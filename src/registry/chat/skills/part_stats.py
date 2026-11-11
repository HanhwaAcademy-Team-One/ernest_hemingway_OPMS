"""부품 통계 스킬 part_stats(PRD-chatbot 5절): 등록 부품의 개수와 속성 값별 분포.

읽기 전용이고 ChatReadSource의 parts·part·search_parts·search_properties·classes만 쓴다. 속성·클래스 이름으로 분기하지 않는다(원칙 1):
속성은 입력 문자열을 검색 칸 목록(search_properties)과 맞춰 정하고, 값은 서버가 정규화한 표시값 그대로 센다.

세는 방법(KAN-130: 값별 개수는 읽기 통로의 집계 함수 part_value_counts가 정확히 센다. 훑기 상한이 없어 'N개 이상'이 없다):
- 속성 없음: 클래스 트리의 부품 수(classes)로 리프 클래스별 개수를 낸다. 조건만 있으면 search_parts의 total이다.
- 속성(group_by) 있음: part_value_counts가 속성 값별 개수와 값 없는 부품 수를 한 번에 센다(조건이 없으면 Neo4j GROUP BY 한 번,
  있으면 search_parts와 같은 일치 판단). 후보가 너무 많으면 SEARCH_TOO_BROAD로 조건을 더 넣어 달라고 알린다(조용히 자르지 않는다).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from registry.chat import form
from registry.chat.errors import ChatSourceError
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, flatten_classes, match_property, pick_class, unit_str
from registry.chat.skills.family_scope import FamilyCounts, add_family_facts, family_counts
from registry.chat.skills.formtools import compact, cut_facts, percent_text, percent_value
from registry.chat.skills.labels import DATATYPE_LABELS, label_of, yes_no
from registry.chat.skills.links import button_only, class_filter_link
from registry.chat.skills.parts import QUERY_REJECTED_CODES, ClassCode, CriterionArg
from registry.chat.source import PartValueCounts
from registry.contracts import (
    CHAT_ID_MAX, SEARCH_SCHEMA_MAX_CRITERIA, SEARCH_SCHEMA_MAX_TEXT, EqualsCriterionIn, PartSearchCriterionIn, PartSearchIn,
    PartSearchPage, RangeCriterionIn, Scalar, SearchPropertyView,
)

NO_VALUE = "값 없음"  # 속성 값이 없는 부품 묶음의 이름
SEPARATOR = " · "
NO_CONDITION = "조건 없음"
DIRECT_LABEL = "리프가 아닌 클래스에 직접 등록"  # 리프가 아닌 클래스에 직접 등록된 부품 묶음의 이름


class PartStatsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_code: ClassCode | None = Field(
        default=None, min_length=1, max_length=CHAT_ID_MAX,
        description="이 클래스(하위 포함)의 부품만 센다. 코드나 이름. 생략하면 클래스별.")
    group_by: str | None = Field(
        default=None, min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT,
        description="값별로 셀 속성 하나. 코드나 이름(예 재질). 생략하면 클래스별 개수.")
    criteria: list[CriterionArg] = Field(
        default_factory=list, max_length=SEARCH_SCHEMA_MAX_CRITERIA,
        description="세기 전에 거를 조건(part_search와 같은 모양). 조건을 쓰려면 클래스가 필요하다.")


class _QueryRejected(Exception):
    """읽기 통로가 조건을 해석하지 못했다고 돌려준 경우(조건을 고쳐 다시 물으면 된다). 오류가 아니라 empty로 낸다."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Grouped:
    """값별 개수. counts는 값이 있는 묶음(표시값, 개수 내림차순), rest는 그 속성에 값이 없는 부품 수다."""

    counts: list[tuple[str, int]]
    rest: int
    basis: int  # 센 부품 수(counts와 rest의 합)


class PartStatsSkill(ReadSkill[PartStatsArgs]):
    what = "부품 통계"
    spec = SkillSpec(
        skill_id="part_stats",
        description="등록 부품의 개수와 분포를 센다. '재질별로 몇 개야?', 'M8 볼트 몇 개야?' 같은 통계 질문에 쓴다. "
                    "group_by는 값별 개수, class_code·criteria는 그 조건의 개수다. 목록은 parts_list·part_search, 최대·최소 부품은 part_extreme이다.",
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
            return button_only(self._by_property(draft, ctx, scope, args))  # 속성별 분포·속성 조건 개수는 화면이 보이지 못한다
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
            rows.append(["-", DIRECT_LABEL, direct])
        draft.table("클래스별 부품 수", ["클래스 코드", "이름", "부품 수"], rows, sid=[draft.sid, onto])
        exact = class_filter_link(draft, scope)  # 클래스별 부품 수는 등록 부품 화면의 분류 필터가 보이는 내용이다(KAN-130 S11)
        named = [(n.label, n.part_count) for n in leaves] + ([(DIRECT_LABEL, direct)] if direct else [])
        scope_text = None if scope is None else next((f"{n.label}({n.code})" for n in roots if n.code == scope), scope)
        detail = [_basis_section(scope_text, None, None, total), _share_section(draft, ctx, "클래스별 부품 수", "클래스", named, total)]
        return draft.finish(exact_link=exact, headline=f"{where}등록 부품은 {total}건이고 {len(leaves) + (1 if direct else 0)}개 클래스로 나뉘어요.",
                            detail=compact(detail))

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
        families = None
        if conditions:  # 계열이 여럿인 상위 분류면 계열별 건수와 조건을 쓸 수 없는 계열을 더한다
            families = family_counts(ctx, code, lambda family: _family_total(ctx, args, family))
            add_family_facts(draft, families, "등록 부품 수")
        for number, text in enumerate(shown, 1):
            draft.fact(f"해석한 조건 {number}", text)
        draft.link("parts", "등록 부품 목록 화면 열기")
        basis = _basis_section(_class_text(ctx, code), group.label if group else None, shown, total)
        if group is None:
            return draft.finish(headline=f"조건({cond})에 맞는 등록 부품은 {total}건이에요." if shown else f"등록 부품은 {total}건이에요.",
                                detail=compact([basis, *_family_sections(families)]))
        grouped = self._group(ctx, code, conditions, group)
        return self._grouped_result(draft, ctx, group, grouped, total, [basis], _family_sections(families))

    @staticmethod
    def _total(ctx: SkillContext, code: str, conditions: list[PartSearchCriterionIn]) -> tuple[int, list[str]]:
        """조건에 맞는 부품 수와 서버가 해석한 조건 문구. 조건이 없으면 목록의 total이다."""
        if not conditions:
            return ctx.source.parts(q=None, class_code=code, page=1, size=1).total, []
        page = _search(ctx, PartSearchIn(class_code=code, criteria=conditions, size=1))
        return page.total, [c.display + (f" ({'; '.join(c.notes)})" if c.notes else "") for c in page.criteria]

    @staticmethod
    def _group(ctx: SkillContext, code: str, conditions: list[PartSearchCriterionIn], group: SearchPropertyView) -> Grouped:
        """읽기 통로의 값별 개수(part_value_counts)를 표시값으로 옮긴다. 같은 표시값은 합친다."""
        try:
            found = ctx.source.part_value_counts(code, group.prop_key, conditions)
        except ChatSourceError as exc:
            if exc.code not in QUERY_REJECTED_CODES:
                raise
            raise _QueryRejected(f"클래스 '{code}'에서 세지 못했어요. {exc.message}") from exc
        return _grouped(found, group)

    @staticmethod
    def _grouped_result(draft: Draft, ctx: SkillContext, group: SearchPropertyView, grouped: Grouped, total: int,
                        head: list[str], tail: list[str]) -> SkillResult:
        draft.fact("집계 기준 속성", f"{group.label} ({group.prop_key})")
        shown = ctx.preview_rows or ctx.max_rows
        draft.fact("값별 개수", _join(grouped.counts, shown, grouped.rest, NO_VALUE))
        rows: list[Sequence[str | int]] = [[value, n] for value, n in grouped.counts]
        if grouped.rest:
            rows.append([NO_VALUE, grouped.rest])
        draft.table(f"{group.label}별 부품 수", [group.label, "부품 수"], rows)
        kinds = len(grouped.counts)
        named = [*grouped.counts, *([(NO_VALUE, grouped.rest)] if grouped.rest else [])]
        detail = [*head, _share_section(draft, ctx, f"{group.label}별 분포", "값 묶음", named, total), *tail]
        if kinds == 0:
            return draft.finish(headline=f"조건에 맞는 등록 부품 {total}건 중 {group.label} 값이 있는 부품은 없어요.", detail=compact(detail))
        return draft.finish(headline=f"{group.label}별로 {kinds}가지 값이 있고, 조건에 맞는 등록 부품은 {total}건이에요.", detail=compact(detail))


# ---------------------------------------------------------------- 상세 양식(KAN-130 S14)


def _basis_section(scope: str | None, group_label: str | None, conditions: Sequence[str] | None, total: int) -> str:
    """집계 기준: 센 분류·나눈 속성·조건·센 부품 수. conditions가 None이면 조건 줄이 없고(클래스별 집계), 빈 목록이면 '조건: 없음'이다."""
    lines = [f"분류: {scope or '전체 클래스'}"]
    if group_label:
        lines.append(f"나눈 속성: {group_label}")
    if conditions is not None:
        lines.append(f"조건: {SEPARATOR.join(conditions) if conditions else '없음'}")
    lines.append(f"조건에 맞는 등록 부품: {total}건")
    return form.section("집계 기준", form.bullets(lines))


def _share_section(draft: Draft, ctx: SkillContext, title: str, noun: str, named: Sequence[tuple[str, int]], total: int) -> str:
    """분포 섹션: `값 · 5개 (50%)` 줄들. 표 행 상한(ctx.max_rows) 안에서만 보이고 나머지는 `외 N건`이다.
    비율은 코드가 센 개수(전체 total 중 몫)로 계산한 파생 값이라 같은 결과의 표(`비율(%)`)에 함께 싣는다."""
    visible = list(named[:ctx.max_rows])
    shares = [percent_value(n, total) for _, n in visible]
    draft.table(f"{title} 비율(%)", [noun, "비율(%)"], [[name, share] for (name, _), share in zip(visible, shares, strict=True)])
    cut_facts(draft, noun, len(named), len(visible))
    lines = [form.describe([name, f"{n}개 ({percent_text(share)}%)"]) for (name, n), share in zip(visible, shares, strict=True)]
    if len(named) > len(visible):
        lines.append(form.more(len(named) - len(visible)))
    return form.section(title, lines)


def _family_sections(found: FamilyCounts | None) -> list[str]:
    """계열별 건수(S10이 사실로 더한 값)와 조건을 쓸 수 없어 제외한 분류."""
    if found is None:
        return []
    counted = form.section("계열별 건수", [form.describe([name, f"{total}건"]) for name, total in found.counts])
    skipped = form.section("이 조건을 쓸 수 없어 제외한 분류", form.bullets(found.skipped))
    return [counted, skipped]


def _class_text(ctx: SkillContext, code: str) -> str:
    """'이름(코드)'. 트리에서 이름을 못 찾으면 코드만."""
    node = next((n for n, _, _ in flatten_classes(ctx.source.classes()) if n.code == code), None)
    return code if node is None else f"{node.label}({node.code})"


# ---------------------------------------------------------------- 세기 도우미


def _grouped(found: PartValueCounts, group: SearchPropertyView) -> Grouped:
    """읽기 통로의 값 → 표시값. 개념은 선택지 이름(없으면 코드), 수치는 정규 단위를 붙인 수, 문자열은 그대로다."""
    labels = {o.code: o.label for o in group.options}
    counts: dict[str, int] = {}
    rest = 0
    for item in found.counts:
        text = _value_text(item.value, group, labels)
        if text is None:
            rest += item.count
        else:
            counts[text] = counts.get(text, 0) + item.count
    return Grouped(_sorted(counts), rest, found.total)


def _value_text(value: Scalar, group: SearchPropertyView, labels: dict[str, str]) -> str | None:
    """값 하나의 표시 문자열. 값이 없거나 빈 문자열이면 None(값 없음 묶음)."""
    if value is None or value == "":
        return None
    if group.datatype == "concept":
        return labels.get(str(value), str(value))
    if group.datatype == "decimal" and isinstance(value, float):
        return unit_str(f"{value:g}", group.canonical_unit)
    return str(value)


def _sorted(counts: dict[str, int]) -> list[tuple[str, int]]:
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def _join(counts: Sequence[tuple[str, int]], limit: int, rest: int, rest_label: str) -> str:
    """'값A: 2개 · 값B: 1개 · 외 N개 값 · 값 없음: M개'. 값이 있는 묶음은 limit개까지, 나머지는 '외 N개 값'으로 줄인다."""
    parts = [f"{name}: {n}개" for name, n in counts[:limit]]
    if len(counts) > limit:
        parts.append(f"외 {len(counts) - limit}개 값")
    if rest:
        parts.append(f"{rest_label}: {rest}개")
    return SEPARATOR.join(parts)


def _family_total(ctx: SkillContext, args: PartStatsArgs, family_code: str) -> int | None:
    """계열 하나에서 같은 조건에 맞는 부품 수. 이 계열에서 조건의 속성을 정하지 못하거나 서버가 조건을 거절하면 None(조건을 쓸 수 없는 계열)이다."""
    props = ctx.source.search_properties(family_code)
    resolved = None if props is None else _resolve_criteria(args.criteria, props)
    if resolved is None or isinstance(resolved, str):
        return None
    try:
        return PartStatsSkill._total(ctx, family_code, [_criterion(c, key) for c, key in resolved])[0]
    except _QueryRejected:
        return None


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
    found = match_property(props, text, lambda p: p.prop_key, lambda p: p.label)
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
