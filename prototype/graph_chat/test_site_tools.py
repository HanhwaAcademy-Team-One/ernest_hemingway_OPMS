"""사이트 조회 도구 단위 테스트. 네트워크 없이 httpx.MockTransport로 사이트 API를 흉내 낸다."""

import httpx
import pytest

from site_tools import (SiteAmbiguous, SiteClient, SiteNotFound, SiteToolRejected, check_call, criterion, project_draft,
                        project_generic, tool_catalog)

REVIEW_ID = "01M6X1WEFMQ195RV6S7NYA4DAG"


def fake_client(seen: list[httpx.Request]) -> SiteClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/api/v1/documents":
            return httpx.Response(200, json={"items": [
                {"review_no": "rv-0003", "review_id": REVIEW_ID, "doc_no": "doc-0003", "doc_id": REVIEW_ID, "filename": "spec_03_bom.txt", "status": "in_review"},
                {"review_no": "rv-0004", "review_id": "X" * 26, "doc_no": "doc-0004", "doc_id": "X" * 26, "filename": "spec_04_flange.md", "status": "in_review"},
            ], "total": 2})
        if request.url.path == f"/api/v1/reviews/{REVIEW_ID}/history":
            return httpx.Response(200, json={"review_no": "rv-0003", "entries": [{"action": "approve"}]})
        return httpx.Response(404, json={"detail": "not found"})

    return SiteClient("http://site/api/v1", httpx.Client(transport=httpx.MockTransport(handler)))


def test_check_call_rejects_unknown_tool_and_args() -> None:
    with pytest.raises(SiteToolRejected):
        check_call("approve", [("review", "rv-0001")])  # 쓰기 도구는 목록에 없다
    with pytest.raises(SiteToolRejected):
        check_call("review_detail", [])
    with pytest.raises(SiteToolRejected):
        check_call("review_queue", [("tab", "everything")])
    with pytest.raises(SiteToolRejected):
        check_call("parts", [("limit", "3")])
    assert check_call("review_queue", [("tab", "approvable")]).args == {"tab": "approvable"}


def test_part_search_needs_class_and_a_condition() -> None:
    with pytest.raises(SiteToolRejected):
        check_call("part_search", [("threadSize", "M8")])
    with pytest.raises(SiteToolRejected):
        check_call("part_search", [("class_code", "HexBolt")])
    assert check_call("part_search", [("class_code", "HexBolt"), ("threadSize", "M8")]).args["threadSize"] == "M8"


def test_criterion_forms() -> None:
    assert criterion("threadSize", "M8") == {"kind": "equals", "prop_key": "threadSize", "value": "M8"}
    assert criterion("length", "25..40") == {"kind": "range", "prop_key": "length", "min": "25", "max": "40"}
    assert criterion("length", ">=30") == {"kind": "range", "prop_key": "length", "min": "30"}
    assert criterion("length", "<=30") == {"kind": "range", "prop_key": "length", "max": "30"}


def test_review_no_is_resolved_to_id_and_path_is_escaped() -> None:
    seen: list[httpx.Request] = []
    client = fake_client(seen)
    result = client.run(check_call("review_history", [("review", "rv-0003")]))
    assert result.request["path"] == f"/reviews/{REVIEW_ID}/history"
    assert result.rows == [{"action": "approve"}]
    # 표시 번호도 ULID도 아니면 파일 이름으로 찾는다. 경로 문자는 파일 이름 검색어일 뿐이다
    assert client.run(check_call("review_history", [("review", "spec_03")])).request["path"] == f"/reviews/{REVIEW_ID}/history"
    with pytest.raises(SiteNotFound):
        client.run(check_call("review_history", [("review", "../../parts")]))
    with pytest.raises(SiteAmbiguous) as ambiguous:
        client.run(check_call("review_history", [("review", "spec_0")]))  # 두 개가 걸리면 사람에게 고르게 한다
    assert [d["doc_no"] for d in ambiguous.value.candidates] == ["doc-0003", "doc-0004"]
    with pytest.raises(SiteNotFound):
        client.run(check_call("part_detail", [("part_no", "../drafts/x")]))
    assert seen[-1].url.raw_path.endswith(b"/parts/..%2Fdrafts%2Fx")


def test_draft_projection_keeps_server_judgement_verbatim() -> None:
    raw = {"review_no": "rv-0003", "doc_no": "doc-0003", "document": {"filename": "a.txt"}, "class": {"code": "HexBolt", "label": "육각볼트"},
           "properties": [{"prop_key": "threadSize", "label": "나사 규격", "value": "M8"}], "issues": [],
           "duplicates": [], "allowed_actions": ["edit", "reject"], "approve_blockers": ["missing_required:strengthGrade"]}
    rows, facts = project_draft(raw)
    assert rows[0]["속성"] == "나사 규격"
    assert facts["허용 조치(allowed_actions)"] == ["edit", "reject"]
    assert facts["승인 차단 사유(approve_blockers)"] == ["missing_required:strengthGrade"]


def test_generic_projection_and_catalog() -> None:
    rows, facts = project_generic({"total": 2, "items": [{"a": 1, "b": {"c": 2}}]})
    assert rows == [{"a": 1, "b": '{"c": 2}'}] and facts == {"total": 2}
    assert "review_detail" in tool_catalog()


def test_empty_values_mean_no_filter() -> None:
    """LLM이 빈 거르기(status='')를 넣어도 사이트로 보내지 않는다. 경로 입력은 비면 여전히 거절한다."""
    assert check_call("ontology_proposals", [("status", " ")]).args == {}
    with pytest.raises(SiteToolRejected):
        check_call("review_history", [("review", "")])


def test_status_values_follow_server_contract() -> None:
    """제안·문서 상태는 서버 계약 값만 받는다(status=pending은 사이트가 422로 거절했다)."""
    with pytest.raises(SiteToolRejected):
        check_call("ontology_proposals", [("status", "pending")])
    assert check_call("ontology_proposals", [("status", "accepted")]).args == {"status": "accepted"}
    assert "accepted 등록 승인·반영 대기" in tool_catalog()
