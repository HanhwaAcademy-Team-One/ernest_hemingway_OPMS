"""진행·결과·작업 내역 스킬의 상세 양식(KAN-130 S13, docs/changes/KAN-130-S9-form.md 5절의 최소 시험 목록).

대상: review_queue·review_detail·documents·document_status(progress.py), review_outcome(outcome.py), work_summary(summary.py), review_activity(activity.py).
스킬마다 글자 그대로 고정 한 번, check_form·assert_detail_grounded, 상한과 `외 N건`, 값이 없는 칸 빼기, found가 아니면 detail 없음,
믿을 수 없는 글(줄바꿈·■)이 문법을 깨지 않음, 협력사 품번이 새지 않음을 본다.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from registry.chat.skills import build_default_registry
from registry.contracts import DocumentView, DraftView, ReviewHistoryEntry, ReviewQueuePage, SplitDecisionRecord
from tests.chat_fakes import FakeChatReadSource, check_result, demo_source, example, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text
from tests.unit.test_chat_skills_outcome import RV3, draft, entry, history, source_for
from tests.unit.test_chat_skills_summary import BOLT_QUEUE, counts, source as summary_source
from tests.unit.test_chat_skills_when import YESTERDAY_1, YESTERDAY_2, _activity_fixture, _doc, _entry, _source

registry = build_default_registry()
BAD_TEXT = "나쁜\n■ 가짜 제목\n• 가짜 글머리.txt"  # 줄바꿈과 문법 기호가 든 믿을 수 없는 글


def run(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None, **ctx_args: Any):
    quote_max = ctx_args.pop("quote_max", 200)
    ctx = replace(skill_ctx(source or demo_source(), **ctx_args), quote_max_chars=quote_max)
    result = run_skill(registry, skill_id, args, ctx)
    check_result(result)
    return result


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def titles(result: Any) -> list[str]:
    return [block.splitlines()[0] for block in result.detail]


def block(result: Any, title_start: str) -> str:
    """제목이 title_start로 시작하는 블록(없으면 실패)."""
    return next(b for b in result.detail if b.startswith(title_start))


def queue_doc(n: int, **changes: Any) -> DocumentView:
    base: DocumentView = example("DocumentView.spec03_in_review")
    return base.model_copy(update={"doc_id": f"01JD{n:022d}", "doc_no": f"doc-{n:04d}", "review_id": f"01JR{n:022d}", "review_no": f"rv-{n:04d}",
                                   "filename": f"spec_{n:02d}.md", **changes})


# ================================================================ review_queue


def test_queue_form_lists_items_then_counts_by_group() -> None:
    result = run("review_queue", {})
    check_form(result)
    assert_detail_grounded(result, "검토 대기 알려줘")
    assert result.detail[0] == (
        "■ 검토 대기 (2건)\nrv-0003\nspec_03_bom_sts.txt · 오류 해결 필요 · 차단 오류 2건 · 업로드 10-30 10:00\n"
        "검토 사유 확정 중복 없이 의심 중복만 있음, 개념 미확정(오류), 필수 값 없음(오류), 모호한 값(경고) · 닮은 품번 P-00000000001 (점수 1.00 · 중복 의심)\n"
        "rv-0005\nspec_05_supplier_known.xlsx · 기존 품번 연결 필요 · 승인 가능 · 업로드 10-30 11:00\n"
        "검토 사유 협력사 품번 근거(이번 범위 밖), 같은 부품 확정(경고) · 닮은 품번 P-00000000001 (점수 1.00 · 확정 중복)")
    assert result.detail[1] == ("■ 에이전트 판정\n• 사람 검토 필요 2건\n• 값 모호 1건\n• 개념 미해소 1건\n• 필수값 누락 1건\n"
                                "• 확정 중복 없이 의심 중복만 있음 1건\n• 협력사 품번 근거(이번 범위 밖) 1건")
    assert result.detail[2] == "■ 묶음별 건수\n• 전체 2건 (승인 가능 탭 1건 · 조치 필요 탭 1건)\n• 오류 해결 필요 1건\n• 기존 품번 연결 필요 1건\n• 재확인 필요 1건"
    assert titles(result) == ["■ 검토 대기 (2건)", "■ 에이전트 판정", "■ 묶음별 건수"]  # 조건이 없으면 조건 섹션이 없다


def test_queue_form_reuses_the_condition_sentence() -> None:
    result = run("review_queue", {"group": "blocked", "proposal_exclude": ["ready"]})
    check_form(result)
    assert block(result, "■ 조건") == "■ 조건\n• 오류 해결 필요 · 제안 판단 대기 제외"
    assert facts(result)["적용한 조건"] == "오류 해결 필요 · 제안 판단 대기 제외"
    assert_detail_grounded(result, "")


def test_queue_form_limits_items_and_counts_the_rest() -> None:
    docs = [queue_doc(n) for n in range(1, 9)]
    page = example("ReviewQueuePage.example")
    result = run("review_queue", {}, demo_source(review_queue=ReviewQueuePage(items=docs, total=8, page=1, size=20, counts=page.counts)))
    lines = result.detail[0].splitlines()
    assert lines[0] == "■ 검토 대기 (8건)" and lines[-1] == "외 3건" and sum(1 for line in lines if line.startswith("rv-")) == 5  # answer_preview_rows
    assert facts(result)["목록에서 줄인 검토 건 수"] == 3
    check_form(result)
    assert_detail_grounded(result, "")


def test_queue_form_leaves_out_missing_values_instead_of_filling_them() -> None:
    page = example("ReviewQueuePage.example")
    bare = queue_doc(7, review_reasons=None)
    result = run("review_queue", {}, demo_source(review_queue=ReviewQueuePage(items=[bare], total=1, page=1, size=20, counts=page.counts)))
    assert result.detail[0].splitlines()[2] == "spec_07.md · 업로드 10-30 10:00"
    assert " - " not in result.detail[0] and "null" not in result.detail[0]  # 집계 전 건은 알 수 없는 칸을 '-'로 채우지 않고 뺀다
    check_form(result)


def test_queue_form_says_so_when_only_part_of_the_queue_was_read() -> None:
    docs = [queue_doc(n) for n in range(1, 5)]
    result = run("review_queue", {"has_blocking_errors": True}, demo_source(queue_items=docs), filter_scan_rows=2)
    assert result.outcome == "found" and result.detail[0].startswith("■ 검토 대기 (") and "건 이상)" in result.detail[0].splitlines()[0]
    assert result.detail[-1] == "■ 조회 범위\n• 일부만 조회했어요. 조건에 맞는 건 수는 '이상'으로 읽어 주세요."
    check_form(result)
    assert_detail_grounded(result, "")


def test_queue_form_is_only_for_found_results() -> None:
    page = example("ReviewQueuePage.example")
    empty = run("review_queue", {}, demo_source(review_queue=page.model_copy(update={"items": [], "total": 0})))
    assert empty.outcome == "empty" and empty.detail == []
    failing = run("review_queue", {}, FakeChatReadSource())
    assert failing.outcome == "error" and failing.detail == []


def test_queue_form_survives_untrusted_filenames_and_never_carries_supplier_part_numbers() -> None:
    page = example("ReviewQueuePage.example")
    evil = queue_doc(7, filename=BAD_TEXT, supplier_part_no="SECRET-123")
    result = run("review_queue", {}, demo_source(review_queue=ReviewQueuePage(items=[evil], total=1, page=1, size=20, counts=page.counts)))
    check_form(result, supplier_part_nos=["SECRET-123"])
    assert result.detail[0].splitlines()[2].startswith("나쁜 ■ 가짜 제목 • 가짜 글머리.txt")
    assert "SECRET-123" not in form_text(result)


# ================================================================ review_detail


def test_review_detail_form_is_identity_approval_issues_and_duplicates() -> None:
    result = run("review_detail", {"review_ref": "rv-0003"})
    check_form(result)
    assert_detail_grounded(result, "rv-0003 승인할 수 있어?")
    assert titles(result) == ["■ rv-0003 · spec_03_bom_sts.txt", "■ 승인할 수 있나요", "■ 에이전트 판정", "■ 이슈 (오류 2건 · 경고 1건)", "■ 중복 후보 (2건)"]
    assert result.detail[0] == "■ rv-0003 · spec_03_bom_sts.txt\n문서 doc-0003 · 상태 검토 대기 · 현재 단계 담당자 검토\n분류 육각볼트 (HexBolt) · 검토 라운드 1 · 온톨로지 버전 0.3.0"
    assert result.detail[1] == ("■ 승인할 수 있나요\n• 허용 조치: 승인, 수정, 클래스 지정, 반려\n• 중복 다시 확인: 가능\n• 반영 전 저장분 1건\n"
                                "• 승인 차단 사유 2건\n• unresolved_concept:material: 재질을 개념 코드로 정하지 못했다(원문 STS)\n"
                                "• missing_required:strengthGrade: 필수 속성 강도 등급의 값이 없다")
    assert result.detail[2] == ("■ 에이전트 판정\n• 판정: 사람 검토 필요\n• 사유: 값 모호\n• 사유: 개념 미해소\n• 사유: 필수값 누락\n"
                                "• 사유: 확정 중복 없이 의심 중복만 있음")
    assert result.detail[3].splitlines()[1] == "• 오류 · 검증 · unresolved_concept:material · 재질을 개념 코드로 정하지 못했다(원문 STS)"  # 오류가 앞
    assert result.detail[4] == ("■ 중복 후보 (2건)\nP-00000000001\n육각볼트 M8 30mm SUS304 아연도금 · 중복 의심 · 점수 1.0 · 핵심 속성으로 찾음\n"
                                "P-00000000003\n육각플랜지볼트 M8 25mm SUS304 아연도금 · 중복 의심 · 점수 0.75 · 핵심 속성으로 찾음")


def test_review_detail_approval_lines_are_the_server_values() -> None:
    """승인 가능 여부·묶음은 서버의 review_reasons 값을 그대로 옮긴다(화면·LLM이 판단하지 않는다)."""
    base: DraftView = example("DraftView.spec03_pending")
    reasons = example("ReviewQueuePage.example").items[1].review_reasons  # 승인 가능한 묶음의 서버 값
    ok = base.model_copy(update={"approve_blockers": [], "pending_edits": {}, "issues": [], "duplicates": [],
                                 "document": base.document.model_copy(update={"review_reasons": reasons})})
    result = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={ok.review_id: ok}))
    assert result.detail[1].splitlines()[:3] == ["■ 승인할 수 있나요", "• 승인 가능 여부: 예", "• 검토 대기 묶음: 기존 품번 연결 필요"]
    assert result.detail[1].splitlines()[-1] == "• 승인 차단 사유 없음"
    assert titles(result) == ["■ rv-0003 · spec_03_bom_sts.txt", "■ 승인할 수 있나요", "■ 에이전트 판정", "■ 검토 사유"]  # 이슈·중복 후보가 없으면 그 섹션이 없다
    check_form(result)
    assert_detail_grounded(result, "")


def test_review_detail_limits_issues_and_blockers_and_counts_the_rest() -> None:
    base: DraftView = example("DraftView.spec03_pending")
    issue = base.issues[1]
    many = [issue.model_copy(update={"prop_key": f"prop{n}", "message": f"값 {n}번이 없다"}) for n in range(1, 8)]
    view = base.model_copy(update={"issues": [base.issues[0], *many], "approve_blockers": [f"unresolved_concept:prop{n}" for n in range(1, 8)]})
    result = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={view.review_id: view}))
    section = next(b for b in result.detail if b.startswith("■ 이슈"))
    assert section.splitlines()[-1] == "외 3건" and section.splitlines()[0] == "■ 이슈 (오류 7건 · 경고 1건)"
    assert result.detail[1].splitlines()[-1] == "외 2건"
    assert facts(result)["목록에서 줄인 이슈 수"] == 3 and facts(result)["목록에서 줄인 승인 차단 사유 수"] == 2
    check_form(result)
    assert_detail_grounded(result, "")


def test_review_detail_survives_untrusted_issue_messages() -> None:
    base: DraftView = example("DraftView.spec03_pending")
    evil = base.model_copy(update={"issues": [base.issues[1].model_copy(update={"message": BAD_TEXT})], "approve_blockers": []})
    result = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={evil.review_id: evil}))
    check_form(result)
    assert any("나쁜 ■ 가짜 제목 • 가짜 글머리.txt" in line for line in block(result, "■ 이슈").splitlines())


def test_review_detail_form_is_only_for_found_results() -> None:
    missing = run("review_detail", {"review_ref": "rv-9999"})
    assert missing.outcome == "empty" and missing.detail == []


# ================================================================ documents


def test_documents_form_lists_items_with_their_status_and_upload_time() -> None:
    result = run("documents", {})
    check_form(result)
    assert_detail_grounded(result, "문서 목록 알려줘")
    assert titles(result) == ["■ 문서 (2건)"]
    assert result.detail[0] == ("■ 문서 (2건)\ndoc-0003\nspec_03_bom_sts.txt · 검토 대기 · 검토 건 rv-0003 · 업로드 10-30 10:00\n"
                                "doc-0010\nspec_09_mixed_table.csv · 검토 대기 · 검토 건 rv-0010 · 분할 확인 완료 · 업로드 10-30 10:00")


def test_documents_form_has_condition_and_status_counts() -> None:
    base: DocumentView = example("DocumentView.spec03_in_review")
    docs = [base.model_copy(update={"doc_id": f"01JD{n:022d}", "doc_no": f"doc-{n:04d}", "filename": f"f{n}.md", "status": status})
            for n, status in enumerate(["in_review", "failed", "in_review", "registered"], start=1)]
    result = run("documents", {}, demo_source(documents={d.doc_id: d for d in docs}))
    assert titles(result) == ["■ 문서 (4건)", "■ 상태별 건수"]
    assert result.detail[1] == "■ 상태별 건수\n• 검토 대기 2건\n• 실패 1건\n• 등록 완료 1건"
    assert facts(result)["검토 대기 문서 수"] == 2
    check_form(result)
    assert_detail_grounded(result, "")
    filtered = run("documents", {"status": "in_review"}, demo_source(documents={d.doc_id: d for d in docs}))
    assert titles(filtered) == ["■ 문서 (2건)", "■ 조건"] and filtered.detail[1] == "■ 조건\n• 상태 '검토 대기'"


def test_documents_form_shows_failure_reason_and_part_no_only_when_present() -> None:
    base: DocumentView = example("DocumentView.spec03_in_review")
    failed = base.model_copy(update={"status": "failed", "failed_reason": BAD_TEXT, "current_stage": "parse", "part_no": None})
    done = base.model_copy(update={"doc_id": "01JDDONE", "doc_no": "doc-0004", "status": "registered", "part_no": "P-00000000011", "review_no": "rv-0004"})
    result = run("documents", {}, demo_source(documents={failed.doc_id: failed, done.doc_id: done}))
    lines = result.detail[0].splitlines()
    assert lines[2] == "spec_03_bom_sts.txt · 실패 · 검토 건 rv-0003 · 실패: 나쁜 ■ 가짜 제목 • 가짜 글머리.txt · 업로드 10-30 10:00"  # 품번이 없으면 그 칸을 뺀다
    assert lines[4] == "spec_03_bom_sts.txt · 등록 완료 · 검토 건 rv-0004 · 품번 P-00000000011 · 업로드 10-30 10:00"
    check_form(result)
    assert_detail_grounded(result, "")


def test_documents_form_limits_items_and_counts_the_rest() -> None:
    docs = [_doc(n, f"2026-11-09T0{n}:00:00+00:00") for n in range(1, 8)]
    result = run("documents", {"period": "yesterday"}, _source(docs))
    lines = result.detail[0].splitlines()
    assert lines[0] == "■ 문서 (7건)" and lines[-1] == "외 2건" and sum(1 for line in lines if line.startswith("doc-")) == 5
    assert result.detail[1] == "■ 조건\n• 기간 '2026-11-09(어제)'" or result.detail[1].startswith("■ 조건\n• 기간 ")
    assert facts(result)["목록에서 줄인 문서 수"] == 2
    check_form(result)
    assert_detail_grounded(result, "어제 업로드한 문서")


def test_documents_form_marks_a_partial_scan() -> None:
    docs = [_doc(n, f"2026-11-09T0{n}:00:00+00:00", status="failed" if n == 1 else "in_review") for n in range(1, 6)]
    result = run("documents", {"period": "yesterday"}, _source(docs), filter_scan_rows=3)
    assert result.outcome == "found" and "건 이상)" in result.detail[0].splitlines()[0]
    assert "• 검토 대기 2건 이상" in result.detail[-1].splitlines() or result.detail[-1].startswith("■ 상태별 건수")
    check_form(result)
    assert_detail_grounded(result, "")


def test_documents_form_is_only_for_found_results() -> None:
    result = run("documents", {"status": "failed"})
    assert result.outcome == "empty" and result.detail == []


# ================================================================ document_status


def test_document_status_form_has_identity_and_every_stage() -> None:
    result = run("document_status", {"doc_ref": "doc-0003"})
    check_form(result)
    assert_detail_grounded(result, "doc-0003 상태 알려줘")
    assert titles(result) == ["■ doc-0003 · spec_03_bom_sts.txt", "■ 처리 단계"]
    assert result.detail[0] == "■ doc-0003 · spec_03_bom_sts.txt\n상태 검토 대기 · 현재 단계 담당자 검토\n검토 건 rv-0003 · 라운드 1 · 업로드 10-30 10:00 · 갱신 10-30 10:00"
    assert result.detail[1] == ("■ 처리 단계\n• 업로드: 완료\n• 파싱: 완료\n• 분류: 완료\n• 속성 추출: 완료\n• 정규화·검증: 완료\n• 중복 판정: 완료\n"
                                "• 담당자 검토: 진행 중\n• 등록: 대기")


def test_document_status_form_shows_candidates_and_the_split_confirmation() -> None:
    result = run("document_status", {"doc_ref": "doc-0010"})
    check_form(result)
    assert_detail_grounded(result, "doc-0010 상태 알려줘")
    assert titles(result) == ["■ doc-0010 · spec_09_mixed_table.csv", "■ 처리 단계", "■ 같은 문서의 후보 (2건)", "■ 분할 확인"]
    assert result.detail[2] == ("■ 같은 문서의 후보 (2건)\nrv-0010\n후보 1 · 품명=육각볼트 | 규격=M10x50 · 검토 대기 · 담당자 검토 · HexBolt\n"
                                "rv-0011\n후보 2 · 품명=육각볼트 | 규격=M8x30 · 업로드됨")  # 단계·클래스가 없는 후보는 그 칸을 뺀다
    assert result.detail[3] == ("■ 분할 확인\n• 이 검토 건은 후보 1/2번째예요\n• 분할 계획: 분할 확인 대기\n• 규칙의 권고: 표의 행 단위로 나누기\n"
                                "• 분할 확인 허용 동작: 권장 분할로 나누기, 나누지 않기\n• 이유: 품명 칸이 있는 표에서 부품 후보 4개를 찾았습니다. 나눌 부품을 확인해 주세요")


def test_document_status_form_records_who_confirmed_the_split() -> None:
    base = demo_source()
    split = next(iter(base.split_views.values()))
    record = SplitDecisionRecord(action="split", use="proposal", exclude=[4], reviewer="홍길동", decided_at="2026-11-10T01:30:00+00:00")
    done = split.model_copy(update={"plan_state": "confirmed", "decision": record})
    result = run("document_status", {"doc_ref": "doc-0010"}, demo_source(splits={done.doc_id: done}))
    assert "• 확인 결과: 나누기 (권장 안) · 뺀 후보 4 · 확인한 사람 홍길동 · 11-10 10:30" in result.detail[3].splitlines()
    assert facts(result)["분할 확인 시각(현지)"] == "11-10 10:30"
    check_form(result)
    assert_detail_grounded(result, "")


def test_document_status_form_shows_the_failure_reason_as_one_line() -> None:
    base: DocumentView = example("DocumentView.spec03_in_review")
    failed = base.model_copy(update={"status": "failed", "failed_reason": BAD_TEXT, "current_stage": "parse"})
    result = run("document_status", {"doc_ref": "doc-0003"}, demo_source(documents={failed.doc_id: failed}))
    check_form(result)
    assert titles(result)[:2] == ["■ doc-0003 · spec_03_bom_sts.txt", "■ 실패 사유"]
    assert result.detail[1] == "■ 실패 사유\n• 파싱 단계에서 실패했어요 · 나쁜 ■ 가짜 제목 • 가짜 글머리.txt"


def test_document_status_form_limits_candidates_and_is_only_for_found_results() -> None:
    base = demo_source()
    multi = next(d for d in base.document_views.values() if d.candidates)
    cands = [multi.candidates[0].model_copy(update={"candidate_no": n, "review_no": f"rv-{n + 20:04d}", "review_id": f"01JC{n:022d}"}) for n in range(1, 9)]
    many = multi.model_copy(update={"candidates": cands, "candidate": multi.candidate.model_copy(update={"candidate_count": 8})})
    result = run("document_status", {"doc_ref": "doc-0010"}, demo_source(documents={many.doc_id: many}))
    block = next(b for b in result.detail if b.startswith("■ 같은 문서의 후보"))
    assert block.splitlines()[0] == "■ 같은 문서의 후보 (8건)" and block.splitlines()[-1] == "외 3건"
    assert_detail_grounded(result, "")
    missing = run("document_status", {"doc_ref": "doc-9999"})
    assert missing.outcome == "empty" and missing.detail == []


# ================================================================ review_outcome


def outcome(status: str, entries: list[ReviewHistoryEntry], args: dict[str, Any] | None = None, **kwargs: Any):
    return run("review_outcome", {"review_ref": RV3, **(args or {})}, source_for(status, entries, **kwargs))


def test_outcome_form_for_a_rejected_review() -> None:
    result = outcome("rejected", [entry(comment="부품 문서가 아니라 반려해요", reason="NOT_PART")], {"focus": "rejection"})
    check_form(result)
    assert_detail_grounded(result, "rv-0003 왜 반려됐어?")
    assert result.headline == "rv-0003 검토 건은 반려됐어요. 사유 분류는 '부품 문서가 아님'이에요."
    assert result.detail[0] == "■ 결과\nrv-0003\nspec_03_bom_sts.txt · 반려\n• 반려 여부: 예\n• 반려 사유 분류: 부품 문서가 아님\n• 반려한 사람: 홍길동 (11-10 10:30)"
    assert result.detail[1] == "■ 사유\n• 검토자 메모(원문 인용): 부품 문서가 아니라 반려해요"
    assert result.detail[-1] == "■ 결정 이력 (1건)\n• 11-10 10:30 · 반려 · 반영됨 · 홍길동"


def test_outcome_form_quotes_the_memo_as_one_line_and_cuts_it() -> None:
    evil = outcome("rejected", [entry(comment=BAD_TEXT, reason="OTHER")])
    check_form(evil)
    assert evil.detail[1] == "■ 사유\n• 검토자 메모(원문 인용): 나쁜 ■ 가짜 제목 • 가짜 글머리.txt"
    long = outcome("rejected", [entry(comment="가" * 300, reason="OTHER")])
    assert long.detail[1].endswith("가" * 200 + "…") and facts(long)["반려 메모(검토자가 적은 글, 원문 인용)"].endswith("…")
    none = outcome("rejected", [entry(comment="", reason="OTHER")])
    assert none.detail[1] == "■ 사유\n• 검토자 메모(원문 인용): 없음"


def test_outcome_form_for_a_pending_review_lists_blockers_and_issues_from_the_server() -> None:
    result = outcome("in_review", [])
    check_form(result)
    assert_detail_grounded(result, "")
    assert titles(result) == ["■ 결과", "■ 차단 사유 (2건)", "■ 이슈 (오류 2건 · 경고 1건)"]
    assert result.detail[0] == "■ 결과\nrv-0003\nspec_03_bom_sts.txt · 검토 대기\n• 반려 여부: 아니오\n• 현재 단계: 담당자 검토\n• 승인 차단 사유 2건\n• 반영 전 저장분 1건"
    assert result.detail[1].splitlines()[1] == "• unresolved_concept:material: 재질을 개념 코드로 정하지 못했다(원문 STS)"


def test_outcome_form_keeps_the_not_rejected_sentence_first_and_lists_the_requested_rejection() -> None:
    result = outcome("in_review", [entry("reject", "not_applied")], {"focus": "rejection"})
    assert form_text(result).splitlines()[0] == "rv-0003 검토 건은 반려된 건이 아니에요(현재 상태: 검토 대기)."
    assert "• 반려를 요청한 기록 1건 (마지막 결과: 반영 안 됨)" in result.detail[0].splitlines()
    assert result.detail[-1] == "■ 결정 이력 (1건)\n• 11-10 10:30 · 반려 · 반영 안 됨 · 홍길동"
    check_form(result)
    assert_detail_grounded(result, "")


def test_outcome_form_for_a_registered_review_and_a_returned_decision() -> None:
    done = outcome("registered", [entry("approve", "applied", link_to="P-00000000001")], part_no="P-00000000011")
    assert done.detail[0] == ("■ 결과\nrv-0003\nspec_03_bom_sts.txt · 등록 완료\n• 반려 여부: 아니오\n• 등록 품번: P-00000000011\n"
                              "• 승인한 사람: 홍길동 (11-10 10:30)\n• 연결한 기존 품번: P-00000000001")
    assert titles(done) == ["■ 결과", "■ 결정 이력 (1건)"]  # 등록된 건은 이슈·차단 사유를 싣지 않는다
    returned = [{"stage": "validate", "level": "error", "prop_key": None, "code": "missing_required", "message": "필수 값 없음"}]
    back = outcome("in_review", [entry("edit", "returned", returned_issues=returned)])
    assert "■ 되돌아온 이슈\n• 오류 · missing_required · 필수 값 없음" in back.detail
    check_form(done)
    check_form(back)
    assert_detail_grounded(done, "")
    assert_detail_grounded(back, "")


def test_outcome_form_for_a_failed_review_quotes_the_failure_reason() -> None:
    result = run("review_outcome", {"review_ref": RV3}, source_for("failed", [], view=draft("failed", failed_reason=BAD_TEXT, current_stage="extract")))
    check_form(result)
    assert result.detail[0].splitlines()[-1] == "• 실패한 단계: 속성 추출"
    assert result.detail[1] == "■ 사유\n• 실패 사유(원문 인용): 나쁜 ■ 가짜 제목 • 가짜 글머리.txt"
    assert_detail_grounded(result, "")


def test_outcome_form_limits_the_history_and_counts_the_rest() -> None:
    entries = [entry("edit", "applied", round_no=n, decided_at=f"2026-11-0{n}T01:30:00+00:00") for n in range(1, 8)]
    result = outcome("in_review", entries)
    block = result.detail[-1]
    assert block.splitlines()[0] == "■ 결정 이력 (7건)" and block.splitlines()[-1] == "외 2건" and facts(result)["목록에서 줄인 결정 이력 수"] == 2
    assert block.splitlines()[1] == "• 11-07 10:30 · 수정 · 반영됨 · 홍길동"  # 최근 것이 앞
    check_form(result)
    assert_detail_grounded(result, "")


def test_outcome_form_never_carries_supplier_part_numbers_or_names_in_links() -> None:
    base: DraftView = draft("in_review")
    spied = base.model_copy(update={"document": base.document.model_copy(update={"supplier_part_no": "SECRET-123"})})
    result = run("review_outcome", {"review_ref": RV3}, demo_source(review_details={RV3: spied}, histories={RV3: history("in_review", [])}))
    check_form(result, supplier_part_nos=["SECRET-123"])
    assert "SECRET-123" not in form_text(result)


def test_outcome_form_is_only_for_found_results() -> None:
    missing = run("review_outcome", {"review_ref": "rv-9999"})
    assert missing.outcome == "empty" and missing.detail == []


# ================================================================ work_summary


def summary(args: dict[str, Any], src: FakeChatReadSource | None = None, **ctx_args: Any):
    result = run("work_summary", args, src if src is not None else summary_source(BOLT_QUEUE), **ctx_args)
    return result


def test_work_summary_form_has_queue_parts_and_document_status() -> None:
    src = summary_source(BOLT_QUEUE, status_counts={"Bolt": {"in_review": 3, "failed": 1, "registered": 2}},
                         unclassified_status_counts={"uploaded": 1, "processing": 2})
    result = summary({"term": "볼트"}, src)
    check_form(result)
    assert_detail_grounded(result, "볼트 내용 정리해줘")
    assert titles(result) == ["■ 검토 대기 (4건)", "■ 등록 부품", "■ 문서 처리 상태", "■ 집계에서 빠진 것"]
    assert result.detail[0] == ("■ 검토 대기 (4건)\n• 전체 4건 (승인 가능 탭 1건 · 조치 필요 탭 3건)\n• 클래스 지정 필요 2건\n• 오류 해결 필요 1건\n"
                                "• 기존 품번 연결 필요 1건\n• 재확인 필요 1건")
    assert result.detail[1] == "■ 등록 부품\n• 등록 부품 3개"
    assert result.detail[2] == ("■ 문서 처리 상태\n• 검토 대기 3건\n• 실패 1건\n• 등록 완료 2건\n"
                                "• 클래스가 아직 정해지지 않은 문서: 업로드됨 1건 · 처리 중 2건")
    assert result.detail[3].startswith("■ 집계에서 빠진 것\n• 분류 전에 멈춘 문서")


def test_work_summary_form_without_any_record_says_so_and_has_no_left_out_section() -> None:
    result = summary({"term": "볼트"})
    assert result.detail[2] == "■ 문서 처리 상태\n• 기록된 문서가 없어요" and "■ 집계에서 빠진 것" not in titles(result)
    empty = summary({"term": "볼트"}, summary_source({"Bolt": counts()}))
    assert empty.detail[0] == "■ 검토 대기 (0건)\n• 지금 처리할 검토 대기 건이 없어요"
    check_form(empty)
    assert_detail_grounded(empty, "")


def test_work_summary_form_lists_each_class_when_the_name_spans_several() -> None:
    result = summary({"term": "플랜지"}, summary_source({"HexFlangeBolt": counts(blocked=1), "HexFlangeNut": counts(approvable=2)}))
    assert result.detail[1] == "■ 등록 부품\n• 등록 부품 2개\n• 육각플랜지볼트 1개\n• 육각플랜지너트 1개"
    assert "■ 대상 범위\n• '플랜지'와 이름이 비슷한 클래스까지 포함했어요" in result.detail
    check_form(result)
    assert_detail_grounded(result, "")


def test_work_summary_form_is_only_for_found_results() -> None:
    result = summary({"term": "없는클래스"})
    assert result.outcome == "empty" and result.detail == []


# ================================================================ review_activity


def test_activity_form_lists_decisions_newest_first_with_counts() -> None:
    result = run("review_activity", {"period": "yesterday"}, _activity_fixture())
    check_form(result)
    assert_detail_grounded(result, "어제 작업 내용 알려줘")
    assert titles(result) == ["■ 작업 내역 (4건)", "■ 조건", "■ 행동별 건수", "■ 검토자별 건수"]
    assert result.detail[0] == ("■ 작업 내역 (4건)\nrv-0002\n11-09 14:32 · 승인 · 반영됨 · 홍길동\nrv-0003\n11-09 14:32 · 승인 · 반영 안 됨 · 김철수\n"
                                "rv-0004\n11-09 14:32 · 반려 · 반영됨 · 홍길동\nrv-0003\n11-09 01:00 · 승인 · 반영됨 · 김철수")
    assert result.detail[1] == "■ 조건\n• 기간 2026-11-09(어제)"
    assert result.detail[2] == "■ 행동별 건수\n• 승인 3건\n• 반려 1건"
    assert result.detail[3] == "■ 검토자별 건수\n• 김철수 2건\n• 홍길동 2건"


def test_activity_form_limits_items_and_hides_action_counts_that_repeat_the_title() -> None:
    result = run("review_activity", {}, _activity_fixture())
    lines = result.detail[0].splitlines()
    assert lines[0] == "■ 작업 내역 (6건)" and lines[-1] == "외 1건" and facts(result)["목록에서 줄인 작업 건수"] == 1
    only = run("review_activity", {"reviewer": "홍길동", "action": "reject"}, _activity_fixture())
    assert titles(only) == ["■ 작업 내역 (1건)", "■ 조건", "■ 검토자별 건수"]  # 행동이 하나뿐이면 행동별 건수는 제목과 같은 말이라 없고, 누가 했는지는 싣는다
    assert only.detail[-1] == "■ 검토자별 건수" + chr(10) + "• 홍길동 1건"
    check_form(result)
    assert_detail_grounded(result, "")


def test_activity_form_caps_the_reviewer_counts_like_the_fact() -> None:
    docs = [_doc(n, YESTERDAY_1) for n in range(1, 8)]
    names = ["가", "나", "다", "라", "마", "바", "사"]
    result = run("review_activity", {}, _source(docs, {d.doc_id: [_entry(name, YESTERDAY_1, "approve", "applied")] for d, name in zip(docs, names, strict=True)}))
    block = next(b for b in result.detail if b.startswith("■ 검토자별 건수"))
    assert block.splitlines()[-1] == "외 3명" and len(block.splitlines()) == 1 + 4 + 1  # answer_preview_facts 4명
    check_form(result)
    assert_detail_grounded(result, "")


def test_activity_form_says_when_only_the_latest_decisions_were_checked() -> None:
    result = run("review_activity", {"outcome": "applied"}, _activity_fixture(), history_scan_reviews=3)
    assert result.outcome == "found" and "건 이상)" in result.detail[0].splitlines()[0]
    assert result.detail[-1].startswith("■ 조회 범위\n• 결과 조건을 가리려고 최신 결정 3건까지만")
    check_form(result)
    assert_detail_grounded(result, "")


def test_activity_form_keeps_reviewer_names_as_one_line_text() -> None:
    doc = _doc(1, YESTERDAY_1)
    result = run("review_activity", {}, _source([doc], {doc.doc_id: [_entry(BAD_TEXT, YESTERDAY_2, "approve", "applied")]}))
    check_form(result)
    assert result.detail[0].splitlines()[2].endswith("나쁜 ■ 가짜 제목 • 가짜 글머리.txt")
    assert all(link.target.id != BAD_TEXT for link in result.links) and not [r for r in result.references if BAD_TEXT in r.value]


def test_activity_form_never_carries_memos_and_is_only_for_found_results() -> None:
    result = run("review_activity", {"period": "yesterday"}, _activity_fixture())
    assert "비밀 메모" not in form_text(result) and "A2-70" not in form_text(result)
    empty = run("review_activity", {"period": "today", "action": "reject"}, _activity_fixture())
    assert empty.outcome == "empty" and empty.detail == []


# ================================================================ 상한: 기본 설정의 양식 글자 수 안에 든다


def test_the_fullest_forms_fit_the_default_character_limit() -> None:
    """항목 상한(answer_preview_rows)까지 꽉 찬 가장 긴 양식이 기본 설정 answer_detail_max_chars 안에 든다(뒤 블록이 빠지지 않는다)."""
    from registry.chat.settings import load_chat_settings

    limit = load_chat_settings(environ={}).call.answer_detail_max_chars
    base: DraftView = example("DraftView.spec03_pending")
    issues = [base.issues[1].model_copy(update={"prop_key": f"prop{n}", "message": f"필수 속성 {n}번의 값이 없어서 승인할 수 없다(문서 원문 STS-{n})"}) for n in range(1, 9)]
    dups = [base.duplicates[0].model_copy(update={"part_no": f"P-{n:011d}", "label": f"육각볼트 M8 30mm SUS304 아연도금 {n}"}) for n in range(1, 9)]
    full = base.model_copy(update={"issues": issues, "approve_blockers": [f"unresolved_concept:prop{n}" for n in range(1, 9)], "duplicates": dups})
    detail = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={full.review_id: full}))
    assert len("\n\n".join(detail.detail)) <= limit and detail.detail[-1].startswith("■ 중복 후보")
    page = example("ReviewQueuePage.example")
    queue = run("review_queue", {}, demo_source(review_queue=ReviewQueuePage(
        items=[queue_doc(n, filename=f"spec_{n:02d}_{'x' * 40}.xlsx") for n in range(1, 21)], total=20, page=1, size=20, counts=page.counts)))
    assert len("\n\n".join(queue.detail)) <= limit and queue.detail[-1].startswith("■ 묶음별 건수")
