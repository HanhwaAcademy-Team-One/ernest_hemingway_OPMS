"""A-20 결정 이력과 웹 요청의 입력 상한 422(CR-004 U4, 7.1 '이력').

TestClient + GoldLLM + InMemoryProductRepo + 임시 SQLite·InMemorySaver + 동기 실행기(tests/api_util.py).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from registry import service
from registry.api.app import create_app
from registry.config import PROJECT_ROOT
from registry.contracts import COMMENT_MAX_LEN, REVIEWER_MAX_LEN, RecheckIn, ReviewHistoryView
from registry.llm.gold_llm import GoldLLM
from tests import scenarios as sc
from tests.api_util import Api, ApiFactory, api_factory

GOLD = PROJECT_ROOT / "data" / "gold"
NEW_SPEC03 = {"material": "SUS304", "strengthGrade": "A2-70"}
HISTORY = "/api/v1/reviews/{}/history"


def gold(stem: str) -> GoldLLM:
    return GoldLLM.from_file(GOLD / f"{stem}.llm.json")


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def history(api: Api, review_id: str) -> ReviewHistoryView:
    res = api.client.get(HISTORY.format(review_id))
    assert res.status_code == 200, res.text
    return ReviewHistoryView.model_validate(res.json())


def round_of(draft: dict[str, Any], reviewer: str = "kim") -> dict[str, Any]:
    return {"reviewer": reviewer, "review_round": draft["review_round"]}


# ---------------------------------------------------------------- A-20


def test_a20_is_declared_in_openapi() -> None:
    paths = TestClient(create_app()).get("/openapi.json").json()["paths"]
    assert "get" in paths["/api/v1/reviews/{review_id}/history"]


def test_a20_404_for_unknown_review(make: ApiFactory) -> None:
    api = make()
    res = api.client.get(HISTORY.format("NOPE"))
    assert res.status_code == 404 and res.json()["error"]["code"] == "DRAFT_NOT_FOUND"


def test_a20_uploaded_has_no_entries(make: ApiFactory) -> None:
    api = make(gold("spec_01_hexbolt_clean"))
    doc = api.upload("spec_01_hexbolt_clean.md").json()
    view = history(api, doc["review_id"])
    assert (view.status, view.entries, view.omitted, view.part_no) == ("uploaded", [], 0, None)
    assert view.review_no == doc["review_no"]


def test_a20_web_edit_and_link_approve_with_comment(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"))
    draft = api.start("spec_03_bom_sts.txt")
    rid = draft["review_id"]
    api.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": NEW_SPEC03})
    api.post(rid, "apply", **round_of(draft))
    api.run()
    draft = api.draft(rid)
    memo = "기존 품번과 같은 부품\n<script>alert(1)</script>"
    res = api.post(rid, "approve", **round_of(draft, "이영희"), link_to="P-00000000001", comment=memo)
    assert res.status_code == 202
    api.run()

    view = history(api, rid)
    assert (view.status, view.part_no, view.omitted) == ("registered", "P-00000000001", 0)
    edit, approve = view.entries
    assert (edit.review_round, edit.action, edit.outcome, edit.edits) == (1, "edit", "applied", NEW_SPEC03)
    assert (approve.review_round, approve.action, approve.reviewer) == (2, "approve", "이영희")
    assert (approve.link_to, approve.comment, approve.comment_truncated) == ("P-00000000001", memo, False)
    assert approve.outcome == "applied" and approve.returned_issues == [] and approve.decided_at


def test_a20_reject_keeps_reason_comment_and_discarded_edits(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"))
    draft = api.start("spec_03_bom_sts.txt")
    rid = draft["review_id"]
    api.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": {"material": "SUS316"}})
    api.post(rid, "reject", **round_of(draft), reject_reason="LOW_QUALITY", comment="스캔 품질이 낮음")
    api.run()
    (entry,) = history(api, rid).entries
    assert (entry.action, entry.reject_reason, entry.comment) == ("reject", "LOW_QUALITY", "스캔 품질이 낮음")
    assert entry.discarded_edits == {"material": "SUS316"} and entry.outcome == "applied"


def test_a20_shows_cli_decision(make: ApiFactory) -> None:
    api = make(gold("spec_01_hexbolt_clean"))
    draft = api.start("spec_01_hexbolt_clean.md")
    rid = draft["review_id"]
    decision = {"action": "reject", "reviewer": "cli", "reject_reason": "OTHER", "comment": "CLI에서 반려"}
    with api.services.runner.open_graph() as graph:  # CLI resume과 같은 경로(service.resume_run)
        service.resume_run(graph, api.services.ctx, draft["document"]["review_no"], decision)
    view = history(api, rid)
    assert view.status == "rejected"
    (entry,) = view.entries
    assert (entry.reviewer, entry.action, entry.comment, entry.outcome) == ("cli", "reject", "CLI에서 반려", "applied")


def test_a20_new_part_approve_returned_by_stale(make: ApiFactory) -> None:
    appearing = sc.AppearingDuplicate("P-00000000001")
    api = make(gold("spec_01_hexbolt_clean"),
               node_overrides={"dedupe": appearing.dedupe, "register": appearing.register})
    draft = api.start("spec_01_hexbolt_clean.md")
    rid = draft["review_id"]
    api.post(rid, "approve", **round_of(draft), comment="신규로 등록")
    api.run()
    assert api.draft(rid)["review_round"] == 2

    view = history(api, rid)
    assert view.status == "in_review"
    (entry,) = view.entries
    assert (entry.action, entry.outcome, entry.comment) == ("approve", "returned", "신규로 등록")
    assert [i.code for i in entry.returned_issues] == ["duplicate_appeared"]


def test_a20_invalid_decision_is_not_applied(make: ApiFactory) -> None:
    api = make(gold("spec_06_bolt_generic"))
    draft = api.start("spec_06_bolt_generic.md")
    rid = draft["review_id"]
    assert draft["allowed_actions"] == ["set_class", "reject"]
    with api.services.runner.open_graph() as graph:  # 추출 전 approve(CLI만 보낼 수 있다)
        service.resume_run(graph, api.services.ctx, rid, {"action": "approve", "reviewer": "cli"})
    (entry,) = history(api, rid).entries
    assert entry.outcome == "not_applied" and [i.code for i in entry.returned_issues] == ["invalid_decision"]


def test_a20_reads_only_decision_rounds_plus_one(make: ApiFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    api = make(gold("spec_03_bom_sts"))
    draft = api.start("spec_03_bom_sts.txt")
    rid = draft["review_id"]
    api.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": NEW_SPEC03})
    api.post(rid, "apply", **round_of(draft))
    api.run()
    draft = api.draft(rid)
    api.post(rid, "approve", **round_of(draft))  # confirmed를 신규로: duplicate_unresolved로 되돌아온다(라운드 3)
    api.run()
    assert api.ops.list_payload_rounds(rid) == [1, 2, 3]

    asked: list[list[int]] = []
    original = api.ops.review_history_rows  # 한 읽기 트랜잭션에서 읽는다(B2-FIX). 읽을 라운드를 엿본다

    def spy(review_id: str, payload_rounds: Any) -> Any:
        def rounds(actions: list[dict[str, Any]]) -> list[int]:
            asked.append(list(payload_rounds(actions)))
            return asked[-1]
        return original(review_id, rounds)

    monkeypatch.setattr(api.ops, "review_history_rows", spy)
    view = history(api, rid)
    assert asked == [[2, 3]]  # 결정이 있는 라운드(1·2) + 1. 라운드 1 payload는 읽지 않는다
    assert [(e.action, e.outcome) for e in view.entries] == [("edit", "applied"), ("approve", "returned")]
    assert [i.code for i in view.entries[1].returned_issues] == ["duplicate_unresolved"]


def test_list_review_actions_has_created_at_and_payload_issues_by_round(make: ApiFactory) -> None:
    api = make(gold("spec_01_hexbolt_clean"))
    draft = api.start("spec_01_hexbolt_clean.md")
    rid = draft["review_id"]
    api.post(rid, "approve", **round_of(draft))
    api.run()
    (row,) = api.ops.list_review_actions(rid)
    assert row["created_at"] and row["action"] == "approve"
    assert api.ops.list_review_payload_issues(rid, []) == {}
    found = api.ops.list_review_payload_issues(rid, [1, 2, 9])
    assert list(found) == [1] and found[1] == api.ops.current_payload(rid)["issues"]  # type: ignore[index]


# ---------------------------------------------------------------- 입력 상한(D19): 웹 요청 모델의 422

# (메서드, 경로, 그 밖의 필수 필드, comment를 받는가). review_id가 없어도 본문 검증이 먼저라 422가 나온다
ROUTES = [
    ("PATCH", "/api/v1/drafts/R1", {"edits": {}}, False),  # A-05
    ("POST", "/api/v1/drafts/R1/approve", {}, True),  # A-06
    ("POST", "/api/v1/drafts/R1/reject", {"reject_reason": "OTHER"}, True),  # A-07
    ("POST", "/api/v1/drafts/R1/apply", {}, False),  # A-12
    ("POST", "/api/v1/drafts/R1/class", {"class_code": "HexBolt"}, True),  # A-13
    ("POST", "/api/v1/drafts/R1/ontology-proposals", {}, False),  # A-17
    ("POST", "/api/v1/drafts/R1/recheck", {}, True),  # A-19
]
ROUTE_IDS = ["A-05", "A-06", "A-07", "A-12", "A-13", "A-17", "A-19"]
COMMENT_ROUTES = [r for r in ROUTES if r[3]]
COMMENT_IDS = [i for i, r in zip(ROUTE_IDS, ROUTES, strict=True) if r[3]]

# 테스트 소스에 보이지 않는 문자 리터럴을 쓰지 않는다(chr 표기)
BAD_REVIEWERS = ["", "  ", "가" * (REVIEWER_MAX_LEN + 1), chr(0x07), chr(0x202E), "kim" + chr(0x202E),
                 chr(0xFEFF), chr(0x200B), chr(0x200B) + "kim", chr(0x200E), chr(0x2028), chr(0x00A0), chr(0x3000),
                 chr(0x3164), chr(0xFE0F), chr(0xE0041)]
BAD_REVIEWER_IDS = ["empty", "blank", "201", "U+0007", "U+202E", "kim-U+202E", "U+FEFF", "U+200B", "U+200B-kim",
                    "U+200E", "U+2028", "U+00A0", "U+3000", "U+3164", "U+FE0F", "U+E0041"]
GOOD_REVIEWERS = ["kim", "김대영", "Kim O'Neil", chr(0x1F600), "가" * REVIEWER_MAX_LEN]
BAD_COMMENTS = ["x" * (COMMENT_MAX_LEN + 1), chr(0x00), chr(0x202E), chr(0xFEFF), "a" + chr(0x200B) + "b"]
GOOD_COMMENTS = ["줄 하나\n줄 둘\r\n\t들여쓰기", chr(0x1F600) + " 확인", "한글 메모", "전각" + chr(0x3000) + "공백",
                 "x" * COMMENT_MAX_LEN, ""]


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    """본문 검증만 보는 테스트는 앱 하나를 함께 쓴다(검토 건을 만들지 않는다)."""
    factories = api_factory(tmp_path_factory.mktemp("limits"))
    yield next(factories)().client
    next(factories, None)  # 열린 연결을 닫는다


def send(client: TestClient, method: str, path: str, body: dict[str, Any]) -> Any:
    return client.request(method, path, json=body)


def assert_no_raw_input(res: Any, raw: str) -> None:
    """422 본문(details 포함)에 입력 원문을 되돌려 싣지 않는다(6.5절)."""
    body = res.json()
    assert body["error"]["code"] == "INVALID_REQUEST"
    for err in body["error"]["details"]["errors"]:
        assert set(err) == {"loc", "msg"}  # pydantic 오류의 input·ctx를 싣지 않는다
    if raw.strip():
        assert raw not in res.text
    unsafe = {ch for ch in raw if not ch.isprintable() and ch not in "\t\n\r"}
    assert not unsafe & set(res.content.decode("utf-8"))


@pytest.mark.parametrize("reviewer", BAD_REVIEWERS, ids=BAD_REVIEWER_IDS)
@pytest.mark.parametrize(("method", "path", "extra", "_c"), ROUTES, ids=ROUTE_IDS)
def test_bad_reviewer_is_422(client: TestClient, method: str, path: str, extra: dict[str, Any], _c: bool,
                             reviewer: str) -> None:
    res = send(client, method, path, {**extra, "reviewer": reviewer, "review_round": 1})
    assert res.status_code == 422, res.text
    assert_no_raw_input(res, reviewer)


@pytest.mark.parametrize("reviewer", GOOD_REVIEWERS, ids=["kim", "hangul", "apostrophe", "emoji", "200"])
@pytest.mark.parametrize(("method", "path", "extra", "_c"), ROUTES, ids=ROUTE_IDS)
def test_good_reviewer_passes_validation(client: TestClient, method: str, path: str, extra: dict[str, Any], _c: bool,
                                         reviewer: str) -> None:
    res = send(client, method, path, {**extra, "reviewer": reviewer, "review_round": 1})
    assert res.status_code == 404 and res.json()["error"]["code"] == "DRAFT_NOT_FOUND"  # 검증을 지나 검토 건 조회까지


@pytest.mark.parametrize("comment", BAD_COMMENTS, ids=["1001", "U+0000", "U+202E", "U+FEFF", "U+200B"])
@pytest.mark.parametrize(("method", "path", "extra", "_c"), COMMENT_ROUTES, ids=COMMENT_IDS)
def test_bad_comment_is_422(client: TestClient, method: str, path: str, extra: dict[str, Any], _c: bool,
                            comment: str) -> None:
    res = send(client, method, path, {**extra, "reviewer": "kim", "review_round": 1, "comment": comment})
    assert res.status_code == 422, res.text
    assert_no_raw_input(res, comment)


@pytest.mark.parametrize("comment", GOOD_COMMENTS, ids=["newline-tab", "emoji", "hangul", "U+3000", "1000", "empty"])
@pytest.mark.parametrize(("method", "path", "extra", "_c"), COMMENT_ROUTES, ids=COMMENT_IDS)
def test_good_comment_passes_validation(client: TestClient, method: str, path: str, extra: dict[str, Any], _c: bool,
                                        comment: str) -> None:
    res = send(client, method, path, {**extra, "reviewer": "kim", "review_round": 1, "comment": comment})
    assert res.status_code == 404 and res.json()["error"]["code"] == "DRAFT_NOT_FOUND"


@pytest.mark.parametrize("reviewer", BAD_REVIEWERS, ids=BAD_REVIEWER_IDS)
def test_recheck_in_rejects_bad_reviewer(reviewer: str) -> None:
    """A-19 요청 모델(RecheckIn)도 같은 타입이다. 라우트 수준 422는 ROUTES의 A-19 행이 같은 표본으로 본다."""
    with pytest.raises(ValueError):
        RecheckIn.model_validate({"reviewer": reviewer, "review_round": 1})


def test_type_error_422_does_not_echo_input(client: TestClient) -> None:
    """형식이 다른 값(숫자 자리에 문자열 등)도 details에 input을 싣지 않는다."""
    raw = "비밀-원문-" + chr(0x202E)
    res = send(client, "POST", "/api/v1/drafts/R1/approve", {"reviewer": "kim", "review_round": raw})
    assert res.status_code == 422
    assert_no_raw_input(res, raw)
