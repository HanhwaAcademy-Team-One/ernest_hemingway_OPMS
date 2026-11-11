"""진행 현황 스킬 4개(KAN-110, PRD-chatbot 5절): review_queue, review_detail, documents, document_status."""

from __future__ import annotations

from typing import Any

import pytest

from registry.chat.errors import ChatSourceError, SkillArgsInvalid
from registry.chat.skills import build_default_registry
from registry.contracts import DocumentView, DraftView, ReviewHistoryView, ReviewQueuePage
from tests.chat_fakes import FakeChatReadSource, all_values, check_result, demo_source, example, run_skill, skill_ctx

registry = build_default_registry()
RV3 = "01JBX3K7Q2M4V8N6R1T5Y9W0ZC"   # rv-0003의 review_id (계약 예시)
DOC10 = "01JC1A4K5N7Q9S1V3X5Z7B9D1F"  # doc-0010의 doc_id (다중 후보 + 분할안)


def run(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None, **ctx_args: Any):
    source = source or demo_source()
    result = run_skill(registry, skill_id, args, skill_ctx(source, **ctx_args))
    check_result(result)
    return result, source


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def rows(result: Any, title: str) -> list[list[Any]]:
    table = next(t for t in result.tables if t.title == title)
    return [[row[c].value for c in table.columns] for row in table.rows]


# ---------------------------------------------------------------- review_queue


def test_review_queue_found_reports_every_server_count() -> None:
    result, source = run("review_queue", {})
    f = facts(result)
    assert f["검토 대기 전체 건수"] == 2 and f["승인 가능 탭 건수"] == 1 and f["조치 필요 탭 건수"] == 1
    assert f["오류 해결 필요 건수"] == 1 and f["기존 품번 연결 필요 건수"] == 1 and f["재확인 필요 건수"] == 1
    assert f["클래스 지정 필요 건수"] == f["저장분 반영 필요 건수"] == f["에이전트 승인 건수"] == f["승인 가능 건수"] == 0
    assert f["조건에 맞는 검토 건 수"] == 2
    query = source.called("review_queue")[0]["query"]
    assert (query.tab, query.group, query.class_code, query.page, query.size) == ("all", None, None, 1, 20)


def test_review_queue_table_projects_server_reasons() -> None:
    result, _ = run("review_queue", {})
    table = rows(result, "검토 대기 목록")
    assert table[0][:7] == ["rv-0003", "spec_03_bom_sts.txt", "오류 해결 필요", "아니오", 2, 0, "개념 미확정, 필수 값 없음, 모호한 값"]
    assert table[0][7] == "P-00000000001 중복 의심" and table[1][2:4] == ["기존 품번 연결 필요", "예"]


def test_review_queue_references_and_links_use_ulids() -> None:
    result, _ = run("review_queue", {})
    page = example("ReviewQueuePage.example")
    assert [(r.kind, r.value) for r in result.references] == [("review", d.review_id) for d in page.items]
    assert [(l.target.screen, l.target.id) for l in result.links] == [("review_queue", None)]


def test_review_queue_single_row_links_to_that_review_by_ulid() -> None:
    page = example("ReviewQueuePage.example")
    one = page.model_copy(update={"items": page.items[:1], "total": 1})
    result, _ = run("review_queue", {}, demo_source(review_queue=one))
    assert [(l.target.screen, l.target.id) for l in result.links] == [("review", RV3)]
    assert "rv-0003" in [v for v in all_values(result)] and "rv-0003" not in [l.target.id for l in result.links]


def test_review_queue_group_and_class_are_sent_to_the_server() -> None:
    _, source = run("review_queue", {"group": "link_required", "class_code": "육각볼트", "page": 2})
    query = source.called("review_queue")[0]["query"]
    assert (query.group, query.class_code, query.page) == ("link_required", "HexBolt", 2)


def test_review_queue_empty_group_echoes_the_condition_and_the_total() -> None:
    page = example("ReviewQueuePage.example")
    none = page.model_copy(update={"items": [], "total": 0})
    result, _ = run("review_queue", {"group": "pending_edits"}, demo_source(review_queue=none))
    assert result.outcome == "empty" and "저장분 반영 필요" in (result.reason or "") and "전체 2건" in (result.reason or "")


def test_review_queue_unknown_class_is_empty_without_querying() -> None:
    result, source = run("review_queue", {"class_code": "Washer"})
    assert result.outcome == "empty" and "Washer" in (result.reason or "") and source.called("review_queue") == []


def test_review_queue_rejects_an_unknown_group() -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "review_queue", {"group": "everything"}, skill_ctx())


def test_review_queue_unsummarized_rows_show_dashes_not_guesses() -> None:
    page: ReviewQueuePage = example("ReviewQueuePage.example")
    bare = page.items[0].model_copy(update={"review_reasons": None})
    counts = page.counts.model_copy(update={"unsummarized": 1})
    result, _ = run("review_queue", {}, demo_source(review_queue=page.model_copy(update={"items": [bare], "total": 1, "counts": counts})))
    assert rows(result, "검토 대기 목록")[0][2:8] == ["-"] * 6 and facts(result)["묶음 집계 전 건수"] == 1


# ---------------------------------------------------------------- review_queue: 조합 가능한 조건


def _qdoc(n: int, *, group: str = "class_pending", proposal: str | None = None, dup: int = 0, blockers: int = 0, pending: int = 0,
          filename: str | None = None, reasons: bool = True) -> DocumentView:
    """검토 대기 행 하나(예시 행을 바탕으로 값을 바꾼다). review_id는 시험용 ULID 모양이다."""
    base: DocumentView = example("ReviewQueuePage.example").items[0]
    assert base.review_reasons is not None
    review_reasons = base.review_reasons.model_copy(update={
        "group": group, "duplicate_count": dup, "blocker_count": blockers, "pending_edit_count": pending,
        "top_duplicate": None, "reasons": []}) if reasons else None
    return base.model_copy(update={
        "review_id": f"01JQ{n:022d}", "review_no": f"rv-{n:04d}", "filename": filename or f"spec_{n:02d}.md", "proposal_state": proposal,
        "review_reasons": review_reasons})


def _queue(*docs: DocumentView) -> FakeChatReadSource:
    return demo_source(queue_items=list(docs))


def _numbers(result: Any) -> list[str]:
    return [row[0] for row in rows(result, "검토 대기 목록")]


MIXED = (
    _qdoc(1, group="class_pending"), _qdoc(2, group="class_pending", proposal="ready"),
    _qdoc(3, group="class_pending", proposal="declined"), _qdoc(4, group="blocked", blockers=2, dup=1),
    _qdoc(5, group="link_required", proposal="applied", dup=2), _qdoc(6, group="class_pending", proposal="failed", dup=1),
    _qdoc(7, group="pending_edits", pending=1, filename="Spring_Pin.xlsx"),
)


def test_review_queue_asks_the_server_for_a_single_group_and_filters_the_rest_in_code() -> None:
    result, source = run("review_queue", {"groups": ["class_pending"], "proposal_exclude": ["ready"]}, _queue(*MIXED))
    assert _numbers(result) == ["rv-0001", "rv-0003", "rv-0006"]
    assert {c["query"].group for c in source.called("review_queue")} == {"class_pending"}  # 묶음 하나는 서버가 거른다
    f = facts(result)
    assert f["조건에 맞는 검토 건 수"] == 3 and f["적용한 조건"] == "클래스 지정 필요 · 제안 판단 대기 제외"


def test_review_queue_legacy_group_and_groups_are_both_accepted() -> None:
    result, source = run("review_queue", {"group": "blocked", "groups": ["class_pending"]}, _queue(*MIXED))
    assert _numbers(result) == ["rv-0001", "rv-0002", "rv-0003", "rv-0004", "rv-0006"]
    assert {c["query"].group for c in source.called("review_queue")} == {None}  # 묶음이 둘이라 코드가 거른다


def test_review_queue_whole_tab_of_groups_is_delegated_as_a_tab() -> None:
    result, source = run("review_queue", {"groups": ["pending_edits", "class_pending", "blocked"], "has_duplicate_candidates": True},
                         _queue(*MIXED))
    assert _numbers(result) == ["rv-0004", "rv-0006"]
    assert {c["query"].tab for c in source.called("review_queue")} == {"needs_action"}


def test_review_queue_proposal_none_means_no_proposal_and_other_states_are_kept() -> None:
    result, _ = run("review_queue", {"proposal_include": ["none"]}, _queue(*MIXED))
    assert _numbers(result) == ["rv-0001", "rv-0004", "rv-0007"]
    result, _ = run("review_queue", {"proposal_exclude": ["ready"]}, _queue(*MIXED))
    assert _numbers(result) == ["rv-0001", "rv-0003", "rv-0004", "rv-0005", "rv-0006", "rv-0007"]  # 제안 없음(None)과 다른 상태 모두
    result, _ = run("review_queue", {"proposal_include": ["none", "failed"], "proposal_exclude": ["none"]}, _queue(*MIXED))
    assert _numbers(result) == ["rv-0006"]  # 제외가 이긴다
    result, _ = run("review_queue", {"proposal_exclude": ["none"]}, _queue(*MIXED))
    assert _numbers(result) == ["rv-0002", "rv-0003", "rv-0005", "rv-0006"]


def test_review_queue_include_fully_excluded_is_empty_without_querying() -> None:
    result, source = run("review_queue", {"proposal_include": ["ready"], "proposal_exclude": ["ready"]}, _queue(*MIXED))
    assert result.outcome == "empty" and "제안 판단 대기 제외" in (result.reason or "") and source.called("review_queue") == []


def test_review_queue_boolean_filters_use_the_servers_counts() -> None:
    queue = _queue(*MIXED)
    assert _numbers(run("review_queue", {"has_duplicate_candidates": True}, queue)[0]) == ["rv-0004", "rv-0005", "rv-0006"]
    assert _numbers(run("review_queue", {"has_duplicate_candidates": False}, queue)[0]) == ["rv-0001", "rv-0002", "rv-0003", "rv-0007"]
    assert _numbers(run("review_queue", {"has_blocking_errors": True}, queue)[0]) == ["rv-0004"]
    assert _numbers(run("review_queue", {"has_pending_edits": True}, queue)[0]) == ["rv-0007"]
    result, _ = run("review_queue", {"has_blocking_errors": False, "has_duplicate_candidates": True, "proposal_exclude": ["applied"]}, queue)
    assert _numbers(result) == ["rv-0006"]  # AND 결합
    assert facts(result)["적용한 조건"] == "제안 새 규칙에 반영됨 제외 · 중복 후보 있음 · 차단 오류 없음"


def test_review_queue_filename_contains_ignores_case() -> None:
    result, _ = run("review_queue", {"filename_contains": "spring_PIN"}, _queue(*MIXED))
    assert _numbers(result) == ["rv-0007"] and facts(result)["적용한 조건"] == "파일명에 'spring_PIN' 포함"
    assert [(link.target.screen, link.target.id) for link in result.links] == [("review", f"01JQ{7:022d}")]  # 한 건이면 그 검토 화면(ULID)


def test_review_queue_multiple_matches_link_to_the_list_and_never_leak_display_numbers() -> None:
    result, _ = run("review_queue", {"proposal_exclude": ["ready"]}, _queue(*MIXED))
    assert [(link.target.screen, link.target.id) for link in result.links] == [("review_queue", None)]
    assert [r.value for r in result.references] == [f"01JQ{n:022d}" for n in (1, 3, 4, 5, 6, 7)]
    assert "rv-0001" in all_values(result)  # 표시 번호는 표의 값으로만 나간다(check_result가 참조·링크 id를 검사한다)


def test_review_queue_filtered_zero_matches_echoes_the_condition() -> None:
    result, _ = run("review_queue", {"groups": ["class_pending"], "has_duplicate_candidates": True, "proposal_include": ["ready"]}, _queue(*MIXED))
    assert result.outcome == "empty"
    assert "클래스 지정 필요 · 제안 판단 대기 · 중복 후보 있음" in (result.reason or "") and "전체 7건" in (result.reason or "")


def test_review_queue_pages_over_the_filtered_rows_with_the_row_limit() -> None:
    many = [_qdoc(n, proposal=None if n % 2 else "ready") for n in range(1, 31)]  # 홀수 15건이 제안 없음
    first, _ = run("review_queue", {"proposal_exclude": ["ready"]}, _queue(*many), max_rows=10)
    assert _numbers(first) == [f"rv-{n:04d}" for n in range(1, 20, 2)] and facts(first)["조건에 맞는 검토 건 수"] == 15
    assert first.tables[0].truncated and any(w.code == "TRUNCATED_RESULT" for w in first.warnings)
    second, _ = run("review_queue", {"proposal_exclude": ["ready"], "page": 2}, _queue(*many), max_rows=10)
    assert _numbers(second) == [f"rv-{n:04d}" for n in range(21, 30, 2)] and not second.tables[0].truncated
    beyond, _ = run("review_queue", {"proposal_exclude": ["ready"], "page": 3}, _queue(*many), max_rows=10)
    assert beyond.outcome == "empty" and "3쪽" in (beyond.reason or "")


def test_review_queue_scan_limit_reports_partial_reads_honestly() -> None:
    many = [_qdoc(n) for n in range(1, 31)]
    result = run_skill(registry, "review_queue", {"proposal_exclude": ["ready"]}, skill_ctx(_queue(*many), filter_scan_rows=7))
    check_result(result)
    f = facts(result)
    assert f["조건에 맞는 검토 건 수"] == "7건 이상" and f["조회 범위"] == "앞쪽 7건만 조회(일부)"
    assert [w.code for w in result.warnings] == ["TRUNCATED_RESULT"] and "일부만 조회했어요" in result.warnings[0].message
    assert len(result.tables[0].rows) == 7 and result.tables[0].truncated is True


def test_review_queue_headline_says_at_least_when_the_scan_was_partial() -> None:
    """첫 줄의 건 수는 facts의 '조건에 맞는 검토 건 수'와 같다: 전부 훑지 못했으면 'N건 이상'이라 전체 개수처럼 말하지 않는다."""
    many = [_qdoc(n) for n in range(1, 31)]
    cut = run_skill(registry, "review_queue", {"proposal_exclude": ["ready"]}, skill_ctx(_queue(*many), filter_scan_rows=7))
    assert cut.headline == "조건(제안 판단 대기 제외)에 맞는 검토 대기는 7건 이상이에요."
    full = run_skill(registry, "review_queue", {"proposal_exclude": ["ready"]}, skill_ctx(_queue(*many[:5]), filter_scan_rows=5))
    assert full.headline == "조건(제안 판단 대기 제외)에 맞는 검토 대기는 5건이에요."


def test_review_queue_scan_limit_with_no_match_does_not_claim_there_is_none() -> None:
    many = [_qdoc(n, proposal="ready") for n in range(1, 31)] + [_qdoc(31, proposal=None)]
    result = run_skill(registry, "review_queue", {"proposal_exclude": ["ready"]}, skill_ctx(_queue(*many), filter_scan_rows=10))
    assert result.outcome == "empty" and "일부만 조회했어요" in (result.reason or "") and "앞쪽 10건" in (result.reason or "")
    assert [w.code for w in result.warnings] == ["TRUNCATED_RESULT"]


def test_review_queue_scan_limit_equal_to_total_is_complete() -> None:
    result = run_skill(registry, "review_queue", {"proposal_exclude": ["ready"]}, skill_ctx(_queue(*[_qdoc(n) for n in range(1, 6)]), filter_scan_rows=5))
    assert facts(result)["조건에 맞는 검토 건 수"] == 5 and "조회 범위" not in facts(result) and result.warnings == []


def test_review_queue_scan_reads_server_pages_until_the_limit() -> None:
    from registry.chat.skills.common import SOURCE_PAGE_SIZE_MAX

    many = [_qdoc(n) for n in range(1, 2 * SOURCE_PAGE_SIZE_MAX + 51)]  # 서버 쪽 크기 상한의 두 배 + 50건
    limit = 2 * SOURCE_PAGE_SIZE_MAX
    source = _queue(*many)
    cut = run_skill(registry, "review_queue", {"proposal_exclude": ["ready"]}, skill_ctx(source, filter_scan_rows=limit))
    assert len(source.called("review_queue")) == 2 and facts(cut)["조건에 맞는 검토 건 수"] == f"{limit}건 이상"
    source = _queue(*many)
    full = run_skill(registry, "review_queue", {"proposal_exclude": ["ready"]}, skill_ctx(source, filter_scan_rows=limit + 50))
    assert len(source.called("review_queue")) == 3 and facts(full)["조건에 맞는 검토 건 수"] == len(many) and "조회 범위" not in facts(full)


def test_review_queue_without_scan_limit_reads_only_one_page_and_says_so() -> None:
    result = run_skill(registry, "review_queue", {"proposal_exclude": ["ready"]},
                       skill_ctx(_queue(*[_qdoc(n) for n in range(1, 31)]), max_rows=20, filter_scan_rows=None))
    assert facts(result)["조건에 맞는 검토 건 수"] == "20건 이상"


def test_review_queue_rows_without_server_summary_are_not_guessed() -> None:
    docs = [_qdoc(1), _qdoc(2, reasons=False)]
    result, _ = run("review_queue", {"has_duplicate_candidates": False}, _queue(*docs))
    assert _numbers(result) == ["rv-0001"] and facts(result)["조건을 판단하지 못한 건 수(묶음 집계 전)"] == 1
    result, _ = run("review_queue", {"proposal_exclude": ["ready"]}, _queue(*docs))
    assert _numbers(result) == ["rv-0001", "rv-0002"]  # 제안 조건은 서버 요약(review_reasons)이 필요 없다


def test_review_queue_server_error_is_error_not_empty() -> None:
    source = demo_source(fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다"), fail_on={"review_queue"})
    result = run_skill(registry, "review_queue", {"proposal_exclude": ["ready"]}, skill_ctx(source))
    assert result.outcome == "error" and "SOURCE_UNAVAILABLE" in (result.reason or "")


def test_review_queue_filtered_unknown_class_is_empty_without_querying() -> None:
    result, source = run("review_queue", {"class_code": "Washer", "proposal_exclude": ["ready"]})
    assert result.outcome == "empty" and source.called("review_queue") == []


def test_review_queue_class_is_passed_to_the_server_with_code_side_filters() -> None:
    _, source = run("review_queue", {"class_code": "육각볼트", "proposal_exclude": ["ready"]}, _queue(*MIXED))
    assert {c["query"].class_code for c in source.called("review_queue")} == {"HexBolt"}


@pytest.mark.parametrize("args", [
    {"proposal_include": ["pending"]}, {"proposal_exclude": ["draft"]}, {"groups": ["everything"]}, {"has_duplicate_candidates": "maybe"},
    {"filename_contains": ""}, {"filename_contains": "   "}, {"filename_contains": "x" * 65}, {"order": "sideways"}, {"tab": "all"},
    {"groups": "class_pending"}, {"page": 0},
])
def test_review_queue_rejects_invalid_filter_arguments(args: dict[str, Any]) -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "review_queue", args, skill_ctx())


def test_scan_limit_default_of_the_test_context_matches_the_settings_file() -> None:
    from registry.chat.settings import load_chat_settings

    assert skill_ctx().filter_scan_rows == load_chat_settings(environ={}).skills.filter_scan_rows


def test_review_queue_proposal_filter_values_match_the_contract() -> None:
    from typing import get_args

    from registry.chat.skills.progress import NO_PROPOSAL, PROPOSAL_FILTER_LABELS, ProposalFilter
    from registry.contracts import ProposalState

    assert set(get_args(ProposalFilter)) == set(get_args(ProposalState)) | {NO_PROPOSAL} == set(PROPOSAL_FILTER_LABELS)


def test_review_queue_schema_explains_the_vocabulary_for_the_planner() -> None:
    schema = next(c for c in registry.catalog() if c["skill_id"] == "review_queue")["args_schema"]["properties"]
    assert {"group", "groups", "class_code", "proposal_include", "proposal_exclude", "has_duplicate_candidates", "has_blocking_errors",
            "has_pending_edits", "filename_contains", "page"} <= set(schema)
    assert "판단 대기" in schema["proposal_include"]["description"] and "제안 없음" in schema["proposal_include"]["description"]
    assert "ready" in schema["proposal_exclude"]["description"] and "분류 불확실" in schema["groups"]["description"]
    assert all(schema[k].get("description") for k in schema)


# ---------------------------------------------------------------- review_detail


def test_review_detail_found_by_display_number() -> None:
    result, source = run("review_detail", {"review_ref": "rv-0003"})
    f = facts(result)
    assert f["검토 번호"] == "rv-0003" and f["문서 상태"] == "검토 대기" and f["현재 단계"] == "담당자 검토" and f["분류"] == "육각볼트 (HexBolt)"
    assert source.called("review_detail") == [{"review_id": RV3}]  # 표시 번호는 ULID로 바꿔서 읽는다
    assert [(r.kind, r.value) for r in result.references] == [("review", RV3), ("document", "01JBX3K7PZ8D2F4H6J8K0M2N4Q")]
    assert [(l.target.screen, l.target.id) for l in result.links] == [("review", RV3)]


def test_review_detail_found_by_ulid_too() -> None:
    result, _ = run("review_detail", {"review_ref": RV3})
    assert result.outcome == "found" and facts(result)["검토 번호"] == "rv-0003"


def test_review_detail_projects_server_values_without_judging() -> None:
    draft: DraftView = example("DraftView.spec03_pending")
    result, _ = run("review_detail", {"review_ref": "rv-0003"})
    f = facts(result)
    assert f["허용 조치"] == "승인(approve), 수정(edit), 클래스 지정(set_class), 반려(reject)" and f["중복 다시 확인 가능"] == "예"
    assert f["승인 차단 사유 수"] == len(draft.approve_blockers) == 2 and f["반영 전 저장분 수"] == 1
    assert f["오류 이슈 수"] == 2 and f["경고 이슈 수"] == 1 and f["중복 후보 수"] == 2
    blockers = rows(result, "승인 차단 사유")
    assert [b[:3] for b in blockers] == [["unresolved_concept:material", "unresolved_concept", "material"],
                                         ["missing_required:strengthGrade", "missing_required", "strengthGrade"]]
    assert [b[0] for b in blockers] == draft.approve_blockers  # 서버 값 그대로
    assert blockers[0][3] == "재질을 개념 코드로 정하지 못했다(원문 STS)"  # 이슈 메시지를 그대로 붙인다
    assert "승인 가능 여부" not in f  # 서버가 주지 않은 값(review_reasons 없음)은 만들지 않는다


def test_review_detail_approvable_is_the_servers_flag_even_if_blockers_look_contradictory() -> None:
    draft: DraftView = example("DraftView.spec03_pending")
    page = example("ReviewQueuePage.example")
    reasons = page.items[1].review_reasons
    assert reasons is not None and reasons.approvable
    patched = draft.model_copy(update={"document": draft.document.model_copy(update={"review_reasons": reasons})})
    result, _ = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={patched.review_id: patched}))
    f = facts(result)
    assert f["승인 가능 여부"] == "예" and f["검토 대기 묶음"] == "기존 품번 연결 필요"  # 차단 사유가 남아 있어도 서버 값 그대로
    not_ok = reasons.model_copy(update={"approvable": False})
    patched2 = draft.model_copy(update={"document": draft.document.model_copy(update={"review_reasons": not_ok})})
    result2, _ = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={patched2.review_id: patched2}))
    assert facts(result2)["승인 가능 여부"] == "아니오"


def test_review_detail_not_in_review_has_no_allowed_actions() -> None:
    draft: DraftView = example("DraftView.spec03_pending")
    done = draft.model_copy(update={"allowed_actions": [], "resume_actions": [], "approve_blockers": [], "issues": []})
    result, _ = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={done.review_id: done}))
    f = facts(result)
    assert f["허용 조치"] == "없음" and f["중복 다시 확인 가능"] == "아니오" and f["승인 차단 사유 수"] == 0
    assert [t.title for t in result.tables] == ["중복 후보"]


def test_review_detail_allowed_actions_follow_the_server_list_exactly() -> None:
    draft: DraftView = example("DraftView.spec03_pending")
    classless = draft.model_copy(update={"allowed_actions": ["set_class", "reject"], "resume_actions": ["set_class", "reject"]})
    result, _ = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={classless.review_id: classless}))
    f = facts(result)
    assert f["허용 조치"] == "클래스 지정(set_class), 반려(reject)" and "approve" not in f["허용 조치"]
    assert f["중복 다시 확인 가능"] == "아니오"


def test_review_detail_no_class_is_stated_not_guessed() -> None:
    draft: DraftView = example("DraftView.spec03_pending")
    classless = draft.model_copy(update={"class_info": draft.class_info.model_copy(update={"code": None, "label": None})})
    result, _ = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={classless.review_id: classless}))
    assert facts(result)["분류"] == "분류 없음"


def test_review_detail_unknown_ref_is_empty_without_a_link() -> None:
    result, source = run("review_detail", {"review_ref": "rv-0099"})
    assert result.outcome == "empty" and "rv-0099" in (result.reason or "") and not result.links and not result.references
    assert source.called("review_detail") == []


def test_review_detail_ulid_that_resolves_but_has_no_draft_is_empty() -> None:
    draft: DraftView = example("DraftView.spec03_pending")
    source = demo_source(review_details={draft.review_id: draft})
    source.review_details.pop(draft.review_id)  # resolve는 못 찾는다
    result, _ = run("review_detail", {"review_ref": draft.review_id}, source)
    assert result.outcome == "empty"


def test_review_detail_display_number_collision_is_ambiguous_not_error() -> None:
    result, source = run("review_detail", {"review_ref": "rv-0003"}, demo_source(ambiguous_refs={"rv-0003"}))
    assert result.outcome == "ambiguous" and "표시 번호" in (result.reason or "") and source.called("review_detail") == []


def test_review_detail_other_source_errors_stay_errors() -> None:
    source = demo_source(fail_with=ChatSourceError("PAYLOAD_OUTDATED", "검토 초안이 옛 계약 버전으로 저장돼 있어 조회할 수 없습니다"),
                         fail_on={"review_detail"})
    result, _ = run("review_detail", {"review_ref": "rv-0003"}, source)
    assert result.outcome == "error" and "PAYLOAD_OUTDATED" in (result.reason or "")


def test_review_detail_candidate_position_is_reported() -> None:
    draft: DraftView = example("DraftView.spec03_pending")
    multi = example("DocumentView.multi_candidate")
    patched = draft.model_copy(update={"document": draft.document.model_copy(update={"candidate": multi.candidate})})
    result, _ = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={patched.review_id: patched}))
    assert facts(result)["같은 문서의 후보 번호"] == "1/2"


class NoDraftSource(FakeChatReadSource):
    """초안(payload)이 아직 없는 건(KAN-135): 번호는 풀리지만 review_detail은 None이다(실제 API는 404 DRAFT_NOT_FOUND)."""

    def resolve_review(self, ref: str) -> str | None:
        self._enter("resolve_review", ref=ref)
        return RV3


def no_draft_history(status: str) -> ReviewHistoryView:
    return ReviewHistoryView(review_id=RV3, review_no="rv-0003", status=status, part_no=None, entries=[], omitted=0)  # type: ignore[arg-type]


def test_review_detail_without_a_draft_reports_the_failed_state_instead_of_not_found() -> None:
    """검토 전에 실패한 건을 '찾지 못했어요'라고 하지 않는다. 상태와 실패 사유(원문 인용)만 알리고 승인 가능 여부는 말하지 않는다."""
    doc: DocumentView = example("DocumentView.spec03_in_review").model_copy(
        update={"status": "failed", "failed_reason": "InvalidSourceKey: 보관소 키 형식이 아닙니다", "current_stage": "parse",
                "review_reasons": None, "review_id": RV3})
    source = NoDraftSource(documents={doc.doc_id: doc}, histories={RV3: no_draft_history("failed")})
    result, _ = run("review_detail", {"review_ref": "rv-0003"}, source)
    f = facts(result)
    # 실패한 건은 기다려도 초안이 생기지 않아 '아직'이라고 하지 않는다
    assert result.outcome == "found" and result.headline == "rv-0003 검토 건은 검토 초안이 없어요(현재 상태: 실패)."
    assert f["현재 상태"] == "실패" and f["검토 초안"] == "없음" and f["실패한 단계"] == "파싱"
    assert f["실패 사유(처리 중 서버가 남긴 문장, 원문 인용)"] == "InvalidSourceKey: 보관소 키 형식이 아닙니다"
    assert not any("승인 가능" in label for label in f)  # 초안에서만 오는 서버 값이라 새로 판단하지 않는다
    assert [(r.kind, r.value) for r in result.references] == [("review", RV3), ("document", doc.doc_id)]
    assert [(l.target.screen, l.target.id) for l in result.links] == [("documents", None)]
    assert source.called("documents")[0]["status"] == "failed"  # 실패 문서만 훑는다
    assert result.detail == ["■ rv-0003\n• 현재 상태 실패\n• 실패 사유(원문 인용): InvalidSourceKey: 보관소 키 형식이 아닙니다\n"
                             "• 검토 초안이 없어 승인 가능 여부·차단 사유·허용 조치는 볼 수 없어요.\n"
                             "• 결과와 이력은 'rv-0003 결과 알려줘'로 물어볼 수 있어요."]


def test_review_detail_without_a_draft_before_processing_does_not_scan_documents() -> None:
    """처리 전인 건은 초안이 곧 생길 수 있어 '아직 없다'고 말한다(실패한 건과 문구가 다르다)."""
    source = NoDraftSource(histories={RV3: no_draft_history("uploaded")})
    result, _ = run("review_detail", {"review_ref": "rv-0003"}, source)
    f = facts(result)
    assert result.headline == "rv-0003 검토 건은 아직 검토 초안이 없어요(현재 상태: 업로드됨)."
    assert f["현재 상태"] == "업로드됨" and f["검토 초안"] == "아직 없음" and "실패 사유(처리 중 서버가 남긴 문장, 원문 인용)" not in f
    assert "검토 초안이 만들어진 뒤에 볼 수 있어요" in result.detail[0]
    assert source.called("documents") == []


def other_failed_row() -> DocumentView:
    """다른 검토 건의 실패 행(문서 목록에서 앞에 온다). 읽기 상한을 1로 두면 이 행만 읽고 멈춘다."""
    return example("DocumentView.spec03_in_review").model_copy(
        update={"doc_id": "01JC1A4K5N7Q9S1V3X5Z7B9D00", "review_id": "01JC1A4M7Q9S1V3X5Z7B9D1F00", "status": "failed",
                "failed_reason": "다른 건의 실패 사유", "review_reasons": None})


def test_review_detail_without_a_draft_beyond_the_scan_limit_has_no_reason_and_no_document() -> None:
    """실패 문서를 읽기 상한(filter_scan_rows)까지만 훑는다. 그 안에 없으면 사유는 '기록 없음'이고 다른 건의 사유·문서를 싣지 않는다
    (review_outcome과 같은 동작. 사유가 실제로 없는 것과 상한 밖이라 못 읽은 것을 가르지 못한다)."""
    target: DocumentView = example("DocumentView.spec03_in_review").model_copy(
        update={"status": "failed", "failed_reason": "InvalidSourceKey: 보관소 키 형식이 아닙니다", "review_reasons": None, "review_id": RV3})
    other = other_failed_row()
    source = NoDraftSource(documents={other.doc_id: other, target.doc_id: target}, histories={RV3: no_draft_history("failed")})
    result, _ = run("review_detail", {"review_ref": "rv-0003"}, source, filter_scan_rows=1)
    f = facts(result)
    assert result.headline == "rv-0003 검토 건은 검토 초안이 없어요(현재 상태: 실패)."
    assert f["실패 사유(처리 중 서버가 남긴 문장, 원문 인용)"] == "기록 없음" and "실패한 단계" not in f
    assert [(r.kind, r.value) for r in result.references] == [("review", RV3)]
    assert "다른 건의 실패 사유" not in " ".join(str(v) for v in all_values(result))


def test_review_detail_without_a_draft_or_a_history_is_still_not_found() -> None:
    result, source = run("review_detail", {"review_ref": "rv-0003"}, NoDraftSource())
    assert result.outcome == "empty" and "찾지 못했어요" in (result.reason or "")
    assert source.called("review_history") == [{"review_id": RV3}]


def test_review_detail_requires_a_ref() -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "review_detail", {}, skill_ctx())


# ---------------------------------------------------------------- documents


def test_documents_list_with_filters_passed_through() -> None:
    result, source = run("documents", {"status": "in_review"})
    assert source.called("documents") == [{"status": "in_review", "plan_state": None, "page": 1, "size": 20}]
    assert facts(result) == {"조건에 맞는 문서 수": 2, "현재 쪽": 1}
    assert rows(result, "문서 목록")[0][:5] == ["doc-0003", "spec_03_bom_sts.txt", "검토 대기", "담당자 검토", "rv-0003"]
    assert [(r.kind, r.value) for r in result.references] == [("document", "01JBX3K7PZ8D2F4H6J8K0M2N4Q"), ("document", DOC10)]
    assert [(l.target.screen, l.target.id) for l in result.links] == [("documents", None)]


def test_documents_without_filter_lists_everything_with_plan_state() -> None:
    result, _ = run("documents", {})
    table = rows(result, "문서 목록")
    assert facts(result)["조건에 맞는 문서 수"] == 2 and [r[0] for r in table] == ["doc-0003", "doc-0010"]
    assert table[0][7] == "-" and table[1][7] == "분할 확인 완료"


def test_documents_plan_state_filter_and_empty_echo() -> None:
    result, source = run("documents", {"plan_state": "proposed"})
    assert source.called("documents")[0]["plan_state"] == "proposed"
    assert result.outcome == "empty" and "분할 확인 대기" in (result.reason or "")


def test_documents_empty_status_echoes_the_label() -> None:
    result, _ = run("documents", {"status": "failed"})
    assert result.outcome == "empty" and "실패" in (result.reason or "") and not result.tables


def test_documents_shows_failure_reason_and_part_no_only_when_present() -> None:
    doc = example("DocumentView.spec03_in_review").model_copy(update={"status": "failed", "failed_reason": "파싱 실패: 빈 파일", "current_stage": "parse"})
    result, _ = run("documents", {"status": "failed"}, demo_source(documents={doc.doc_id: doc}))
    row = rows(result, "문서 목록")[0]
    assert row[2:4] == ["실패", "파싱"] and row[5] == "-" and row[6] == "파싱 실패: 빈 파일"


def test_documents_rejects_bad_filters() -> None:
    for bad in ({"status": "done"}, {"plan_state": "maybe"}, {"page": 0}):
        with pytest.raises(SkillArgsInvalid):
            run_skill(registry, "documents", bad, skill_ctx())


def test_documents_page_beyond_the_end_is_empty() -> None:
    result, _ = run("documents", {"page": 9})
    assert result.outcome == "empty" and "9쪽" in (result.reason or "")


# ---------------------------------------------------------------- document_status


def test_document_status_with_split_links_to_the_split_screen() -> None:
    result, source = run("document_status", {"doc_ref": "doc-0010"})
    f = facts(result)
    assert f["문서 번호"] == "doc-0010" and f["분할 계획 상태"] == "분할 확인 완료" and f["같은 문서의 후보 번호"] == "1/2"
    assert f["분할안 상태"] == "분할 확인 대기" and f["규칙의 권고"] == "표의 행 단위로 나누기"
    assert f["분할 확인 허용 동작"] == "권장 분할로 나누기, 나누지 않기"
    assert [(l.target.screen, l.target.id) for l in result.links] == [("document_split", DOC10)]
    assert source.called("document") == [{"doc_id": DOC10}] and source.called("split") == [{"doc_id": DOC10}]
    assert len(rows(result, "처리 단계")) == 8 and rows(result, "처리 단계")[6] == ["담당자 검토", "진행 중"]


def test_document_status_tables_for_candidates_and_split_options() -> None:
    result, _ = run("document_status", {"doc_ref": DOC10})
    cands = rows(result, "같은 문서의 후보")
    assert [c[:3] for c in cands] == [[1, "품명=육각볼트 | 규격=M10x50", "rv-0010"], [2, "품명=육각볼트 | 규격=M8x30", "rv-0011"]]
    assert cands[1][3] == "업로드됨" and cands[1][4] == "-" and cands[1][5] == "-"
    reasons = rows(result, "분할 확인이 필요한 이유")
    assert "부품 후보 4개" in reasons[0][0]
    assert rows(result, "권장 분할 후보")[0][2] > 0  # 블록 수만 싣는다
    refs = [(r.kind, r.value) for r in result.references]
    assert ("document", DOC10) in refs and ("review", "01JC1A4M7Q9S1V3X5Z7B9D1F3H") in refs


def test_document_status_confirmed_split_decision_is_summarized() -> None:
    split = example("SplitProposalView.spec10_sections_confirmed")
    doc = example("DocumentView.multi_candidate").model_copy(update={"doc_id": split.doc_id, "doc_no": split.doc_no})
    result, _ = run("document_status", {"doc_ref": split.doc_no}, demo_source(documents={doc.doc_id: doc}, splits={split.doc_id: split}))
    f = facts(result)
    assert f["분할 확인 결과"] == "나누기 (권장 안)" and f["분할 확인한 사람"] == "kim" and f["분할 확인 시각"] == "2026-11-05T02:10:00+00:00"
    assert f["분할안 상태"] == "분할 확인 완료"


def test_document_status_without_split_links_to_the_documents_screen() -> None:
    result, _ = run("document_status", {"doc_ref": "doc-0003"})
    assert [(l.target.screen, l.target.id) for l in result.links] == [("documents", None)]
    assert "분할안 상태" not in facts(result) and facts(result)["상태"] == "검토 대기"


def test_document_status_failed_document_shows_the_reason() -> None:
    doc = example("DocumentView.spec03_in_review").model_copy(update={"status": "failed", "failed_reason": "분류 단계 실패", "current_stage": "map_class"})
    result, _ = run("document_status", {"doc_ref": doc.doc_no}, demo_source(documents={doc.doc_id: doc}))
    f = facts(result)
    assert f["상태"] == "실패" and f["현재 단계"] == "분류" and f["실패 사유"] == "분류 단계 실패"


def test_document_status_unknown_doc_is_empty() -> None:
    result, source = run("document_status", {"doc_ref": "doc-0099"})
    assert result.outcome == "empty" and "doc-0099" in (result.reason or "") and not result.links
    assert source.called("document") == [] and source.called("split") == []


def test_document_status_display_number_collision_is_ambiguous() -> None:
    result, _ = run("document_status", {"doc_ref": "doc-0003"}, demo_source(ambiguous_refs={"doc-0003"}))
    assert result.outcome == "ambiguous"


def test_document_status_never_exposes_document_text_or_supplier_part_numbers() -> None:
    split = example("SplitProposalView.spec09_table_rows")
    doc = example("DocumentView.multi_candidate").model_copy(update={"supplier": "S-SECRET", "supplier_part_no": "SUP-NO-123456"})
    result, _ = run("document_status", {"doc_ref": doc.doc_no}, demo_source(documents={doc.doc_id: doc}, splits={split.doc_id: split}))
    text = " ".join(str(v) for v in all_values(result))
    assert "SUP-NO-123456" not in text and "S-SECRET" not in text
    assert all(block.text not in text for block in split.blocks)  # 블록 본문(문서 원문)은 싣지 않는다


def split_with_failed_second_candidate(reason: str | None = "InvalidSourceKey: 보관소 키 형식이 아닙니다") -> tuple[DocumentView, DocumentView]:
    """doc-0010(후보 2건)의 후보 2(rv-0011)를 실패로 바꾼 문서 뷰와, 문서 목록에 있는 그 후보의 실패 행."""
    multi: DocumentView = example("DocumentView.multi_candidate")
    second = multi.candidates[1]
    doc = multi.model_copy(update={"candidates": [multi.candidates[0], second.model_copy(update={"status": "failed", "current_stage": "parse"})]})
    row = multi.model_copy(update={"review_id": second.review_id, "review_no": second.review_no, "status": "failed", "current_stage": "parse",
                                   "failed_reason": reason, "candidates": []})
    return doc, row


def candidate_block(result: Any) -> str:
    return next(b for b in result.detail if b.startswith("■ 같은 문서의 후보"))


def test_document_status_of_a_split_document_counts_candidate_states_instead_of_candidate_one() -> None:
    """나뉜 문서의 상태는 후보 1의 상태다(A-03). 첫 줄은 후보 상태별 건수로 말하고, 상태·단계가 어느 후보 기준인지 밝힌다(KAN-135)."""
    result, source = run("document_status", {"doc_ref": "doc-0010"})
    f = facts(result)
    assert result.headline == "doc-0010 문서는 후보 2건으로 나뉘었고, 업로드됨 1건 · 검토 대기 1건이에요."
    assert f["후보 상태별 건수"] == "업로드됨 1건 · 검토 대기 1건" and f["상태·단계 기준 후보"] == "후보 1 (rv-0010)"
    assert result.detail[0].splitlines()[1].startswith("후보 1 (rv-0010) 기준 · 상태 검토 대기")
    assert source.called("documents") == []  # 실패 후보가 없으면 문서 목록을 훑지 않는다


def test_document_status_of_a_single_document_keeps_its_own_state() -> None:
    result, _ = run("document_status", {"doc_ref": "doc-0003"})
    assert result.headline == "doc-0003 문서는 검토 대기 상태예요." and "후보 상태별 건수" not in facts(result)
    assert "기준" not in result.detail[0]


def test_document_status_shows_why_a_failed_candidate_failed() -> None:
    """후보 요약에는 실패 사유가 없어 문서 목록의 그 후보 행에서 읽는다. 원문 인용임을 밝히고 한 줄로 싣는다."""
    doc, row = split_with_failed_second_candidate()
    source = demo_source(documents={doc.doc_id: doc, "failed-row": row})
    result, _ = run("document_status", {"doc_ref": "doc-0010"}, source)
    assert result.headline == "doc-0010 문서는 후보 2건으로 나뉘었고, 검토 대기 1건 · 실패 1건이에요."
    table = rows(result, "같은 문서의 후보")
    assert [r[-1] for r in table] == ["-", "InvalidSourceKey: 보관소 키 형식이 아닙니다"]
    block = candidate_block(result)
    assert "rv-0011\n후보 2 · " in block and "실패 · 파싱 · " in block
    assert block.endswith("실패 사유(원문 인용): InvalidSourceKey: 보관소 키 형식이 아닙니다")
    assert source.called("documents")[0]["status"] == "failed"  # 실패 문서만 훑는다


def test_document_status_failed_candidate_without_a_recorded_reason_has_no_reason_line() -> None:
    doc, row = split_with_failed_second_candidate(reason=None)
    result, _ = run("document_status", {"doc_ref": "doc-0010"}, demo_source(documents={doc.doc_id: doc, "failed-row": row}))
    assert "실패 사유(원문 인용)" not in candidate_block(result) and [r[-1] for r in rows(result, "같은 문서의 후보")] == ["-", "-"]


def test_document_status_failed_candidate_beyond_the_scan_limit_has_no_reason_line() -> None:
    """실패 문서를 읽기 상한까지만 훑는다. 그 안에 없는 후보는 사유 없이 상태만 보이고, 다른 건의 사유를 싣지 않는다."""
    doc, row = split_with_failed_second_candidate()
    other = other_failed_row()
    source = demo_source(documents={other.doc_id: other, doc.doc_id: doc, "failed-row": row})
    result, _ = run("document_status", {"doc_ref": "doc-0010"}, source, filter_scan_rows=1)
    assert result.headline == "doc-0010 문서는 후보 2건으로 나뉘었고, 검토 대기 1건 · 실패 1건이에요."
    assert "실패 사유(원문 인용)" not in candidate_block(result)
    assert "다른 건의 실패 사유" not in " ".join(str(v) for v in all_values(result))


def test_documents_count_split_documents_once_and_say_how_many_rows() -> None:
    """문서 목록 API는 검토 건마다 한 행이라 나뉜 문서는 후보 수만큼 있다. 고유 문서 수와 처리 건 수를 함께 말한다(KAN-135)."""
    doc, row = split_with_failed_second_candidate()
    single: DocumentView = example("DocumentView.spec03_in_review")
    result, _ = run("documents", {}, demo_source(documents={single.doc_id: single, doc.doc_id: doc, "failed-row": row}))
    assert result.headline == "업로드한 문서는 2개(후보로 나뉜 것까지 3건)이에요."
    f = facts(result)
    assert f["조건에 맞는 문서 수"] == 3 and f["고유 문서 수(나뉜 문서는 한 번만)"] == 2
    assert result.detail[0].startswith("■ 처리 건 (3건, 문서 2개)")


def test_documents_on_several_pages_count_split_documents_by_scanning() -> None:
    """한 쪽에 다 들어오지 않으면 같은 조건으로 훑어 고유 문서 수를 센다(쪽당 2건, 행 3건)."""
    doc, row = split_with_failed_second_candidate()
    single: DocumentView = example("DocumentView.spec03_in_review")
    source = demo_source(documents={single.doc_id: single, doc.doc_id: doc, "failed-row": row})
    result, _ = run("documents", {}, source, max_rows=2)
    assert result.headline == "업로드한 문서는 2개(후보로 나뉜 것까지 3건)이에요."
    assert facts(result)["고유 문서 수(나뉜 문서는 한 번만)"] == 2 and result.detail[0].startswith("■ 처리 건 (3건, 문서 2개)")


def test_documents_beyond_the_scan_limit_do_not_guess_the_distinct_count() -> None:
    """읽기 상한(filter_scan_rows) 안에서 끝까지 훑지 못하면 고유 문서 수를 세지 않는다(읽은 만큼만으로 어림하지 않는다).
    이때는 서버의 행 수만 말한다(나뉜 문서가 있어도 '문서 N건'이라 부르는 예전 문장 그대로다)."""
    doc, row = split_with_failed_second_candidate()
    single: DocumentView = example("DocumentView.spec03_in_review")
    source = demo_source(documents={single.doc_id: single, doc.doc_id: doc, "failed-row": row})
    result, _ = run("documents", {}, source, max_rows=2, filter_scan_rows=2)
    assert result.headline == "업로드한 문서는 3건이에요." and "고유 문서 수(나뉜 문서는 한 번만)" not in facts(result)
    assert result.detail[0].startswith("■ 문서 (3건)")


def test_documents_without_split_documents_keep_the_same_sentence() -> None:
    result, _ = run("documents", {"status": "in_review"})
    assert result.headline == "상태 '검토 대기'에 맞는 문서는 2건이에요." and "고유 문서 수(나뉜 문서는 한 번만)" not in facts(result)
    assert result.detail[0].startswith("■ 문서 (2건)")


def test_documents_filtered_by_file_name_also_count_split_documents_once() -> None:
    doc, row = split_with_failed_second_candidate()
    result, _ = run("documents", {"filename_contains": "mixed"}, demo_source(documents={doc.doc_id: doc, "failed-row": row}))
    assert result.headline == "파일명 포함 'mixed'에 맞는 문서는 1개(후보로 나뉜 것까지 2건)이에요."
    assert facts(result)["고유 문서 수(나뉜 문서는 한 번만)"] == 1


def test_document_status_requires_a_ref() -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "document_status", {}, skill_ctx())
