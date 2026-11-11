"""클래스 처리 현황 정리 스킬 `work_summary`(PRD-chatbot 5절): "볼트 내용 정리해줘", "너트 작업 정리해줘".

용어 하나가 여러 클래스(육각볼트·육각플랜지볼트 …)에 걸려도 되묻지 않고 한 묶음으로 보고(classfamily.py) 그 묶음의 현재 처리 현황을 모은다.

- 검토 대기: 최상위 일치 클래스마다 읽기 통로의 검토 대기 집계(클래스 필터 적용 후, 탭·묶음 필터 적용 전)를 읽어 더한다.
  최상위 클래스들은 서로 겹치지 않으므로 합산이 중복되지 않는다. 승인 가능 여부는 서버가 센 값의 합일 뿐 새로 판단하지 않는다.
- 등록 부품: 클래스 트리의 part_count(자기와 하위 클래스 부품 수의 합, class_tree 스킬과 같은 값)를 최상위 클래스끼리 더한다.
- 문서 처리 상태(KAN-130 S2, K17): 최상위 일치 클래스마다 읽기 통로의 문서 상태별 집계(document_status_counts, 운영 DB review_task.class_code 기준)를
  읽어 더한다. 분류 결과(class_code)는 검토 단계(stage_review)에서 처음 기록되므로 분류 전의 업로드됨·처리 중·분류 전에 실패한 건은 클래스를 알 수 없다.
  그 건들은 클래스 미정 문서로 따로 알리고 클래스별 건수에 넣지 않는다(추측해 채우지 않는다). 한 문서에서 여러 후보가 나오면 검토 건(후보) 단위로 센다.
읽기 전용이다. 클래스 이름으로 분기하지 않는다(원칙 1). 표시 번호·협력사 품번·문서 원문은 결과에 넣지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, field_validator

from registry.chat import form
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.classfamily import label_limit, match_family
from registry.chat.skills.common import Draft, ReadSkill
from registry.chat.skills.labels import DOC_STATUS_LABELS, QUEUE_GROUP_LABELS
from registry.chat.skills.links import add_filtered_link, build_query
from registry.chat.skills.progress import count_lines, rest_fact, shown_limit
from registry.contracts import CHAT_ID_MAX, ClassNode, ReviewQueueCounts, ReviewQueueQuery

SIZE_ONE = 1  # 건수만 필요해 한 건짜리 쪽만 읽는다(집계는 쪽과 무관하다)
GROUP_JOINER = " · "  # 묶음별 건수를 한 줄로 잇는 구분자
NOT_COUNTED = "분류 전에 멈춘 문서(업로드됨·처리 중·분류 전 실패)는 클래스가 아직 기록되지 않아 클래스별로 셀 수 없어요(클래스 미정 문서로 따로 알려요)"
STATUS_SOURCE = "문서 처리 상태별 건수"
QUEUE_LINK_LABEL = "검토 대기 보기"
QUEUE_FILTER_SUFFIX = " 검토 대기 보기"  # 앞에 클래스 이름이 붙는다: '볼트 검토 대기 보기'
CLASS_HINT = "'클래스 계층 알려줘'로 클래스를 확인할 수 있어요."


class WorkSummaryArgs(BaseModel):
    """처리 현황을 정리할 클래스. 이름이 여러 클래스에 걸쳐도 묶어서 본다."""

    model_config = ConfigDict(extra="forbid")

    term: str = Field(
        min_length=1, max_length=CHAT_ID_MAX,
        description="처리 현황을 정리할 클래스의 이름·코드·별칭 한 개(예 볼트, 너트, 와셔, HexBolt). '내용 정리해줘'·'작업 정리해줘' 같은 말은 빼고 "
                    "클래스 말만 넣는다. 상위 이름(볼트)이면 그 아래 하위 클래스를 모두 묶는다.")

    @field_validator("term")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("공백만 있는 값은 쓸 수 없습니다")
        return value.strip()


def _sum_counts(parts: Sequence[ReviewQueueCounts]) -> ReviewQueueCounts:
    """검토 대기 집계를 칸마다 더한다(서버가 센 값의 합. 칸 이름은 계약 모델에서 읽는다)."""
    return ReviewQueueCounts(**{name: sum(getattr(c, name) for c in parts) for name in ReviewQueueCounts.model_fields})


def _group_line(counts: ReviewQueueCounts) -> str:
    """0이 아닌 묶음별 건수: '오류 해결 필요 1건 · 클래스 지정 필요 2건'(건수가 큰 묶음부터, 같으면 화면의 묶음 순서)."""
    dumped = counts.model_dump()
    found = [(label, dumped[group]) for group, label in QUEUE_GROUP_LABELS.items() if dumped[group]]
    found.sort(key=lambda item: -item[1])  # 안정 정렬이라 같은 건수는 묶음 순서를 지킨다
    return GROUP_JOINER.join(f"{label} {count}건" for label, count in found)


def _headline(t: _Tally) -> str:
    """found 첫 줄. 값은 facts의 '검토 대기 전체 건수'·'등록 부품 수'와 같다(일부 클래스만 셌으면 '이상')."""
    more, end = (" 이상", "이에요") if t.partial else ("", "예요")
    if t.queue.total == 0 and t.parts == 0 and not t.partial:
        return f"{t.label} 관련해서는 지금 처리할 건이 없어요."
    if t.queue.total == 0:
        return f"{t.label} 관련해서는 지금 처리할 검토 대기 건이 없어요. 등록 부품은 {t.parts}개{more}{end}."
    return f"{t.label} 관련 처리 현황은 검토 대기 {t.queue.total}건{more}, 등록 부품 {t.parts}개{more}{end}."


class WorkSummarySkill(ReadSkill[WorkSummaryArgs]):
    what = "클래스 처리 현황"
    spec = SkillSpec(
        skill_id="work_summary",
        description="클래스 하나(볼트·너트·와셔 등)의 현재 처리 현황을 한 번에 정리한다: 검토 대기 건수(승인 가능·조치 필요·묶음별), 문서 처리 상태별 건수(처리 중·실패·등록 완료 등), 등록 부품 수. "
                    "'볼트 내용 정리해줘'·'너트 작업 정리해줘'·'와셔 현황 알려줘'처럼 클래스 이름에 내용·작업·현황·처리 현황·요약·정리를 붙여 물을 때 쓴다. "
                    "이름이 여러 클래스(육각볼트·육각플랜지볼트)에 걸쳐도 되묻지 않고 묶어서 센다. 조건을 걸어 목록을 보려면 review_queue를 쓴다.",
        suggestion="볼트 현황 정리해줘", input_schema=WorkSummaryArgs, data_kinds=("registry_state", "part_master", "ontology"))

    def read(self, args: WorkSummaryArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "registry_state", "review_queue", "검토 대기")
        nodes = ctx.source.classes()
        family = match_family(nodes, args.term, label_limit(ctx))
        if family is None:
            return draft.finish("empty", f"클래스 '{args.term}'을(를) 찾지 못했어요. {CLASS_HINT}")
        roots = list(family.roots[:ctx.max_rows])  # 클래스가 너무 많이 걸리면 앞쪽만 센다(읽기 호출 수 상한)
        counted = [(root, _queue_counts(ctx, root)) for root in roots]
        statuses = [ctx.source.document_status_counts(class_code=root.code) for root in roots]
        tally = _Tally(
            label=family.label, term=args.term, exact=family.exact, members=len(family.member_codes), found=len(family.roots),
            counted=len(roots), queue=_sum_counts([counts for _, counts in counted]),
            parts=sum(root.part_count for root in roots), unclassified=_unclassified(ctx, nodes),  # part_count가 이미 하위를 포함해 최상위끼리만 더한다
            statuses=_sum_statuses(statuses), unset=ctx.source.document_status_counts(class_code=None, unclassified=True))
        class_sid = draft.add_source("ontology", "class_tree", "클래스 계층")
        parts_sid = draft.add_source("part_master", "class_tree", "클래스별 등록 부품 수")
        docs_sid = draft.add_source("registry_state", "document_status_counts", STATUS_SOURCE)
        _facts(draft, tally, class_sid, parts_sid, docs_sid)
        draft.table("클래스별 처리 현황", ["클래스 코드", "이름", "검토 대기", "승인 가능 탭", "조치 필요 탭", "등록 부품 수", "문서 처리 상태"],
                    [[root.code, root.label, c.total, c.approvable_total, c.needs_action_total, root.part_count, _status_line(st, zeros=True)]
                     for (root, c), st in zip(counted, statuses, strict=True)],
                    more=tally.partial, sid=[draft.sid, parts_sid, class_sid, docs_sid])
        if tally.queue.total > 0:
            _queue_link(draft, family.roots)
        # 검토 대기·문서·부품을 모은 요약이라 한 화면이 아니다(KAN-130 S11)
        return draft.finish(headline=_headline(tally), exact_link=False, detail=_form(draft, ctx, tally, counted))


def _sum_statuses(parts: Sequence[Mapping[str, int]]) -> dict[str, int]:
    """문서 상태별 건수를 상태마다 더한다(서버가 센 값의 합. 최상위 클래스끼리는 겹치지 않는다)."""
    total: dict[str, int] = {}
    for counts in parts:
        for status, count in counts.items():
            total[status] = total.get(status, 0) + count
    return total


def _status_line(counts: Mapping[str, int], *, zeros: bool) -> str:
    """상태별 건수 한 줄: '업로드됨 0건 · 처리 중 1건 …'(화면의 상태 순서). zeros가 False면 0건인 상태는 뺀다. 모르는 상태 값은 그대로 이름으로 쓴다."""
    order = [*DOC_STATUS_LABELS, *sorted(set(counts) - set(DOC_STATUS_LABELS))]
    return GROUP_JOINER.join(f"{DOC_STATUS_LABELS.get(s, s)} {counts.get(s, 0)}건" for s in order if zeros or counts.get(s, 0))


def _queue_link(draft: Draft, roots: Sequence[ClassNode]) -> None:
    """검토 대기 링크. 일치한 최상위 클래스가 정확히 하나면 그 클래스 필터가 걸린 목록으로 보낸다(화면의 class 매개변수는 하위를 포함한다).
    여럿이면 한 클래스로 거를 수 없어(화면은 클래스 하나만 받는다) query 없는 목록이다."""
    query = build_query("review_queue", {"class": roots[0].code}) if len(roots) == 1 else None
    if query is None:
        draft.link("review_queue", QUEUE_LINK_LABEL)
        return
    add_filtered_link(draft, "review_queue", f"{roots[0].label}{QUEUE_FILTER_SUFFIX}", query)


def _queue_counts(ctx: SkillContext, root: ClassNode) -> ReviewQueueCounts:
    """클래스 하나(하위 전부)의 검토 대기 집계. 서버의 집계를 그대로 읽는다."""
    return ctx.source.review_queue(ReviewQueueQuery(class_code=root.code, size=SIZE_ONE)).counts


def _unclassified(ctx: SkillContext, nodes: Sequence[ClassNode]) -> int | None:
    """어떤 클래스에도 속하지 않은 검토 대기 건 수: 클래스 필터가 없는 전체 집계에서 최상위 클래스들의 집계를 뺀다.
    최상위 클래스가 상한(ctx.max_rows)보다 많으면 읽기 호출이 늘어나므로 세지 않는다(None)."""
    if not nodes or len(nodes) > ctx.max_rows:
        return None
    everything = ctx.source.review_queue(ReviewQueueQuery(size=SIZE_ONE)).counts.total
    return max(everything - sum(_queue_counts(ctx, top).total for top in nodes), 0)


@dataclass(frozen=True)
class _Tally:
    """모은 값. found는 일치한 최상위 클래스 수, counted는 그중 실제로 센 수(상한에 닿으면 found보다 작다)."""

    label: str
    term: str
    exact: bool
    members: int
    found: int
    counted: int
    queue: ReviewQueueCounts
    parts: int
    unclassified: int | None  # 클래스가 정해지지 않은 검토 대기 건 수. 세지 않았으면 None
    statuses: Mapping[str, int]  # 일치한 클래스에 기록된 검토 건의 상태별 건수
    unset: Mapping[str, int]  # 클래스가 아직 기록되지 않은 검토 건(분류 전)의 상태별 건수. 어느 클래스에도 넣지 않는다

    @property
    def partial(self) -> bool:
        return self.counted < self.found


def _form(draft: Draft, ctx: SkillContext, t: _Tally, counted: Sequence[tuple[ClassNode, ReviewQueueCounts]]) -> list[str]:
    """상세 양식(KAN-130 S13): 검토 대기 -> 등록 부품 -> 문서 처리 상태 -> 집계에서 빠진 것 -> 대상 범위. 값은 위 사실·표와 같다."""
    more = " 이상" if t.partial else ""
    queue = form.bullets(count_lines(t.queue)) if t.queue.total else form.bullets(["지금 처리할 검토 대기 건이 없어요"])
    shown, rest = form.shown_and_rest(counted, shown_limit(ctx))
    rest_fact(draft, "목록에서 줄인 클래스 수", rest)
    parts = [f"등록 부품 {t.parts}개{more}", *(f"{root.label} {root.part_count}개" for root, _ in shown if len(counted) > 1)]
    if len(counted) > 1 and rest:
        parts.append(form.more(rest))
    blocks = [form.section(f"검토 대기 ({t.queue.total}건{more})", queue), form.section("등록 부품", form.bullets(parts)),
              form.section("문서 처리 상태", _document_lines(t)), form.section("집계에서 빠진 것", _left_out_lines(t))]
    if not t.exact:
        blocks.append(form.section("대상 범위", form.bullets([f"'{t.term}'와 이름이 비슷한 클래스까지 포함했어요"])))
    return [b for b in blocks if b]


def _document_lines(t: _Tally) -> list[str]:
    """문서 처리 상태별 건수(0건은 뺀다)와, 클래스가 아직 정해지지 않은 문서는 따로(클래스별 건수에 넣지 않는다)."""
    known = _status_line(t.statuses, zeros=False)
    unset = _status_line(t.unset, zeros=False)
    lines = [f"{DOC_STATUS_LABELS.get(s, s)} {t.statuses[s]}건" for s in [*DOC_STATUS_LABELS, *sorted(set(t.statuses) - set(DOC_STATUS_LABELS))] if t.statuses.get(s, 0)]
    if unset:
        lines.append(f"클래스가 아직 정해지지 않은 문서: {unset}")
    return form.bullets(lines if known or unset else ["기록된 문서가 없어요"])


def _left_out_lines(t: _Tally) -> list[str]:
    """집계에서 빠진 것과 그 이유: 클래스가 기록되기 전에 멈춘 문서, 클래스가 정해지지 않은 검토 대기 건, 상한에 닿아 세지 않은 클래스."""
    lines: list[str] = []
    if _status_line(t.unset, zeros=False):
        lines.append(NOT_COUNTED)
    if t.unclassified:
        lines.append(f"클래스가 정해지지 않은 검토 대기 {t.unclassified}건은 위 건수에 넣지 않았어요")
    if t.partial:
        lines.append(f"일치한 클래스 {t.found}개 중 앞쪽 {t.counted}개만 집계했어요")
    return form.bullets(lines)


def _facts(draft: Draft, t: _Tally, class_sid: str, parts_sid: str, docs_sid: str) -> None:
    """답 문장이 쓸 값. 채팅에는 표가 보이지 않아 핵심 값은 모두 사실로 낸다."""
    draft.fact("대상 클래스", t.label, class_sid)
    draft.fact("하위 포함 클래스 수", t.members, class_sid)
    if not t.exact:
        draft.fact("대상 범위", f"'{t.term}'와 이름이 비슷한 클래스까지 포함했어요", class_sid)
    draft.fact("검토 대기 전체 건수", t.queue.total)
    draft.fact("승인 가능 탭 건수", t.queue.approvable_total)
    draft.fact("조치 필요 탭 건수", t.queue.needs_action_total)
    groups = _group_line(t.queue)
    if groups:
        draft.fact("묶음별 검토 대기 건수", groups)
    if t.queue.recheck:
        draft.fact("재확인 필요 건수", t.queue.recheck)
    if t.queue.unsummarized:
        draft.fact("묶음 집계 전 건수", t.queue.unsummarized)
    draft.fact("등록 부품 수", t.parts, parts_sid)
    if t.unclassified:
        draft.fact("클래스가 정해지지 않은 검토 대기 건수(위 건수에 포함하지 않음)", t.unclassified)
    draft.fact("문서 처리 상태별 건수", _status_line(t.statuses, zeros=True), docs_sid)
    unset = _status_line(t.unset, zeros=False)
    if unset:
        draft.fact("클래스가 아직 정해지지 않은 문서의 상태별 건수(위 건수에 포함하지 않음)", unset, docs_sid)
    draft.fact("집계에서 빠진 것", NOT_COUNTED, draft.add_source("system_policy", "work_summary", "집계 범위 안내"))
    if t.partial:
        draft.fact("집계 범위", f"일치한 클래스 {t.found}개 중 앞쪽 {t.counted}개만 집계(일부)", class_sid)


__all__ = ["WorkSummarySkill"]
