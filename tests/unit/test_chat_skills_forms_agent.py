"""검토 대기·검토 상세의 에이전트 판정·사유(KAN-130 S13 추가): review_queue의 인자 agent·agent_reason과 검토 사유 정리 양식.

에이전트 판정(AgentAssessment)과 사유 코드표(agent_review.AGENT_REASONS)는 서버 값이다. 스킬은 그 값을 코드로 거르고 줄로 옮길 뿐 판단하지 않는다.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from registry.agent_review import AGENT_REASONS
from registry.chat.errors import SkillArgsInvalid
from registry.chat.skills import build_default_registry
from registry.contracts import AgentAssessment, AgentReason, DocumentView, DraftView, DuplicatePreview, ReviewQueuePage
from tests.chat_fakes import FakeChatReadSource, check_result, demo_source, example, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text

registry = build_default_registry()
BAD_TEXT = "나쁜\n■ 가짜 제목\n• 가짜 글머리.txt"


def run(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None, **ctx_args: Any):
    ctx = replace(skill_ctx(source or demo_source(), **ctx_args), quote_max_chars=200)
    result = run_skill(registry, skill_id, args, ctx)
    check_result(result)
    return result


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def titles(result: Any) -> list[str]:
    return [b.splitlines()[0] for b in result.detail]


def block(result: Any, title_start: str) -> str:
    return next(b for b in result.detail if b.startswith(title_start))


def rows(result: Any, title: str) -> list[list[Any]]:
    table = next(t for t in result.tables if t.title == title)
    return [[row[c].value for c in table.columns] for row in table.rows]


def agent_doc(n: int, *codes: str, verdict: str = "needs_human", basis: tuple[str, ...] = (), score: float | None = 0.9, group: str = "blocked",
              assessed: bool = True) -> DocumentView:
    """에이전트 판정이 실린 검토 대기 건. codes는 AGENT_REASONS의 사유 코드(서버가 판정에 넣은 것)다."""
    base: DocumentView = example("DocumentView.spec03_in_review")
    reasons = base.review_reasons
    assert reasons is not None
    assessment = AgentAssessment(verdict=verdict, link_to=None, basis=list(basis), rule_version="1",  # type: ignore[arg-type]
                                 reasons=[AgentReason(code=c, label=AGENT_REASONS[c], kind="agent") for c in codes]) if assessed else None
    top = None if score is None else DuplicatePreview(part_no=f"P-{n:011d}", label="육각볼트", score=score, verdict="suspected", via="key_props")
    changed = reasons.model_copy(update={"agent_assessment": assessment, "top_duplicate": top, "group": group})
    return base.model_copy(update={"doc_id": f"01JD{n:022d}", "doc_no": f"doc-{n:04d}", "review_id": f"01JR{n:022d}", "review_no": f"rv-{n:04d}",
                                   "filename": f"spec_{n:02d}.md", "review_reasons": changed})


def source_of(*docs: DocumentView) -> FakeChatReadSource:
    return demo_source(queue_items=list(docs))


def suspected_world() -> FakeChatReadSource:
    return source_of(agent_doc(1, "suspected_only", score=0.8666), agent_doc(2, "class_pending", group="class_pending"),
                     agent_doc(3, "suspected_only", "human_value", score=0.5),
                     agent_doc(4, verdict="agent_approved", group="approvable", score=None, basis=("중복 후보 0건 → 신규 등록",)))


def test_agent_reason_filter_lists_only_the_suspected_only_reviews_with_their_reasons() -> None:
    result = run("review_queue", {"agent_reason": "suspected_only"}, suspected_world())
    check_form(result)
    assert_detail_grounded(result, "에이전트 판단 중 확정 중복 없이 의심 중인 건 보여줘")
    assert result.headline == "조건(에이전트 사유 확정 중복 없이 의심 중복만 있음)에 맞는 검토 대기는 2건이에요."
    assert result.exact_link is False  # 화면이 에이전트 사유를 필터로 표현하지 못해 바로 이동하지 않는다
    assert titles(result) == ["■ 검토 대기 (2건)", "■ 에이전트 판정", "■ 조건", "■ 묶음별 건수"]
    assert result.detail[0] == (
        "■ 검토 대기 (2건)\nrv-0001\nspec_01.md · 오류 해결 필요 · 차단 오류 2건 · 업로드 10-30 10:00\n"
        "검토 사유 확정 중복 없이 의심 중복만 있음, 개념 미확정(오류), 필수 값 없음(오류), 모호한 값(경고) · 닮은 품번 P-00000000001 (점수 0.87 · 중복 의심)\n"
        "rv-0003\nspec_03.md · 오류 해결 필요 · 차단 오류 2건 · 업로드 10-30 10:00\n"
        "검토 사유 확정 중복 없이 의심 중복만 있음, 사람이 수정한 값 있음, 개념 미확정(오류), 필수 값 없음(오류), 모호한 값(경고) · 닮은 품번 P-00000000003 (점수 0.50 · 중복 의심)")
    assert result.detail[1] == "■ 에이전트 판정\n• 사람 검토 필요 2건\n• 확정 중복 없이 의심 중복만 있음 2건\n• 사람이 수정한 값 있음 1건"
    assert result.detail[2] == "■ 조건\n• 에이전트 사유 확정 중복 없이 의심 중복만 있음"
    f = facts(result)
    assert f["에이전트 판정별 건수"] == "사람 검토 필요 2건" and f["에이전트 사유별 건수"] == "확정 중복 없이 의심 중복만 있음 2건 · 사람이 수정한 값 있음 1건"
    assert [r[0] for r in rows(result, "검토 대기 목록")] == ["rv-0001", "rv-0003"]
    assert rows(result, "검토 대기 목록")[0][-4:] == ["사람 검토 필요", "확정 중복 없이 의심 중복만 있음", "0.87", "-"]  # 점수는 소수 둘째 자리(표와 양식이 같다)


def test_agent_reason_matches_a_code_or_a_label_and_combines_with_the_other_filters_by_and() -> None:
    by_label = run("review_queue", {"agent_reason": "확정 중복 없이 의심"}, suspected_world())  # 코드가 아니라 문구 일부로도 푼다
    assert facts(by_label)["조건에 맞는 검토 건 수"] == 2
    both = run("review_queue", {"agent_reason": "suspected_only", "has_duplicate_candidates": True, "group": "blocked"}, suspected_world())
    assert facts(both)["조건에 맞는 검토 건 수"] == 2
    assert "에이전트 사유" in facts(both)["적용한 조건"] and "오류 해결 필요" in facts(both)["적용한 조건"]
    none = run("review_queue", {"agent_reason": "suspected_only", "group": "approvable"}, suspected_world())
    assert none.outcome == "empty" and none.detail == []


def test_agent_verdict_filter_and_its_combination_with_a_reason() -> None:
    approved = run("review_queue", {"agent": "agent_approved"}, suspected_world())
    assert approved.headline == "조건(에이전트 판정 에이전트 승인)에 맞는 검토 대기는 1건이에요."
    assert block(approved, "■ 에이전트 판정") == "■ 에이전트 판정\n• 에이전트 승인 1건"
    assert "근거 중복 후보 0건 → 신규 등록" in block(approved, "■ 검토 대기").splitlines()[3]  # 판정 근거는 서버 문장 그대로
    check_form(approved)
    assert_detail_grounded(approved, "")
    needs = run("review_queue", {"agent": "needs_human", "agent_reason": "class_pending"}, suspected_world())
    assert [r[0] for r in rows(needs, "검토 대기 목록")] == ["rv-0002"]
    contradicting = run("review_queue", {"agent": "agent_approved", "agent_reason": "suspected_only"}, suspected_world())
    assert contradicting.outcome == "empty"


def test_unknown_agent_reason_lists_the_known_ones_from_the_code_table() -> None:
    result = run("review_queue", {"agent_reason": "없는사유"}, suspected_world())
    assert result.outcome == "empty" and result.detail == []
    assert result.reason is not None and "에이전트 사유 '없는사유'을(를) 찾지 못했어요" in result.reason
    assert all(f"{code}({label})" in result.reason for code, label in AGENT_REASONS.items())  # 코드표를 읽어 보인다(스킬에 문구를 박지 않았다)


def test_agent_filters_are_row_filters_bounded_by_the_scan_limit() -> None:
    docs = [agent_doc(n, "suspected_only") for n in range(1, 6)]
    result = run("review_queue", {"agent_reason": "suspected_only"}, source_of(*docs), filter_scan_rows=3)
    assert result.outcome == "found" and facts(result)["조건에 맞는 검토 건 수"] == "3건 이상"
    assert block(result, "■ 검토 대기").splitlines()[0] == "■ 검토 대기 (3건 이상)" and titles(result)[-1] == "■ 조회 범위"
    # 훑은 범위가 조건에 맞는 건 전부가 아니면 제목에 센 기준을 밝힌다
    assert block(result, "■ 에이전트 판정") == "■ 에이전트 판정 (이 쪽 3건 기준)\n• 사람 검토 필요 3건\n• 확정 중복 없이 의심 중복만 있음 3건"
    check_form(result)
    assert_detail_grounded(result, "")


def test_a_review_without_a_server_assessment_is_not_guessed_to_match() -> None:
    result = run("review_queue", {"agent_reason": "suspected_only"}, source_of(agent_doc(1, "suspected_only"), agent_doc(2, assessed=False)))
    assert facts(result)["조건에 맞는 검토 건 수"] == 1 and facts(result)["조건을 판단하지 못한 건 수(묶음 집계 전)"] == 1


def test_agent_reason_counts_are_capped_and_the_rest_is_counted() -> None:
    codes = ["not_first_round", "human_value", "class_pending", "suspected_only", "confirmed_tie", "candidate_conflicts", "key_not_compared"]
    result = run("review_queue", {}, source_of(*[agent_doc(n, code) for n, code in enumerate(codes, start=1)]))
    lines = block(result, "■ 에이전트 판정").splitlines()
    assert lines[1] == "• 사람 검토 필요 7건" and lines[-1] == "외 2건" and len(lines) == 1 + 1 + 5 + 1  # 제목 + 판정 + 사유 5개(answer_preview_rows) + 줄임
    assert facts(result)["목록에서 줄인 에이전트 사유 수"] == 2
    check_form(result)
    assert_detail_grounded(result, "")


def test_agent_block_says_when_it_counts_only_this_page() -> None:
    page = example("ReviewQueuePage.example")
    docs = [agent_doc(n, "suspected_only") for n in range(1, 4)]
    result = run("review_queue", {}, demo_source(review_queue=ReviewQueuePage(items=docs, total=30, page=1, size=20, counts=page.counts)))
    assert block(result, "■ 에이전트 판정").splitlines()[0] == "■ 에이전트 판정 (이 쪽 3건 기준)"


def test_agent_arguments_reject_blank_and_unknown_verdicts() -> None:
    for bad in ({"agent": "maybe"}, {"agent_reason": "  "}):
        with pytest.raises(SkillArgsInvalid):
            run_skill(registry, "review_queue", bad, skill_ctx())


def test_review_detail_has_the_agent_verdict_with_basis_and_the_review_reasons() -> None:
    base: DraftView = example("DraftView.spec03_pending")
    reasons = example("ReviewQueuePage.example").items[0].review_reasons
    assert reasons is not None
    assessment = AgentAssessment(verdict="agent_approved", link_to="P-00000000001", reasons=[], rule_version="1",
                                 basis=["확정 중복 1건(점수 1.0) → 연결", BAD_TEXT])
    view = base.model_copy(update={"agent_assessment": assessment, "document": base.document.model_copy(update={"review_reasons": reasons})})
    result = run("review_detail", {"review_ref": "rv-0003"}, demo_source(review_details={view.review_id: view}))
    check_form(result)
    assert_detail_grounded(result, "")
    assert block(result, "■ 에이전트 판정") == ("■ 에이전트 판정\n• 판정: 에이전트 승인\n• 근거: 확정 중복 1건(점수 1.0) → 연결\n"
                                                "• 근거: 나쁜 ■ 가짜 제목 • 가짜 글머리.txt\n• 연결할 기존 품번: P-00000000001")
    assert block(result, "■ 검토 사유") == "■ 검토 사유\n• 개념 미확정 · 오류 · 1건\n• 필수 값 없음 · 오류 · 1건\n• 모호한 값 · 경고 · 1건"
    assert facts(result)["검토 사유(대표 이슈)"] == "개념 미확정(오류) 1건, 필수 값 없음(오류) 1건, 모호한 값(경고) 1건"
    assert "SECRET" not in form_text(result)
