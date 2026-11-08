"""데모 백엔드(REGISTRY_BACKEND=gold)의 여러 부품 사양서(CR-012 7.4절). Neo4j·LLM·네트워크 없이 실제 규칙으로 돈다.

spec_09를 올려 시작하면 분할 확인 대기로 끝나고(자동 시작도 건너뛴다), 확인하면 형제가 생기며, 후보마다 GoldLibrary가 자기 후보의
gold 응답을 줘서 운영 DB에 쌓이는 첫 검토 payload가 gold 실행(run_gold_multi)과 같다. 분할 확인 API(A-36·A-37)와 그 화면 흐름은
API 병합 뒤 몫이라 여기서는 서비스 함수(confirm_split)로 확인한다.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from registry import service
from registry.api.app import create_app
from registry.api.auto_start import AutoStarter
from registry.api.deps import ApiServices
from registry.api.gates import ConcurrencyGate
from registry.api.runner import Runner
from registry.config import AutoStartSettings, Settings, load_settings
from registry.context import Backend, build_backend
from registry.llm.gold_llm import GoldLibrary
from registry.split import SplitDecision
from tests.api_util import Api
from tests.conftest import TEST_ENV, with_auto_confirm
from tests.gold.conftest import MULTI_SPECS, load_gold, run_gold_multi

GOLD_ENV = {**TEST_ENV, "REGISTRY_BACKEND": "gold"}
IDS = ("review_id", "review_no", "doc_id", "doc_no")


def demo_services(settings: Settings) -> Iterator[tuple[Api, Backend]]:
    backend = build_backend(settings)
    runner = Runner(backend.ctx, backend.open_graph, max_queue=20, sync=True, proposals=backend.proposals)
    svc = ApiServices(ctx=backend.ctx, runner=runner, settings=settings, proposals=backend.proposals,
                      ontology_versions=backend.ontology_versions,
                      download_gate=ConcurrencyGate(settings.api.max_concurrent_downloads),
                      batch_gate=ConcurrencyGate(settings.upload.batch.max_concurrent),
                      search_gate=ConcurrencyGate(settings.part_search.max_concurrent),
                      proposal_graphs=backend.proposal_graphs)
    yield Api(client=TestClient(create_app(svc)), services=svc), backend
    runner.close()
    backend.close()


@pytest.fixture
def demo() -> Iterator[tuple[Api, Backend]]:
    """수동 확인 경로: 자동 확정을 끈다(11/09, tests/conftest.with_auto_confirm)."""
    yield from demo_services(with_auto_confirm(load_settings(environ=GOLD_ENV, dotenv_path=None), enabled=False))


@pytest.fixture
def demo_auto() -> Iterator[tuple[Api, Backend]]:
    """settings.yaml 그대로: 애매함 없는 분할은 자동 확정한다."""
    yield from demo_services(load_settings(environ=GOLD_ENV, dotenv_path=None))


def stored_payload(api: Api, review_id: str) -> dict[str, Any]:
    """운영 DB review_payload의 첫 검토 payload(웹 검토 화면이 읽는 값). 표시 번호·id는 실행마다 달라 뺀다."""
    payload = api.ops.current_payload(review_id)
    assert payload is not None, review_id
    return {k: v for k, v in payload.items() if k not in IDS}


@pytest.mark.parametrize("stem", MULTI_SPECS)
def test_demo_waits_for_confirmation_then_each_candidate_gets_its_own_gold_review(
        demo: tuple[Api, Backend], stem: str, tmp_path: Path) -> None:
    api, backend = demo
    gold, ops = load_gold(stem), api.ops
    doc = api.upload(gold["source"], **{k: v for k, v in gold["inputs"].items() if v})
    assert doc.status_code == 201, doc.text
    doc_id, first_id = doc.json()["doc_id"], doc.json()["review_id"]
    starter = AutoStarter(api.services, AutoStartSettings(enabled=True, max_waiting=20, retry_seconds=30))

    assert starter.feed_once() == 1  # 자동 시작이 후보 1을 넣는다
    api.run()
    record = ops.get_source_doc(doc_id)
    assert record is not None and record["plan_status"] == "proposed"  # 확인 대기: 그래프를 돌리지 않았다
    assert [(t["review_id"], t["status"]) for t in ops.tasks_of_doc(doc_id)] == [(first_id, "uploaded")]
    assert ops.current_payload(first_id) is None
    assert starter.feed_once() == 0  # 확인 대기 문서는 자동 시작이 건너뛴다

    plan = service.confirm_split(backend.ctx, doc_id, SplitDecision("split"), decided_by="gold")
    tasks = ops.tasks_of_doc(doc_id)
    assert [t["candidate_no"] for t in tasks] == list(range(1, len(plan.candidates) + 1))
    assert tasks[0]["review_id"] == first_id and all(t["status"] == "uploaded" for t in tasks)
    assert starter.feed_once() == len(tasks)  # 형제까지 후보 번호 순으로 들어간다
    api.run()

    expected = run_gold_multi(stem, tmp_path)
    library = backend.ctx.llm
    assert isinstance(library, GoldLibrary)
    for task in ops.tasks_of_doc(doc_id):
        number = task["candidate_no"]
        assert library.for_review(task["review_id"]).name.endswith(f"#{number}")  # 후보의 응답을 쓴다
        want = expected.run_of(number).payload
        assert want is not None
        assert stored_payload(api, task["review_id"]) == {k: v for k, v in want.items() if k not in IDS}, number


@pytest.mark.parametrize("stem", MULTI_SPECS)
def test_demo_flow_through_the_split_api(demo: tuple[Api, Backend], stem: str, tmp_path: Path) -> None:
    """화면과 같은 길: 업로드 → 자동 시작 → 목록의 확인 대기 → A-36 → A-37 → 후보마다 A-04가 gold와 같다."""
    api, _ = demo
    gold = load_gold(stem)
    doc = api.upload(gold["source"], **{k: v for k, v in gold["inputs"].items() if v})
    assert doc.status_code == 201, doc.text
    doc_id = doc.json()["doc_id"]
    starter = AutoStarter(api.services, AutoStartSettings(enabled=True, max_waiting=20, retry_seconds=30))
    assert starter.feed_once() == 1
    api.run()

    pending = api.client.get("/api/v1/documents", params={"plan_state": "proposed"}).json()
    assert [d["doc_id"] for d in pending["items"]] == [doc_id] and pending["items"][0]["plan_state"] == "proposed"
    assert api.process(doc_id).status_code == 409  # SPLIT_CONFIRM_REQUIRED

    view = api.client.get(f"/api/v1/documents/{doc_id}/split").json()
    assert view["plan_state"] == "proposed" and view["allowed"] == ["split_proposal", "no_split"]
    assert [c["candidate_no"] for c in view["proposal"]["candidates"]] == [c["candidate_no"] for c in gold["plan"]["candidates"]]

    done = api.client.post(f"/api/v1/documents/{doc_id}/split", json={"action": "split", "reviewer": "kim"})
    assert done.status_code == 200, done.text
    assert api.client.get(f"/api/v1/documents/{doc_id}/split").json()["allowed"] == []  # 확인됨: 읽기 전용
    assert api.client.post(f"/api/v1/documents/{doc_id}/split", json={"action": "split", "reviewer": "kim"}).status_code == 409
    assert starter.feed_once() == len(gold["plan"]["candidates"])
    api.run()

    expected = run_gold_multi(stem, tmp_path)
    detail = api.client.get(f"/api/v1/documents/{doc_id}/status").json()
    assert [c["candidate_no"] for c in detail["candidates"]] == [c["candidate_no"] for c in gold["plan"]["candidates"]]
    for summary in detail["candidates"]:
        number = summary["candidate_no"]
        draft = api.draft(summary["review_id"])
        assert draft["document"]["candidate"]["candidate_no"] == number
        assert draft["document"]["candidate"]["candidate_count"] == len(detail["candidates"])
        want = expected.run_of(number).payload
        assert want is not None
        assert {k: v for k, v in draft.items() if k in want and k not in IDS} == {k: v for k, v in want.items() if k not in IDS}, number


def test_demo_fails_clearly_when_the_confirmed_plan_no_longer_matches_the_prepared_candidates(
        demo: tuple[Api, Backend]) -> None:
    """후보를 빼면 번호가 바뀌어 다른 행의 gold 응답을 줄 수 있다: 데모는 조용히 틀리지 않고 그 후보를 failed로 둔다."""
    api, backend = demo
    gold = load_gold("spec_09_mixed_table")
    doc = api.upload(gold["source"], **{k: v for k, v in gold["inputs"].items() if v})
    doc_id = doc.json()["doc_id"]
    starter = AutoStarter(api.services, AutoStartSettings(enabled=True, max_waiting=20, retry_seconds=30))
    assert starter.feed_once() == 1
    api.run()
    plan = service.confirm_split(backend.ctx, doc_id, SplitDecision("split", exclude=(5,)), decided_by="gold")
    assert len(plan.candidates) == len(gold["plan"]["candidates"]) - 1
    assert starter.feed_once() == len(plan.candidates)
    api.run()
    tasks = api.ops.tasks_of_doc(doc_id)
    assert [t["status"] for t in tasks] == ["failed"] * len(tasks)
    assert all("GoldLLMExhausted" in (t["failed_reason"] or "") and "후보" in (t["failed_reason"] or "") for t in tasks)


@pytest.mark.parametrize("stem", MULTI_SPECS)
def test_demo_confirms_an_unambiguous_split_by_itself_and_each_candidate_gets_its_gold_review(
        demo_auto: tuple[Api, Backend], stem: str, tmp_path: Path) -> None:
    """11/09: spec_09·spec_10은 애매함 없는 분할이라 확인 없이 확정된다. 이어서 자동 시작이 후보를 처리해 gold와 같은 첫 검토 payload가 쌓인다."""
    api, _ = demo_auto
    gold, ops = load_gold(stem), api.ops
    doc = api.upload(gold["source"], **{k: v for k, v in gold["inputs"].items() if v})
    assert doc.status_code == 201, doc.text
    doc_id = doc.json()["doc_id"]
    starter = AutoStarter(api.services, AutoStartSettings(enabled=True, max_waiting=20, retry_seconds=30))
    assert starter.feed_once() == 1
    api.run()
    plan = ops.doc_plan(doc_id)
    assert plan is not None and (plan["plan_status"], plan["plan_decided_by"]) == ("confirmed", "auto-split v1")
    tasks = ops.tasks_of_doc(doc_id)
    assert [t["candidate_no"] for t in tasks] == [c["candidate_no"] for c in gold["plan"]["candidates"]]
    assert all(t["status"] == "uploaded" for t in tasks)
    assert starter.feed_once() == len(tasks)  # 후보 1과 형제가 후보 번호 순으로 들어간다
    api.run()
    expected = run_gold_multi(stem, tmp_path)
    for task in ops.tasks_of_doc(doc_id):
        want = expected.run_of(task["candidate_no"]).payload
        assert want is not None
        assert stored_payload(api, task["review_id"]) == {k: v for k, v in want.items() if k not in IDS}, task["candidate_no"]
