"""Cypher의 출처·소유 속성 null 안전 규칙(CR-002 D4)을 정적으로 고정한다.

Cypher에서 `null <> 'x'`, `NOT null = 'x'`, `NOT null IN [...]`는 모두 null이고 WHERE에서 거짓이다. 그래서 '다른 소유자면 막는다'를
이 꼴로 쓰면 소유자가 없는 기록(시드·들여옴, null)이 빠져나가 덮어쓰인다. 출처·소유 속성은 `= $값`(null은 매치되지 않는 것이
의도일 때만), `IS NULL`·`IS NOT NULL`, `coalesce`로 비교하고, 소유 확인(다르면 롤백)은 Python `!=`로 한다.
"""

from __future__ import annotations

import ast
import importlib
import re
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

import registry

# 출처·소유 속성(D4). 백틱으로 감싼 이름(`x`.`source`)도 같은 속성이다
_NAME = r"(?:created_by_review|review_id|origin|record_origin|source)"
_PROP = rf"\.(?:`{_NAME}`|{_NAME}\b)"  # .p 또는 .`p`
_REF = rf"(?:`[^`]+`|\w+){_PROP}"  # x.p
_OPERAND = r"""(?:\$\w+|'[^']*'|"[^"]*"|(?:`[^`]+`|\w+)(?:\.(?:`[^`]+`|\w+))?)"""  # $x, 'v', "v", x, x.y
_NOT = r"\bNOT(?:\s+|\s*\(+\s*)"  # NOT 뒤에 공백, 또는 괄호 하나 이상
_NE = r"(?:<>|!=)"
FORBIDDEN: dict[str, re.Pattern[str]] = {
    "<> 비교(x.p <> …)": re.compile(rf"{_PROP}\s*{_NE}"),
    "<> 비교(… <> x.p)": re.compile(rf"{_NE}\s*{_REF}"),
    "부정 같음·포함(NOT x.p = …, NOT x.p IN …)": re.compile(rf"{_NOT}{_REF}\s*(?:=|IN\b)"),
    "부정 같음(NOT … = x.p)": re.compile(rf"{_NOT}{_OPERAND}\s*=\s*{_REF}"),
}

# 모듈 수준 문자열 상수로 Cypher를 두는 모듈(원칙 12)
TARGET_MODULES = (
    "registry.stores.product_queries",
    "registry.stores.registry_audit",
    "registry.stores.reservation_migration",
    "registry.stores.part_migration",
    "registry.stores.fixed_value_migration",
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
        elif isinstance(value, dict):
            yield from ((f"{name}[{k!r}]", v) for k, v in value.items() if isinstance(v, str))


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


_CYPHER = re.compile(r"\b(?:MATCH|MERGE)\b")
SRC = Path(registry.__file__).resolve().parent


def _literal_strings(node: ast.expr) -> Iterator[str]:
    """대입 값 안의 문자열 리터럴(목록·튜플·사전 값·이어 붙이기·f-string의 고정 부분)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.List | ast.Tuple | ast.Set):
        for item in node.elts:
            yield from _literal_strings(item)
    elif isinstance(node, ast.Dict):
        for item in node.values:
            yield from _literal_strings(item)
    elif isinstance(node, ast.BinOp):
        yield from _literal_strings(node.left)
        yield from _literal_strings(node.right)
    elif isinstance(node, ast.JoinedStr):
        yield "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))


def modules_with_cypher_constants() -> set[str]:
    """src/registry에서 모듈 수준 대입 값에 MATCH·MERGE가 든 문자열이 있는 모듈. import하지 않고 소스만 읽는다."""
    found = set()
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        values = [st.value for st in tree.body if isinstance(st, ast.Assign | ast.AnnAssign) and st.value is not None]
        if any(_CYPHER.search(text) for value in values for text in _literal_strings(value)):
            found.add(".".join(path.relative_to(SRC.parent).with_suffix("").parts).removesuffix(".__init__"))
    return found


def test_every_module_with_cypher_constants_is_a_target() -> None:
    """Cypher 상수를 둔 모듈이 새로 생기면 TARGET_MODULES에 넣어야 한다(빠지면 위 정적 검사가 그 모듈을 보지 않는다)."""
    found = modules_with_cypher_constants()
    assert "registry.stores.product_queries" in found  # 훑기 자체가 동작한다
    assert sorted(found - set(TARGET_MODULES)) == [], "TARGET_MODULES에 더할 모듈"


@pytest.mark.parametrize("cypher", [
    "MATCH (p:Part) WHERE p.created_by_review <> 'seed' RETURN p",
    "MATCH (p:Part) WHERE p.record_origin<>$origin RETURN p",
    "MATCH ()-[r:REFERS_TO]->() WHERE NOT r.source = $source RETURN r",
    "MATCH (r:PartReservation) WHERE NOT r.origin IN $origins RETURN r",
    "MATCH (r:PartReservation) WHERE NOT (r.review_id = $review_id) RETURN r",
    "MATCH (r:PartReservation) WHERE NOT(r.origin='seed') RETURN r",
    "MATCH (p:Part) WHERE $review_id <> p.created_by_review RETURN p",  # 피연산자 순서 반대
    "MATCH ()-[r:REFERS_TO]->() WHERE 'seed' <> r.source RETURN r",
    "MATCH (p:Part) WHERE NOT $origin = p.record_origin RETURN p",
    "MATCH (p:Part) WHERE NOT 'seed' = p.record_origin RETURN p",
    "MATCH (r:PartReservation) WHERE NOT ((r.origin IN $origins)) RETURN r",  # 괄호 여러 개 + IN
    "MATCH (r:PartReservation) WHERE NOT ((r.review_id = $review_id)) RETURN r",
    "MATCH (p:Part) WHERE p.`source` <> $s RETURN p",  # 백틱 속성
    "MATCH (p:Part) WHERE NOT `p`.`record_origin` = $o RETURN p",
    "MATCH (p:Part) WHERE p.review_id != $r RETURN p",  # !=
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
    "MATCH (x) WHERE $s <> x.sources RETURN x",
    "MATCH (p:Part) WHERE p.created_by_review IS NOT NULL AND p.record_origin = $o RETURN p",
    "MATCH (p:Part) WHERE NOT p.part_no IN $nos RETURN p",
])
def test_allowed_forms_pass(cypher: str) -> None:
    assert violations(cypher) == []
