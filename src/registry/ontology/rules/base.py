"""속성 간 규칙 플러그인의 공통 부분(PRD 10.5절 '규칙 플러그인').

플러그인 하나 = rules/<type>.py 파일 하나. 모듈은 TYPE(문자열)과 Spec(RuleBase 하위 Pydantic 모델)을 둔다.
evaluate(spec, props) -> list[Issue]는 Step 2b에서 더한다. 컴파일러는 type으로 플러그인을 찾는다.
"""

from __future__ import annotations

import importlib
import pkgutil
from functools import cache
from types import ModuleType

from registry.ontology.spec import RuleBase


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
