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
            "allowed_actions": ["approve", "edit", "set_class", "reject"],
            "resume_actions": ["approve", "edit", "set_class", "reject", "recheck"], "approve_blockers": [], "pending_edits": {},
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
        prepare(client, "retry", {"review": "rv-0001"}, set())  # 없는 쓰기 도구
    with pytest.raises(SiteToolRejected):
        prepare(client, "recheck", {"review": "rv-0001", "link_to": "P-1"}, set())  # recheck가 받지 않는 입력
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


LIMITS = site_actions.UploadLimits(max_bytes=10, max_name_chars=20, max_archive_bytes=30)


def test_prepare_upload_checks_limits_before_sending() -> None:
    card, view = site_actions.prepare_upload("a.md", b"hello", LIMITS)
    assert card is not None and card.action == "upload" and card.file == ("a.md", b"hello")
    card, view = site_actions.prepare_upload("../../etc/b.zip", b"z" * 25, LIMITS)
    assert card is not None and card.action == "upload_batch" and card.file[0] == "b.zip"  # 경로는 떼고 이름만
    for name, data, why in [("a.pdf", b"x", "올릴 수 있는"), ("a.md", b"x" * 11, "너무 큽니다"), ("a.md", b"", "빈 파일"),
                            ("x" * 30 + ".md", b"x", "이름")]:
        card, view = site_actions.prepare_upload(name, data, LIMITS)
        assert card is None and "card_id" not in view and any(why in r for r in view["reasons"]), name


def upload_client(sent: list, status: str = "in_review", duplicate: bool = False) -> SiteClient:
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((request.method, request.url.path))
        doc = {"doc_id": "D1", "doc_no": "doc-0009", "filename": "a.md", "status": "uploaded", "review_no": None,
               "duplicate_of": {"doc_no": "doc-0001", "filename": "a.md"} if duplicate else None}
        if request.url.path == "/api/v1/documents":
            return httpx.Response(201, json=doc)
        if request.url.path == "/api/v1/documents/D1/status":
            return httpx.Response(200, json={**doc, "status": status, "review_no": "rv-0009",
                                             "review_reasons": {"group": "link_required"}})
        if request.url.path == "/api/v1/upload-batches":
            return httpx.Response(201, json={"filename": "b.zip", "documents": [{**doc, "relative_path": "x/a.md", "review_no": None}],
                                             "skipped": [{"path": "x/.DS_Store", "reason": "system_file"}]})
        return httpx.Response(404, json={})

    return SiteClient("http://site/api/v1", httpx.Client(transport=httpx.MockTransport(handler)))


def test_execute_upload_waits_and_relays_server_group() -> None:
    sent: list = []
    card, _ = site_actions.prepare_upload("a.md", b"hello", LIMITS)
    out = site_actions.execute_upload(upload_client(sent), card)
    text, refs = site_actions.upload_text(out)
    assert sent[0] == ("POST", "/api/v1/documents") and refs == ["rv-0009"]
    assert "기존 품번 연결 필요" in text and "바로" not in text


def test_execute_upload_duplicate_and_batch() -> None:
    card, _ = site_actions.prepare_upload("a.md", b"hello", LIMITS)
    sent: list = []
    text, refs = site_actions.upload_text(site_actions.execute_upload(upload_client(sent, duplicate=True), card))
    # 중복이어도 사이트는 처리한다(11/08 확인: doc-0010이 rv-0010이 됨). 경고만 붙이고 결과를 기다린다
    assert "같은 파일이 이미 올라와 있습니다: doc-0001" in text and "rv-0009" in text and any(p.endswith("/status") for _, p in sent)
    card, _ = site_actions.prepare_upload("b.zip", b"zz", LIMITS)
    text, refs = site_actions.upload_text(site_actions.execute_upload(upload_client([]), card))
    assert "문서 1개" in text and "시스템 파일" in text and refs == ["doc-0009"]


def test_recheck_card_follows_web_rules() -> None:
    """웹처럼 resume_actions에 recheck가 있고 저장분이 없을 때만 버튼을 켠다. 중복 후보는 웹 문구로 보인다."""
    dups = [{"part_no": "P-1", "verdict": "suspected", "conflicts": {"length": {}}}, {"part_no": "P-2", "verdict": "confirmed", "conflicts": {}}]
    hint = {"part_nos": ["P-7", "P-8"], "total": 3}
    sent: list = []
    card, view = prepare(client_for(draft(duplicates=dups, document={"filename": "a.md", "recheck": hint}), sent),
                         "recheck", {"review": "rv-0001"}, set())
    assert card is not None and card.body == {"review_round": 1, "comment": ""}
    assert view["duplicates"] == ["P-1 (중복 의심, 핵심 속성 다름: length)", "P-2 (확정 중복)"]
    assert "새 품번 P-7, P-8 외 1건이(가) 등록됐습니다" in view["changes"][0]
    assert view["request"][0]["path"] == f"/drafts/{RID}/recheck" and all(m == "GET" for m, _, _ in sent)
    card, view = prepare(client_for(draft(resume_actions=["set_class", "reject"]), []), "recheck", {"review": "rv-0001"}, set())
    assert card is None and "허용하지 않습니다" in view["reasons"][0]
    card, view = prepare(client_for(draft(pending_edits={"material": {}}), []), "recheck", {"review": "rv-0001"}, set())
    assert card is None and site_actions.RECHECK_PENDING in view["reasons"][0]


def test_execute_recheck_posts_recheck_path() -> None:
    sent: list = []
    client = client_for(draft(), sent)
    card, _ = prepare(client, "recheck", {"review": "rv-0001", "comment": "새 품번 등록됨"}, set())
    execute(client, card, "김검토", None)
    posts = [(path, body) for method, path, body in sent if method == "POST"]
    assert posts == [(f"/api/v1/drafts/{RID}/recheck", {"review_round": 1, "comment": "새 품번 등록됨", "reviewer": "김검토 · 챗봇"})]


def test_recheck_result_text_tells_unread_from_none() -> None:
    view = {"status": "done", "result": {"review_status": "in_review", "review_round": 3, "part_no": None,
                                         "returned_issues": [{"code": "dup", "message": "중복 의심 1건"}]}}
    text = result_text("recheck", "rv-0001", view, ["P-1 (중복 의심)"])
    assert "중복을 다시 확인했습니다" in text and "회차는 3" in text and "• P-1 (중복 의심)" in text and "중복 의심 1건" in text
    assert "지금 중복 후보: 없음" in result_text("recheck", "rv-0001", view, [])
    assert "다시 읽지 못했습니다" in result_text("recheck", "rv-0001", view, None)
