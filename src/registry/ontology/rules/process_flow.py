"""process_flow: 한 계열의 제조 단계 순서와, 그 순서가 부품 포함 관계(composed_of)와 모순되지 않는가.

예: 로봇 장비 계열은 구매 → 가공 → 표면처리 → 모듈 조립 → 최종 조립 → 검사 → 포장 순으로 만든다.
분류가 어느 단계에서 만들어지는가는 class_trait의 process_stage 특성(분류가 가진 사실)이고, 이 규칙은 단계의 순서만 둔다.
제작 경로(어느 분류를 어느 단계에서 만드는가)는 저장하지 않고 포함 그래프와 단계 특성에서 derive_route가 계산한다.

명세(spec):
- applies_to: 계열 분류(하위 분류 포함). 하위 분류가 다른 process_flow를 따로 선언하면 가까운 선언이 이긴다
- stages: 개념 체계 process_stage의 개념 코드를 만드는 순서대로(앞 = 먼저)

컴파일 검사: 단계가 process_stage 체계의 개념이고 중복이 없다, 한 분류에 선언이 하나다, 이 계열 분류들의 process_stage 특성이
stages에 속한다, 구조-단계 일관성(composed_of로 부모-자식인 두 분류의 단계가 모두 선언돼 있을 때 부모가 자식보다 앞선 단계면 오류).
부모가 여러 단계에 걸치면 가장 뒤 단계를, 자식은 가장 앞 단계를 비교한다(부모의 모든 단계가 자식의 모든 단계보다 앞설 때만 모순이다).
부모와 같은 단계인 자식은 허용한다. 계열 밖 분류(예: 규격품)의 단계가 이 흐름의 stages에 없으면 순서를 비교할 수 없어 건너뛴다.
등록 검증(evaluate)에는 걸리지 않는다(DECLARATIVE).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field, model_validator

from registry.ontology.rules import composed_of
from registry.ontology.rules.class_trait import TYPE as TRAIT_TYPE
from registry.ontology.rules.class_trait import traits_of
from registry.ontology.spec import RuleBase
from registry.state import Issue

if TYPE_CHECKING:
    from registry.ontology.compiled import CompiledOntology

TYPE = "process_flow"
DECLARATIVE = True  # 품목 하나를 검증하는 규칙이 아니다(컴파일러가 클래스의 rules에 넣지 않는다)
STAGE_TRAIT = "process_stage"  # 분류가 만들어지는 단계를 선언하는 class_trait의 체계 이름(class_trait의 FUNCTION과 같은 쓰임)


class Spec(RuleBase):
    type: Literal["process_flow"]
    stages: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def _distinct_stages(self) -> Spec:
        twice = sorted({s for s in self.stages if self.stages.count(s) > 1})
        if twice:
            raise ValueError(f"stages에 같은 단계가 두 번 있다({', '.join(twice)})")
        return self


def props(spec: Spec) -> list[str]:
    return []


def schemes(spec: Spec) -> list[str]:
    return [STAGE_TRAIT]


def evaluate(spec: Spec, values: Mapping[str, Any]) -> list[Issue]:
    """등록 검증에서는 하지 않는다. 제조 순서는 품목 값이 아니라 분류의 사실이다."""
    return []


# ---------------------------------------------------------------- 스냅샷에서 선언 찾기


def _specs(snapshot: CompiledOntology) -> list[Spec]:
    return [Spec.model_validate({"id": rid, "type": r.type, "applies_to": r.applies_to, "severity": r.severity,
                                 "message": r.message, **r.spec})
            for rid, r in sorted(snapshot.rules.items()) if r.type == TYPE]


def flow_of(snapshot: CompiledOntology, class_code: str) -> Spec | None:
    """분류가 속한 제조 흐름. 조상에서 내려오며 가장 가까운 선언이 이긴다. 없으면 None."""
    cls = snapshot.classes.get(class_code)
    if cls is None:
        return None
    by_owner: dict[str, Spec] = {}
    for spec in _specs(snapshot):  # 같은 분류의 선언이 둘이면 컴파일 오류이므로 여기서는 id순 첫 선언을 쓴다
        by_owner.setdefault(spec.applies_to, spec)
    return next((by_owner[c] for c in reversed(cls.path) if c in by_owner), None)


def stages_of(snapshot: CompiledOntology, class_code: str) -> tuple[str, ...]:
    """분류가 만들어지는 단계(process_stage 특성, 하위 분류는 조상의 선언을 물려받는다). 선언이 없으면 빈 튜플."""
    return traits_of(snapshot, class_code).get(STAGE_TRAIT, ())


def _stage_owner(snapshot: CompiledOntology, class_code: str) -> str | None:
    """process_stage 선언이 있는 가장 가까운 분류(자신 포함). 선언이 없으면 None. 같은 선언에서 오는 오류를 한 번만 내려고 쓴다."""
    cls = snapshot.classes.get(class_code)
    declared = {r.applies_to for r in snapshot.rules.values() if r.type == TRAIT_TYPE and r.spec.get("trait") == STAGE_TRAIT}
    return next((c for c in reversed(cls.path) if c in declared), None) if cls else None


def _family(snapshot: CompiledOntology, spec: Spec) -> list[str]:
    """이 흐름이 가장 가까운 선언인 분류(applies_to와 그 하위 중 더 가까운 흐름이 없는 것)."""
    return [c for c in composed_of.subtree(snapshot, spec.applies_to)
            if (flow := flow_of(snapshot, c)) is not None and flow.id == spec.id]


# ---------------------------------------------------------------- 컴파일 검사


def check_snapshot(spec: Spec, snapshot: CompiledOntology) -> list[str]:
    errors = _stage_errors(spec, snapshot)
    twins = sorted(s.id for s in _specs(snapshot) if s.applies_to == spec.applies_to)
    if len(twins) > 1:
        errors.append(f"{spec.applies_to}의 process_flow 선언이 둘 이상이다({', '.join(twins)})")
    errors += _family_errors(spec, snapshot)
    return errors + _consistency_errors(spec, snapshot)


def _stage_errors(spec: Spec, snapshot: CompiledOntology) -> list[str]:
    if STAGE_TRAIT not in {c.scheme for c in snapshot.concepts.values()}:
        return [f"개념 체계 {STAGE_TRAIT!r}이(가) concepts.csv에 없다"]
    return [f"단계 {stage!r}은(는) 체계 {STAGE_TRAIT}의 개념이 아니다" for stage in spec.stages
            if stage not in snapshot.concepts or snapshot.concepts[stage].scheme != STAGE_TRAIT]


def _family_errors(spec: Spec, snapshot: CompiledOntology) -> list[str]:
    """이 계열 분류의 process_stage 특성이 stages에 속한다(같은 선언은 한 번만 알린다)."""
    errors: list[str] = []
    reported: set[tuple[str | None, str]] = set()
    for code in _family(snapshot, spec):
        for stage in stages_of(snapshot, code):
            key = (_stage_owner(snapshot, code), stage)
            if stage not in spec.stages and key not in reported:
                reported.add(key)
                errors.append(f"{code}의 {STAGE_TRAIT} {stage!r}이(가) 이 흐름의 stages에 없다")
    return errors


def _consistency_errors(spec: Spec, snapshot: CompiledOntology) -> list[str]:
    """구조-단계 일관성: 부모(이 계열 분류)의 모든 단계가 자식의 모든 단계보다 앞서면 오류. 같은 선언끼리는 한 번만 알린다."""
    order = {stage: i for i, stage in enumerate(spec.stages)}
    errors: list[str] = []
    reported: set[tuple[str | None, str | None]] = set()
    rules = composed_of.effective_compositions(snapshot)
    for parent in _family(snapshot, spec):
        rule = rules.get(parent)
        parent_stages = [order[s] for s in stages_of(snapshot, parent) if s in order]
        if rule is None or not parent_stages:
            continue
        for part in rule.parts:
            for child in composed_of.subtree(snapshot, part.class_code):
                child_stages = [order[s] for s in stages_of(snapshot, child) if s in order]
                key = (_stage_owner(snapshot, parent), _stage_owner(snapshot, child))
                if child_stages and max(parent_stages) < min(child_stages) and key not in reported:
                    reported.add(key)
                    errors.append(
                        f"구조와 단계가 모순이다: {parent}({_names(spec, parent_stages)})가 포함하는 {child}"
                        f"({_names(spec, child_stages)})가 더 늦은 단계다(composed_of {rule.id}). 부모는 자식이 만들어진 뒤에 만든다")
    return errors


def _names(spec: Spec, indexes: list[int]) -> str:
    return ", ".join(spec.stages[i] for i in sorted(set(indexes)))


# ---------------------------------------------------------------- 제작 경로 계산


@dataclass(frozen=True)
class RouteStep:
    stage: str
    classes: tuple[str, ...]  # 이 단계에서 만들어지거나 들어오는 분류. 자식이 먼저, 같은 높이면 코드순


@dataclass(frozen=True)
class Route:
    flow_id: str
    steps: tuple[RouteStep, ...]  # stages의 순서대로. 분류가 없는 단계는 뺀다
    unplaced: tuple[str, ...] = ()  # 단계가 선언되지 않았거나 이 흐름의 stages에 없어 놓지 못한 분류(코드순)


def derive_route(snapshot: CompiledOntology, class_code: str) -> Route | None:
    """분류를 만들기까지의 제작 경로. 포함 그래프(composed_of)에서 닿는 분류를 process_stage 단계로 놓고,
    같은 단계 안에서는 자식이 부모보다 앞서게 한다(위상 순서). 저장된 순서가 아니라 선언에서 계산한다.
    분류가 없거나 제조 흐름이 없으면 None."""
    flow = flow_of(snapshot, class_code)
    if flow is None:
        return None
    rules = composed_of.effective_compositions(snapshot)
    heights: dict[str, int] = {}

    def height(code: str, active: frozenset[str]) -> int:
        """가장 먼 잎까지의 거리(잎 = 0). 순환은 컴파일이 막지만 스냅샷이 임의여도 끝나게 진행 중인 분류는 건너뛴다."""
        if code in heights:
            return heights[code]
        rule = rules.get(code)
        below = [height(p.class_code, active | {code}) for p in rule.parts if p.class_code not in active | {code}] if rule else []
        heights[code] = 1 + max(below) if below else 0
        return heights[code]

    height(class_code, frozenset())
    order = {stage: i for i, stage in enumerate(flow.stages)}
    by_stage: dict[str, list[str]] = {}
    unplaced: list[str] = []
    for code in heights:
        placed = [s for s in stages_of(snapshot, code) if s in order]
        if not placed:
            unplaced.append(code)
        for stage in placed:
            by_stage.setdefault(stage, []).append(code)
    steps = tuple(RouteStep(stage, tuple(sorted(by_stage[stage], key=lambda c: (heights[c], c))))
                  for stage in flow.stages if stage in by_stage)
    return Route(flow_id=flow.id, steps=steps, unplaced=tuple(sorted(unplaced)))
