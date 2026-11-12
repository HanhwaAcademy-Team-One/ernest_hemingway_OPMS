"""fit_check: 부품 한 개의 숫자 속성이 다른 값(다른 분류의 속성 또는 호출할 때 받는 문맥값)에 여유를 더한 것과 맞는가.
예: 볼트 길이 >= 홈 깊이 + 나사 끝 여유. 설계는 docs/changes/CR-NEXT-part-relation-rule.md.

`왼쪽 속성  연산자  (오른쪽 + margin.add)` 한 건을 판정한다.
- applies_to: 왼쪽 분류(하위 분류에도 적용된다), subject.prop: 왼쪽 속성(decimal)
- op: ge·gt·le·lt·eq. eq만 허용오차 tol을 쓴다(없으면 0). 기준(target)은 모든 연산자에서 오른쪽 + margin.add다
- against: 오른쪽. {class, prop}(다른 분류의 속성, 호출 때 그 부품의 값을 받는다) 또는 {context: 속성 키}(호출 때 받는 문맥값) 중 정확히 하나.
  문맥 키는 properties.yaml에 decimal+단위로 선언하되 어느 분류에도 붙이지 않아도 된다(lint W1이 제외한다)
- warn_within: 만족해도 여유가 이 값 이하면 조건부(선택)
품목 하나를 검증하는 규칙이 아니라 관계를 선언하는 규칙이다. 그래서 등록 검증(evaluate)에는 걸리지 않고(항상 이슈 없음) 컴파일러가
클래스의 rules에 넣지 않는다(DECLARATIVE). 승인 가능 여부·allowed_actions에는 쓰지 않는 참고 판정이다.

판정(FitJudgement.verdict, 여유 = 만족하는 쪽으로 남은 양):
- ge·gt: 여유 = 왼쪽 − 기준, le·lt: 여유 = 기준 − 왼쪽, eq: 여유 = tol − |왼쪽 − 기준|. ge·le·eq는 여유 >= 0, gt·lt는 여유 > 0이면 만족
- ok: 만족하고 여유 > warn_within(또는 warn_within 없음) / conditional: 만족하지만 여유 <= warn_within(thin_margin)
- no: 만족하지 못함(shortfall, 모자란 양은 gap의 음수) / unknown: 값이 비어 있음(추측해 채우지 않는다. 원칙 4)
- CAD 근사 치수(Operand.approximate)는 통과·실패로 단정하지 않는다: 통과·조건부는 conditional, 실패는 unknown으로 낮추고 approximate_value를 남긴다
값은 호출하는 쪽이 정규형(기준 단위, 지금은 mm)으로 바꿔 준다. 이 모듈은 단위를 바꾸지 않는다. 계산은 십진수(Decimal)로 해서
부동소수점 오차로 경계값(길이 18.0 = 16.0 + 2.0)이 흔들리지 않게 한다. 숫자는 시험용 가정이며 설계 기준이 아니다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from registry.ontology.rules.base import spec_of
from registry.ontology.spec import PropertySpec, RuleBase
from registry.state import Issue

if TYPE_CHECKING:
    from registry.ontology.compiled import CompiledOntology

TYPE = "fit_check"
DECLARATIVE = True  # 품목 하나를 검증하는 규칙이 아니다(컴파일러가 클래스의 rules에 넣지 않는다)

Op = Literal["ge", "gt", "le", "lt", "eq"]
OPS: tuple[Op, ...] = ("ge", "gt", "le", "lt", "eq")
Verdict = Literal["ok", "conditional", "no", "unknown"]
VERDICT_RANK: dict[Verdict, int] = {"ok": 0, "conditional": 1, "unknown": 2, "no": 3}  # 클수록 나쁘다. 전체 판정은 가장 나쁜 쪽
# 닫힌 이유 코드. 문장 틀은 registry.fit_text.REASON_TEXTS에 있고 모든 코드에 문장이 있음을 시험이 고정한다
ReasonCode = Literal["shortfall", "thin_margin", "value_missing", "value_unreadable", "approximate_value",
                     "unit_unconvertible", "no_rule"]
REASON_CODES: tuple[ReasonCode, ...] = ("shortfall", "thin_margin", "value_missing", "value_unreadable",
                                        "approximate_value", "unit_unconvertible", "no_rule")
Problem = Literal["missing", "unreadable", "unit_unconvertible"]
Side = Literal["left", "right"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class Subject(_Model):
    prop: str


class Against(_Model):
    """오른쪽. class+prop(다른 분류의 속성) 또는 context(호출 때 받는 값) 중 정확히 하나."""

    cls: str | None = Field(default=None, alias="class")
    prop: str | None = None
    context: str | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> Against:
        by_class = self.cls is not None or self.prop is not None
        if by_class and self.context is not None:
            raise ValueError("against는 class+prop과 context 중 하나만 쓴다")
        if by_class and (self.cls is None or self.prop is None):
            raise ValueError("against의 class와 prop은 함께 있어야 한다")
        if not by_class and self.context is None:
            raise ValueError("against에 class+prop 또는 context가 있어야 한다")
        return self

    @property
    def key(self) -> str:
        """오른쪽 속성 키(분류 기반이면 prop, 문맥 기반이면 context)."""
        key = self.prop if self.cls is not None else self.context
        assert key is not None
        return key


class Margin(_Model):
    add: float = Field(default=0.0, ge=0)  # 오른쪽에 더하는 여유(왼쪽·오른쪽 속성의 기준 단위와 같은 단위)


class Spec(RuleBase):
    type: Literal["fit_check"]
    subject: Subject
    op: Op
    against: Against
    margin: Margin = Field(default_factory=Margin)
    warn_within: float | None = Field(default=None, ge=0)
    tol: float | None = Field(default=None, ge=0)  # eq만

    @model_validator(mode="after")
    def _consistent(self) -> Spec:
        if self.tol is not None and self.op != "eq":
            raise ValueError("tol은 op가 eq일 때만 쓴다")
        return self


def props(spec: Spec) -> list[str]:
    """컴파일러가 속성 표에 있는지 보는 키. 문맥 키는 check가 따로 본다(어느 분류의 속성도 아니어도 된다)."""
    return [spec.subject.prop, *([spec.against.prop] if spec.against.cls is not None and spec.against.prop else [])]


def class_props(spec: Spec) -> dict[str, list[str]]:
    """왼쪽 분류는 subject.prop을, 분류 기반이면 오른쪽 분류는 against.prop을 유효 속성으로 가져야 한다. 같은 분류면 합친다."""
    need: dict[str, list[str]] = {spec.applies_to: [spec.subject.prop]}
    if spec.against.cls is not None and spec.against.prop is not None:
        need[spec.against.cls] = list(dict.fromkeys([*need.get(spec.against.cls, []), spec.against.prop]))
    return need


def other_classes(spec: Spec) -> list[str]:
    return [spec.against.cls] if spec.against.cls is not None else []


def context_props(spec: Spec) -> list[str]:
    """이 규칙이 문맥값으로 받는 속성 키(lint W1이 '어느 분류의 속성도 아니다' 경고에서 뺀다)."""
    return [spec.against.context] if spec.against.context is not None else []


def check(spec: Spec, properties: Mapping[str, PropertySpec]) -> list[str]:
    """두 속성이 decimal이고 기준 단위가 같다. 문맥 키는 properties.yaml에 decimal+단위로 선언돼 있다. 오류 문장 목록."""
    out: list[str] = []
    units: list[str] = []
    for name, key in (("subject", spec.subject.prop), ("against", spec.against.key)):
        prop = properties.get(key)
        if prop is None:
            if name == "against" and spec.against.context is not None:  # 분류 기반 속성은 컴파일러가 이미 '없다'고 알린다
                out.append(f"문맥 키 {key!r}이(가) properties.yaml에 없다")
        elif prop.datatype != "decimal":
            out.append(f"{key}은(는) decimal이어야 한다({prop.datatype})")
        elif prop.canonical_unit is None:
            out.append(f"{key}에 기준 단위(canonical_unit)가 없다")
        else:
            units.append(prop.canonical_unit)
    if len(units) == 2 and units[0] != units[1]:
        out.append(f"{spec.subject.prop}({units[0]})와(과) {spec.against.key}({units[1]})의 기준 단위가 다르다")
    return out


def check_snapshot(spec: Spec, snapshot: CompiledOntology) -> list[str]:
    """같은 (왼쪽 분류, 오른쪽, 속성 쌍)에 규칙이 둘 이상이면 어느 쪽을 따를지 정할 수 없다(mates_with의 '한 쌍에 규칙 하나')."""
    mine = _identity(spec)
    twins = sorted(rid for rid, rule in snapshot.rules.items()
                   if rule.type == TYPE and _identity(spec_of(rid, rule)) == mine)
    return [f"같은 비교({spec.applies_to}.{spec.subject.prop} ~ {spec.against.cls or '문맥'} {spec.against.key})를 하는 "
            f"규칙이 둘 이상이다({', '.join(twins)})"] if len(twins) > 1 else []


def _identity(spec: Any) -> tuple[str, str, str | None, str]:
    return spec.applies_to, spec.subject.prop, spec.against.cls, spec.against.key


def evaluate(spec: Spec, values: Mapping[str, Any]) -> list[Issue]:
    """등록 검증에서는 하지 않는다. 비교는 값 둘이 있어야 판단한다(judge)."""
    return []


# ---------------------------------------------------------------- 판정


@dataclass(frozen=True)
class Operand:
    """한쪽 값. value는 정규형(기준 단위) 숫자다. 없으면 problem이 이유(없음·읽을 수 없음·단위 변환 불가)다."""

    value: float | None = None
    approximate: bool = False  # CAD 근사 치수 등. 통과·실패로 단정하지 않는다
    problem: Problem = "missing"  # value가 None일 때만 쓴다


@dataclass(frozen=True)
class FitReason:
    code: ReasonCode
    prop: str | None = None  # 이유가 가리키는 속성 키(none이면 규칙 전체)
    side: Side | None = None
    left: float | None = None
    right: float | None = None
    required: float | None = None  # 기준(오른쪽 + 여유)
    gap: float | None = None  # 여유(만족하는 쪽으로 남은 양). 음수면 모자란 양


@dataclass(frozen=True)
class FitJudgement:
    verdict: Verdict
    reasons: tuple[FitReason, ...] = ()
    missing: tuple[str, ...] = ()  # unknown일 때 값이 비어 있는 속성 키
    left: float | None = None  # 읽은 값(비어 있으면 None). unknown이어도 있는 쪽 값은 남긴다
    right: float | None = None
    required: float | None = None
    gap: float | None = None


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def _slack(spec: Spec, left: Decimal, target: Decimal) -> Decimal:
    """만족하는 쪽으로 남은 양(여유)."""
    if spec.op in ("ge", "gt"):
        return left - target
    if spec.op in ("le", "lt"):
        return target - left
    return _dec(spec.tol or 0.0) - abs(left - target)


def _satisfied(spec: Spec, slack: Decimal) -> bool:
    return slack > 0 if spec.op in ("gt", "lt") else slack >= 0


def _unknown(spec: Spec, left: Operand, right: Operand) -> FitJudgement | None:
    sides: tuple[tuple[Side, Operand, str], ...] = (("left", left, spec.subject.prop), ("right", right, spec.against.key))
    code_of: dict[Problem, ReasonCode] = {"missing": "value_missing", "unreadable": "value_unreadable",
                                          "unit_unconvertible": "unit_unconvertible"}
    reasons = tuple(FitReason(code_of[o.problem], prop, side) for side, o, prop in sides if o.value is None)
    if not reasons:
        return None
    return FitJudgement("unknown", reasons, tuple(r.prop for r in reasons if r.prop), left=left.value, right=right.value)


def judge(spec: Spec, left: Operand, right: Operand) -> FitJudgement:
    """규칙 하나로 왼쪽·오른쪽 값을 견준다. 값이 비어 있으면 unknown, 그 밖에는 위 판정표를 따른다."""
    missing = _unknown(spec, left, right)
    if missing is not None:
        return missing
    assert left.value is not None and right.value is not None
    target = _dec(right.value) + _dec(spec.margin.add)
    slack = _slack(spec, _dec(left.value), target)
    numbers = {"left": left.value, "right": right.value, "required": float(target), "gap": float(slack)}
    reasons: list[FitReason] = []
    if not _satisfied(spec, slack):
        verdict: Verdict = "no"
        reasons.append(FitReason("shortfall", spec.subject.prop, "left", **numbers))
    elif spec.warn_within is not None and slack <= _dec(spec.warn_within):
        verdict = "conditional"
        reasons.append(FitReason("thin_margin", spec.subject.prop, "left", **numbers))
    else:
        verdict = "ok"
    approximate = [(side, prop) for side, operand, prop in (("left", left, spec.subject.prop), ("right", right, spec.against.key))
                   if operand.approximate]
    if approximate:  # 근사 치수는 통과·실패로 단정하지 않는다. 실패는 알 수 없음으로, 나머지는 조건부로 낮춘다
        verdict = "unknown" if verdict == "no" else "conditional"
        reasons = [r for r in reasons if r.code != "shortfall"]
        reasons += [FitReason("approximate_value", prop, side, **numbers) for side, prop in approximate]
    return FitJudgement(verdict, tuple(reasons), (), **numbers)


# ---------------------------------------------------------------- 스냅샷에서 규칙 찾기(분류 계층을 따라간다)


class UnknownClass(LookupError):
    def __init__(self, class_code: str) -> None:
        super().__init__(f"분류가 없다: {class_code}")
        self.class_code = class_code


class RuleNotFound(LookupError):
    def __init__(self, rule_id: str) -> None:
        super().__init__(f"fit_check 규칙이 없다: {rule_id}")
        self.rule_id = rule_id


class RuleNotApplicable(ValueError):
    """규칙의 분류 쌍이 아니다(rule_id를 지정했는데 부품 분류가 맞지 않는다)."""

    def __init__(self, rule_id: str, class_code: str) -> None:
        super().__init__(f"규칙 {rule_id}은(는) {class_code}에 적용되지 않는다")
        self.rule_id, self.class_code = rule_id, class_code


@dataclass(frozen=True)
class RuleResult:
    rule_id: str
    spec: Spec
    judgement: FitJudgement
    left: Operand  # 판정에 쓴 양쪽 값(근사 표시를 응답에 싣는 데 쓴다)
    right: Operand


@dataclass(frozen=True)
class FitOutcome:
    """전체 판정(규칙별 판정 중 가장 나쁜 것). 적용할 규칙이 없으면 unknown이고 results가 비어 있다(서비스가 no_rule을 알린다)."""

    verdict: Verdict
    results: tuple[RuleResult, ...]


def _under(snapshot: CompiledOntology, class_code: str, ancestor: str) -> bool:
    cls = snapshot.classes.get(class_code)
    return cls is not None and ancestor in cls.path


def fit_specs(snapshot: CompiledOntology) -> list[tuple[str, Spec]]:
    """스냅샷의 fit_check 규칙(규칙 id순)."""
    out: list[tuple[str, Spec]] = []
    for rule_id, rule in sorted(snapshot.rules.items()):
        if rule.type == TYPE:
            spec = spec_of(rule_id, rule)
            assert isinstance(spec, Spec)
            out.append((rule_id, spec))
    return out


def _operand(value: Operand | float | None) -> Operand:
    return value if isinstance(value, Operand) else Operand(value)


def _select(snapshot: CompiledOntology, class_code: str, rule_id: str | None, against_class: str | None
            ) -> list[tuple[str, Spec]]:
    """부품 분류에 적용할 규칙. rule_id를 주면 그 규칙 하나(분류가 맞지 않으면 RuleNotApplicable)다.
    주지 않으면 분류가 맞는 규칙 중 문맥 기반 규칙 전부와, 상대 부품(against_class)이 있을 때 그 분류가 맞는 분류 기반 규칙이다."""
    specs = fit_specs(snapshot)
    if rule_id is not None:
        found = next((s for s in specs if s[0] == rule_id), None)
        if found is None:
            raise RuleNotFound(rule_id)
        _, spec = found
        if not _under(snapshot, class_code, spec.applies_to) or (
                spec.against.cls is not None and against_class is not None
                and not _under(snapshot, against_class, spec.against.cls)):
            raise RuleNotApplicable(rule_id, class_code)
        return [found]
    return [(rid, s) for rid, s in specs if _under(snapshot, class_code, s.applies_to) and (
        s.against.cls is None or (against_class is not None and _under(snapshot, against_class, s.against.cls)))]


def judge_fit(snapshot: CompiledOntology, class_code: str, values: Mapping[str, Operand | float | None],
              context: Mapping[str, Operand | float | None] | None = None, rule_id: str | None = None, *,
              against: tuple[str, Mapping[str, Operand | float | None]] | None = None) -> FitOutcome:
    """부품(class_code, 정규형 values)에 적용되는 fit_check 규칙을 판정한다. 분류·속성 이름으로 분기하지 않고 규칙 데이터만 본다.
    context는 문맥 기반 규칙의 오른쪽 값(속성 키 -> 값), against는 분류 기반 규칙의 상대 부품(분류 코드, 정규형 값)이다.
    규칙이 없는 분류면 results가 빈 unknown이다. 분류가 스냅샷에 없으면 UnknownClass."""
    if class_code not in snapshot.classes:
        raise UnknownClass(class_code)
    context = context or {}
    results: list[RuleResult] = []
    for rid, spec in _select(snapshot, class_code, rule_id, against[0] if against else None):
        left = _operand(values.get(spec.subject.prop))
        if spec.against.cls is not None:
            right = _operand(against[1].get(spec.against.key) if against else None)
        else:
            right = _operand(context.get(spec.against.key))
        results.append(RuleResult(rid, spec, judge(spec, left, right), left, right))
    worst = max((r.judgement.verdict for r in results), key=VERDICT_RANK.__getitem__, default="unknown")
    return FitOutcome(worst, tuple(results))
