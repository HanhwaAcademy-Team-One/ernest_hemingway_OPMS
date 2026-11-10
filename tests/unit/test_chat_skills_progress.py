"""진행 현황 스킬 4개(KAN-110, PRD-chatbot 5절): review_queue, review_detail, documents, document_status."""

from __future__ import annotations

from typing import Any

import pytest

from registry.chat.errors import ChatSourceError, SkillArgsInvalid
from registry.chat.skills import build_default_registry
from registry.contracts import DraftView, ReviewQueuePage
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


def test_document_status_requires_a_ref() -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "document_status", {}, skill_ctx())
