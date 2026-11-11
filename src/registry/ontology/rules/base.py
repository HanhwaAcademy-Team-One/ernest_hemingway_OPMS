"""속성 간 규칙 플러그인의 공통 부분(PRD 10.5절 '규칙 플러그인').

플러그인 하나 = rules/<type>.py 파일 하나. 모듈은 TYPE(문자열)과 Spec(RuleBase 하위 Pydantic 모델)을 둔다.
evaluate(spec, props) -> list[Issue]는 Step 2b에서 더한다. 컴파일러는 type으로 플러그인을 찾는다.

관계·특성을 선언하는 규칙(mates_with·substitutes·class_trait)을 위한 선택 요소:
class_props(spec)(분류별로 있어야 하는 속성), other_classes(spec)(applies_to 말고 규칙이 잇는 분류), check(spec, properties)(속성 자료형 검사),
check_snapshot(spec, snapshot)(펼친 뒤 검사), schemes(spec)(규칙이 쓰는 개념 체계),
context_props(spec)(호출할 때 값을 받는 속성 키. 분류에 붙이지 않아도 lint W1이 경고하지 않는다),
DECLARATIVE = True(품목 하나를 검증하는 규칙이 아니라 클래스의 rules에 넣지 않는다).
"""

from __future__ import annotations

import importlib
import math
import pkgutil
from functools import cache
from types import ModuleType
from typing import TYPE_CHECKING, Any

from registry.ontology.spec import RuleBase

if TYPE_CHECKING:
    from registry.ontology.compiled import CompiledOntology, CompiledRule


@cache
def plugins() -> dict[str, ModuleType]:
    """rules 패키지의 모듈 중 TYPE을 둔 것을 type -> 모듈로 모은다."""
    from registry.ontology import rules

    found: dict[str, ModuleType] = {}
    for info in pkgutil.iter_modules(rules.__path__):
        module = importlib.import_module(f"{rules.__name__}.{info.name}")
        rule_type = getattr(module, "TYPE", None)
        if rule_type is None:
            continue
        if rule_type in found:
            raise RuntimeError(f"규칙 유형 {rule_type}이(가) 두 플러그인에 있다")
        found[rule_type] = module
    return found


def spec_model(rule_type: str) -> type[RuleBase] | None:
    module = plugins().get(rule_type)
    return getattr(module, "Spec", None) if module else None


def referenced_props(spec: RuleBase) -> list[str]:
    """규칙이 참조하는 속성 키. 플러그인이 props()를 두면 그것을 쓴다."""
    module = plugins()[spec.type]
    return list(module.props(spec))


def class_props(spec: RuleBase) -> dict[str, list[str]]:
    """분류 코드 -> 그 분류의 속성이어야 하는 속성 키. 기본은 applies_to 하나가 props() 전부를 갖는다.
    플러그인이 class_props()를 두면(두 분류 이상을 잇는 규칙) 그것을 쓴다. 첫 키는 늘 applies_to다."""
    hook = getattr(plugins()[spec.type], "class_props", None)
    return hook(spec) if hook else {spec.applies_to: referenced_props(spec)}


def is_declarative(rule_type: str) -> bool:
    """품목 하나를 검증하는 규칙이 아니라 관계·특성을 선언하는 규칙인가(DECLARATIVE). 등록 검증(validate)이 돌리지 않으므로
    클래스의 rules에 넣지 않는다."""
    return bool(getattr(plugins().get(rule_type), "DECLARATIVE", False))


def spec_of(rule_id: str, rule: CompiledRule) -> RuleBase:
    """스냅샷의 규칙 하나를 플러그인 Spec으로 되살린다(_cross_rules와 같은 방식)."""
    module = plugins()[rule.type]
    return module.Spec.model_validate({"id": rule_id, "type": rule.type, "applies_to": rule.applies_to,
                                       "severity": rule.severity, "message": rule.message, **rule.spec})


def other_classes_of(rule_id: str, rule: CompiledRule) -> list[str]:
    """스냅샷의 규칙에서 applies_to 말고 규칙이 잇는 분류(Neo4j WITH_CLASS 관계용). 없으면 빈 목록."""
    extra = getattr(plugins()[rule.type], "other_classes", None)
    return list(extra(spec_of(rule_id, rule))) if extra else []


def rule_schemes(snapshot: CompiledOntology) -> set[str]:
    """규칙이 쓰는 개념 체계(플러그인의 schemes()). lint가 '어느 속성도 쓰지 않는 체계'에서 뺀다."""
    out: set[str] = set()
    for rule_id, rule in snapshot.rules.items():
        hook = getattr(plugins()[rule.type], "schemes", None)
        if hook:
            out |= set(hook(spec_of(rule_id, rule)))
    return out


def rule_context_props(snapshot: CompiledOntology) -> set[str]:
    """규칙이 호출할 때 값을 받는 속성(플러그인의 context_props()). lint가 '어느 리프의 유효 속성도 아니다'(W1)에서 뺀다."""
    out: set[str] = set()
    for rule_id, rule in snapshot.rules.items():
        hook = getattr(plugins()[rule.type], "context_props", None)
        if hook:
            out |= set(hook(spec_of(rule_id, rule)))
    return out


def snapshot_errors(snapshot: CompiledOntology) -> list[str]:
    """펼친 스냅샷을 알아야 하는 규칙 검사(플러그인의 check_snapshot(spec, snapshot) -> 오류 문장 목록). 컴파일이 부른다."""
    out: list[str] = []
    for rule_id, rule in sorted(snapshot.rules.items()):
        hook = getattr(plugins()[rule.type], "check_snapshot", None)
        if hook:
            out += [f"rules.{rule_id}: {text}" for text in hook(spec_of(rule_id, rule), snapshot)]
    return out


def values_equal(a: Any, b: Any) -> bool:
    """두 정규형 값이 같은가. 숫자는 값으로 견준다(0.5 = 0.50). 개념형은 코드 문자열이 같으면 같다."""
    number = (int, float)
    if isinstance(a, number) and isinstance(b, number) and not isinstance(a, bool) and not isinstance(b, bool):
        return math.isclose(a, b, abs_tol=1e-9)
    return bool(a == b)
