"""쓰기 확인 카드·실행 단위 테스트. 네트워크 없이 httpx.MockTransport로 사이트 API를 흉내 낸다."""

import json

import httpx
import pytest

import site_actions
from site_actions import CardStore, approve_reasons, execute, prepare, result_text
from site_tools import SiteClient, SiteToolRejected

RID = "01M6X1VS6GFZ0246BPHF3BWQP5"


def draft(**over):
    base = {"review_no": "rv-0001", "review_round": 1, "document": {"filename": "a.md"}, "class": {"label": "육각볼트"},
            "allowed_actions": ["approve", "edit", "set_class", "reject"], "approve_blockers": [], "pending_edits": {},
            "duplicates": [], "issues": [], "properties": [{"prop_key": "material", "label": "재질", "value": None, "raw_value": "STS"}]}
    return {**base, **over}


def client_for(d: dict, sent: list[tuple[str, str, dict | None]]) -> SiteClient:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        sent.append((request.method, request.url.path, body))
        path = request.url.path.removeprefix("/api/v1")
        if path == "/documents":
            return httpx.Response(200, json={"items": [{"review_no": "rv-0001", "review_id": RID, "doc_no": "doc-0001", "doc_id": RID,
                                                        "filename": "a.md", "status": "in_review"}], "total": 1})
        if path == f"/drafts/{RID}" and request.method == "GET":
            return httpx.Response(200, json=d)
        if path == f"/drafts/{RID}" and request.method == "PATCH":
            return httpx.Response(200, json=d)
        if path.startswith(f"/drafts/{RID}/"):
            return httpx.Response(202, json={"action_id": "A1", "status": "queued"})
        if path == "/actions/A1":
            return httpx.Response(200, json={"action_id": "A1", "status": "done", "kind": "approve", "error": None,
                                             "result": {"review_status": "registered", "review_round": 1, "part_no": "P-00000000016",
                                                        "returned_issues": []}})
        return httpx.Response(404, json={"detail": "x"})

    return SiteClient("http://site/api/v1", httpx.Client(transport=httpx.MockTransport(handler)))


def test_approve_reasons_follow_web_rules() -> None:
    assert approve_reasons(draft(), None, False) == []
    blocked = draft(approve_blockers=["missing_required:strengthGrade"],
                    issues=[{"code": "missing_required", "prop_key": "strengthGrade", "message": "강도 등급이 없습니다"}])
    assert "강도 등급이 없습니다" in approve_reasons(blocked, None, False)[0]
    confirmed = draft(duplicates=[{"part_no": "P-3", "verdict": "confirmed", "conflicts": {}}])
    assert "확정 중복" in approve_reasons(confirmed, None, False)[0]
    assert approve_reasons(confirmed, "P-3", False) == []
    assert "중복 후보 중에서" in approve_reasons(confirmed, "P-9", False)[0]
    conflict = draft(duplicates=[{"part_no": "P-3", "verdict": "suspected", "conflicts": {"length": {}}}])
    assert "핵심 속성이 다릅니다" in approve_reasons(conflict, "P-3", False)[0]
    assert approve_reasons(conflict, "P-3", True) == []
    assert "추출하지 않았습니다" in approve_reasons(draft(allowed_actions=["set_class", "reject"]), None, False)[0]


def test_prepare_makes_no_write_and_blocked_card_has_no_id() -> None:
    sent: list = []
    card, view = prepare(client_for(draft(), sent), "approve", {"review": "rv-0001"}, {"HexBolt"})
    assert card is not None and view["card_id"] == card.card_id and card.body["review_round"] == 1
    assert all(method == "GET" for method, _, _ in sent)
    sent.clear()
    card, view = prepare(client_for(draft(approve_blockers=["x:-"]), sent), "approve", {"review": "rv-0001"}, {"HexBolt"})
    assert card is None and "card_id" not in view and view["reasons"]


def test_prepare_rejects_bad_input() -> None:
    client = client_for(draft(), [])
    with pytest.raises(SiteToolRejected):
        prepare(client, "recheck", {"review": "rv-0001"}, set())
    with pytest.raises(SiteToolRejected):
        prepare(client, "set_class", {"review": "rv-0001", "class_code": "Nope"}, {"HexBolt"})
    with pytest.raises(SiteToolRejected):
        prepare(client, "edit", {"review": "rv-0001", "colour": "red"}, set())
    with pytest.raises(SiteToolRejected):
        prepare(client, "reject", {"review": "rv-0001", "reject_reason": "BAD"}, set())


def test_card_is_single_use() -> None:
    store = CardStore()
    card, _ = prepare(client_for(draft(), []), "approve", {"review": "rv-0001"}, set())
    store.add(card)
    assert store.take(card.card_id) is card
    with pytest.raises(SiteToolRejected):
        store.take(card.card_id)
    with pytest.raises(SiteToolRejected):
        store.take("unknown")


def test_execute_approve_adds_reviewer_and_waits_for_action() -> None:
    sent: list = []
    client = client_for(draft(), sent)
    card, _ = prepare(client, "approve", {"review": "rv-0001"}, set())
    view = execute(client, card, "김검토", None)
    method, path, body = next(s for s in sent if s[0] == "POST")
    assert path.endswith(f"/drafts/{RID}/approve") and body["reviewer"] == "김검토" + site_actions.REVIEWER_SUFFIX
    assert body["review_round"] == 1 and body["link_to"] is None
    assert result_text("approve", "rv-0001", view) == "rv-0001을 P-00000000016로 등록했습니다."


def test_execute_edit_saves_then_applies() -> None:
    sent: list = []
    client = client_for(draft(), sent)
    card, view = prepare(client, "edit", {"review": "rv-0001", "material": "SUS304"}, set())
    assert view["changes"] == ["재질: STS → SUS304"]
    execute(client, card, "김검토", None)
    writes = [(m, p.rsplit("/", 1)[-1]) for m, p, _ in sent if m != "GET"]
    assert writes == [("PATCH", RID), ("POST", "apply")]
    assert next(b for m, _, b in sent if m == "PATCH")["edits"] == {"material": "SUS304"}


def test_execute_reject_needs_reason_and_reviewer() -> None:
    client = client_for(draft(), [])
    card, view = prepare(client, "reject", {"review": "rv-0001"}, set())
    assert view["needs"] == ["reject_reason"]
    with pytest.raises(SiteToolRejected):
        execute(client, card, "김검토", None)
    with pytest.raises(SiteToolRejected):
        execute(client, card, "  ", "NOT_PART")
