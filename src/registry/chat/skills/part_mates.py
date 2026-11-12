"""짝 부품 스킬 part_mates(KAN-130 S7): 기준 부품(품번 하나 또는 규격)과 맞는 상대 분류의 등록 부품을 찾는다.
'P-00000000004랑 맞는 너트 알려줘', 'M8 볼트에 맞는 너트와 와셔', '이 너트에 맞는 와셔는?', 'M8 SUS304 볼트 짝 부품'.

읽기 전용이고 새 읽기 함수 없이 기존 통로만 쓴다(ChatReadSource의 ontology_schema·classes·part·part_value_counts·search_properties·
search_parts·parts_batch). 규칙은 온톨로지 스냅샷의 스키마 뷰(OntologySchemaView.rules)에서 읽는다. 원칙 9처럼 CompiledOntology와
registry.ontology.rules.mates_with를 가져오지 않고, 같은 판정 의미를 규칙의 spec_json({with, blocking, match})으로 이 파일에서 다시 한다.
클래스·속성·개념 이름으로 분기하지 않는다(원칙 1): 분류 쌍과 비교 속성은 모두 규칙에서, 값 같음의 방식은 속성 자료형에서 읽는다.

함정: 클래스 뷰(SchemaClassView.rules)에는 선언 규칙(짝·대체)이 들어 있지 않다. 그래서 뷰의 전체 rules를 유형으로 거르고,
분류 계층은 SchemaClassView.parent를 따라 올라가 하위 분류(HexBolt → Bolt)에도 규칙을 적용한다(mates_with.partners·_under와 같은 의미).

판정(mates_with.judge와 같다. '맞는다'는 말은 이 코드의 판정만 쓴다. LLM은 짝 여부를 판단하지 않는다):
- unrelated: blocking 값이 다르다(짝 후보가 아니다. 수를 세지 않는다)
- unknown:   blocking은 같은데 match 속성 중 한쪽이라도 값이 없고, 값이 다른 속성은 없다
- mismatch:  blocking은 같은데 match 속성 중 양쪽에 값이 있고 서로 다른 것이 있다(예: 보통 나사 볼트와 가는 나사 너트)
- fits:      blocking과 match 속성이 모두 양쪽에 있고 같다. 숫자는 값으로 견준다(0.5와 0.50은 같다)

기준(둘 중 하나):
- part_no: 등록 부품 하나. 규칙 속성의 값은 그 부품의 값이다.
- term(+criteria): 규격만 말한 '볼트', 'M8 볼트'처럼 부품 한 건이 아니라 값 집합이다. 조건에 맞는 부품들의 규칙 속성 값 분포(part_value_counts)를
  읽어 속성마다 값이 하나뿐일 때만(모두 같은 규격) 그 값을 기준으로 쓴다. 값이 여럿이면(M8 보통 나사와 가는 나사 등) 추측하지 않고 되묻는다.

- 개관(KAN-130 S9): term만 있고(part_no·criteria 없음) 값이 여럿이라 기준을 하나로 정할 수 없으면 되묻지 않고 규격(blocking 값)별로 양쪽 분류에
  모두 등록된 규격을 훑어 짝이 있는 규격만 보여 준다("현재 짝을 이루는 와셔와 볼트가 있을까?"). 규격 수·분류별 부품 수는 설정
  mates_overview_specs·mates_overview_items가 묶는다. part_no나 criteria가 있으면 되묻기 그대로다.

답은 두 가지다: 사실·표(값 대조와 평가가 쓴다)와 상세 양식(SkillResult.detail, 코드가 사실·표의 값을 옮겨 만든 섹션 블록, form.py).
상세 양식은 맞는 부품(품번 줄 + 설명 줄), '짝인 이유'(규칙의 message와 실제 비교 값), '어긋난 부품'·'알 수 없는 부품'이다.

후보 읽기: 상대 분류(또는 질문이 좁힌 하위 분류)에서 blocking 속성이 같은 부품을 search_parts로 읽고(앞쪽 mates_scan_parts건까지), 값은
parts_batch로 읽어 코드가 판정한다. 후보가 상한을 넘으면 앞쪽만 판정했다고 알린다. blocking 값이 없는 후보는 검색에 걸리지 않는다.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from registry.chat.errors import ChatSourceError
from registry.chat.form import bullets, count_title, describe, item, labelled, more, section
from registry.chat.korean import particle
from registry.chat.settings import MATES_LIMIT_SCHEMA_MAX
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.classfamily import ClassFamily, label_limit, match_family
from registry.chat.skills.common import Draft, ReadSkill, flatten_classes, page_size, unit_str
from registry.chat.skills.part_insight import read_parts
from registry.chat.skills.part_stats import _criterion, _resolve_criteria
from registry.chat.skills.part_stats import _QueryRejected as _StatsRejected
from registry.chat.skills.parts import QUERY_REJECTED_CODES, CriterionArg, _link_parts
from registry.chat.source import PartValueCounts
from registry.contracts import (
    CHAT_ID_MAX, SEARCH_SCHEMA_MAX_CRITERIA, SEARCH_SCHEMA_MAX_TEXT, ClassNode, EqualsCriterionIn, OntologySchemaView, PartSearchCriterionIn,
    PartSearchIn, PartValueView, PartView, Scalar,
)

RULE_TYPE = "mates_with"  # 스키마 뷰 규칙의 유형 이름(온톨로지 규칙 유형 중 이 스킬이 읽는 것)
NUMBER_TOLERANCE = 1e-9  # 수치 값이 같다고 보는 차이(mates_with.values_equal의 abs_tol과 같다. 시험이 규칙 판정과 맞춰 본다)
SEPARATOR = " · "
KEY_JOINER = "·"
CLASS_HINT = "'클래스 계층 알려줘'로 클래스를 확인할 수 있어요."
NO_VALUE = "값 없음"

Verdict = Literal["fits", "mismatch", "unknown", "unrelated"]


class MateCriterion(BaseModel):
    """기준 부품을 좁히는 같음 조건 하나."""

    model_config = ConfigDict(extra="forbid")

    property: str = Field(min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT, description="속성 코드나 이름")
    value: str = Field(min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT, description="같음 값(예 M8, SUS304)")


class PartMatesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_no: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX,
                                description="기준 부품의 우리 회사 품번. 품번이 없고 규격만 말했으면 term.")
    term: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX,
                             description="품번 대신 기준 부품의 클래스 이름 하나(예 볼트).")
    criteria: list[MateCriterion] = Field(default_factory=list, max_length=SEARCH_SCHEMA_MAX_CRITERIA,
                                          description="term을 좁히는 조건(예 나사 규격 M8).")
    partner_term: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX,
                                     description="찾을 짝의 클래스 이름 하나(예 너트, 와셔). 생략하면 짝이 되는 모든 분류.")
    limit: int | None = Field(default=None, ge=1, le=MATES_LIMIT_SCHEMA_MAX, description="분류마다 보일 부품 수. 서버 한도 이하.")


@dataclass(frozen=True)
class _Anchor:
    """기준 분류. part가 있으면 품번으로 정한 등록 부품 하나다."""

    code: str
    label: str
    part: PartView | None


@dataclass(frozen=True)
class _Rule:
    """규칙 하나를 기준 분류에서 본 모양: 반대쪽 분류(partner_class)와 비교 속성."""

    rule_id: str
    partner_class: str
    blocking: str
    match: tuple[str, ...]
    message: str = ""  # 규칙의 사람 말(SchemaRuleView.message). 답의 '짝인 이유'가 그대로 옮긴다

    @property
    def props(self) -> tuple[str, ...]:
        return (self.blocking, *self.match)


@dataclass(frozen=True)
class _Group:
    """후보를 찾는 한 묶음: 규칙과 후보를 읽는 분류(규칙의 상대 분류이거나 질문이 좁힌 그 하위 분류)."""

    rule: _Rule
    search_code: str


@dataclass(frozen=True)
class _Verdict:
    verdict: Verdict
    props: tuple[str, ...] = ()  # mismatch: 값이 다른 속성. unknown: 값을 모르는 속성


@dataclass(frozen=True)
class _Base:
    """기준: 분류 코드와 규칙 속성의 값(값이 없으면 None). part가 있으면 등록 부품 하나, 없으면 규격(부품 count건)이다."""

    class_code: str
    class_label: str
    values: dict[str, Scalar]
    part_no: str | None
    count: int


@dataclass
class _Judged:
    """묶음 하나의 판정 결과. fits는 맞는 부품(품번순), mismatch·unknown은 (품번, 속성)."""

    group: _Group
    label: str
    registered: int  # 그 분류(하위 포함)의 등록 부품 수
    skipped: str | None = None  # 읽지 않은 이유(기준에 blocking 값이 없음)
    total: int = 0  # blocking 값이 같은 후보 수(서버가 센 값)
    scanned: int = 0  # 그중 판정한 수
    fits: list[str] = field(default_factory=list)
    mismatch: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)
    unknown: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)
    views: dict[str, PartView] = field(default_factory=dict)

    @property
    def partial(self) -> bool:
        return self.total > self.scanned


class _Spread:
    """term만 말했는데 규칙 속성 값이 여럿이라 기준을 하나로 정할 수 없다는 표시(되묻지 않고 개관으로 간다)."""


_SPREAD = _Spread()


class _Rejected(Exception):
    """읽기 통로가 조건을 해석하지 못했다고 돌려준 경우. 오류가 아니라 empty로 낸다(조건을 고쳐 다시 물으면 된다)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class PartMatesSkill(ReadSkill[PartMatesArgs]):
    what = "짝 부품 조회"
    spec = SkillSpec(
        skill_id="part_mates",
        description="기준 부품(품번 또는 규격)과 맞는 짝 부품을 찾는다. '이 볼트에 맞는 너트·와셔', 'M8 볼트 짝'처럼 맞물리는 부품을 묻는 질문에 쓴다. "
                    "짝인지는 온톨로지 짝 규칙을 코드가 판정한다. 같은 클래스끼리 비슷한 부품은 part_search다.",
        suggestion="M8 볼트에 맞는 너트는?", input_schema=PartMatesArgs, data_kinds=("part_master", "ontology"), chain_arg="part_no")

    def read(self, args: PartMatesArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "part_master", "part_mates", "짝 부품 조회")
        view = ctx.source.ontology_schema(None)
        if view is None:
            return draft.finish("empty", "온톨로지 스키마를 찾지 못해 짝 규칙을 알 수 없어요. '온톨로지 버전 목록 알려줘'로 기록된 버전을 확인할 수 있어요.")
        onto = _Ontology(view)
        tree = ctx.source.classes()
        partner_family = None
        if args.partner_term is not None:
            partner_family = match_family(tree, args.partner_term, label_limit(ctx))
            if partner_family is None:
                return draft.finish("empty", f"짝 분류 '{args.partner_term}'을(를) 찾지 못했어요. {CLASS_HINT}")
        anchor = self._anchor(ctx, draft, onto, tree, args)
        if isinstance(anchor, SkillResult):
            return anchor
        rules = onto.rules_for(anchor.code)
        if not rules:
            return draft.finish("empty", f"{anchor.label} 클래스에는 짝 규칙이 없어요(온톨로지 {view.version}). 짝 규칙이 있는 분류만 맞는 부품을 찾을 수 있어요.")
        groups = _groups(onto, rules, partner_family)
        if not groups:
            names = KEY_JOINER.join(dict.fromkeys(onto.label(r.partner_class) for r in rules))
            return draft.finish("empty", f"'{args.partner_term}'은(는) {anchor.label}의 짝 분류가 아니에요. 짝 분류: {names}.")
        counts = {node.code: node.part_count for node, _, _ in flatten_classes(tree)}
        try:
            base = self._base(ctx, draft, onto, anchor, groups, args)
            if isinstance(base, SkillResult):
                return base
            if isinstance(base, _Spread):
                return _overview(draft, ctx, onto, anchor, groups, counts, args)
            judged = [_judge_group(ctx, onto, base, g, counts.get(g.search_code, 0)) for g in groups]
        except _Rejected as exc:
            return draft.finish("empty", exc.message)
        return _answer(draft, ctx, onto, base, judged, args)

    # ---------------------------------------------------------------- 기준 분류·값

    @staticmethod
    def _anchor(ctx: SkillContext, draft: Draft, onto: _Ontology, tree: Sequence[ClassNode], args: PartMatesArgs) -> _Anchor | SkillResult:
        """기준이 되는 분류. 품번이 있으면 그 부품의 클래스, 없으면 term이 가리키는 클래스(하나여야 한다)."""
        if args.part_no is not None:
            part = ctx.source.part(args.part_no)
            if part is None:
                return draft.finish("empty", f"품번 '{args.part_no}'에 해당하는 등록 부품이 없어요. 품번을 확인하거나 '등록 부품 목록 알려줘'로 찾아볼 수 있어요.")
            return _Anchor(part.class_code, part.class_label, part)
        if args.term is None:
            return draft.finish("ambiguous", "어떤 부품에 맞는 짝을 찾을지 알려 주세요. 기준 부품의 품번이나, 클래스 이름과 규격이 필요해요.")
        family = match_family(tree, args.term, label_limit(ctx))
        if family is None:
            return draft.finish("empty", f"클래스 '{args.term}'을(를) 찾지 못했어요. {CLASS_HINT}")
        if len(family.roots) > 1:
            draft.table("후보 클래스", ["클래스 코드", "이름", "등록 부품 수"], [[n.code, n.label, n.part_count] for n in family.roots])
            return draft.finish("ambiguous", f"'{args.term}'에 해당하는 클래스가 여러 개예요. 클래스 코드 중 하나로 다시 지정해 주세요.")
        node = family.roots[0]
        if node.part_count == 0:
            return draft.finish("empty", f"{node.label} 클래스에 등록된 부품이 없어요. '클래스 계층 알려줘'로 클래스별 부품 수를 확인할 수 있어요.")
        return _Anchor(node.code, node.label, None)

    def _base(self, ctx: SkillContext, draft: Draft, onto: _Ontology, anchor: _Anchor, groups: Sequence[_Group],
              args: PartMatesArgs) -> _Base | SkillResult | _Spread:
        keys = list(dict.fromkeys(key for g in groups for key in g.rule.props))
        if anchor.part is not None:
            values = {v.prop_key: v.value for v in anchor.part.values}
            return _Base(anchor.code, anchor.label, {k: _present(values.get(k)) for k in keys}, anchor.part.part_no, 1)
        conditions = self._conditions(ctx, draft, args, anchor.code)
        if isinstance(conditions, SkillResult):
            return conditions
        return self._profile(ctx, draft, onto, anchor, keys, conditions, spread_ok=not args.criteria)

    @staticmethod
    def _conditions(ctx: SkillContext, draft: Draft, args: PartMatesArgs, class_code: str) -> list[PartSearchCriterionIn] | SkillResult:
        """term을 좁히는 조건을 검색 조건으로. 속성을 못 정하면 쓸 수 있는 속성 표로 되묻는다."""
        if not args.criteria:
            return []
        props = ctx.source.search_properties(class_code)
        if props is None:
            return draft.finish("empty", f"클래스 '{class_code}'의 검색 속성을 찾지 못했어요.")
        resolved = _resolve_criteria([CriterionArg(property=c.property, value=c.value) for c in args.criteria], props)
        if isinstance(resolved, str):
            draft.table(f"'{class_code}'에서 조건에 쓸 수 있는 속성", ["속성 코드", "속성"], [[p.prop_key, p.label] for p in props])
            return draft.finish("ambiguous", f"{resolved} 속성 코드 중에서 골라 다시 지정해 주세요.")
        try:
            return [_criterion(c, key) for c, key in resolved]
        except (_StatsRejected, ValidationError):
            return draft.finish("empty", "조건의 값이 비었거나 너무 길어요. 값을 줄여 다시 물어보세요.")

    @staticmethod
    def _profile(ctx: SkillContext, draft: Draft, onto: _Ontology, anchor: _Anchor, keys: Sequence[str],
                 conditions: Sequence[PartSearchCriterionIn], *, spread_ok: bool = False) -> _Base | SkillResult | _Spread:
        """조건에 맞는 기준 클래스 부품들의 규칙 속성 값 분포로 기준 값을 정한다. 속성마다 값이 하나뿐일 때만 정해진다.
        값이 여럿일 때 spread_ok(term만 말했다)이면 되묻지 않고 _SPREAD를 돌려 개관으로 가게 한다(KAN-130 S9)."""
        values: dict[str, Scalar] = {}
        count = 0
        for number, key in enumerate(keys):
            try:
                found = ctx.source.part_value_counts(anchor.code, key, list(conditions))
            except ChatSourceError as exc:
                if exc.code not in QUERY_REJECTED_CODES:
                    raise
                raise _Rejected(f"클래스 '{anchor.code}'에서 값을 읽지 못했어요. {exc.message}") from exc
            if found.total == 0:
                return draft.finish("empty", f"조건에 맞는 {anchor.label} 부품이 없어요. 조건을 바꿔 다시 물어보세요.")
            present = [c for c in found.counts if _present(c.value) is not None]
            missing = sum(c.count for c in found.counts if _present(c.value) is None)
            if len(present) > 1 or (present and missing):
                if spread_ok:
                    return _SPREAD
                draft.table(f"{onto.prop_label(key)} 값 분포", [onto.prop_label(key), "부품 수"],
                            [[_show(onto, key, c.value), c.count] for c in found.counts])
                _base_candidates(ctx, draft, anchor.code, conditions)
                return draft.finish("ambiguous", f"{anchor.label} 중에 {onto.prop_label(key)} 값이 여러 가지라 기준을 하나로 정하지 못했어요. "
                                                 "품번이나 값을 더 알려 주세요.")
            values[key] = present[0].value if present else None
            count = count or found.total
        return _Base(anchor.code, anchor.label, values, None, count)


# ---------------------------------------------------------------- 스키마 뷰에서 규칙 읽기


class _Ontology:
    """스키마 뷰(OntologySchemaView)에서 짝 규칙·분류 계층·속성 이름을 읽는 도우미. 읽기만 한다."""

    def __init__(self, view: OntologySchemaView) -> None:
        self.view = view
        self.classes = {c.code: c for c in view.classes}
        self.props = {p.key: p for p in view.properties}
        self.concepts = {(c.scheme, c.code): c.pref_label for c in view.concepts}

    def chain(self, code: str) -> list[str]:
        """분류 자신부터 상위로 올라가는 경로(mates_with의 path와 같다). 순환을 만나면 멈춘다."""
        out: list[str] = []
        current: str | None = code
        while current is not None and current not in out:
            out.append(current)
            node = self.classes.get(current)
            current = node.parent if node else None
        return out

    def under(self, code: str, ancestor: str) -> bool:
        return ancestor in self.chain(code)

    def label(self, code: str) -> str:
        node = self.classes.get(code)
        return node.label if node else code

    def prop_label(self, key: str) -> str:
        prop = self.props.get(key)
        return prop.label if prop else key

    def datatype(self, key: str) -> str:
        prop = self.props.get(key)
        return prop.datatype if prop else "string"

    def rules_for(self, class_code: str) -> list[_Rule]:
        """이 분류(또는 그 상위 분류)가 규칙의 한쪽인 규칙마다 반대쪽 분류. 규칙 id순(뷰가 id순이다)."""
        out: list[_Rule] = []
        for rule in self.view.rules:
            if rule.type != RULE_TYPE:
                continue
            spec = _spec(rule.spec_json)
            if spec is None:
                continue
            with_class, blocking, match = spec
            for mine, other in ((rule.applies_to, with_class), (with_class, rule.applies_to)):
                if self.under(class_code, mine):
                    out.append(_Rule(rule.rule_id, other, blocking, match, rule.message))
        return out


def _spec(text: str) -> tuple[str, str, tuple[str, ...]] | None:
    """규칙의 spec_json에서 (with, blocking, match). 모양이 다르면 None(그 규칙은 건너뛴다)."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    with_class, blocking, match = data.get("with"), data.get("blocking"), data.get("match", [])
    if not isinstance(with_class, str) or not isinstance(blocking, str) or not isinstance(match, list):
        return None
    if not all(isinstance(m, str) for m in match):
        return None
    return with_class, blocking, tuple(match)


def _groups(onto: _Ontology, rules: Sequence[_Rule], family: ClassFamily | None) -> list[_Group]:
    """규칙마다 후보를 읽을 분류. 짝 분류를 말했으면(family) 그 분류와 겹치는 규칙만 남기고, 규칙의 분류보다 좁게 말하면 그 하위 분류만 읽는다."""
    out: list[_Group] = []
    for rule in rules:
        if family is None:
            codes = [rule.partner_class]
        else:
            codes = []
            for root in family.roots:
                if onto.under(root.code, rule.partner_class):
                    codes.append(root.code)  # 질문이 더 좁다(육각너트): 그 하위 분류만
                elif onto.under(rule.partner_class, root.code):
                    codes.append(rule.partner_class)  # 질문이 더 넓다(체결 부품): 규칙의 분류
        out.extend(_Group(rule, code) for code in dict.fromkeys(codes))
    return out


def _base_candidates(ctx: SkillContext, draft: Draft, class_code: str, conditions: Sequence[PartSearchCriterionIn]) -> None:
    """기준을 하나로 정하지 못했을 때 사용자가 품번으로 고를 수 있게 기준 후보 부품(앞쪽 한 쪽)을 표로 보인다. 읽지 못하면 표 없이 되묻는다."""
    try:
        if conditions:
            found = ctx.source.search_parts(PartSearchIn(class_code=class_code, criteria=list(conditions), size=page_size(ctx)))
        else:
            found = ctx.source.parts(q=None, class_code=class_code, page=1, size=page_size(ctx))
    except ChatSourceError as exc:
        if exc.code not in QUERY_REJECTED_CODES:
            raise
        return
    except ValidationError:
        return
    draft.table("기준 후보 부품", ["품번", "클래스"], [[item.part_no, item.class_label] for item in found.items], more=found.total > len(found.items))
    for item in found.items:
        draft.ref("part", item.part_no)


# ---------------------------------------------------------------- 판정


def _present(value: Scalar) -> Scalar:
    """값이 없으면(None·빈 문자열) None, 있으면 그대로."""
    return None if value is None or value == "" else value


def _same(a: Scalar, b: Scalar, datatype: str) -> bool:
    """속성 자료형을 따르는 값 같음. 수치는 값으로(0.5와 0.50), 그 밖은 문자열(개념은 코드)로 견준다."""
    if datatype == "decimal":
        try:
            return math.isclose(float(a), float(b), abs_tol=NUMBER_TOLERANCE)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return False
    return str(a) == str(b)


def judge(rule: _Rule, base: Mapping[str, Scalar], other: Mapping[str, Scalar], datatype_of: Mapping[str, str]) -> _Verdict:
    """두 부품의 값(속성 코드 → 값)을 규칙으로 견준다. mates_with.judge와 같은 의미이고 순서는 판정에 영향이 없다."""
    kind = datatype_of.get
    a, b = _present(base.get(rule.blocking)), _present(other.get(rule.blocking))
    if a is None or b is None:
        return _Verdict("unknown", (rule.blocking,))
    if not _same(a, b, kind(rule.blocking, "string")):
        return _Verdict("unrelated")
    pairs = [(p, _present(base.get(p)), _present(other.get(p))) for p in rule.match]
    differ = tuple(p for p, x, y in pairs if x is not None and y is not None and not _same(x, y, kind(p, "string")))
    if differ:
        return _Verdict("mismatch", differ)
    missing = tuple(p for p, x, y in pairs if x is None or y is None)
    return _Verdict("unknown", missing) if missing else _Verdict("fits")


def _judge_group(ctx: SkillContext, onto: _Ontology, base: _Base, group: _Group, registered: int) -> _Judged:
    """묶음 하나: 후보(blocking 값이 같은 부품)를 읽어 판정한다."""
    rule = group.rule
    judged = _Judged(group, onto.label(group.search_code), registered)
    if registered == 0:
        return judged
    blocking = base.values.get(rule.blocking)
    if blocking is None:
        judged.skipped = f"기준에 {onto.prop_label(rule.blocking)} 값이 없어 후보를 찾을 수 없어요"
        return judged
    part_nos, judged.total = _candidates(ctx, group, str(blocking))
    judged.scanned = len(part_nos)
    judged.views = read_parts(ctx, part_nos)
    datatypes = {key: onto.datatype(key) for key in rule.props}
    for part_no in sorted(part_nos):
        view = judged.views.get(part_no)
        if view is None:
            continue
        verdict = judge(rule, base.values, {v.prop_key: v.value for v in view.values}, datatypes)
        if verdict.verdict == "fits":
            judged.fits.append(part_no)
        elif verdict.verdict == "mismatch":
            judged.mismatch.append((part_no, verdict.props))
        elif verdict.verdict == "unknown":
            judged.unknown.append((part_no, verdict.props))
    return judged


def _candidates(ctx: SkillContext, group: _Group, blocking_value: str) -> tuple[list[str], int]:
    """상대 분류에서 blocking 속성이 같은 부품의 품번(앞쪽 mates_scan_parts건까지)과 전체 수. 검색 쪽 크기만큼 쪽을 넘겨 읽는다."""
    cap = ctx.mates_scan_parts or ctx.filter_scan_rows or ctx.max_rows
    size = page_size(ctx)
    found: list[str] = []
    total = 0
    page_no = 1
    while len(found) < cap:
        try:
            body = PartSearchIn(class_code=group.search_code, page=page_no, size=size, criteria=[
                EqualsCriterionIn(kind="equals", prop_key=group.rule.blocking, value=blocking_value)])
            page = ctx.source.search_parts(body)
        except ValidationError:
            raise _Rejected("기준 값이 너무 길어 후보를 찾지 못했어요.") from None
        except ChatSourceError as exc:
            if exc.code not in QUERY_REJECTED_CODES:
                raise
            raise _Rejected(f"클래스 '{group.search_code}'에서 후보를 읽지 못했어요. {exc.message}") from exc
        total = page.total
        found.extend(hit.part_no for hit in page.items)
        if not page.items or len(found) >= total:
            break
        page_no += 1
    return found[:cap], total


# ---------------------------------------------------------------- 답


def _show(onto: _Ontology, key: str, value: Scalar) -> str:
    """기준 값의 표시. 값이 없으면 '값 없음', 수치는 기준 단위를 붙이고 개념은 이름으로 낸다."""
    value = _present(value)
    if value is None:
        return NO_VALUE
    prop = onto.props.get(key)
    if prop is not None and prop.datatype == "decimal" and isinstance(value, (int, float)):
        return unit_str(f"{value:g}", prop.canonical_unit)
    if prop is not None and prop.scheme:
        return onto.concepts.get((prop.scheme, str(value)), str(value))
    return str(value)


def _base_values_text(onto: _Ontology, base: _Base, keys: Sequence[str]) -> str:
    return SEPARATOR.join(f"{onto.prop_label(key)} {_show(onto, key, base.values.get(key))}" for key in keys)


def _base_text(onto: _Ontology, base: _Base, keys: Sequence[str]) -> str:
    """답 문장에서 기준을 부르는 말: '{품번}({클래스})' 또는 '{클래스}({규격})'."""
    if base.part_no is not None:
        return f"{base.part_no}({base.class_label})"
    return f"{base.class_label}({_base_values_text(onto, base, keys)})"


def _rule_text(onto: _Ontology, rule: _Rule) -> str:
    """규칙을 읽는 문구: '나사 규격이 같고 피치도 같으면 맞아요'. 비교 속성은 규칙에서 읽은 것이다."""
    blocking = onto.prop_label(rule.blocking)
    same = f"{blocking}{particle(blocking, '이', '가')} 같"
    if not rule.match:
        return f"{same}으면 맞아요"
    return f"{same}고 {KEY_JOINER.join(onto.prop_label(p) for p in rule.match)}도 같으면 맞아요"


def _props_text(onto: _Ontology, props: Sequence[str]) -> str:
    return KEY_JOINER.join(onto.prop_label(p) for p in props)


def _preview(nos: Sequence[str], limit: int, total: int) -> str:
    """'P-1 · P-2 · 외 N건'. 앞쪽 limit건만 적고 남은 수를 센다."""
    shown = list(nos[:limit])
    rest = total - len(shown)
    text = SEPARATOR.join(shown)
    return f"{text}{SEPARATOR}외 {rest}건" if rest > 0 and text else text


def _pairs_preview(onto: _Ontology, pairs: Sequence[tuple[str, tuple[str, ...]]], limit: int) -> str:
    shown = [f"{no}({_props_text(onto, props)})" for no, props in pairs[:limit]]
    rest = len(pairs) - len(shown)
    text = SEPARATOR.join(shown)
    return f"{text}{SEPARATOR}외 {rest}건" if rest > 0 else text


def _empty_reason(onto: _Ontology, base: _Base, keys: Sequence[str], judged: Sequence[_Judged]) -> str:
    """맞는 부품이 하나도 없을 때의 문장: 없는 이유를 분류마다 코드 문장으로 붙인다."""
    labels = KEY_JOINER.join(dict.fromkeys(j.label for j in judged))
    lines = [f"{_base_text(onto, base, keys)}에 맞는 {labels}{particle(labels, '이', '가')} 아직 등록돼 있지 않아요."]
    lines.extend(_group_note(onto, j) for j in judged)
    return " ".join(lines)


def _group_note(onto: _Ontology, j: _Judged) -> str:
    """맞는 부품이 없는 분류 하나의 이유 한 문장(등록 부품 없음·기준 값 없음·같은 규격 없음·어긋남·알 수 없음)."""
    blocking = onto.prop_label(j.group.rule.blocking)
    if j.registered == 0:
        return f"{j.label}{particle(j.label, '은', '는')} 등록된 부품이 없어요."
    if j.skipped:
        return f"{j.label}: {j.skipped}."
    if j.total == 0:
        return f"{blocking}{particle(blocking, '이', '가')} 같은 {j.label}{particle(j.label, '이', '가')} 없어요."
    return _judged_note(onto, j)


def _judged_note(onto: _Ontology, j: _Judged) -> str:
    """후보는 있었지만 맞지 않은 이유(어긋남·알 수 없음·일부만 판정)."""
    blocking = onto.prop_label(j.group.rule.blocking)
    parts = [f"{blocking}{particle(blocking, '이', '가')} 같은 {j.label} {j.total}건을 살펴봤어요"]
    if j.mismatch:
        reasons = KEY_JOINER.join(dict.fromkeys(onto.prop_label(p) for _, props in j.mismatch for p in props))
        parts.append(f"{len(j.mismatch)}건은 {reasons} 값이 달라 맞지 않아요")
    if j.unknown:
        reasons = KEY_JOINER.join(dict.fromkeys(onto.prop_label(p) for _, props in j.unknown for p in props))
        parts.append(f"{len(j.unknown)}건은 {reasons} 값이 없어 맞는지 알 수 없어요")
    if j.partial:
        parts.append(f"앞쪽 {j.scanned}건만 판정했어요")
    return f"{j.label}: " + ", ".join(parts) + "."


def _answer(draft: Draft, ctx: SkillContext, onto: _Ontology, base: _Base, judged: Sequence[_Judged], args: PartMatesArgs) -> SkillResult:
    keys = list(dict.fromkeys(key for j in judged for key in j.group.rule.props))
    total_fits = sum(len(j.fits) for j in judged)
    if total_fits == 0:
        return draft.finish("empty", _empty_reason(onto, base, keys, judged))
    cap = ctx.mates_max_shown or ctx.max_rows
    with_fits = sum(1 for j in judged if j.fits)
    shown_cap = max(1, min(args.limit or cap, cap, ctx.max_rows // with_fits))  # 표 행 상한 안에서 분류에 나눈다(상세 양식의 항목이 표 값에 모두 있게)
    rules_sid = draft.add_source("ontology", "mates_with", "짝 규칙")
    _facts(draft, ctx, onto, base, keys, judged, shown_cap, rules_sid)
    shown = _table(draft, onto, judged, shown_cap)
    _problem_tables(draft, onto, base, judged, shown_cap)
    if base.part_no is not None:
        draft.ref("part", base.part_no)
    for no in shown:
        draft.ref("part", no)
    single = len(judged) == 1
    linked_exact = _link_parts(draft, shown, {"class": judged[0].group.search_code} if single else None)  # 분류 목록은 맞는 부품만 담지 못한다
    counts = SEPARATOR.join(f"{j.label} {len(j.fits)}건" for j in judged)
    return draft.finish(headline=f"{_base_text(onto, base, keys)}에 맞는 부품은 {counts}이에요.", exact_link=linked_exact and total_fits == 1,
                        detail=_detail(onto, base, judged, shown_cap))


def _facts(draft: Draft, ctx: SkillContext, onto: _Ontology, base: _Base, keys: Sequence[str], judged: Sequence[_Judged], shown_cap: int,
           rules_sid: str) -> None:
    preview = ctx.preview_rows or ctx.max_rows
    if base.part_no is not None:
        draft.fact("기준 부품", f"{base.part_no} ({base.class_label})")
    else:
        draft.fact("기준 클래스", base.class_label)
        draft.fact("기준 부품 수", base.count)
    draft.fact("기준 값", _base_values_text(onto, base, keys))
    for j in judged:
        rule = j.group.rule
        draft.fact(f"{j.label} 짝 규칙", _rule_text(onto, rule), rules_sid)
        if rule.message:
            draft.fact(f"{j.label} 짝 규칙 설명", rule.message, rules_sid)
        draft.fact(f"{j.label} 맞는 부품 수", len(j.fits))
        if j.registered == 0:
            draft.fact(f"{j.label} 등록 부품 수", 0)
            continue
        if j.skipped:
            draft.fact(f"{j.label} 판정하지 못한 이유", j.skipped)
            continue
        draft.fact(f"{onto.prop_label(rule.blocking)} 같은 {j.label} 수", j.total)
        if j.partial:
            draft.fact(f"{j.label} 판정한 부품 수", j.scanned)
        if j.fits:
            draft.fact(f"맞는 {j.label}", _preview(j.fits, min(preview, shown_cap), len(j.fits)))
        if j.mismatch:
            draft.fact(f"{j.label} 어긋난 부품 수", len(j.mismatch))
            draft.fact(f"{j.label} 어긋난 부품", _pairs_preview(onto, j.mismatch, preview))
        if j.unknown:
            draft.fact(f"{j.label} 알 수 없는 부품 수", len(j.unknown))
            draft.fact(f"{j.label} 알 수 없는 부품", _pairs_preview(onto, j.unknown, preview))
    draft.fact("온톨로지 버전", onto.view.version, rules_sid)


def _table(draft: Draft, onto: _Ontology, judged: Sequence[_Judged], shown_cap: int) -> list[str]:
    """맞는 부품 표(분류마다 shown_cap건까지). 보인 품번을 돌려준다."""
    rows: list[list[str]] = []
    shown: list[str] = []
    more = False
    for j in judged:
        more = more or j.partial or len(j.fits) > shown_cap
        for no in j.fits[:shown_cap]:
            view = j.views[no]
            by_key = {v.prop_key: v for v in view.values}
            rows.append([no, j.label, view.class_label, SEPARATOR.join(_labelled(by_key, k, onto) for k in j.group.rule.props),
                         SEPARATOR.join(f"{v.label} {v.display}" for v in _key_values(onto, view, j.group.rule.props, by_key)) or "-"])
            shown.append(no)
    draft.table("맞는 부품", ["품번", "분류", "클래스", "맞춘 속성", "핵심 속성"], rows, more=more)
    return shown


def _labelled(by_key: Mapping[str, PartValueView], key: str, onto: _Ontology) -> str:
    value = by_key.get(key)
    return f"{onto.prop_label(key)} {value.display if value else NO_VALUE}"


def _key_values(onto: _Ontology, view: PartView, rule_props: Sequence[str], by_key: Mapping[str, PartValueView]) -> list[PartValueView]:
    """그 부품 클래스의 핵심 속성 중 규칙 속성이 아닌 값(스키마 뷰의 key_properties 순서)."""
    node = onto.classes.get(view.class_code)
    keys = [k.prop for k in node.key_properties] if node else []
    return [by_key[k] for k in keys if k in by_key and k not in rule_props]


# ---------------------------------------------------------------- 상세 양식(KAN-130 S9, docs/changes/KAN-130-S9-form.md)


def _displays(view: PartView) -> dict[str, str]:
    """부품의 속성 코드 → 표시 값(서버가 만든 display)."""
    return {v.prop_key: v.display for v in view.values}


def _value_text(value: PartValueView) -> str:
    """부품 값 하나를 설명 줄에 놓는 말. 수치는 속성 이름을 붙이고('내경 21 mm') 그 밖은 값만('M20', 'SS400')이다. 단위는 display에 있다."""
    return labelled(value.label, value.display) if value.datatype == "decimal" else value.display


def _values_text(onto: _Ontology, view: PartView, rule_props: Sequence[str]) -> list[str]:
    """설명 줄의 값들: 규칙 속성(규칙의 순서) 다음에 그 클래스의 핵심 속성(스키마 뷰 순서). 값이 없는 속성은 뺀다(채우지 않는다)."""
    by_key = {v.prop_key: v for v in view.values}
    chosen = [by_key[k] for k in rule_props if k in by_key]
    chosen.extend(_key_values(onto, view, rule_props, by_key))
    return [_value_text(v) for v in chosen]


def _describe(onto: _Ontology, view: PartView, rule_props: Sequence[str]) -> str:
    """부품 설명 한 줄: `평와셔 · M20 · 내경 21 mm · …`(분류 라벨 + 규칙 속성 값 + 핵심 속성 값)."""
    return describe([view.class_label, *_values_text(onto, view, rule_props)])


def _compare_text(onto: _Ontology, rule: _Rule, mine: Mapping[str, str], other: Mapping[str, str]) -> str:
    """실제 비교 값: `나사 규격 M8 = M8, 피치 1.25 mm = 1.25 mm`. 비교 속성이 하나뿐인 규칙은 다른 속성을 비교하지 않는다고 덧붙인다."""
    text = ", ".join(f"{onto.prop_label(k)} {mine.get(k, NO_VALUE)} = {other.get(k, NO_VALUE)}" for k in rule.props)
    return text if rule.match else f"{text} (이 규칙은 {onto.prop_label(rule.blocking)}만 비교해요)"


def _rule_line(onto: _Ontology, rule: _Rule) -> str:
    """규칙의 사람 말(message). 비었으면 비교 속성 이름으로 만든 문장."""
    return f"규칙: {rule.message or _rule_text(onto, rule)}"


def _detail(onto: _Ontology, base: _Base, judged: Sequence[_Judged], cap: int) -> list[str]:
    """기준 부품(또는 규격)이 있는 모드의 상세 양식: 분류별 맞는 부품 → 짝인 이유 → 어긋난 부품 → 알 수 없는 부품.
    덜 중요한 섹션이 뒤라서 상한(answer_detail_max_chars)을 넘으면 뒤부터 빠진다."""
    blocks = [_fit_section(onto, j, cap) for j in judged if j.fits]
    blocks.append(_reason_section(onto, base, judged))
    blocks.append(_mismatch_section(onto, base, judged, cap))
    blocks.append(_unknown_section(onto, judged, cap))
    return [b for b in blocks if b]


def _fit_section(onto: _Ontology, j: _Judged, cap: int) -> str:
    """`■ 와셔 (2건)` + 맞는 부품(품번 줄, 설명 줄)을 cap건까지 + `외 N건`."""
    lines = [item(no, _describe(onto, j.views[no], j.group.rule.props)) for no in j.fits[:cap]]
    if len(j.fits) > cap:
        lines.append(more(len(j.fits) - cap))
    if j.partial:
        lines.append(f"후보 {j.total}건 중 앞쪽 {j.scanned}건만 판정했어요")
    return section(count_title(j.label, len(j.fits)), lines)


def _reason_section(onto: _Ontology, base: _Base, judged: Sequence[_Judged]) -> str:
    """`■ 짝인 이유`: 규칙의 사람 말과 실제 비교 값(분류마다). 맞는 부품이 없는 분류는 그 이유 한 문장."""
    lines: list[str] = []
    seen: set[str] = set()
    for j in judged:
        rule = j.group.rule
        if not j.fits:
            lines.append(_group_note(onto, j))
            continue
        if rule.rule_id not in seen:
            seen.add(rule.rule_id)
            lines.append(_rule_line(onto, rule))
        mine = {k: _show(onto, k, base.values.get(k)) for k in rule.props}
        lines.append(f"{j.label}: {_compare_text(onto, rule, mine, _displays(j.views[j.fits[0]]))}")
    return section("짝인 이유", bullets(lines))


def _mismatch_texts(onto: _Ontology, base: _Base, view: PartView, props: Sequence[str]) -> list[str]:
    """어긋난 속성마다 `피치가 달라요 (1 mm, 기준 1.25 mm)`."""
    by = _displays(view)
    return [f"{onto.prop_label(p)}{particle(onto.prop_label(p), '이', '가')} 달라요 ({by.get(p, NO_VALUE)}, 기준 {_show(onto, p, base.values.get(p))})"
            for p in props]


def _mismatch_section(onto: _Ontology, base: _Base, judged: Sequence[_Judged], cap: int) -> str:
    """`■ 어긋난 부품 (N건)`: 호칭은 같은데 규칙 속성의 값이 다른 부품과 어느 속성이 달라서인지."""
    total = sum(len(j.mismatch) for j in judged)
    lines = [item(no, describe([j.views[no].class_label, *_mismatch_texts(onto, base, j.views[no], props)]))
             for j in judged for no, props in j.mismatch[:cap]]
    shown = sum(min(len(j.mismatch), cap) for j in judged)
    if total > shown:
        lines.append(more(total - shown))
    return section(count_title("어긋난 부품", total), lines)


def _unknown_section(onto: _Ontology, judged: Sequence[_Judged], cap: int) -> str:
    """`■ 알 수 없는 부품 (N건)`: 규칙 속성의 값이 없어 맞는지 알 수 없는 부품을 한 줄씩(추측해 맞다고 하지 않는다)."""
    total = sum(len(j.unknown) for j in judged)
    lines = [f"{no}({j.views[no].class_label}): {_props_text(onto, props)} 값이 없어 맞는지 알 수 없어요"
             for j in judged for no, props in j.unknown[:cap]]
    shown = sum(min(len(j.unknown), cap) for j in judged)
    body = bullets(lines)
    if total > shown:
        body.append(more(total - shown))
    return section(count_title("알 수 없는 부품", total), body)


def _problem_tables(draft: Draft, onto: _Ontology, base: _Base, judged: Sequence[_Judged], cap: int) -> None:
    """상세 양식의 '어긋난 부품'·'알 수 없는 부품'에 나오는 값이 모두 표에도 있게 한다(값 대조와 근거 시험이 표를 본다)."""
    mismatched = [[no, j.label, _props_text(onto, props), ", ".join(_displays(j.views[no]).get(p, NO_VALUE) for p in props),
                   ", ".join(_show(onto, p, base.values.get(p)) for p in props)] for j in judged for no, props in j.mismatch[:cap]]
    if mismatched:
        draft.table("어긋난 부품", ["품번", "분류", "달라진 속성", "값", "기준 값"], mismatched, more=any(len(j.mismatch) > cap for j in judged))
    unknown = [[no, j.label, _props_text(onto, props)] for j in judged for no, props in j.unknown[:cap]]
    if unknown:
        draft.table("알 수 없는 부품", ["품번", "분류", "값이 없는 속성"], unknown, more=any(len(j.unknown) > cap for j in judged))


# ---------------------------------------------------------------- 개관: 기준 부품 없이 짝이 있는 규격을 훑는다(KAN-130 S9)


@dataclass
class _Side:
    """규격 하나에서 상대 분류 한 쪽의 판정: 기준 쪽 부품과 짝인 부품(품번순)과 그 값, 읽은 후보 수."""

    group: _Group
    label: str
    fits: list[str]
    views: dict[str, PartView]
    total: int
    scanned: int
    example: tuple[str, str] | None  # 짝인 (기준 쪽 품번, 상대 쪽 품번) 한 쌍: '짝인 이유'의 실제 비교 값을 여기서 읽는다


@dataclass
class _Spec:
    """양쪽 분류에 모두 등록된 규격(blocking 값) 하나."""

    key: str
    value: Scalar
    shown: str
    anchor_fits: list[str]  # 어느 상대 분류와든 짝이 있는 기준 쪽 부품(예시 쌍의 부품이 앞)
    anchor_views: dict[str, PartView]
    anchor_total: int
    anchor_scanned: int
    sides: list[_Side]

    @property
    def mated(self) -> bool:
        return any(side.fits for side in self.sides)


def _norm(value: Scalar, datatype: str) -> str:
    """두 분류의 blocking 값이 같은지 견주는 열쇠. 수치는 값으로(0.5와 0.50), 그 밖은 글자 그대로."""
    if datatype == "decimal":
        try:
            return f"{float(value):g}"  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return str(value)
    return str(value)


def _read_counts(ctx: SkillContext, class_code: str, key: str) -> PartValueCounts:
    try:
        return ctx.source.part_value_counts(class_code, key, [])
    except ChatSourceError as exc:
        if exc.code not in QUERY_REJECTED_CODES:
            raise
        raise _Rejected(f"클래스 '{class_code}'에서 값을 읽지 못했어요. {exc.message}") from exc


def _common_specs(ctx: SkillContext, onto: _Ontology, anchor: _Anchor, live: Sequence[_Group]) -> dict[tuple[str, str], Scalar]:
    """기준 분류와 상대 분류 양쪽에 등록된 blocking 값(기준 쪽 부품 수 내림차순). 키는 (속성 코드, 견줌 열쇠)."""
    anchor_counts = {key: _read_counts(ctx, anchor.code, key) for key in dict.fromkeys(g.rule.blocking for g in live)}
    specs: dict[tuple[str, str], Scalar] = {}
    for group in live:
        key = group.rule.blocking
        datatype = onto.datatype(key)
        theirs = {_norm(c.value, datatype) for c in _read_counts(ctx, group.search_code, key).counts if _present(c.value) is not None}
        for count in anchor_counts[key].counts:
            if _present(count.value) is not None and _norm(count.value, datatype) in theirs:
                specs.setdefault((key, _norm(count.value, datatype)), count.value)
    return specs


def _examine(ctx: SkillContext, onto: _Ontology, anchor: _Anchor, live: Sequence[_Group], key: str, value: Scalar) -> _Spec:
    """규격 하나를 읽어 판정한다: 기준 쪽 후보와 상대 쪽 후보(각각 앞쪽 mates_scan_parts건까지)를 짝 규칙으로 견준다."""
    groups = [g for g in live if g.rule.blocking == key]
    a_nos, a_total = _candidates(ctx, _Group(groups[0].rule, anchor.code), str(value))
    a_views = read_parts(ctx, a_nos)
    a_values = {no: {v.prop_key: v.value for v in view.values} for no, view in a_views.items()}
    mated: list[str] = []
    sides: list[_Side] = []
    for group in groups:
        p_nos, p_total = _candidates(ctx, group, str(value))
        p_views = read_parts(ctx, p_nos)
        datatypes = {k: onto.datatype(k) for k in group.rule.props}
        fits: list[str] = []
        example: tuple[str, str] | None = None
        for p_no in sorted(p_nos):
            view = p_views.get(p_no)
            if view is None:
                continue
            p_values = {v.prop_key: v.value for v in view.values}
            partners = [a for a in sorted(a_values) if judge(group.rule, a_values[a], p_values, datatypes).verdict == "fits"]
            if partners:
                fits.append(p_no)
                mated.extend(partners)
                example = example or (partners[0], p_no)
        sides.append(_Side(group, onto.label(group.search_code), fits, p_views, p_total, len(p_nos), example))
    first = [s.example[0] for s in sides if s.example]
    anchor_fits = list(dict.fromkeys([*first, *sorted(set(mated))]))
    return _Spec(key, value, _show(onto, key, value), anchor_fits, a_views, a_total, len(a_nos), sides)


def _spec_title(onto: _Ontology, spec: _Spec, several_keys: bool) -> str:
    """규격 이름(표·짝인 이유가 쓴다). 규칙의 비교 속성(blocking)이 둘 이상이면 속성 이름을 붙인다."""
    return labelled(onto.prop_label(spec.key), spec.shown) if several_keys else spec.shown


def _overview_empty(onto: _Ontology, groups: Sequence[_Group], counts: Mapping[str, int], note: str) -> str:
    """개관에서 짝이 없을 때의 문장: 어느 분류가 등록돼 있지 않은지와 이유."""
    unregistered = [onto.label(g.search_code) for g in groups if counts.get(g.search_code, 0) == 0]
    lines = [note]
    lines.extend(f"{label}{particle(label, '은', '는')} 등록된 부품이 없어요." for label in dict.fromkeys(unregistered))
    return " ".join(lines)


def _overview(draft: Draft, ctx: SkillContext, onto: _Ontology, anchor: _Anchor, groups: Sequence[_Group], counts: Mapping[str, int],
              args: PartMatesArgs) -> SkillResult:
    """기준 부품 없이 짝을 물었을 때(term만 있고 규칙 속성 값이 여럿): 양쪽에 등록된 규격 중 짝이 있는 규격만 분류별 섹션(규격 순 항목)으로 보인다.
    읽는 양은 규격 수(mates_overview_specs)와 규격마다 후보 수(mates_scan_parts)가 묶는다. 판정은 기준 모드와 같은 코드(judge)다."""
    shown_cap = ctx.mates_max_shown or ctx.max_rows
    spec_cap = min(ctx.mates_overview_specs or shown_cap, shown_cap)
    item_cap = min(args.limit or ctx.mates_overview_items or shown_cap, shown_cap)
    live = [g for g in groups if counts.get(g.search_code, 0) > 0]
    labels = KEY_JOINER.join(dict.fromkeys(onto.label(g.search_code) for g in groups))
    with_ = particle(anchor.label, "과", "와")
    if not live:
        return draft.finish("empty", _overview_empty(onto, groups, counts, f"등록된 {anchor.label}{with_} 맞는 {labels}{particle(labels, '이', '가')} 아직 등록돼 있지 않아요."))
    specs = _common_specs(ctx, onto, anchor, live)
    keys = KEY_JOINER.join(dict.fromkeys(onto.prop_label(g.rule.blocking) for g in live))
    if not specs:
        note = f"{anchor.label}{with_} {labels}에 {keys} 값이 같은 부품이 아직 없어요."
        return draft.finish("empty", _overview_empty(onto, groups, counts, note))
    examined = [_examine(ctx, onto, anchor, live, key, value) for (key, _), value in list(specs.items())[:spec_cap]]
    rows = [spec for spec in examined if spec.mated]
    if not rows:
        note = f"{keys} 값이 같은 {anchor.label}{with_} {labels}는 {len(examined)}개 규격에 있지만, 규칙을 모두 만족하는 짝은 없어요."
        return draft.finish("empty", _overview_empty(onto, groups, counts, note))
    return _overview_found(draft, ctx, onto, anchor, live, specs, rows, item_cap, len(examined))


def _overview_found(draft: Draft, ctx: SkillContext, onto: _Ontology, anchor: _Anchor, live: Sequence[_Group],
                    specs: Mapping[tuple[str, str], Scalar], rows: Sequence[_Spec], item_cap: int, examined: int) -> SkillResult:
    """개관의 found 결과: 사실·표(값 대조가 쓴다)와 분류별 섹션·'짝인 이유'(상세 양식)."""
    classes = 1 + len({side.group.search_code for spec in rows for side in spec.sides if side.fits})
    item_cap = max(1, min(item_cap, ctx.max_rows // (len(rows) * classes)))  # 표 행 상한 안에서(상세 양식의 항목이 표 값에 모두 있게)
    several = len({spec.key for spec in rows}) > 1
    rules_sid = draft.add_source("ontology", "mates_with", "짝 규칙")
    draft.fact("기준 클래스", anchor.label)
    draft.fact("양쪽에 등록된 규격 수", len(specs))
    draft.fact("살펴본 규격 수", examined)
    draft.fact("분류마다 보이는 부품 수", item_cap)
    for g in live:
        draft.fact(f"{onto.label(g.search_code)} 짝 규칙", _rule_text(onto, g.rule), rules_sid)
        if g.rule.message:
            draft.fact(f"{onto.label(g.search_code)} 짝 규칙 설명", g.rule.message, rules_sid)
    table_rows: list[list[str]] = []
    shown: list[str] = []
    by_class: dict[str, _ClassBlock] = {anchor.label: _ClassBlock(anchor.label)}  # 기준 분류가 앞, 상대 분류가 뒤(처음 나온 순서)
    cut = False
    for spec in rows:
        title = _spec_title(onto, spec, several)
        props = tuple(dict.fromkeys(p for side in spec.sides for p in side.group.rule.props))
        draft.fact(f"{title} 맞는 {anchor.label} 수", len(spec.anchor_fits))
        by_class[anchor.label].add(onto, title, [(no, spec.anchor_views[no]) for no in spec.anchor_fits], props, item_cap, table_rows, shown)
        for side in (s for s in spec.sides if s.fits):
            draft.fact(f"{title} 맞는 {side.label} 수", len(side.fits))
            block = by_class.setdefault(side.label, _ClassBlock(side.label))
            block.add(onto, title, [(no, side.views[no]) for no in side.fits], side.group.rule.props, item_cap, table_rows, shown)
        cut = cut or len(spec.anchor_fits) > item_cap or any(len(s.fits) > item_cap for s in spec.sides)
    blocks = [block.section(draft) for block in by_class.values() if block.total]
    draft.fact("온톨로지 버전", onto.view.version, rules_sid)
    draft.table("규격별 짝 부품", ["규격", "분류", "품번", "클래스", "속성"], table_rows, more=cut)
    blocks.append(_overview_reasons(onto, rows, several, len(specs), examined))
    for no in shown:
        draft.ref("part", no)
    _link_parts(draft, shown, None)
    partners = KEY_JOINER.join(dict.fromkeys(side.label for spec in rows for side in spec.sides if side.fits))
    headline = f"{anchor.label}{particle(anchor.label, '과', '와')} {partners}의 짝이 있는 규격을 {len(rows)}개 찾았어요."
    return draft.finish(headline=headline, exact_link=False, detail=[b for b in blocks if b])


@dataclass
class _ClassBlock:
    """개관의 분류 섹션 하나(`■ 와셔 (3건)`): 규격 순으로 쌓은 항목 줄과 전체·보인 건수."""

    label: str
    lines: list[str] = field(default_factory=list)
    total: int = 0
    shown: int = 0

    def add(self, onto: _Ontology, title: str, parts: Sequence[tuple[str, PartView]], props: Sequence[str], cap: int,
            table_rows: list[list[str]], shown: list[str]) -> None:
        """한 규격의 부품을 cap건까지 항목(품번 줄 + 설명 줄)으로 쌓는다. 보인 부품은 표 행과 품번 목록에도 쌓는다. 규격은 설명 줄 맨 앞(규칙 속성 값)에 보인다."""
        self.total += len(parts)
        for no, view in parts[:cap]:
            self.lines.append(item(no, _describe(onto, view, props)))
            table_rows.append([title, self.label, no, view.class_label, describe(_values_text(onto, view, props))])
            shown.append(no)
            self.shown += 1

    def section(self, draft: Draft) -> str:
        """`■ 와셔 (3건)` + 항목들 + `외 N건`(N = 전체 − 보인 수). 건수는 사실에도 싣는다(양식의 값이 사실에 모두 있게)."""
        draft.fact(f"맞는 {self.label} 전체 수", self.total)
        draft.fact(f"보인 {self.label} 수", self.shown)
        rest = self.total - self.shown
        return section(count_title(self.label, self.total), [*self.lines, *([more(rest)] if rest > 0 else [])])


def _overview_reasons(onto: _Ontology, rows: Sequence[_Spec], several: bool, common: int, examined: int) -> str:
    """개관의 `■ 짝인 이유`: 규칙의 사람 말(규칙마다 한 번)과 규격·분류마다 실제 비교 값, 읽기 한도 안내."""
    lines: list[str] = []
    seen: set[str] = set()
    for spec in rows:
        for side in (s for s in spec.sides if s.fits):
            rule = side.group.rule
            if rule.rule_id not in seen:
                seen.add(rule.rule_id)
                lines.append(_rule_line(onto, rule))
    for spec in rows:
        title = _spec_title(onto, spec, several)
        for side in (s for s in spec.sides if s.example):
            mine_no, other_no = side.example  # type: ignore[misc]
            compare = _compare_text(onto, side.group.rule, _displays(spec.anchor_views[mine_no]), _displays(side.views[other_no]))
            lines.append(f"{title} · {side.label}: {compare}")
    if common > examined:
        lines.append(f"양쪽에 등록된 규격 {common}개 중 앞쪽 {examined}개만 살펴봤어요")
    if any(spec.anchor_total > spec.anchor_scanned or any(s.total > s.scanned for s in spec.sides) for spec in rows):
        lines.append("일부 규격은 부품이 많아 앞쪽만 판정했어요")
    return section("짝인 이유", bullets(lines))


__all__ = ["PartMatesSkill", "judge"]
