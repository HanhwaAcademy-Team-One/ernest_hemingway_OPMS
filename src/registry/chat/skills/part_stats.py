"""부품 통계 스킬 part_stats(PRD-chatbot 5절): 등록 부품의 개수와 속성 값별 분포.

읽기 전용이고 ChatReadSource의 parts·part·search_parts·search_properties·classes만 쓴다. 속성·클래스 이름으로 분기하지 않는다(원칙 1):
속성은 입력 문자열을 검색 칸 목록(search_properties)과 맞춰 정하고, 값은 서버가 정규화한 표시값 그대로 센다.

세는 방법(집계 전용 읽기 통로가 없어서 기존 함수로 센다):
- 속성 없음: 클래스 트리의 부품 수(classes)로 리프 클래스별 개수를 낸다. 조건만 있으면 search_parts의 total이다.
- 개념 속성(선택지가 있는 것): 선택 가능한 개념마다 search_parts(같음 조건 추가)의 total을 세므로 정확하다. 조회는 ctx.max_rows개 선택지까지다.
- 그 밖의 속성(문자열·수치): 부품 목록을 ctx.filter_scan_rows건까지 훑어 part()로 값을 읽어 센다. 상한에 닿으면 '개 이상'으로 정직하게 알린다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from registry.chat.errors import ChatSourceError
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import SOURCE_PAGE_SIZE_MAX, Draft, ReadSkill, flatten_classes, match_text, page_size, pick_class, unit_str
from registry.chat.skills.labels import DATATYPE_LABELS, label_of, yes_no
from registry.chat.skills.parts import QUERY_REJECTED_CODES, ClassCode, CriterionArg
from registry.contracts import (
    CHAT_ID_MAX, SEARCH_SCHEMA_MAX_CRITERIA, SEARCH_SCHEMA_MAX_TEXT, ChatWarning, EqualsCriterionIn, PartSearchCriterionIn,
    PartSearchIn, PartSearchPage, RangeCriterionIn, SearchOption, SearchPropertyView,
)

NO_VALUE = "값 없음"  # 속성 값이 없는 부품 묶음의 이름
UNCOUNTED = "세지 않은 값·값 없음"  # 선택지를 다 세지 못했을 때 나머지 묶음의 이름
SEPARATOR = " · "
NO_CONDITION = "조건 없음"


class PartStatsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_code: ClassCode | None = Field(
        default=None, min_length=1, max_length=CHAT_ID_MAX,
        description="이 클래스(상위 클래스면 하위 전부)의 부품만 센다. 클래스 코드나 이름. 생략하면 전체(클래스가 하나뿐일 때) 또는 클래스별.")
    group_by: str | None = Field(
        default=None, min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT,
        description="값별로 나눠 셀 속성 하나. 속성 코드나 이름(예 재질, 나사 규격). 생략하면 클래스별 개수만 낸다.")
    criteria: list[CriterionArg] = Field(
        default_factory=list, max_length=SEARCH_SCHEMA_MAX_CRITERIA,
        description="세기 전에 거를 속성 조건(part_search와 같은 모양). 없으면 클래스 전체. 조건을 쓰려면 클래스를 알아야 한다.")


class _QueryRejected(Exception):
    """읽기 통로가 조건을 해석하지 못했다고 돌려준 경우(조건을 고쳐 다시 물으면 된다). 오류가 아니라 empty로 낸다."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Grouped:
    """값별 개수. counts는 값이 있는 묶음(개수 내림차순), rest는 값이 없거나 세지 않은 부품 수다."""

    counts: list[tuple[str, int]]
    rest: int
    rest_label: str
    basis: int  # 센 부품 수(전체 이하)
    lower_bound: bool  # 앞쪽 일부만 훑어 센 값이라 개수가 '이상'이다
    note: str | None  # 일부만 셌을 때 범위 설명(경고·사실에 쓴다)


class PartStatsSkill(ReadSkill[PartStatsArgs]):
    what = "부품 통계"
    spec = SkillSpec(
        skill_id="part_stats",
        description="등록 부품의 개수와 분포를 센다. '재질별로 몇 개야?', '클래스별 부품 수', 'M8 볼트 몇 개야?' 같은 통계 질문에 쓴다. "
                    "group_by에 속성(재질·나사 규격 등) 하나를 주면 값별 개수, class_code와 criteria를 주면 그 조건의 개수다. "
                    "목록이 필요하면 parts_list·part_search를 쓴다. 상한을 넘으면 'N개 이상'으로 알린다.",
        suggestion="재질별로 몇 개야?", input_schema=PartStatsArgs, data_kinds=("part_master", "ontology"))

    def read(self, args: PartStatsArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "part_master", "part_stats", "부품 통계")
        scope = self._scope(ctx, args)
        if isinstance(scope, SkillResult):
            return scope
        if args.group_by is None and not args.criteria:
            return self._by_class(draft, ctx, scope, args.class_code)
        assert scope is not None  # 속성·조건이 있으면 _scope가 클래스를 정했다
        try:
            return self._by_property(draft, ctx, scope, args)
        except _QueryRejected as exc:
            return draft.finish("empty", exc.message)

    # ---------------------------------------------------------------- 범위

    @staticmethod
    def _scope(ctx: SkillContext, args: PartStatsArgs) -> str | None | SkillResult:
        """세는 클래스 코드. 클래스를 주지 않았고 속성·조건이 있으면 최상위 클래스가 하나일 때만 그것을 쓴다."""
        if args.class_code is not None:
            return pick_class(ctx, args.class_code)
        if args.group_by is None and not args.criteria:
            return None
        roots = ctx.source.classes()
        if len(roots) == 1:
            return roots[0].code
        draft = Draft(ctx, "ontology", "class_tree", "클래스 계층")
        if not roots:
            return draft.finish("empty", "등록된 클래스가 없어요.")
        draft.table("후보 클래스", ["클래스 코드", "이름", "등록 부품 수"], [[n.code, n.label, n.part_count] for n in roots])
        return draft.finish("ambiguous", "속성으로 세려면 클래스를 알려 주세요. 아래 클래스 코드 중 하나로 다시 지정해 주세요.")

    # ---------------------------------------------------------------- 클래스별

    @staticmethod
    def _by_class(draft: Draft, ctx: SkillContext, scope: str | None, class_text: str | None) -> SkillResult:
        """속성도 조건도 없을 때: 클래스 트리의 부품 수로 리프 클래스별 개수를 낸다."""
        tree = ctx.source.classes()
        roots = tree if scope is None else [n for n, _, _ in flatten_classes(tree) if n.code == scope]
        total = sum(n.part_count for n in roots)
        where = f"클래스 '{class_text}'의 " if class_text else ""
        if total == 0:
            return draft.finish("empty", f"{where}등록 부품이 없어요. '클래스 계층 알려줘'로 클래스별 부품 수를 확인할 수 있어요.")
        leaves = [n for n, _, _ in flatten_classes(roots) if n.leaf and n.part_count > 0]
        leaves.sort(key=lambda n: (-n.part_count, n.code))
        direct = total - sum(n.part_count for n in leaves)  # 리프가 아닌 클래스에 직접 등록된 부품
        onto = draft.add_source("ontology", "class_tree", "클래스 계층")
        draft.fact("조건에 맞는 등록 부품 수", total)
        draft.fact("부품이 있는 클래스 수", len(leaves) + (1 if direct else 0))
        shown = ctx.preview_rows or ctx.max_rows
        draft.fact("클래스별 개수", _join([(n.label, n.part_count) for n in leaves], shown, direct, "리프가 아닌 클래스"))
        rows: list[Sequence[str | int]] = [[n.code, n.label, n.part_count] for n in leaves]
        if direct:
            rows.append(["-", "리프가 아닌 클래스에 직접 등록", direct])
        draft.table("클래스별 부품 수", ["클래스 코드", "이름", "부품 수"], rows, sid=[draft.sid, onto])
        draft.link("parts", "등록 부품 목록 화면 열기")
        return draft.finish(headline=f"{where}등록 부품은 {total}건이고 {len(leaves) + (1 if direct else 0)}개 클래스로 나뉘어요.")

    # ---------------------------------------------------------------- 속성·조건

    def _by_property(self, draft: Draft, ctx: SkillContext, code: str, args: PartStatsArgs) -> SkillResult:
        props = ctx.source.search_properties(code)
        if props is None:
            return draft.finish("empty", f"클래스 '{args.class_code or code}'의 검색 속성을 찾지 못했어요.")
        group = None
        if args.group_by is not None:
            group = _one_property(props, args.group_by)
            if isinstance(group, str):
                return _property_help(draft, props, group, args.class_code or code)
        resolved = _resolve_criteria(args.criteria, props)
        if isinstance(resolved, str):
            return _property_help(draft, props, resolved, args.class_code or code)
        if group is not None and any(key == group.prop_key for _, key in resolved):
            return draft.finish("empty", f"'{group.label}'은(는) 세는 기준이라 같은 속성의 조건과 함께 쓸 수 없어요. 조건에서 빼고 다시 물어보세요.")
        conditions = [_criterion(c, key) for c, key in resolved]
        total, shown = self._total(ctx, code, conditions)
        cond = SEPARATOR.join(shown) if shown else NO_CONDITION
        if total == 0:
            return draft.finish("empty", f"클래스 '{args.class_code or code}', 조건({cond})에 맞는 등록 부품이 없어요. 조건을 바꿔 다시 물어보세요.")
        draft.fact("검색 클래스", code)
        draft.fact("조건에 맞는 등록 부품 수", total)
        for number, text in enumerate(shown, 1):
            draft.fact(f"해석한 조건 {number}", text)
        draft.link("parts", "등록 부품 목록 화면 열기")
        if group is None:
            return draft.finish(headline=f"조건({cond})에 맞는 등록 부품은 {total}건이에요." if shown else f"등록 부품은 {total}건이에요.")
        grouped = self._group(ctx, code, conditions, group, total)
        return self._grouped_result(draft, ctx, group, grouped, total)

    @staticmethod
    def _total(ctx: SkillContext, code: str, conditions: list[PartSearchCriterionIn]) -> tuple[int, list[str]]:
        """조건에 맞는 부품 수와 서버가 해석한 조건 문구. 조건이 없으면 목록의 total이다."""
        if not conditions:
            return ctx.source.parts(q=None, class_code=code, page=1, size=1).total, []
        page = _search(ctx, PartSearchIn(class_code=code, criteria=conditions, size=1))
        return page.total, [c.display + (f" ({'; '.join(c.notes)})" if c.notes else "") for c in page.criteria]

    def _group(self, ctx: SkillContext, code: str, conditions: list[PartSearchCriterionIn], group: SearchPropertyView, total: int) -> Grouped:
        selectable = [o for o in group.options if o.expands_to == [o.code]]  # 상위 개념 그룹은 겹쳐 세지 않게 뺀다
        if group.datatype == "concept" and selectable:
            return _by_options(ctx, code, conditions, group, selectable, total)
        return self._by_scan(ctx, code, conditions, group, total)

    @staticmethod
    def _by_scan(ctx: SkillContext, code: str, conditions: list[PartSearchCriterionIn], group: SearchPropertyView, total: int) -> Grouped:
        """부품 목록을 상한까지 훑어 part()의 표시값으로 센다."""
        counts: dict[str, int] = {}
        missing = 0
        names = _scan_part_nos(ctx, code, conditions, total)
        read = 0
        for part_no in names:
            view = ctx.source.part(part_no)
            if view is None:
                continue
            read += 1
            value = next((v.display for v in view.values if v.prop_key == group.prop_key), None)
            if value is None or value == "":
                missing += 1
            else:
                counts[value] = counts.get(value, 0) + 1
        partial = read < total
        note = f"전체 {total}건 중 앞쪽 {read}건만 훑어 센 값이에요." if partial else None
        return Grouped(_sorted(counts), missing, NO_VALUE, read, partial, note)

    @staticmethod
    def _grouped_result(draft: Draft, ctx: SkillContext, group: SearchPropertyView, grouped: Grouped, total: int) -> SkillResult:
        if grouped.note:
            draft.warnings.append(ChatWarning(code="TRUNCATED_RESULT", message=grouped.note))  # 표가 잘릴 때의 기본 경고보다 먼저 둔다
        draft.fact("집계 기준 속성", f"{group.label} ({group.prop_key})")
        if grouped.note:
            draft.fact("집계 범위", grouped.note)
        shown = ctx.preview_rows or ctx.max_rows
        draft.fact("값별 개수", _join(grouped.counts, shown, grouped.rest, grouped.rest_label, grouped.lower_bound))
        rows: list[Sequence[str | int]] = [[value, n] for value, n in grouped.counts]
        if grouped.rest:
            rows.append([grouped.rest_label, grouped.rest])
        draft.table(f"{group.label}별 부품 수{' (앞쪽 일부 기준, 개수는 이상)' if grouped.lower_bound else ''}", [group.label, "부품 수"], rows)
        kinds = len(grouped.counts)
        if kinds == 0:
            return draft.finish(headline=f"조건에 맞는 등록 부품 {total}건 중 {group.label} 값이 있는 부품은 없어요.")
        if grouped.lower_bound:
            return draft.finish(headline=f"조건에 맞는 등록 부품은 {total}건이고, 앞쪽 {grouped.basis}건에서 {group.label} 값이 {kinds}가지 이상 나와요. 개수는 '이상'으로 봐 주세요.")
        return draft.finish(headline=f"{group.label}별로 {kinds}가지 값이 있고, 조건에 맞는 등록 부품은 {total}건이에요.")


# ---------------------------------------------------------------- 세기 도우미


def _sorted(counts: dict[str, int]) -> list[tuple[str, int]]:
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def _count_text(n: int, lower_bound: bool) -> str:
    return f"{n}개 이상" if lower_bound else f"{n}개"


def _join(counts: Sequence[tuple[str, int]], limit: int, rest: int, rest_label: str, lower_bound: bool = False) -> str:
    """'값A: 2개 · 값B: 1개 · 외 N개 값 · 값 없음: M개'. 값이 있는 묶음은 limit개까지, 나머지는 '외 N개 값'으로 줄인다."""
    parts = [f"{name}: {_count_text(n, lower_bound)}" for name, n in counts[:limit]]
    if len(counts) > limit:
        parts.append(f"외 {len(counts) - limit}개 값")
    if rest:
        parts.append(f"{rest_label}: {_count_text(rest, lower_bound)}")
    return SEPARATOR.join(parts)


def _by_options(ctx: SkillContext, code: str, conditions: list[PartSearchCriterionIn], group: SearchPropertyView,
                selectable: Sequence[SearchOption], total: int) -> Grouped:
    """선택 가능한 개념마다 같음 조건을 더해 서버에 센다(정확). 선택지가 ctx.max_rows개를 넘으면 앞쪽만 센다."""
    options = list(selectable)[:ctx.max_rows]
    counts: dict[str, int] = {}
    for option in options:
        body = PartSearchIn(class_code=code, size=1, criteria=[*conditions, EqualsCriterionIn(kind="equals", prop_key=group.prop_key, value=option.code)])
        found = _search(ctx, body).total
        if found:
            counts[option.label] = counts.get(option.label, 0) + found
    rest = total - sum(counts.values())
    partial = len(selectable) > len(options)
    note = f"선택지 {len(selectable)}개 중 앞쪽 {len(options)}개만 세어서 나머지 값은 한데 묶었어요." if partial else None
    return Grouped(_sorted(counts), max(rest, 0), UNCOUNTED if partial else NO_VALUE, total, False, note)


def _scan_part_nos(ctx: SkillContext, code: str, conditions: list[PartSearchCriterionIn], total: int) -> list[str]:
    """훑을 품번 목록. 읽는 수는 ctx.filter_scan_rows까지(없으면 한 쪽)다."""
    limit = ctx.filter_scan_rows if ctx.filter_scan_rows is not None else page_size(ctx)
    want = min(limit, total)
    size = min(SOURCE_PAGE_SIZE_MAX, limit)
    names: list[str] = []
    page = 1
    while len(names) < want:
        if conditions:
            batch = [h.part_no for h in _search(ctx, PartSearchIn(class_code=code, criteria=conditions, page=page, size=size)).items]
        else:
            batch = [p.part_no for p in ctx.source.parts(q=None, class_code=code, page=page, size=size).items]
        if not batch:
            break
        names.extend(batch)
        page += 1
    return names[:want]


def _search(ctx: SkillContext, body: PartSearchIn) -> PartSearchPage:
    """search_parts. 조건을 고쳐 다시 물으면 되는 거절은 _QueryRejected로, 저장소 장애는 그대로 올린다."""
    try:
        return ctx.source.search_parts(body)
    except ChatSourceError as exc:
        if exc.code not in QUERY_REJECTED_CODES:
            raise
        raise _QueryRejected(f"클래스 '{body.class_code}'에서 세지 못했어요. {exc.message}") from exc


# ---------------------------------------------------------------- 속성 해석


def _one_property(props: Sequence[SearchPropertyView], text: str) -> SearchPropertyView | str:
    """속성 하나로 정해지면 그 속성, 아니면 문제를 설명하는 문장."""
    found = match_text(props, text, lambda p: p.prop_key, lambda p: p.label)
    if len(found) == 1:
        return found[0]
    return f"속성 '{text}'은(는) {'여러 속성에 해당해요' if found else '이 클래스의 검색 속성에 없어요'}."


def _resolve_criteria(criteria: Sequence[CriterionArg], props: Sequence[SearchPropertyView]) -> list[tuple[CriterionArg, str]] | str:
    out: list[tuple[CriterionArg, str]] = []
    for criterion in criteria:
        found = _one_property(props, criterion.property)
        if isinstance(found, str):
            return found
        if (criterion.min is not None or criterion.max is not None) and "range" not in found.kinds:
            return f"속성 '{found.label}'({found.prop_key})은(는) 범위 조건을 쓸 수 없어요. 같음 조건으로 지정해 주세요."
        out.append((criterion, found.prop_key))
    return out


def _property_help(draft: Draft, props: Sequence[SearchPropertyView], problem: str, class_text: str) -> SkillResult:
    """속성을 정하지 못했을 때: 쓸 수 있는 속성 목록을 후보 표로 안내한다(ambiguous)."""
    rows = [[p.prop_key, p.label, label_of(DATATYPE_LABELS, p.datatype), yes_no(p.key)] for p in props]
    draft.table(f"'{class_text}'에서 쓸 수 있는 속성", ["속성 코드", "속성", "자료형", "핵심 속성"], rows)
    return draft.finish("ambiguous", f"{problem} 속성 코드 중에서 골라 다시 지정해 주세요.")


def _criterion(arg: CriterionArg, key: str) -> PartSearchCriterionIn:
    try:
        if arg.value is not None:
            return EqualsCriterionIn(kind="equals", prop_key=key, value=unit_str(arg.value, arg.unit))
        return RangeCriterionIn(kind="range", prop_key=key, min=_with_unit(arg.min, arg.unit), max=_with_unit(arg.max, arg.unit))
    except ValidationError:
        raise _QueryRejected("조건의 값이 비었거나 너무 길어요. 값을 줄여 다시 물어보세요.") from None


def _with_unit(value: str | None, unit: str | None) -> str | None:
    return unit_str(value, unit) if value else None


__all__ = ["PartStatsSkill"]
