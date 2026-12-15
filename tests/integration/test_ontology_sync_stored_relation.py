"""저장형 관계(협력사 SUPPLIES) sync: :Relation·:Entity 노드와 FROM·TO·HAS_ATTRIBUTE, 제품 데이터 보호, 통화 개념 삭제 보호.
testcontainers Neo4j."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology import loader
from registry.stores.neo4j_client import Neo4jClient
from tests.integration.test_ontology_sync import _count, _insert_seed, _sync
from tests.ontology_util import compile_dir, copy_fixture, edit_yaml, replace_text, set_version

pytestmark = pytest.mark.neo4j

# 협력사 단가 선은 제품 데이터다(등록이 만든다). 여기서는 sync가 건드리지 않는지 보려고 직접 만든다
INSERT_SUPPLY = """
MATCH (p:Part {part_no: $part_no})
CREATE (:Supplier {code: 'ACME', name: '에이씨엠이'})-[:SUPPLIES {unitPrice: '12.5', currency: $currency}]->(p)
"""


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


@pytest.fixture
def supplied(clean_neo4j: Neo4jClient, src: Path) -> Neo4jClient:
    """온톨로지 sync 뒤 시드 품목 둘, 협력사 ACME가 첫 품목을 KRW 12.5로 공급하는 선."""
    _sync(clean_neo4j, compile_dir(src))
    _insert_seed(clean_neo4j)
    clean_neo4j.write(lambda tx: tx.run(INSERT_SUPPLY, part_no="P-00000000001", currency="KRW").consume())
    return clean_neo4j


def _rows(client: Neo4jClient, query: str, **params: Any) -> list[dict[str, Any]]:
    return client.read(lambda tx: [r.data() for r in tx.run(query, **params)])


def test_sync_writes_relation_and_entity_nodes(clean_neo4j: Neo4jClient, src: Path) -> None:
    _sync(clean_neo4j, compile_dir(src))
    assert _rows(clean_neo4j, "MATCH (n:Relation) RETURN n.code AS code, n.kind AS kind, n.symmetric AS symmetric "
                              "ORDER BY code") == [
        {"code": "SUPPLIES", "kind": "stored", "symmetric": False},
        {"code": "matesWith", "kind": "computed", "symmetric": True}]
    assert _rows(clean_neo4j, "MATCH (n:Entity) RETURN n.code AS code, n.label_ko AS ko") == [
        {"code": "Supplier", "ko": "협력사"}]
    # 저장형: 개체 → 부품 클래스(하위 리프가 물려받는다)
    assert _count(clean_neo4j, "MATCH (:Relation {code: 'SUPPLIES'})-[:FROM {pair: 0}]->(:Entity {code: 'Supplier'}) "
                               "RETURN count(*)") == 1
    assert _count(clean_neo4j, "MATCH (:Relation {code: 'SUPPLIES'})-[:TO {pair: 0}]->(:Class {code: 'MechanicalPart'}) "
                               "RETURN count(*)") == 1
    attrs = _rows(clean_neo4j, "MATCH (:Relation {code: 'SUPPLIES'})-[a:HAS_ATTRIBUTE]->(p:Property) "
                               "RETURN p.key AS key, a.required AS required, a.min_exclusive AS min_exclusive ORDER BY key")
    assert attrs == [{"key": "currency", "required": True, "min_exclusive": None},
                     {"key": "unitPrice", "required": True, "min_exclusive": 0.0}]
    # 계산형(matesWith)도 같은 모양으로 쌍이 남는다
    mates = _rows(clean_neo4j, "MATCH (:Relation {code: 'matesWith'})-[f:FROM]->(c:Class) "
                               "RETURN f.pair AS pair, c.code AS code, f.match AS match ORDER BY pair")
    assert mates == [{"pair": 0, "code": "Bolt", "match": ["threadSize", "pitch", "threadDirection"]},
                     {"pair": 1, "code": "Bolt", "match": ["threadSize"]}]
    assert _count(clean_neo4j, "MATCH (:Relation {code: 'matesWith'})-[r:TO]->(:Class) RETURN count(r)") == 2


def test_sync_creates_unique_constraints_and_is_idempotent(clean_neo4j: Neo4jClient, src: Path) -> None:
    compiled = compile_dir(src)
    _sync(clean_neo4j, compiled)
    names = {r["name"] for r in _rows(clean_neo4j, "SHOW CONSTRAINTS YIELD name RETURN name")}
    assert {"relation_code", "entity_code"} <= names
    before = (_count(clean_neo4j, "MATCH (n) RETURN count(n)"), _count(clean_neo4j, "MATCH ()-[r]->() RETURN count(r)"))
    assert _sync(clean_neo4j, compiled).unchanged
    after = (_count(clean_neo4j, "MATCH (n) RETURN count(n)"), _count(clean_neo4j, "MATCH ()-[r]->() RETURN count(r)"))
    assert before == after


def test_resync_leaves_product_data_alone(supplied: Neo4jClient, src: Path) -> None:
    """온톨로지를 다시 sync해도 :Part·:Supplier·SUPPLIES 선은 그대로다(:Entity는 :Supplier와 다른 노드)."""
    def product() -> list[dict[str, Any]]:
        return _rows(supplied, "MATCH (s:Supplier)-[r:SUPPLIES]->(p:Part) "
                               "RETURN s.code AS supplier, s.name AS name, p.part_no AS part_no, properties(r) AS edge")

    before = product()
    assert before == [{"supplier": "ACME", "name": "에이씨엠이", "part_no": "P-00000000001",
                       "edge": {"unitPrice": "12.5", "currency": "KRW"}}]
    counts = {label: _count(supplied, f"MATCH (n:{label}) RETURN count(n)") for label in ("Part", "Supplier", "SupplierPart")}
    edit_yaml(src / "relations.yaml", lambda d: d["relations"]["SUPPLIES"]["attributes"]["unitPrice"].__setitem__(
        "min_exclusive", 0.5))
    set_version(src, "0.4.0")
    _sync(supplied, compile_dir(src))
    assert product() == before
    assert counts == {label: _count(supplied, f"MATCH (n:{label}) RETURN count(n)") for label in counts}
    assert _rows(supplied, "MATCH (:Relation {code: 'SUPPLIES'})-[a:HAS_ATTRIBUTE]->(:Property {key: 'unitPrice'}) "
                           "RETURN a.min_exclusive AS v") == [{"v": 0.5}]  # 관계 속성은 새 값으로 다시 쓴다
    # 개체 종류(:Entity)는 관계 정의(:Relation)에만 이어지고 제품 협력사(:Supplier)와는 이어지지 않는다
    assert _count(supplied, "MATCH (:Entity)-[r]-(n) WHERE NOT n:Relation RETURN count(r)") == 0


def test_removing_currency_used_by_supply_edge_is_refused(supplied: Neo4jClient, src: Path) -> None:
    """품목 속성값이 아니라 SUPPLIES 선의 통화로만 쓰이는 개념도 삭제 보호를 받는다(CONCEPT_USAGE)."""
    before = _rows(supplied, "MATCH (v:OntologyVersion {current: true}) RETURN v.hash AS hash")
    replace_text(src / "vocab" / "concepts.csv", "currency,KRW,원화,,true,false\n", "")
    for line in ("concept,KRW,원,ko\n", "concept,KRW,Korean won,en\n", "concept,KRW,Won,en\n"):
        replace_text(src / "vocab" / "terms.csv", line, "")
    set_version(src, "1.0.0")
    with pytest.raises(loader.SyncRefused, match="개념 KRW 삭제: 품목 1건"):
        _sync(supplied, compile_dir(src))
    assert _rows(supplied, "MATCH (v:OntologyVersion {current: true}) RETURN v.hash AS hash") == before
    assert _count(supplied, "MATCH (:Concept {code: 'KRW'}) RETURN count(*)") == 1


def test_removing_unused_currency_is_allowed(supplied: Neo4jClient, src: Path) -> None:
    replace_text(src / "vocab" / "concepts.csv", "currency,EUR,유로,,true,false\n", "")
    replace_text(src / "vocab" / "terms.csv", "concept,EUR,Euro,en\n", "")
    set_version(src, "1.0.0")
    _sync(supplied, compile_dir(src))
    assert _count(supplied, "MATCH (:Concept {code: 'EUR'}) RETURN count(*)") == 0
    assert _count(supplied, "MATCH (:Concept {code: 'KRW'}) RETURN count(*)") == 1


def test_concept_usage_counts_each_part_once_across_both_paths(supplied: Neo4jClient) -> None:
    """한 개념을 속성 값과 단가 선이 함께 가리켜도 품번은 한 번만 센다."""
    supplied.write(lambda tx: tx.run(
        "MATCH (p:Part {part_no: 'P-00000000003'}), (x:Concept {code: 'KRW'}) CREATE (p)-[:HAS_VALUE {prop: 'x'}]->(x)").consume())
    supplied.write(lambda tx: tx.run(
        "MATCH (p:Part {part_no: 'P-00000000003'}) "
        "CREATE (:Supplier {code: 'BETA', name: 'b'})-[:SUPPLIES {unitPrice: '3', currency: 'KRW'}]->(p)").consume())
    usage = {r["code"]: sorted(r["part_nos"]) for r in _rows(supplied, loader.queries.CONCEPT_USAGE)}
    assert usage["KRW"] == ["P-00000000001", "P-00000000003"]
    assert usage["SUS304"] == ["P-00000000001", "P-00000000003"]  # 기존 속성 값 경로는 그대로다


def test_removing_relation_and_entity_deletes_their_nodes(supplied: Neo4jClient, src: Path) -> None:
    (src / "entities.yaml").unlink()
    edit_yaml(src / "relations.yaml", lambda d: d["relations"].pop("SUPPLIES"))
    set_version(src, "1.0.0")
    report = _sync(supplied, compile_dir(src))
    assert report.required == "major"
    assert _rows(supplied, "MATCH (n:Relation) RETURN n.code AS code") == [{"code": "matesWith"}]
    assert _count(supplied, "MATCH (n:Entity) RETURN count(n)") == 0
    assert _count(supplied, "MATCH (:Relation)-[r:FROM]->(:Entity) RETURN count(r)") == 0
    assert _count(supplied, "MATCH (:Supplier)-[r:SUPPLIES]->(:Part) RETURN count(r)") == 1  # 제품 데이터는 그대로
