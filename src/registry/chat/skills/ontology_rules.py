"""온톨로지 규칙 설명 스킬 ontology_rules(PRD-chatbot 5절): 클래스 하나의 필수 속성·허용 범위·허용 값·단위·검증 규칙을 규칙 중심으로 짧게 정리한다.

- ontology_schema의 클래스 상세와 같은 읽기 함수(ontology_schema(version))를 쓴다. 다른 점: 채팅은 표를 그리지 않으므로
  답에 쓸 핵심 값(필수·선택 속성 목록, 속성별 허용 범위·허용 값, 적용 규칙 문장)을 한 줄 사실로 먼저 내고, 속성 하나만 묻는 경우를 따로 다룬다.
  정의·깊이·개념 전체 표처럼 스키마 개요에 가까운 내용은 내지 않는다(ontology_schema가 맡는다).
- 값은 SchemaClassView·SchemaPropertyView·SchemaConceptView·SchemaRuleView의 필드뿐이다. 클래스·속성·개념 이름으로 분기하지 않고(원칙 1)
  입력을 스키마의 코드·이름·별칭과 맞춰 볼 뿐이다. 규칙의 spec_json은 JSON으로 읽어 속성 코드가 나오는지만 본다(내용은 해석하지 않는다).
- 온톨로지 제안의 문장은 다루지 않는다(원칙 16).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from registry.chat import form
from registry.chat.korean import with_topic
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill
from registry.chat.skills.formtools import compact, cut_facts, list_limit
from registry.chat.skills.labels import DATATYPE_LABELS, LEVEL_LABELS, label_of, yes_no
from registry.chat.skills.links import button_only
from registry.chat.skills.ontology_search import (
    EXACT, NONE_TEXT, PARTIAL, alias_index, joined, key_rank, make_probe, match_keys, name_code, prop_label,
)
from registry.contracts import (
    CHAT_ID_MAX, ChatScalar, OntologySchemaView, SchemaClassView, SchemaConceptView, SchemaEffectivePropertyView,
    SchemaKeyPropertyView, SchemaPropertyView, SchemaRuleView,
)

T = TypeVar("T")
REQUIRED, OPTIONAL = "필수", "선택"


class OntologyRulesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_code: str = Field(min_length=1, max_length=CHAT_ID_MAX,
                            description="규칙을 볼 클래스 하나. 클래스 코드·이름·별칭(예 HexBolt, 육각볼트, 6각볼트).")
    property: str | None = Field(
        default=None, min_length=1, max_length=CHAT_ID_MAX,
        description="이 속성 하나의 규칙만 본다. 속성 코드·이름(예 material, 재질, 길이). 생략하면 클래스의 필수·선택 속성과 규칙 전체.")
    version: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX, description="온톨로지 버전(예 0.4.0). 생략하면 현재 버전.")


class OntologyRulesSkill(ReadSkill[OntologyRulesArgs]):
    what = "온톨로지 규칙"
    spec = SkillSpec(
        skill_id="ontology_rules",
        description="클래스 하나의 규칙을 정리해 알려 준다: 필수·선택 속성, 속성별 허용 범위·허용 값(개념)·단위, 적용되는 검증 규칙. "
                    "property를 주면 그 속성 하나의 규칙만 본다. '볼트에서 꼭 필요한 속성이 뭐야', '재질에는 어떤 값을 쓸 수 있어'처럼 규칙을 묻는 질문에 쓴다. "
                    "클래스 목록·정의·개요는 ontology_schema를 쓴다.",
        suggestion="볼트 필수 속성 알려줘", input_schema=OntologyRulesArgs, data_kinds=("ontology",))

    def read(self, args: OntologyRulesArgs, ctx: SkillContext) -> SkillResult:
        return button_only(self._read(args, ctx))  # 규칙·용어·관계 한 건은 스키마 화면이 그대로 보이지 못한다: 버튼만(KAN-130 S11)

    def _read(self, args: OntologyRulesArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "ontology", "ontology_rules", "온톨로지 규칙")
        view = ctx.source.ontology_schema(args.version)
        if view is None:
            which = f"버전 '{args.version}'" if args.version else "현재 버전"
            return draft.finish("empty", f"온톨로지 {which}의 스키마를 찾지 못했어요. '온톨로지 버전 목록 알려줘'로 기록된 버전을 확인할 수 있어요.")
        draft.ref("ontology_version", view.version)
        draft.link("ontology_version", f"스키마 {view.version} 화면 열기", view.version)
        aliases = alias_index(view)
        classes = resolve(view.classes, args.class_code, lambda c: match_keys(c.code, c.label, c.label_en, aliases.get(("class", c.code), []), c.terms))
        if not classes:
            return draft.finish("empty", f"버전 {view.version}에서 클래스 '{args.class_code}'을(를) 찾지 못했어요. '클래스 계층 알려줘'로 클래스 코드를 확인할 수 있어요.")
        if len(classes) > 1:
            draft.table("후보 클래스", ["클래스 코드", "이름", "상위 클래스 코드"], [[c.code, c.label, c.parent or NONE_TEXT] for c in classes])
            return draft.finish("ambiguous", f"'{args.class_code}'에 해당하는 클래스가 여러 개예요. 클래스 코드 중 하나로 다시 지정해 주세요.")
        explainer = _Explainer(draft, view, classes[0], aliases)
        if args.property is None:
            return explainer.whole_class()
        return explainer.one_property(args.property)


def resolve(items: Sequence[T], text: str, keys_of: Callable[[T], list[tuple[str, str]]]) -> list[T]:
    """입력이 가리키는 항목. 코드 정확 일치 -> 대소문자 무시 코드 -> 이름·별칭 정확 일치 -> 부분 일치 순으로 처음 걸리는 단계의 전부(둘 이상이면 모호)."""
    probe = make_probe(text)
    wanted = text.strip()
    levels: list[Callable[[list[tuple[str, str]]], bool]] = [
        lambda keys: keys[0][1] == wanted,
        lambda keys: keys[0][1].casefold() == wanted.casefold(),
        lambda keys: any(key_rank(probe, t) == EXACT for _, t in keys[1:]),
        lambda keys: any(key_rank(probe, t) == PARTIAL for _, t in keys),
    ]
    for level in levels:
        found = [i for i in items if level(keys_of(i))]
        if found:
            return found
    return []


class _Explainer:
    """클래스 하나의 규칙을 facts·tables로 옮긴다."""

    def __init__(self, draft: Draft, view: OntologySchemaView, cls: SchemaClassView, aliases: dict[tuple[str, str], list[str]]) -> None:
        self.draft, self.view, self.cls, self.aliases = draft, view, cls, aliases
        self.props = {p.key: p for p in view.properties}
        self.limit = draft.ctx.max_rows
        self.key_props = {k.prop: k for k in cls.key_properties}
        self.rules = [r for r in view.rules if r.rule_id in set(cls.rules)]

    # ---- 클래스 전체
    def whole_class(self) -> SkillResult:
        cls, fact = self.cls, self.draft.fact
        required = [e for e in cls.properties if e.required]
        optional = [e for e in cls.properties if not e.required]
        fact("클래스", name_code(cls.label, cls.code))
        fact("필수 속성", joined([self._prop_name(e.prop_key) for e in required], self.limit))
        fact("선택 속성", joined([self._prop_name(e.prop_key) for e in optional], self.limit))
        for entry in cls.properties[:self.limit]:
            self._value_rules(entry)
        for rule in self.rules[:self.limit]:
            fact(f"규칙 {rule.rule_id}", f"{rule.message} ({label_of(LEVEL_LABELS, rule.severity)})")
        if cls.key_properties:
            fact("핵심 속성", joined([self._prop_name(k.prop) for k in cls.key_properties], self.limit))
        blocking = [self._prop_name(k.prop) for k in cls.key_properties if k.blocking]
        if blocking:
            fact("블로킹 속성", joined(blocking, self.limit))
        if cls.distinguishing:
            fact("구분 속성", joined([self._prop_name(k) for k in cls.distinguishing], self.limit))
        fact("필수 속성 수", len(required))
        fact("선택 속성 수", len(optional))
        fact("적용 규칙 수", len(self.rules))
        fact("스키마 버전", self.view.version)
        ordered = [*required, *optional]
        if ordered:
            self.draft.table("속성 규칙", PROPERTY_COLUMNS, [self._property_row(e) for e in ordered])
        self._rule_table(self.rules)
        detail = self._class_detail(required, optional)
        if not ordered:
            return self.draft.finish(headline=f"{cls.label} ({cls.code}) 클래스에는 속성 규칙이 없어요.", detail=detail)
        return self.draft.finish(headline=f"{cls.label} ({cls.code}) 클래스의 필수 속성은 {len(required)}개, 선택 속성은 {len(optional)}개예요.", detail=detail)

    # ---- 상세 양식(KAN-130 S14)
    def _class_detail(self, required: Sequence[SchemaEffectivePropertyView], optional: Sequence[SchemaEffectivePropertyView]) -> list[str]:
        """클래스 양식: 필수 속성 -> 선택 속성 -> 적용 규칙 -> 핵심·구분 속성. 속성은 표(속성 규칙, 필수가 먼저)의 첫 max_rows행 안에서만 보인다."""
        limit = list_limit(self.draft.ctx)
        required_shown = required[:limit]
        optional_shown = optional[:min(limit, max(0, self.limit - len(required)))]
        blocks = [self._property_section("필수 속성", required, required_shown), self._property_section("선택 속성", optional, optional_shown)]
        blocks.append(self._rule_section(self.rules))
        blocks.append(self._declared_section())
        cls = self.cls
        notes = [f"핵심 속성: {joined([self._prop_name(k.prop) for k in cls.key_properties], self.limit)}"] if cls.key_properties else []
        blocking = [self._prop_name(k.prop) for k in cls.key_properties if k.blocking]
        if blocking:
            notes.append(f"블로킹 속성: {joined(blocking, self.limit)}")
        if cls.distinguishing:
            notes.append(f"구분 속성: {joined([self._prop_name(k) for k in cls.distinguishing], self.limit)}")
        blocks.append(form.section("핵심·구분 속성", form.bullets(notes)))
        return compact(blocks)

    def _declared_section(self) -> str:
        """선언 규칙(짝·대체·특성처럼 품목 하나를 검증하지 않는 규칙): 이 클래스나 상위 클래스가 대상이거나 규칙 안에 나오는 것. 규칙 문구는 그대로 인용한다.
        검증 규칙(cls.rules)과 같은 표가 아니라 별도 표(선언 규칙)에 싣는다(양식의 값은 같은 결과의 표에 있어야 한다)."""
        by_code = {c.code: c for c in self.view.classes}
        lineage: list[str] = []
        current: str | None = self.cls.code
        while current is not None and current in by_code and current not in lineage:
            lineage.append(current)
            current = by_code[current].parent
        own = {r.rule_id for r in self.rules}
        declared = [r for r in self.view.rules if r.rule_id not in own and (r.applies_to in lineage or any(_mentions(r, code) for code in lineage))]
        if not declared:
            return ""
        self.draft.table("선언 규칙", ["규칙 코드", "유형", "설명"], [[r.rule_id, r.type, r.message] for r in declared])
        shown = declared[:min(self.limit, list_limit(self.draft.ctx))]
        cut_facts(self.draft, "선언 규칙", len(declared), len(shown))
        lines = [form.item(r.rule_id, r.message) for r in shown] + ([form.more(len(declared) - len(shown))] if len(declared) > len(shown) else [])
        return form.section(f"선언 규칙 ({len(declared)}개)", lines)

    def _property_section(self, title: str, entries: Sequence[SchemaEffectivePropertyView], shown: Sequence[SchemaEffectivePropertyView]) -> str:
        if not shown:
            return ""  # 표 밖이라 보일 항목이 없으면 섹션을 만들지 않는다(`외 N건`만 있는 섹션은 뜻이 없다)
        cut_facts(self.draft, title, len(entries), len(shown), total_label=f"{title} 수")
        lines = [form.item(e.prop_key, self._property_line(e)) for e in shown]
        if len(entries) > len(shown):
            lines.append(form.more(len(entries) - len(shown)))
        return form.section(f"{title} ({len(entries)}개)", lines)

    def _property_line(self, entry: SchemaEffectivePropertyView) -> list[str]:
        """속성 한 줄 설명: 이름 · 자료형 · 기준 단위 · 허용 범위 · 핵심 속성 여부. 값이 없는 칸은 뺀다(표의 같은 칸과 같은 값)."""
        prop = self.props.get(entry.prop_key)
        keyed = self.key_props.get(entry.prop_key)
        unit = prop.canonical_unit if prop else None
        return [self._label(entry.prop_key), label_of(DATATYPE_LABELS, prop.datatype) if prop else "", unit or "",
                f"허용 범위 {span}" if (span := _range_text(entry.min, entry.max, unit)) else "", _key_text(keyed.blocking) if keyed else ""]

    def _rule_section(self, rules: Sequence[SchemaRuleView]) -> str:
        """적용 규칙: 규칙 코드 줄 + 규칙 문구(사람이 쓴 데이터라 그대로 인용하고 등급을 붙인다). 문구는 사실 `규칙 코드`에 있는 값이다."""
        shown = rules[:list_limit(self.draft.ctx)]
        cut_facts(self.draft, "적용 규칙", len(rules), len(shown), total_label="적용 규칙 수")
        lines = [form.item(r.rule_id, f"{r.message} ({label_of(LEVEL_LABELS, r.severity)})") for r in shown]
        if len(rules) > len(shown):
            lines.append(form.more(len(rules) - len(shown)))
        return form.section(f"적용 규칙 ({len(rules)}개)", lines)

    def _value_rules(self, entry: SchemaEffectivePropertyView) -> None:
        """속성 하나의 허용 범위·허용 값을 한 줄씩(있을 때만)."""
        prop = self.props.get(entry.prop_key)
        name = self._prop_name(entry.prop_key)
        span = _range_text(entry.min, entry.max, prop.canonical_unit if prop else None)
        if span:
            self.draft.fact(f"{name} 허용 범위", span)
        if prop and prop.scheme:
            self.draft.fact(f"{name} 허용 값", joined(self._allowed(prop), self.limit))

    # ---- 속성 하나
    def one_property(self, text: str) -> SkillResult:
        cls, draft = self.cls, self.draft
        found = resolve(cls.properties, text, lambda e: self._entry_keys(e))
        if not found:
            return self._missing_property(text)
        if len(found) > 1:
            draft.table("후보 속성", ["속성 코드", "이름"], [[e.prop_key, self._label(e.prop_key)] for e in found])
            return draft.finish("ambiguous", f"'{text}'에 해당하는 속성이 여러 개예요. 속성 코드 중 하나로 다시 지정해 주세요.")
        entry = found[0]
        prop = self.props.get(entry.prop_key)
        fact = draft.fact
        fact("클래스", name_code(cls.label, cls.code))
        fact("속성", self._prop_name(entry.prop_key))
        fact("필수 여부", REQUIRED if entry.required else OPTIONAL)
        if prop is not None:
            self._property_facts(entry, prop)
        keyed = self.key_props.get(entry.prop_key)
        fact("핵심 속성 여부", yes_no(keyed is not None))
        if keyed is not None:
            fact("블로킹 속성 여부", yes_no(keyed.blocking))
        if entry.prop_key in cls.distinguishing:
            fact("구분 속성 여부", yes_no(True))
        related = [r for r in self.rules if _mentions(r, entry.prop_key)]
        for rule in related[:self.limit]:
            fact(f"규칙 {rule.rule_id}", f"{rule.message} ({label_of(LEVEL_LABELS, rule.severity)})")
        fact("스키마 버전", self.view.version)
        draft.table("속성 규칙", PROPERTY_COLUMNS, [self._property_row(entry)])
        if prop is not None and prop.scheme:
            draft.table(f"허용 개념({prop.scheme})", ["개념 코드", "이름", "상위 개념 코드", "선택 가능"],
                        [[c.code, c.pref_label, c.broader or NONE_TEXT, yes_no(c.selectable)] for c in self._concepts(prop.scheme)])
        self._rule_table(related)
        kind = REQUIRED if entry.required else OPTIONAL
        return draft.finish(headline=f"{with_topic(self._label(entry.prop_key))} {cls.label} 클래스에서 {kind} 속성이에요.",
                            detail=compact([self._property_head(entry, keyed), self._allowed_section(prop), self._rule_section(related)]))

    def _property_head(self, entry: SchemaEffectivePropertyView, keyed: SchemaKeyPropertyView | None) -> str:
        """속성 하나의 머리: 클래스에서의 필수 여부·자료형·기준 단위, 허용 범위, 핵심·블로킹·구분 여부(사실에 있는 값)."""
        prop, cls = self.props.get(entry.prop_key), self.cls
        unit = prop.canonical_unit if prop else None
        lines = [form.describe([name_code(cls.label, cls.code), REQUIRED if entry.required else OPTIONAL,
                                label_of(DATATYPE_LABELS, prop.datatype) if prop else "", unit or ""])]
        notes = [f"허용 범위: {span}"] if (span := _range_text(entry.min, entry.max, unit)) else []
        if keyed is not None:
            notes.append("핵심 속성이에요." + (" 짝을 가르는 블로킹 속성이기도 해요." if keyed.blocking else ""))
        if entry.prop_key in cls.distinguishing:
            notes.append("구분 속성이에요.")
        return form.section(self._prop_name(entry.prop_key), [*lines, *form.bullets(notes)])

    def _allowed_section(self, prop: SchemaPropertyView | None) -> str:
        """허용 값(개념형): `이름 (코드)` 한 줄씩. 사실 `허용 값`이 담은 앞 max_rows개 안에서만 보이고 나머지는 `외 N건`이다."""
        allowed = self._allowed(prop)
        shown = allowed[:min(self.limit, list_limit(self.draft.ctx) * 2)]
        cut_facts(self.draft, "허용 값", len(allowed), len(shown), total_label="허용 값 수")
        lines = [*shown, *([form.more(len(allowed) - len(shown))] if len(allowed) > len(shown) else [])]
        return form.section("허용 값", lines)

    def _property_facts(self, entry: SchemaEffectivePropertyView, prop: SchemaPropertyView) -> None:
        fact = self.draft.fact
        fact("자료형", label_of(DATATYPE_LABELS, prop.datatype))
        if prop.canonical_unit:
            fact("기준 단위", prop.canonical_unit)
            fact("단위 생략 시 기준 단위로 읽기", yes_no(prop.assume_unit))
        span = _range_text(entry.min, entry.max, prop.canonical_unit)
        if span:
            fact("허용 범위", span)
        if prop.scheme:
            fact("개념 체계", prop.scheme)
            fact("허용 값", joined(self._allowed(prop), self.limit))
        if entry.fixed:  # 이 클래스가 고정한 개념(CR-NEXT). 서버 값을 이름 (코드)로만 옮긴다
            fact("고정 값", self._fixed_text(prop, entry.fixed))
        if prop.pattern:
            fact("형식(정규식)", prop.pattern)
        conversions = _json_list_length(prop.value_patterns_json)
        if conversions:
            fact("값 형식 변환 수", conversions)
        changed = _severity_text(entry, self.view.severity_defaults)
        if changed:
            fact("기본과 다른 이슈 등급", changed)

    def _missing_property(self, text: str) -> SkillResult:
        """클래스에 없는 속성: 온톨로지 전체에는 있는지와 이 클래스의 속성을 알려 준다."""
        cls = self.cls
        elsewhere = resolve(self.view.properties, text, lambda p: match_keys(
            p.key, p.label, p.label_en, self.aliases.get(("property", p.key), []), p.terms))
        mine = joined([self._prop_name(e.prop_key) for e in cls.properties], self.limit)
        if elsewhere:
            names = joined([name_code(p.label, p.key) for p in elsewhere], self.limit)
            return self.draft.finish("empty", f"{cls.label} ({cls.code}) 클래스에는 속성 '{text}'의 규칙이 없어요. 온톨로지에는 {names}이(가) 있지만 이 클래스의 속성은 아니에요. "
                                              f"이 클래스의 속성: {mine}")
        return self.draft.finish("empty", f"속성 '{text}'을(를) 찾지 못했어요. {cls.label} ({cls.code}) 클래스의 속성: {mine}")

    # ---- 표·이름 붙이기
    def _property_row(self, entry: SchemaEffectivePropertyView) -> list[ChatScalar]:
        prop = self.props.get(entry.prop_key)
        keyed = self.key_props.get(entry.prop_key)
        unit = prop.canonical_unit if prop else None
        allowed = joined(self._allowed(prop), self.limit) if prop and prop.scheme else NONE_TEXT
        return [entry.prop_key, self._label(entry.prop_key), REQUIRED if entry.required else OPTIONAL,
                label_of(DATATYPE_LABELS, prop.datatype if prop else None), unit or NONE_TEXT, _range_text(entry.min, entry.max, unit) or NONE_TEXT,
                allowed, _key_text(keyed.blocking if keyed else None), _severity_text(entry, self.view.severity_defaults) or NONE_TEXT]

    def _rule_table(self, rules: Sequence[SchemaRuleView]) -> None:
        if rules:
            self.draft.table("적용 규칙", ["규칙 코드", "유형", "등급", "설명"],
                             [[r.rule_id, r.type, label_of(LEVEL_LABELS, r.severity), r.message] for r in rules])

    def _label(self, key: str) -> str:
        prop = self.props.get(key)
        return prop.label if prop else key

    def _prop_name(self, key: str) -> str:
        return prop_label(self.props, key)

    def _entry_keys(self, entry: SchemaEffectivePropertyView) -> list[tuple[str, str]]:
        prop = self.props.get(entry.prop_key)
        if prop is None:
            return [("코드", entry.prop_key), ("이름", entry.prop_key)]
        return match_keys(prop.key, prop.label, prop.label_en, self.aliases.get(("property", prop.key), []), prop.terms)

    def _concepts(self, scheme: str) -> list[SchemaConceptView]:
        return [c for c in self.view.concepts if c.scheme == scheme]

    def _fixed_text(self, prop: SchemaPropertyView, code: str) -> str:
        concept = next((c for c in self._concepts(prop.scheme or "") if c.code == code), None)
        return name_code(concept.pref_label, code) if concept else code

    def _allowed(self, prop: SchemaPropertyView | None) -> list[str]:
        """허용 값: 체계에서 고를 수 있는 개념(selectable)의 '이름 (코드)'."""
        if prop is None or not prop.scheme:
            return []
        return [name_code(c.pref_label, c.code) for c in self._concepts(prop.scheme) if c.selectable]


PROPERTY_COLUMNS = ["속성 코드", "이름", "필수 여부", "자료형", "기준 단위", "허용 범위", "허용 값", "핵심 속성", "기본과 다른 이슈 등급"]


def _number(value: float) -> str:
    return f"{value:g}"


def _range_text(low: float | None, high: float | None, unit: str | None) -> str | None:
    """허용 범위 문구: '3~300 mm', '3 mm 이상', '300 mm 이하'. 한도가 없으면 None."""
    suffix = f" {unit}" if unit else ""
    if low is not None and high is not None:
        return f"{_number(low)}~{_number(high)}{suffix}"
    if low is not None:
        return f"{_number(low)}{suffix} 이상"
    if high is not None:
        return f"{_number(high)}{suffix} 이하"
    return None


def _key_text(blocking: bool | None) -> str:
    """핵심 속성 칸: 핵심이 아니면 '-', 핵심이면 블로킹 여부."""
    if blocking is None:
        return NONE_TEXT
    return "핵심(블로킹)" if blocking else "핵심"


def _severity_text(entry: SchemaEffectivePropertyView, defaults: Mapping[str, str]) -> str:
    """스키마 기본 등급(severity_defaults)과 다른 이슈 등급만. 코드는 서버 값 그대로 둔다. 모두 기본이면 빈 문자열."""
    return ", ".join(f"{code}={label_of(LEVEL_LABELS, level)}" for code, level in sorted(entry.severity.items())
                     if defaults.get(code) != level)


def _json_list_length(text: str) -> int:
    """정규 JSON 목록의 길이. 목록이 아니거나 JSON이 아니면 0."""
    try:
        data = json.loads(text)
    except ValueError:
        return 0
    return len(data) if isinstance(data, list) else 0


def _mentions(rule: SchemaRuleView, key: str) -> bool:
    """규칙의 spec_json 어딘가(키 또는 값)에 속성 코드가 나오는가. 내용은 해석하지 않는다."""
    try:
        spec = json.loads(rule.spec_json)
    except ValueError:
        return False
    return _contains(spec, key)


def _contains(node: Any, key: str) -> bool:
    if isinstance(node, str):
        return node == key
    if isinstance(node, dict):
        return key in node or any(_contains(v, key) for v in node.values())
    if isinstance(node, list):
        return any(_contains(v, key) for v in node)
    return False


__all__ = ["OntologyRulesSkill"]
