"""A-19 중복 다시 확인(recheck, CR-004 D6·D8). 동기 실행기라 작업 순서를 테스트가 정한다(sleep 없음).

검사 순서(4.3절): 같은 요청 → 200, STALE_ROUND, ACTION_EXISTS, INVALID_STATE, 추출 전 INVALID_STATE(not_extracted),
PENDING_EDITS, 대기열 자리(429), 202.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from registry.api.app import create_app
from registry.config import PROJECT_ROOT
from registry.contracts import ActionView
from registry.lifecycle import RECHECK, resume_actions_for
from registry.llm.gold_llm import GoldLLM
from tests.api_util import ApiFactory, api_factory
from tests.fakes import FakeLLM

GOLD = PROJECT_ROOT / "data" / "gold"
SAME_PART = "spec_03_bom_sts.txt"  # FakeLLM.clean_sample은 같은 추출값을 계속 주므로 두 검토 건이 같은 부품이 된다


def gold(stem: str) -> GoldLLM:
    return GoldLLM.from_file(GOLD / f"{stem}.llm.json")


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def code(res: Any) -> str:
    return res.json()["error"]["code"]


def round_of(draft: dict[str, Any]) -> dict[str, Any]:
    return {"reviewer": "kim", "review_round": draft["review_round"]}


def test_openapi_lists_recheck_route() -> None:
    paths = TestClient(create_app()).get("/openapi.json").json()["paths"]
    assert "post" in paths["/api/v1/drafts/{review_id}/recheck"]


def test_recheck_runs_to_next_round_and_double_click_is_same_action(make: ApiFactory) -> None:
    api = make(gold("spec_01_hexbolt_clean"))
    draft = api.start("spec_01_hexbolt_clean.md")
    rid = draft["review_id"]
    first = api.post(rid, "recheck", **round_of(draft), comment="새 품번 확인")
    second = api.post(rid, "recheck", **round_of(draft))
    assert (first.status_code, second.status_code) == (202, 200)
    assert second.json() == first.json() and first.json()["kind"] == "recheck"
    assert first.json()["action_id"] == f"{rid}-r1"
    api.run()
    done = ActionView.model_validate(api.action(first.json()["action_id"]))
    assert done.status == "done" and done.kind == "recheck" and done.result is not None
    assert (done.result.review_status, done.result.review_round) == ("in_review", 2)
    assert api.draft(rid)["review_round"] == 2
    actions = api.ops.list_review_actions(rid)
    assert [a["action"] for a in actions] == ["recheck"] and actions[0]["payload"]["comment"] == "새 품번 확인"


def test_recheck_shows_part_registered_meanwhile(make: ApiFactory) -> None:
    """B가 기다리는 사이 같은 부품 A가 신규 등록되면, B의 재확인 뒤 payload 후보에 A의 품번이 confirmed로 보인다."""
    api = make(FakeLLM.clean_sample())
    a, b = api.start(SAME_PART), api.start(SAME_PART)
    assert all(d["verdict"] != "confirmed" for d in b["duplicates"])
    approved = api.post(a["review_id"], "approve", **round_of(a))
    api.run()
    part_no = api.action(approved.json()["action_id"])["result"]["part_no"]
    assert part_no is not None and part_no not in [d["part_no"] for d in b["duplicates"]]

    assert api.post(b["review_id"], "recheck", **round_of(b)).status_code == 202
    api.run()
    after = api.draft(b["review_id"])
    assert after["review_round"] == 2
    assert (after["duplicates"][0]["part_no"], after["duplicates"][0]["verdict"]) == (part_no, "confirmed")
    assert after["allowed_actions"] == ["approve", "edit", "set_class", "reject"]  # payload 값은 그대로(D7)


def test_recheck_stale_round_and_action_exists(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"))
    draft = api.start("spec_03_bom_sts.txt")
    rid = draft["review_id"]
    assert api.post(rid, "approve", **round_of(draft)).status_code == 202
    exists = api.post(rid, "recheck", **round_of(draft))  # 같은 라운드에 이미 승인 요청이 있다
    assert exists.status_code == 409 and code(exists) == "ACTION_EXISTS"
    assert exists.json()["error"]["details"] == {"action_id": f"{rid}-r1", "kind": "approve"}
    api.run()  # 차단 오류로 다시 멈춰 라운드 2
    stale = api.post(rid, "recheck", **round_of(draft))  # 라운드 1 화면에서 재확인
    assert stale.status_code == 409 and code(stale) == "STALE_ROUND"
    assert stale.json()["error"]["details"] == {"review_round": 1, "current_round": 2}


def test_recheck_not_in_review_is_invalid_state(make: ApiFactory) -> None:
    api = make(gold("spec_01_hexbolt_clean"))
    draft = api.start("spec_01_hexbolt_clean.md")
    rid = draft["review_id"]
    api.ops.update_review_task(rid, status="failed", failed_reason="테스트")
    res = api.post(rid, "recheck", **round_of(draft))
    assert res.status_code == 409 and code(res) == "INVALID_STATE"
    assert res.json()["error"]["details"] == {"status": "failed"}
    assert api.ops.get_action(f"{rid}-r1") is None


def test_recheck_before_extract_is_refused_with_same_rule_as_resume_actions(make: ApiFactory) -> None:
    api = make(gold("spec_06_bolt_generic"))
    draft = api.start("spec_06_bolt_generic.md")
    rid = draft["review_id"]
    assert RECHECK not in resume_actions_for(draft["allowed_actions"])  # 화면의 resume_actions와 같은 함수
    res = api.post(rid, "recheck", **round_of(draft))
    assert res.status_code == 409 and code(res) == "INVALID_STATE"
    assert res.json()["error"]["details"] == {"reason": "not_extracted", "status": "in_review"}
    assert api.ops.get_action(f"{rid}-r1") is None and api.services.runner.pending == 0  # 실행기에 넣지 않았다
    assert api.client.get(f"/api/v1/documents/{draft['document']['doc_id']}/status").json()["status"] == "in_review"


def test_recheck_with_pending_edits_is_refused_and_keeps_them(make: ApiFactory) -> None:
    api = make(gold("spec_01_hexbolt_clean"))
    draft = api.start("spec_01_hexbolt_clean.md")
    rid = draft["review_id"]
    assert api.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": {"length": "45"}}).status_code == 200
    res = api.post(rid, "recheck", **round_of(draft))
    assert res.status_code == 409 and code(res) == "PENDING_EDITS"
    assert res.json()["error"]["message"] == "반영하지 않은 저장분이 있습니다. 서버에 반영하면 중복도 다시 확인합니다"
    assert res.json()["error"]["details"] == {"prop_keys": ["length"]}
    assert api.draft(rid)["pending_edits"] == {"length": "45"}  # 버리지 않는다
    approve = api.post(rid, "approve", **round_of(draft))
    assert approve.json()["error"]["message"] == "반영하지 않은 저장분이 있습니다. 서버에 반영한 뒤 승인하세요"


def test_recheck_queue_full_is_429(make: ApiFactory) -> None:
    api = make(gold("spec_01_hexbolt_clean"), max_queue=1)
    draft = api.start("spec_01_hexbolt_clean.md")
    rid = draft["review_id"]
    other = api.upload("spec_03_bom_sts.txt").json()
    assert api.process(other["doc_id"]).status_code == 202  # 자리 하나를 차지한다
    full = api.post(rid, "recheck", **round_of(draft))
    assert full.status_code == 429 and code(full) == "QUEUE_FULL"
    assert api.ops.get_action(f"{rid}-r1") is None


@pytest.mark.parametrize("body", [
    {"reviewer": " ", "review_round": 1},
    {"reviewer": "kim", "review_round": 1, "comment": "x" * 1001},
    {"reviewer": "kim"},
    {"reviewer": "kim", "review_round": 1, "edits": {"length": "30"}},  # 모르는 필드
])
def test_recheck_request_contract_is_422(make: ApiFactory, body: dict[str, Any]) -> None:
    api = make(gold("spec_01_hexbolt_clean"))
    draft = api.start("spec_01_hexbolt_clean.md")
    res = api.client.post(f"/api/v1/drafts/{draft['review_id']}/recheck", json=body)
    assert res.status_code == 422 and code(res) == "INVALID_REQUEST"
