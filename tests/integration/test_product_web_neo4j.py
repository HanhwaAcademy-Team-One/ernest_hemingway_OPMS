"""ProductRepo 웹 조회(PRD 10.6절, Step 10): Neo4jProductRepo와 InMemoryProductRepo가 같은 시드에서 같은 답을 낸다."""

from __future__ import annotations

from typing import Any

import pytest

from registry.config import PROJECT_ROOT
from registry.ontology import loader
from registry.ontology.compile import compile_ontology
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo
from tests.conftest import part_no_format

pytestmark = pytest.mark.neo4j

SEED_DIR = PROJECT_ROOT / "data" / "seed"
COMPILED = compile_ontology(PROJECT_ROOT / "ontology")
CLEAN = loader.GitState(commit="0" * 40, dirty=False)


@pytest.fixture
def repos(clean_neo4j: Neo4jClient) -> tuple[Neo4jProductRepo, InMemoryProductRepo]:
    loader.sync(clean_neo4j, COMPILED, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, COMPILED, SEED_DIR, fmt=part_no_format())
    fmt = part_no_format()
    return Neo4jProductRepo(clean_neo4j, fmt=fmt), InMemoryProductRepo.from_seed(COMPILED, SEED_DIR, fmt=fmt)


def without_time(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in r.items() if k != "created_at"} for r in rows]


@pytest.mark.parametrize(("class_codes", "q"), [
    (None, None), (COMPILED.descendants("Bolt"), None), (["HexFlangeBolt"], None), (None, "p-0000000000"), (None, "00000000002"), (None, "sus304"),
    (None, "없는값"),
])
def test_list_parts_matches_memory(repos: tuple[Neo4jProductRepo, InMemoryProductRepo],
                                   class_codes: list[str] | None, q: str | None) -> None:
    neo, mem = repos
    neo_rows, neo_total = neo.list_parts(class_codes, q, 1, 50)
    mem_rows, mem_total = mem.list_parts(class_codes, q, 1, 50)
    assert neo_total == mem_total
    assert sorted(without_time(neo_rows), key=lambda r: r["part_no"]) == sorted(without_time(mem_rows),
                                                                               key=lambda r: r["part_no"])
    assert all(r["created_at"] for r in neo_rows)


def test_list_parts_pages(repos: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    neo, _ = repos
    first, total = neo.list_parts(None, None, 1, 2)
    second, _ = neo.list_parts(None, None, 2, 2)
    assert total == 3 and len(first) == 2 and len(second) == 1
    assert {r["part_no"] for r in first + second} == {"P-00000000001", "P-00000000002", "P-00000000003"}


def test_part_detail_suppliers_counts_match_memory(repos: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    neo, mem = repos
    for part_no in ("P-00000000001", "P-00000000002", "P-00000000003"):
        a, b = neo.get_part_detail(part_no), mem.get_part_detail(part_no)
        assert a is not None and b is not None
        assert {k: v for k, v in a.items() if k != "created_at"} == {k: v for k, v in b.items() if k != "created_at"}
    assert neo.get_part_detail("NOPE") is None
    detail = neo.get_part_detail("P-00000000001")
    assert detail is not None and detail["supplier_parts"] == [
        {"supplier": "SupplierB", "supplier_name": "가상 협력사 B", "supplier_part_no": "HB-0830", "source": "seed"}]
    assert neo.list_suppliers() == mem.list_suppliers() == [
        {"code": "SupplierA", "name": "가상 협력사 A"}, {"code": "SupplierB", "name": "가상 협력사 B"}]
    assert neo.count_by_class() == mem.count_by_class()
