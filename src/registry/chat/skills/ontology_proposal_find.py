"""온톨로지 제안을 대상 클래스(코드·이름)로 찾는 읽기 도우미(KAN-130 S14). ontology_proposals 스킬이 target 인자를 받았을 때만 쓴다.

- 읽기 통로의 제안 목록(ChatReadSource.ontology_proposals)을 쪽 단위로 훑어 코드가 거른다. 새 Protocol 함수는 없다.
  target을 주면 상태 기본 필터(판단할 것만)를 풀어 모든 상태에서 찾는다(검사 실패·반영됨도 찾는다). status를 함께 주면 그 상태만이다.
- 읽기 한도는 SkillContext.filter_scan_rows(없으면 표 행 상한)다. 넘으면 앞쪽만 읽었다고 코드 문장·사실로 알린다.
- 거르는 방법: 공백을 없애고 대소문자를 무시한 대상 클래스 코드·제안 라벨과 맞춰 본다. 코드 정확 일치 -> 라벨 정확 일치 -> 부분 일치 순으로 처음 걸리는 단계의 전부다.
  제안 라벨은 비교에만 쓴다(원칙 1: 클래스 이름으로 분기하지 않고 입력을 데이터와 맞춰 볼 뿐이다).
- 한 건이 정해지면 질문이 가리키는 화면(검토 건 또는 제안 그래프) 링크 하나를 exact로 낸다. 검토 건 링크는 읽기 통로로 존재를 확인한 값만이다.
  링크를 하나만 두는 이유: 서비스는 이동 요청에서 링크 대상이 둘 이상이면 되묻는다. 그래서 질문이 고른 쪽만 링크로 낸다.
- 제안 문장(대상 이름·라벨)은 화면에 보이는 답에만 쓴다. 웹의 대화 기록은 이 스킬을 쓴 답의 문장·링크 문구를 저장하지 않는다(chatHistory.ts). 길이는 form.one_line으로 줄인다.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Literal, get_args

from registry.chat import form
from registry.chat.errors import ChatSourceError
from registry.chat.skills.base import SkillContext, SkillResult
from registry.chat.skills.common import Draft, page_size
from registry.chat.skills.formtools import compact, list_limit, local_stamp
from registry.chat.skills.labels import DOC_STATUS_LABELS, PROPOSAL_STATUS_LABELS, label_of
from registry.contracts import ChatScalar, DraftView, OntologyProposalSummary, PAGE_MAX, ProposalStatus

log = logging.getLogger(__name__)

ALL_STATUSES: list[str] = list(get_args(ProposalStatus))  # target을 주면 이 전부에서 찾는다(상태 기본 필터를 풀어 invalid·applied도 포함)
OpenScreen = Literal["review", "proposal"]
DECISION_LABELS = {"accept": "등록 승인", "decline": "웹 반려"}  # ProposalDecision 값의 이름(상태 이름 표 PROPOSAL_STATUS_LABELS와 같은 말)
CANDIDATE_COLUMNS = ["검토 번호", "대상 클래스", "상태", "기준 버전"]


def squash(text: str) -> str:
    """공백을 모두 없애고 대소문자를 무시한 꼴(비교용)."""
    return "".join(text.split()).casefold()


def scan(ctx: SkillContext, statuses: list[str]) -> tuple[list[OntologyProposalSummary], int]:
    """제안 목록을 쪽 단위로 한도(filter_scan_rows)까지 읽는다. (읽은 제안, 전체 건수). 쪽 수는 계약의 쪽 번호 상한이 막는다."""
    limit = ctx.filter_scan_rows or ctx.max_rows
    size = page_size(ctx)
    found: list[OntologyProposalSummary] = []
    total = 0
    for page_no in range(1, PAGE_MAX + 1):
        page = ctx.source.ontology_proposals(statuses=statuses, page=page_no, size=size)
        total = page.total
        found.extend(page.items)
        if not page.items or len(found) >= total or len(found) >= limit:
            break
    return found[:limit], total


def pick(items: Sequence[OntologyProposalSummary], target: str) -> list[OntologyProposalSummary]:
    """target이 가리키는 제안. 대상 클래스 코드 정확 일치 -> 제안 라벨 정확 일치 -> 코드·라벨 부분 일치 순으로 처음 걸리는 단계의 전부."""
    wanted = squash(target)
    if not wanted:
        return []
    tiers = (
        [p for p in items if p.target_class and squash(p.target_class) == wanted],
        [p for p in items if p.target_label and squash(p.target_label) == wanted],
        [p for p in items if wanted in squash(p.target_class or "") or wanted in squash(p.target_label or "")],
    )
    return next((tier for tier in tiers if tier), [])


def find_by_target(draft: Draft, ctx: SkillContext, target: str, status: str | None, open_screen: OpenScreen) -> SkillResult:
    """target으로 제안을 찾아 한 건이면 상세와 링크를, 여럿이면 후보 표(되묻기)를, 없으면 안내를 낸다."""
    items, total = scan(ctx, ALL_STATUSES if status is None else [status])
    cut = total > len(items)
    scope = "모든 상태" if status is None else f"{label_of(PROPOSAL_STATUS_LABELS, status)}({status})"
    note = f" 앞쪽 {len(items)}건만 읽었어요(전체 {total}건)." if cut else ""
    matches = pick(items, target)
    if not matches:
        known = list(dict.fromkeys(p.target_class for p in items if p.target_class))[:list_limit(ctx)]
        hint = f" 지금 제안의 대상 클래스: {', '.join(known)}" if known else " 온톨로지 제안이 아직 없어요."
        return draft.finish("empty", f"{scope}에서 대상 '{target}'에 해당하는 온톨로지 제안을 찾지 못했어요.{note}{hint}")
    if len(matches) > 1:
        rows: list[Sequence[ChatScalar]] = [[p.review_no or p.proposal_id, p.target_class or "-", label_of(PROPOSAL_STATUS_LABELS, p.status), p.base_version]
                                            for p in matches]
        draft.table("후보 제안", CANDIDATE_COLUMNS, rows)
        draft.link("ontology_proposals", "온톨로지 제안 화면 열기")
        return draft.finish("ambiguous", f"대상 '{target}'에 해당하는 온톨로지 제안이 {len(matches)}건이에요. 대상 클래스 코드나 검토 번호로 다시 지정해 주세요.{note}", exact_link=False)
    return _one(draft, ctx, matches[0], open_screen, scope, (len(items), total) if cut else None)


def _one(draft: Draft, ctx: SkillContext, p: OntologyProposalSummary, open_screen: OpenScreen, scope: str, cut: tuple[int, int] | None) -> SkillResult:
    review = _review(ctx, p)
    quote = ctx.quote_max_chars
    label = form.one_line(p.target_label or "", quote)
    draft.ref("proposal", p.proposal_id)
    draft.fact("조회 범위", scope)
    draft.fact("찾은 제안 수", 1)
    draft.fact("제안 상태", label_of(PROPOSAL_STATUS_LABELS, p.status))
    draft.fact("제안 대상 클래스", p.target_class or "-")
    if label:
        draft.fact("제안 대상 이름", label)
    draft.fact("기준 버전", p.base_version)
    draft.fact("검토 번호", p.review_no or "-")
    draft.fact("요청자", p.requested_by)
    draft.fact("요청 시각(현지)", local_stamp(ctx, p.requested_at))
    for name, value in (("제안 클래스 수", p.counts.classes), ("제안 속성 수", p.counts.properties), ("제안 개념 수", p.counts.concepts),
                        ("제안 표기 수", p.counts.terms), ("검사 오류 수", p.counts.check_errors), ("검사 경고 수", p.counts.check_warnings)):
        draft.fact(name, value)
    if cut is not None:
        draft.fact("읽은 제안 수", cut[0])
        draft.fact("전체 제안 수", cut[1])
    if review is not None:
        draft.fact("검토 건 파일명", form.one_line(review.document.filename, quote))
        draft.fact("검토 건 상태", label_of(DOC_STATUS_LABELS, review.document.status))
    last = p.last_decision
    if last is not None:
        draft.fact("마지막 판단", DECISION_LABELS[last.decision])
        draft.fact("마지막 판단자", form.one_line(last.reviewer, quote))
        draft.fact("마지막 판단 시각(현지)", local_stamp(ctx, last.decided_at))
        if last.comment:
            draft.fact("마지막 판단 메모", form.one_line(last.comment, quote))
    draft.table("찾은 제안", ["검토 번호", "상태", "대상 클래스", "대상 이름", "기준 버전", "요청자", "요청 시각", "검사 오류 수", "검사 경고 수"],
                [[p.review_no or "-", label_of(PROPOSAL_STATUS_LABELS, p.status), p.target_class or "-", label or "-", p.base_version, p.requested_by,
                  local_stamp(ctx, p.requested_at), p.counts.check_errors, p.counts.check_warnings]])
    exact = _link(draft, p, review, open_screen)
    name = p.target_class or p.review_no or "제안"
    return draft.finish(headline=f"{name} 온톨로지 제안은 {label_of(PROPOSAL_STATUS_LABELS, p.status)} 상태예요.", exact_link=exact,
                        detail=_detail(ctx, p, review, label, cut))


def _review(ctx: SkillContext, p: OntologyProposalSummary) -> DraftView | None:
    """제안을 낸 검토 건. 읽지 못하면(없음·저장소 장애) None이고 그 줄만 빠진다. 장애 코드는 로그에만 남긴다."""
    try:
        review_id = ctx.source.resolve_review(p.review_id)
        return None if review_id is None else ctx.source.review_detail(review_id)
    except ChatSourceError as exc:
        log.warning("제안을 낸 검토 건을 읽지 못했어요: %s", exc.code)
        return None


def _link(draft: Draft, p: OntologyProposalSummary, review: DraftView | None, open_screen: OpenScreen) -> bool:
    """질문이 고른 화면 링크 하나. 검토 건을 골랐는데 읽지 못했으면 존재를 확인하지 못했으니 제안 화면 링크로 바꾸고 바로 이동하지 않는다(False)."""
    if open_screen == "review" and review is not None:
        draft.ref("review", p.review_id)
        draft.link("review", f"{review.review_no} 검토 화면 열기", p.review_id)
        return True
    draft.link("ontology_proposal", "온톨로지 제안 화면 열기", p.proposal_id)
    return open_screen == "proposal"


def _detail(ctx: SkillContext, p: OntologyProposalSummary, review: DraftView | None, label: str, cut: tuple[int, int] | None) -> list[str]:
    """한 건의 상세 양식: 제안 -> 제안 규모 -> 연결된 검토 건 -> 마지막 판단. 큰 내용(제안 본문의 속성 목록 전체)은 싣지 않는다."""
    head = form.section("온톨로지 제안", [
        form.item(p.target_class or p.review_no or p.proposal_id, [label, label_of(PROPOSAL_STATUS_LABELS, p.status), f"기준 버전 {p.base_version}",
                                                              p.requested_by, local_stamp(ctx, p.requested_at)]),
        *form.bullets([f"앞쪽 {cut[0]}건 안에서 찾았어요(전체 {cut[1]}건)." if cut else ""])])
    c = p.counts
    size = form.section("제안 규모", [form.describe([f"클래스 {c.classes}개", f"속성 {c.properties}개", f"개념 {c.concepts}개", f"표기 {c.terms}개"]),
                                      form.describe([f"검사 오류 {c.check_errors}건", f"경고 {c.check_warnings}건"])])
    if review is not None:
        linked = form.section("연결된 검토 건", [form.item(review.review_no, [form.one_line(review.document.filename, ctx.quote_max_chars),
                                                                            label_of(DOC_STATUS_LABELS, review.document.status)])])
    else:
        linked = form.section("연결된 검토 건", [form.item(p.review_no or p.review_id), *form.bullets(["검토 건 내용을 읽지 못했어요."])])
    last = p.last_decision
    decided = form.section("마지막 판단", [] if last is None else [
        form.item(DECISION_LABELS[last.decision], [form.one_line(last.reviewer, ctx.quote_max_chars), local_stamp(ctx, last.decided_at),
                                                   "" if last.current else "이전 판단"]),
        *form.bullets([f"메모: {form.one_line(last.comment, ctx.quote_max_chars)}"] if last.comment else [])])
    return compact([head, size, linked, decided])


__all__ = ["ALL_STATUSES", "OpenScreen", "find_by_target", "pick", "scan"]
