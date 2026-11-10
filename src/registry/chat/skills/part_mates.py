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
from registry.chat.korean import particle
from registry.chat.settings import MATES_LIMIT_SCHEMA_MAX
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.classfamily import ClassFamily, label_limit, match_family
from registry.chat.skills.common import Draft, ReadSkill, flatten_classes, page_size, unit_str
from registry.chat.skills.part_insight import read_parts
from registry.chat.skills.part_stats import _criterion, _resolve_criteria
from registry.chat.skills.part_stats import _QueryRejected as _StatsRejected
from registry.chat.skills.parts import QUERY_REJECTED_CODES, CriterionArg, _link_parts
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
        suggestion="M8 볼트에 맞는 너트는?", input_schema=PartMatesArgs, data_kinds=("part_master", "ontology"))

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
              args: PartMatesArgs) -> _Base | SkillResult:
        keys = list(dict.fromkeys(key for g in groups for key in g.rule.props))
        if anchor.part is not None:
            values = {v.prop_key: v.value for v in anchor.part.values}
            return _Base(anchor.code, anchor.label, {k: _present(values.get(k)) for k in keys}, anchor.part.part_no, 1)
        conditions = self._conditions(ctx, draft, args, anchor.code)
        if isinstance(conditions, SkillResult):
            return conditions
        return self._profile(ctx, draft, onto, anchor, keys, conditions)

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
                 conditions: Sequence[PartSearchCriterionIn]) -> _Base | SkillResult:
        """조건에 맞는 기준 클래스 부품들의 규칙 속성 값 분포로 기준 값을 정한다. 속성마다 값이 하나뿐일 때만 정해진다."""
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
                    out.append(_Rule(rule.rule_id, other, blocking, match))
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
    for j in judged:
        blocking = onto.prop_label(j.group.rule.blocking)
        if j.registered == 0:
            lines.append(f"{j.label}{particle(j.label, '은', '는')} 등록된 부품이 없어요.")
        elif j.skipped:
            lines.append(f"{j.label}: {j.skipped}.")
        elif j.total == 0:
            lines.append(f"{blocking}{particle(blocking, '이', '가')} 같은 {j.label}{particle(j.label, '이', '가')} 없어요.")
        else:
            lines.append(_judged_note(onto, j))
    return " ".join(lines)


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
    shown_cap = min(args.limit or cap, cap)
    rules_sid = draft.add_source("ontology", "mates_with", "짝 규칙")
    _facts(draft, ctx, onto, base, keys, judged, shown_cap, rules_sid)
    shown = _table(draft, onto, judged, shown_cap)
    if base.part_no is not None:
        draft.ref("part", base.part_no)
    for no in shown:
        draft.ref("part", no)
    single = len(judged) == 1
    linked_exact = _link_parts(draft, shown, {"class": judged[0].group.search_code} if single else None)  # 분류 목록은 맞는 부품만 담지 못한다
    counts = SEPARATOR.join(f"{j.label} {len(j.fits)}건" for j in judged)
    return draft.finish(headline=f"{_base_text(onto, base, keys)}에 맞는 부품은 {counts}이에요.", exact_link=linked_exact and total_fits == 1)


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


__all__ = ["PartMatesSkill", "judge"]
