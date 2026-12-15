"""협력사 단가 등록 시나리오(KAN-supplier-price 5절)를 Neo4j 상품 저장소로 돈다. 메모리 저장소판은 tests/unit/test_quote_flow.py.

실제 ontology/ 원본을 sync(저장형 관계 SUPPLIES 포함)·시드 적재한 testcontainers Neo4j + 파일 SQLite 운영 DB + 체크포인터, LLM은 gold 출력이다.
같은 시나리오(tests/quote_util.run_price_scenario)가 메모리와 Neo4j에서 같은 결과를 낸다: 신규 승인 → SUPPLIES 하나 →
같은 쌍의 다른 단가는 price_conflict로 롤백 → 단가 변경 허용으로 갱신 → 검사 16 어긋남 0건. 관계는 같은 쌍에 하나뿐이다."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology import ddl, loader
from registry.ontology.source import FileOntologySource, Neo4jOntologySource
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo
from registry.stores.registry_audit import Neo4jRegistryAudit
from tests.conftest import part_no_format
from tests.gold.conftest import ONTOLOGY_DIR, SEED_DIR
from tests.quote_util import QuoteWorld, run_price_scenario

pytestmark = pytest.mark.neo4j

CLEAN = loader.GitState(commit="0" * 40, dirty=False)


@pytest.fixture
def world(clean_neo4j: Neo4jClient, tmp_path: Path) -> QuoteWorld:
    compiled = FileOntologySource(ONTOLOGY_DIR).compiled
    clean_neo4j.schema(ddl.ALL)
    loader.sync(clean_neo4j, compiled, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, compiled, SEED_DIR, fmt=part_no_format())
    return QuoteWorld(tmp_path, ontology=Neo4jOntologySource(clean_neo4j),
                      products=Neo4jProductRepo(clean_neo4j, fmt=part_no_format()))


def one(client: Neo4jClient, query: str, **params: Any) -> Any:
    record = client.read(lambda tx: tx.run(query, **params).single())
    return None if record is None else record[0]


def test_price_scenario_matches_the_memory_repo(world: QuoteWorld, clean_neo4j: Neo4jClient) -> None:
    part_no = run_price_scenario(world, Neo4jRegistryAudit(clean_neo4j))
    relations = one(clean_neo4j, "MATCH (:Supplier {code: 'SupplierA'})-[r:SUPPLIES]->(:Part {part_no: $p}) RETURN count(r)",
                    p=part_no)
    assert relations == 1  # 같은 쌍에 관계는 하나이고, 값은 두 번째 승인(단가 변경 허용)에서 바뀌었다
    assert one(clean_neo4j, "MATCH (:Supplier {code: 'SupplierA'})-[r:SUPPLIES]->(:Part {part_no: $p}) RETURN r.unitPrice",
               p=part_no) == "150"


def test_document_supplier_needs_confirmation_then_saves(world: QuoteWorld, clean_neo4j: Neo4jClient) -> None:
    first = world.start("quote_01_wing_bolt_krw")
    assert world.resume(first, "approve").status == "registered"  # 확인 없이 승인: 부품만 등록되고 단가는 저장하지 않는다
    assert one(clean_neo4j, "MATCH ()-[r:SUPPLIES]->() RETURN count(r)") == 0

    second = world.start("quote_01_wing_bolt_krw")  # 같은 문서를 다시: 이제 확정 중복이라 그 품번에 연결하며 단가 저장을 확인한다
    assert second.payload is not None
    part_no = second.payload["duplicates"][0]["part_no"]
    done = world.resume(second, "approve", link_to=part_no, confirm_doc_supplier=True)
    assert done.status == "registered"
    row = world.supply("SupplierA", part_no)
    assert row is not None and (row["unit_price"], row["currency"]) == ("120", "KRW")


def test_unmatched_supplier_does_not_create_a_supplier(world: QuoteWorld, clean_neo4j: Neo4jClient) -> None:
    first = world.start("quote_05_unknown_supplier")
    assert world.resume(first, "approve", confirm_doc_supplier=True).status == "registered"
    assert one(clean_neo4j, "MATCH (s:Supplier) RETURN count(s)") == 2  # 시드의 SupplierA·SupplierB뿐
    assert one(clean_neo4j, "MATCH ()-[r:SUPPLIES]->() RETURN count(r)") == 0
