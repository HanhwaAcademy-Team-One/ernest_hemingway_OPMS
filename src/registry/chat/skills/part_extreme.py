"""극값 부품 스킬 part_extreme(KAN-130 S5): 한 클래스 묶음 안에서 수치 속성이 가장 큰·작은 부품을 찾는다.
'가장 긴 볼트', '제일 짧은 육각볼트', 'M8 중에 가장 긴 거', '지름이 제일 큰 너트', '길이 상위 3개'.

읽기 전용이고 새 읽기 함수 없이 기존 통로만 쓴다(ChatReadSource의 classes·search_properties·part_value_counts·search_parts·parts_batch).
클래스·속성 이름으로 분기하지 않는다(원칙 1): 용어는 클래스 트리(classfamily), 속성은 검색 칸 목록(search_properties)과 맞춰 볼 뿐이다.

계산 방법(새 계산을 만들지 않고 서버가 센 값을 비교한다):
1. 최상위 일치 클래스(roots, 서로 겹치지 않는다)마다 part_value_counts로 속성 값 분포를 읽는다(조건이 있으면 같은 일치 판단이 걸린 분포).
   값은 서버가 정규화한 정규 단위(canonical_unit)의 수다. 수치(decimal) 속성만 지원한다.
2. 숫자를 비교해 극값(최대·최소)부터 값별 부품 수를 더해 가며 limit개를 채울 때까지 값을 고른다. 마지막 값의 동률은 모두 포함한다.
3. 고른 값마다 search_parts의 범위 조건(min=max=그 값, 허용오차 미적용)으로 부품을 읽는다. 사용자의 같은 속성 조건은 이 범위로 바꾼다
   (분포가 이미 그 조건을 통과한 값이라 같은 속성 조건을 또 걸면 계약이 거절한다). 표시 상한(max_rows)을 넘으면 '외 N건'으로 줄인다.
4. 보이는 부품의 핵심 속성 값은 parts_batch 한 번(여러 묶음이면 batch_max_parts개씩)으로 읽는다.
수치가 아닌 속성(개념·문자열)이나 클래스에 없는 속성은 계산하지 않고 쓸 수 있는 수치 속성 표로 되묻는다(ambiguous).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from registry.chat.errors import ChatSourceError
from registry.chat.form import bullets, count_title, describe, item, labelled, more, section
from registry.chat.korean import particle
from registry.chat.settings import EXTREME_LIMIT_SCHEMA_MAX
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.classfamily import ClassFamily, label_limit, match_family
from registry.chat.skills.common import Draft, ReadSkill, match_text, unit_str
from registry.chat.skills.labels import DATATYPE_LABELS, label_of, yes_no
from registry.chat.skills.part_insight import value_text
from registry.chat.skills.part_stats import _criterion, _resolve_criteria
from registry.chat.skills.parts import QUERY_REJECTED_CODES, CriterionArg, _link_parts
from registry.contracts import (
    CHAT_ID_MAX, SEARCH_SCHEMA_MAX_CRITERIA, SEARCH_SCHEMA_MAX_TEXT, ClassNode, PartSearchCriterionIn, PartSearchIn, PartView,
    RangeCriterionIn, SearchPropertyView,
)

Direction = Literal["max", "min"]
DIRECTION_LABELS: dict[str, str] = {"max": "최댓값", "min": "최솟값"}
DIRECTION_WORDS: dict[str, str] = {"max": "가장 큰", "min": "가장 작은"}  # '찾은 방법' 문장에서 값을 꾸미는 말
SEPARATOR = " · "
CLASS_HINT = "'클래스 계층 알려줘'로 클래스를 확인할 수 있어요."
NUMERIC_DATATYPE = "decimal"  # 값을 숫자로 비교할 수 있는 자료형(계약 Datatype 중 수치)


class PartExtremeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    term: str = Field(
        min_length=1, max_length=CHAT_ID_MAX,
        description="클래스 이름 한 개(예 볼트, 육각볼트). '가장 긴' 같은 말은 뺀다.")
    prop_key: str = Field(
        min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT,
        description="비교할 수치 속성 하나(예 길이, 두께, 지름). 사용자가 말한 대로.")
    direction: Direction = Field(
        default="max", description="max=큰 쪽(길다·크다·최대), min=작은 쪽(짧다·작다·얇다·최소)")
    limit: int = Field(
        default=1, ge=1, le=EXTREME_LIMIT_SCHEMA_MAX,
        description="상위 N개의 N. 동률은 모두 보인다.")
    criteria: list[CriterionArg] = Field(
        default_factory=list, max_length=SEARCH_SCHEMA_MAX_CRITERIA,
        description="먼저 거를 조건(part_search와 같은 모양).")

    @field_validator("term", "prop_key")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("공백만 있는 값은 쓸 수 없습니다")
        return value.strip()


@dataclass(frozen=True)
class _Scope:
    """극값을 찾는 클래스 하나(최상위 일치 클래스)와 그 클래스에서 정한 속성·조건."""

    node: ClassNode
    prop: SearchPropertyView
    conditions: tuple[PartSearchCriterionIn, ...]
    key_props: frozenset[str]  # 그 클래스 범위에서 핵심 속성인 속성 코드
    labels: tuple[tuple[str, str], ...] = ()  # 그 클래스의 검색 속성 (코드, 이름). 상세 양식이 조건의 속성을 이름으로 말한다


@dataclass
class _Values:
    """클래스별 값 분포를 합친 것. by_value[값]에는 (범위, 그 값의 부품 수)가 들어 있다."""

    by_value: dict[float, list[tuple[_Scope, int]]] = field(default_factory=dict)
    with_value: int = 0  # 속성 값이 있는 부품 수
    without_value: int = 0  # 속성 값이 없는 부품 수(비교에서 빠진다)
    unreadable: int = 0  # 숫자로 읽지 못한 값을 가진 부품 수(비교에서 빠진다)


class _Rejected(Exception):
    """읽기 통로가 조건을 해석하지 못했다고 돌려준 경우. 오류가 아니라 empty로 낸다(조건을 고쳐 다시 물으면 된다)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class PartExtremeSkill(ReadSkill[PartExtremeArgs]):
    what = "극값 부품 조회"
    spec = SkillSpec(
        skill_id="part_extreme",
        description="한 클래스 안에서 수치 속성(길이·지름·두께)이 가장 큰·작은 부품을 찾는다. '가장 긴 볼트', '길이 상위 3개'처럼 "
                    "가장·제일·최대·최소·상위 N을 묻는 질문에 쓴다. 개수·분포는 part_stats다.",
        suggestion="가장 긴 볼트가 뭐야?", input_schema=PartExtremeArgs, data_kinds=("part_master", "ontology"), yields_parts=True)

    def read(self, args: PartExtremeArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "part_master", "part_extreme", "극값 부품 조회")
        cap = ctx.extreme_max_limit or ctx.max_rows
        if args.limit > cap:
            return draft.finish("ambiguous", f"한 번에 부품 {cap}개까지 찾을 수 있어요. 지금은 {args.limit}개라서 {cap}개 이하로 줄여 다시 물어보세요.")
        family = match_family(ctx.source.classes(), args.term, label_limit(ctx))
        if family is None:
            return draft.finish("empty", f"클래스 '{args.term}'을(를) 찾지 못했어요. {CLASS_HINT}")
        roots = list(family.roots[:ctx.max_rows])  # 클래스가 너무 많이 걸리면 앞쪽만 본다(읽기 호출 수 상한)
        if sum(node.part_count for node in roots) == 0:
            return draft.finish("empty", f"{family.label} 클래스에 등록된 부품이 없어요. '클래스 계층 알려줘'로 클래스별 부품 수를 확인할 수 있어요.")
        scopes = self._scopes(ctx, draft, roots, args)
        if isinstance(scopes, SkillResult):
            return scopes
        try:
            values = self._values(ctx, scopes)
            return self._answer(draft, ctx, family, scopes, values, args)
        except _Rejected as exc:
            return draft.finish("empty", exc.message)

    # ---------------------------------------------------------------- 범위(클래스·속성·조건 해석)

    @staticmethod
    def _scopes(ctx: SkillContext, draft: Draft, roots: Sequence[ClassNode], args: PartExtremeArgs) -> list[_Scope] | SkillResult:
        """클래스마다 속성·조건을 정한다. 수치 속성이 아니거나 없는 클래스는 뺀다. 하나도 남지 않으면 되묻는다."""
        scopes: list[_Scope] = []
        problem = f"속성 '{args.prop_key}'은(는) 이 클래스의 검색 속성에 없어요."
        numeric: list[SearchPropertyView] = []
        for node in roots:
            props = ctx.source.search_properties(node.code)
            if props is None:
                continue
            numeric += [p for p in props if p.datatype == NUMERIC_DATATYPE and all(p.prop_key != q.prop_key for q in numeric)]
            found = _pick_property(props, args.prop_key)
            if isinstance(found, str):
                problem = found
                continue
            resolved = _resolve_criteria(args.criteria, props)
            if isinstance(resolved, str):
                problem = resolved
                continue
            try:
                conditions = tuple(_criterion(c, key) for c, key in resolved)
            except ValidationError:
                return draft.finish("empty", "조건의 값이 비었거나 너무 길어요. 값을 줄여 다시 물어보세요.")
            scopes.append(_Scope(node, found, conditions, frozenset(p.prop_key for p in props if p.key), tuple((p.prop_key, p.label) for p in props)))
        if scopes:
            return scopes
        rows = [[p.prop_key, p.label, p.canonical_unit or "-", yes_no(p.key)] for p in numeric]
        if rows:
            draft.table("크기를 비교할 수 있는 수치 속성", ["속성 코드", "속성", "기준 단위", "핵심 속성"], rows)
        return draft.finish("ambiguous", f"{problem} 위 수치 속성 중에서 골라 다시 물어보세요." if rows else f"{problem} 이 클래스에는 크기를 비교할 수 있는 수치 속성이 없어요.")

    # ---------------------------------------------------------------- 값 분포

    @staticmethod
    def _values(ctx: SkillContext, scopes: Sequence[_Scope]) -> _Values:
        """클래스마다 값 분포를 읽어 숫자 값별로 합친다. 값의 단위가 클래스마다 다르면 비교하지 않는다."""
        units = {s.prop.canonical_unit for s in scopes}
        if len(units) > 1:
            raise _Rejected("클래스마다 속성의 기준 단위가 달라 한 번에 비교하지 못해요. 클래스를 하나로 좁혀 다시 물어보세요.")
        out = _Values()
        for scope in scopes:
            try:
                found = ctx.source.part_value_counts(scope.node.code, scope.prop.prop_key, list(scope.conditions))
            except ChatSourceError as exc:
                if exc.code not in QUERY_REJECTED_CODES:
                    raise
                raise _Rejected(f"클래스 '{scope.node.code}'에서 값을 읽지 못했어요. {exc.message}") from exc
            for item in found.counts:
                if item.value is None or item.value == "":
                    out.without_value += item.count
                elif isinstance(item.value, float):
                    out.by_value.setdefault(item.value, []).append((scope, item.count))
                    out.with_value += item.count
                else:
                    out.unreadable += item.count
        return out

    # ---------------------------------------------------------------- 답

    def _answer(self, draft: Draft, ctx: SkillContext, family: ClassFamily, scopes: Sequence[_Scope], values: _Values,
                args: PartExtremeArgs) -> SkillResult:
        prop = scopes[0].prop
        if not values.by_value:
            return draft.finish("empty", _no_values_sentence(family.label, prop.label, values))
        chosen = _choose(values, args.direction, args.limit)
        shown_cap = ctx.max_rows
        hits: list[tuple[float, _Scope, str]] = []  # (값, 범위, 품번)
        for value, members in chosen:
            for scope, _ in members:
                if len(hits) >= shown_cap:
                    break
                hits.extend((value, scope, no) for no in self._read_parts(ctx, scope, value, prop))
        found_total = sum(n for _, members in chosen for _, n in members)
        hits = hits[:shown_cap]
        views = self._read_views(ctx, [no for _, _, no in hits])
        self._facts(draft, ctx, family, scopes, values, chosen, args, found_total, hits)
        self._table(draft, scopes, hits, views, found_total)
        for _, _, no in hits:
            draft.ref("part", no)
        single_root = len(scopes) == 1
        linked_exact = _link_parts(draft, [no for _, _, no in hits], {"class": scopes[0].node.code} if single_root else None)
        top_value, top_members = chosen[0]
        top_count = sum(n for _, n in top_members)
        return draft.finish(headline=_headline(family.label, prop, args, top_value, top_count, found_total),
                            exact_link=linked_exact and found_total == 1,
                            detail=_detail(draft, family, scopes, values, chosen, args, found_total, hits, views))

    @staticmethod
    def _read_parts(ctx: SkillContext, scope: _Scope, value: float, prop: SearchPropertyView) -> list[str]:
        """그 클래스에서 속성 값이 정확히 value인 부품 품번(표시 상한까지)."""
        exact = RangeCriterionIn(kind="range", prop_key=scope.prop.prop_key, min=_value_text(value, prop), max=_value_text(value, prop))
        others = [c for c in scope.conditions if c.prop_key != scope.prop.prop_key]  # 같은 속성 조건은 이 범위가 대신한다
        try:
            body = PartSearchIn(class_code=scope.node.code, criteria=[*others, exact], size=ctx.max_rows)
            page = ctx.source.search_parts(body)
        except ValidationError:
            raise _Rejected("조건이 너무 많아 부품을 읽지 못했어요. 조건을 줄여 다시 물어보세요.") from None
        except ChatSourceError as exc:
            if exc.code not in QUERY_REJECTED_CODES:
                raise
            raise _Rejected(f"클래스 '{scope.node.code}'에서 부품을 읽지 못했어요. {exc.message}") from exc
        return [hit.part_no for hit in page.items]

    @staticmethod
    def _read_views(ctx: SkillContext, part_nos: Sequence[str]) -> dict[str, PartView]:
        """보이는 부품의 핵심 속성 값을 일괄 읽기로(batch_max_parts개씩)."""
        size = ctx.batch_max_parts or ctx.max_rows
        views: dict[str, PartView] = {}
        for start in range(0, len(part_nos), size):
            views.update(ctx.source.parts_batch(part_nos[start:start + size]))
        return views

    @staticmethod
    def _facts(draft: Draft, ctx: SkillContext, family: ClassFamily, scopes: Sequence[_Scope], values: _Values,
               chosen: Sequence[tuple[float, list[tuple[_Scope, int]]]], args: PartExtremeArgs, found_total: int,
               hits: Sequence[tuple[float, _Scope, str]]) -> None:
        prop = scopes[0].prop
        draft.fact("검색 클래스", family.label)
        draft.fact("비교 속성", f"{prop.label} ({prop.prop_key})")
        draft.fact("방향", DIRECTION_LABELS[args.direction])
        draft.fact(f"{family.label} {prop.label} {DIRECTION_LABELS[args.direction]}", _value_label(chosen[0][0], prop))
        if len(chosen) > 1:
            draft.fact("고른 값별 부품 수", SEPARATOR.join(f"{_value_label(v, prop)}: {sum(n for _, n in m)}개" for v, m in chosen))
        draft.fact("값이 있는 부품 수", values.with_value)
        if values.without_value:
            draft.fact("값이 없어 비교에서 뺀 부품 수", values.without_value)
        if values.unreadable:
            draft.fact("숫자로 읽지 못해 비교에서 뺀 부품 수", values.unreadable)
        draft.fact("해당 부품 수", found_total)
        for number, condition in enumerate(_conditions_text(scopes[0]), 1):
            draft.fact(f"적용한 조건 {number}", condition)
        preview = ctx.preview_rows or ctx.max_rows
        shown = [no for _, _, no in hits]
        text = SEPARATOR.join(shown[:preview])
        rest = found_total - min(len(shown), preview)
        draft.fact("해당 부품", f"{text}{SEPARATOR}외 {rest}건" if rest > 0 and text else text)

    @staticmethod
    def _table(draft: Draft, scopes: Sequence[_Scope], hits: Sequence[tuple[float, _Scope, str]], views: dict[str, PartView],
               found_total: int) -> None:
        prop = scopes[0].prop
        rows = []
        for value, scope, no in hits:
            view = views.get(no)
            keys = [v for v in (view.values if view else []) if v.prop_key in scope.key_props and v.prop_key != prop.prop_key]
            rows.append([no, view.class_label if view else scope.node.label, _value_label(value, prop),
                         SEPARATOR.join(f"{v.label} {v.display}" for v in keys) or "-"])
        draft.table(f"{prop.label} 극값 부품", ["품번", "클래스", prop.label, "핵심 속성"], rows, more=found_total > len(hits))


# ---------------------------------------------------------------- 상세 양식(KAN-130 S12)


def _detail(draft: Draft, family: ClassFamily, scopes: Sequence[_Scope], values: _Values,
            chosen: Sequence[tuple[float, list[tuple[_Scope, int]]]], args: PartExtremeArgs, found_total: int,
            hits: Sequence[tuple[float, _Scope, str]], views: dict[str, PartView]) -> list[str]:
    """극값 부품의 상세 양식: `■ 해당 부품 (N건)`(품번 줄 + 극값·핵심 속성 설명 줄, 동률이면 여럿) → `■ 찾은 방법`(값 분포를 읽은 사실 범위 안의 근거).
    헤드라인이 극값(`길이 최댓값은 40 mm`)을 말한다. 양식의 값은 모두 사실·표에도 있다."""
    prop = scopes[0].prop
    lines: list[str] = []
    for value, scope, no in hits:
        view = views.get(no)
        keys = [value_text(v) for v in (view.values if view else []) if v.prop_key in scope.key_props and v.prop_key != prop.prop_key]
        lines.append(item(no, describe([view.class_label if view else scope.node.label, labelled(prop.label, _value_label(value, prop)), *keys])))
    if found_total > len(hits):
        draft.fact("양식에 보인 부품 수", len(hits))  # `외 N건`의 N = 해당 부품 수 − 보인 부품 수
        lines.append(more(found_total - len(hits)))
    return [section(count_title("해당 부품", found_total), lines), section("찾은 방법", bullets(_method_lines(family, scopes, values, chosen, args)))]


def _method_lines(family: ClassFamily, scopes: Sequence[_Scope], values: _Values,
                  chosen: Sequence[tuple[float, list[tuple[_Scope, int]]]], args: PartExtremeArgs) -> list[str]:
    """어떻게 찾았는지: 값이 있는 부품 중 극값을 찾았고, 상위 N개면 고른 값별 부품 수, 적용한 조건, 비교에서 뺀 부품. 모두 사실에 있는 값이다."""
    prop = scopes[0].prop
    lines = [f"{family.label} {values.with_value}개 중 {prop.label}{particle(prop.label, '이', '가')} {DIRECTION_WORDS[args.direction]} 값을 찾았어요: "
             f"{_value_label(chosen[0][0], prop)}"]  # 값(단위 영문) 뒤에는 조사를 붙이지 않는다
    if len(chosen) > 1:
        lines.append("고른 값별 부품 수 " + SEPARATOR.join(f"{_value_label(v, prop)} {sum(n for _, n in m)}개" for v, m in chosen))
    lines.extend(f"적용한 조건 {condition}" for condition in _conditions_text(scopes[0], named=True))
    if values.without_value:
        lines.append(f"{prop.label} 값이 없어 비교에서 뺀 부품 {values.without_value}개")
    if values.unreadable:
        lines.append(f"숫자로 읽지 못해 비교에서 뺀 부품 {values.unreadable}개")
    return lines


# ---------------------------------------------------------------- 순수 도우미


def _choose(values: _Values, direction: Direction, limit: int) -> list[tuple[float, list[tuple[_Scope, int]]]]:
    """극값부터 값별 부품 수를 더해 limit개 이상이 될 때까지 값을 고른다(마지막 값의 동률은 모두 포함)."""
    ordered = sorted(values.by_value.items(), key=lambda item: item[0], reverse=direction == "max")
    chosen: list[tuple[float, list[tuple[_Scope, int]]]] = []
    count = 0
    for value, members in ordered:
        chosen.append((value, members))
        count += sum(n for _, n in members)
        if count >= limit:
            break
    return chosen


def _pick_property(props: Sequence[SearchPropertyView], text: str) -> SearchPropertyView | str:
    """속성 하나로 정해지면 그 속성, 아니면 문제를 설명하는 문장. 코드·이름이 정확히 맞는 것을 먼저, 없으면 이름의 일부가 맞는 수치 속성."""
    found = match_text(props, text, lambda p: p.prop_key, lambda p: p.label)
    if not found:
        wanted = "".join(text.split()).casefold()
        found = [p for p in props if p.datatype == NUMERIC_DATATYPE and wanted in "".join(p.label.split()).casefold()]
    if len(found) > 1:
        return f"속성 '{text}'은(는) 여러 속성에 해당해요."
    if not found:
        return f"속성 '{text}'은(는) 이 클래스의 검색 속성에 없어요."
    if found[0].datatype != NUMERIC_DATATYPE:
        return f"속성 '{found[0].label}'은(는) {label_of(DATATYPE_LABELS, found[0].datatype)} 속성이라 크기를 비교할 수 없어요."
    return found[0]


def _value_label(value: float, prop: SearchPropertyView) -> str:
    return unit_str(f"{value:g}", prop.canonical_unit)


def _value_text(value: float, prop: SearchPropertyView) -> str:
    """search_parts의 범위 끝에 넣는 원문. 반올림 없이 같은 값을 되살리도록 repr를 쓴다."""
    return unit_str(repr(value), prop.canonical_unit)


def _conditions_text(scope: _Scope, *, named: bool = False) -> list[str]:
    """적용한 조건을 사용자가 읽는 문구로(서버가 해석한 문구가 아니라 입력한 키·값). named이면 속성 코드 대신 이름(상세 양식)이다."""
    names = dict(scope.labels)
    out: list[str] = []
    for condition in scope.conditions:
        key = names.get(condition.prop_key, condition.prop_key) if named else condition.prop_key
        if condition.kind == "equals":
            out.append(f"{key} = {condition.value}")
        else:
            out.append(f"{key} {condition.min or ''}~{condition.max or ''}")
    return out


def _no_values_sentence(label: str, prop_label: str, values: _Values) -> str:
    if values.unreadable and not values.without_value:
        return f"{label} 클래스의 {prop_label} 값을 숫자로 읽지 못해 비교할 수 없어요."
    return f"조건에 맞는 {label} 중 {prop_label} 값이 있는 부품이 없어요. 조건을 바꿔 다시 물어보세요."


def _headline(label: str, prop: SearchPropertyView, args: PartExtremeArgs, top_value: float, top_count: int, total: int) -> str:
    """found 첫 줄: 극값과 그 값을 가진 부품 수(facts의 값과 같다)."""
    head = f"{label} {prop.label} {DIRECTION_LABELS[args.direction]}은 {_value_label(top_value, prop)}이고"
    if total > top_count:
        return f"{head}, 상위 값까지 모두 {total}건을 찾았어요."
    return f"{head}, 해당 부품은 {top_count}건이에요."


__all__ = ["PartExtremeSkill"]
