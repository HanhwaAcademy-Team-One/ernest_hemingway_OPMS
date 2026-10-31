"""Cypher의 출처·소유 속성 null 안전 규칙(CR-002 D4)을 정적으로 고정한다.

Cypher에서 `null <> 'x'`, `NOT null = 'x'`, `NOT null IN [...]`는 모두 null이고 WHERE에서 거짓이다. 그래서 '다른 소유자면 막는다'를
이 꼴로 쓰면 소유자가 없는 기록(시드·들여옴, null)이 빠져나가 덮어쓰인다. 출처·소유 속성은 `= $값`(null은 매치되지 않는 것이
의도일 때만), `IS NULL`·`IS NOT NULL`, `coalesce`로 비교하고, 소유 확인(다르면 롤백)은 Python `!=`로 한다.
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Iterator
from types import ModuleType

import pytest

# 출처·소유 속성(D4)
_PROPS = r"(?:created_by_review|review_id|origin|record_origin|source)\b"
FORBIDDEN: dict[str, re.Pattern[str]] = {
    "<> 비교": re.compile(rf"\.{_PROPS}\s*<>"),
    "부정 같음(NOT x.p =)": re.compile(rf"\bNOT\s+\w+\.{_PROPS}\s*="),
    "부정 포함(NOT x.p IN)": re.compile(rf"\bNOT\s+\w+\.{_PROPS}\s+IN\b"),
    "괄호 부정(NOT (x.p = …))": re.compile(rf"\bNOT\s*\(\s*\w+\.{_PROPS}\s*="),
}

# 모듈 수준 문자열 상수로 Cypher를 두는 모듈(원칙 12). U4가 reservation_audit의 이름 변경(registry_audit)과 part_migration을 반영한다
TARGET_MODULES = (
    "registry.stores.product_queries",
    "registry.stores.reservation_audit",
    "registry.stores.reservation_migration",
    "registry.eval_db",
    "registry.ontology.queries",
)

HOW_TO = ("CR-002 D4: 출처·소유 속성(created_by_review, review_id, origin, record_origin, source)은 Cypher에서 <>나 NOT … =·"
          "NOT … IN으로 비교하지 않는다. null이면 결과가 null(거짓)이라 소유자가 없는 기록이 빠져나간다. "
          "걸러 낼 때는 `x.p = $값`(null은 매치되지 않는 것이 의도일 때만), `x.p IS NULL`·`IS NOT NULL`, "
          "`coalesce(x.p, $기본값) = $값`을 쓰고, 소유 확인(다르면 롤백)은 값을 돌려받아 Python `!=`로 한다")


def _constants(module: ModuleType) -> Iterator[tuple[str, str]]:
    """모듈 수준 문자열 상수와 문자열 목록·튜플 상수의 원소."""
    for name, value in vars(module).items():
        if name.startswith("__"):
            continue
        if isinstance(value, str):
            yield name, value
        elif isinstance(value, list | tuple):
            yield from ((f"{name}[{i}]", v) for i, v in enumerate(value) if isinstance(v, str))


def violations(text: str) -> list[str]:
    return [f"{kind}: {m.group(0)!r}" for kind, pattern in FORBIDDEN.items() for m in pattern.finditer(text)]


@pytest.mark.parametrize("module_name", TARGET_MODULES)
def test_queries_do_not_compare_provenance_with_negation(module_name: str) -> None:
    module = importlib.import_module(module_name)
    found = [f"{module_name}.{name} {v}" for name, text in _constants(module) for v in violations(text)]
    assert found == [], HOW_TO + "\n" + "\n".join(found)


def test_target_modules_have_queries() -> None:
    """대상 모듈 이름이 바뀌면(import 실패) 위 검사가 조용히 비지 않게, 각 모듈에 Cypher 상수가 있음을 확인한다."""
    for module_name in TARGET_MODULES:
        texts = [text for _, text in _constants(importlib.import_module(module_name))]
        assert any("MATCH" in t or "MERGE" in t for t in texts), module_name


@pytest.mark.parametrize("cypher", [
    "MATCH (p:Part) WHERE p.created_by_review <> 'seed' RETURN p",
    "MATCH (p:Part) WHERE p.record_origin<>$origin RETURN p",
    "MATCH ()-[r:REFERS_TO]->() WHERE NOT r.source = $source RETURN r",
    "MATCH (r:PartReservation) WHERE NOT r.origin IN $origins RETURN r",
    "MATCH (r:PartReservation) WHERE NOT (r.review_id = $review_id) RETURN r",
    "MATCH (r:PartReservation) WHERE NOT(r.origin='seed') RETURN r",
])
def test_forbidden_forms_are_caught(cypher: str) -> None:
    assert violations(cypher)


@pytest.mark.parametrize("cypher", [
    "MATCH (p:Part) WHERE p.record_origin = $review_origin RETURN p",
    "MATCH (r:PartReservation) WHERE coalesce(r.origin, $review_origin) = $review_origin RETURN r",
    "MATCH (p:Part) WHERE p.created_by_review IS NULL RETURN p",
    "OPTIONAL MATCH (sp)-[:REFERS_TO]->(other:Part) WHERE other <> p RETURN other",  # 노드 비교
    "MATCH (n:Class) WHERE NOT n.code IN $keys RETURN n",  # 출처·소유 속성이 아니다
    "MATCH (p:Part) WHERE NOT EXISTS { MATCH (:PartReservation {part_no: p.part_no, status: 'used'}) } RETURN p",
    "MATCH (x) WHERE x.sources <> $s RETURN x",  # 다른 이름의 속성
])
def test_allowed_forms_pass(cypher: str) -> None:
    assert violations(cypher) == []
