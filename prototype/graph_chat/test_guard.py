"""check_cypher 안전 검사 확인(LLM·Neo4j 없이). 실행: python -m pytest prototype/graph_chat/test_guard.py"""

from __future__ import annotations

import pytest
from graph_chat_server import CypherRejected, check_cypher


@pytest.mark.parametrize("cypher", [
    "MATCH (p:Part) RETURN p.part_no LIMIT 5",
    "MATCH (p:Part {material: 'SUS304'}) WHERE p.length >= 30 RETURN p LIMIT 5;",
    "OPTIONAL MATCH (p:Part) RETURN count(p)",
    "MATCH (p:Part) WHERE p.note = 'DELETE this; SET x' RETURN p LIMIT 1",  # 문자열 값 안의 글자는 보지 않는다
    "MATCH (p:Part) WITH p ORDER BY p.created_at DESC RETURN p.part_no LIMIT 3",
    "MATCH (s:Supplier) RETURN s.code AS set_code LIMIT 3",
])
def test_읽기_쿼리는_통과한다(cypher: str) -> None:
    check_cypher(cypher)


@pytest.mark.parametrize("cypher", [
    "MATCH (p:Part) DETACH DELETE p",
    "match (p:Part) set p.x = 1 return p",
    "MERGE (p:Part {part_no: 'X'}) RETURN p",
    "CREATE (p:Part) RETURN p",
    "MATCH (p:Part) REMOVE p.material RETURN p",
    "DROP CONSTRAINT x",
    "CALL db.labels()",
    "MATCH (p:Part) CALL { WITH p RETURN p } RETURN p",
    "LOAD CSV FROM 'http://x' AS r RETURN r",
    "MATCH (p:Part) RETURN p; MATCH (q:Part) DELETE q",
    "MATCH (p:Part) /* 주석 */ DELETE p",
    "MATCH (r:PartReservation) RETURN r",
    "MATCH (v:`OntologyVersion`) RETURN v.snapshot",
    "MATCH (q:PriceObservation) RETURN q.unit_price",
    "MATCH (o:DemoSupplierOffer) RETURN o.supplier_part_no",
    "MATCH (p:Part) FOREACH (x IN [1] | SET p.y = x)",
    "EXPLAIN MATCH (p:Part) RETURN p",
    "// 주석만",
    "",
])
def test_쓰기와_내부_라벨은_막는다(cypher: str) -> None:
    with pytest.raises(CypherRejected):
        check_cypher(cypher)
