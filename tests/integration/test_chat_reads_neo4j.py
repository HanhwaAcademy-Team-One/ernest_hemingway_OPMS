"""챗봇 부품 읽기 통로의 Neo4j 질의(KAN-130)를 실제 Neo4j로: 값별 개수(GROUP BY), 일괄 상세 읽기, 검토 건 생성 부품, 협력사별 부품 수.
메모리 저장소와 같은 답을 내는지, 쿼리 계획이 :Part 레이블 스캔이 아닌지, 속성 키가 파라미터로만 들어가는지를 본다."""

from __future__ import annotations

from typing import Any

import pytest

from registry import part_search as ps
from registry.config import PROJECT_ROOT, Settings
from registry.ontology import loader
from registry.ontology.compile import compile_ontology
from registry.origin import ORIGIN_REVIEW, ORIGIN_SEED
from registry.stores import product_queries as q
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo
from tests.conftest import part_no_format
from tests.part_search_util import PARTS, REQUESTS, PartRow, memory_repo, request, search_snapshot

pytestmark = pytest.mark.neo4j

SEED_DIR = PROJECT_ROOT / "data" / "seed"
COMPILED = compile_ontology(PROJECT_ROOT / "ontology")
SEARCH = search_snapshot()
CLEAN = loader.GitState(commit="0" * 40, dirty=False)
REVIEW_A = "01JBX3K7Q2M4V8N6R1T5Y9W0ZA"
REVIEW_B = "01JBX3K7Q2M4V8N6R1T5Y9W0ZB"
SET_CREATED_AT = "MATCH (p:Part {part_no: $part_no}) SET p.created_at = datetime($at)"


@pytest.fixture
def seeded(clean_neo4j: Neo4jClient) -> tuple[Neo4jProductRepo, InMemoryProductRepo]:
    loader.sync(clean_neo4j, COMPILED, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, COMPILED, SEED_DIR, fmt=part_no_format())
    fmt = part_no_format()
    return Neo4jProductRepo(clean_neo4j, fmt=fmt), InMemoryProductRepo.from_seed(COMPILED, SEED_DIR, fmt=fmt)


def _put(tx: Any, row: PartRow, review_id: str | None = None) -> None:
    tx.run(q.UPSERT_PART, class_code=row.class_code, part_no=row.part_no, values=row.values, review_id=review_id,
           origin=ORIGIN_SEED if review_id is None else ORIGIN_REVIEW,
           blocking_key=SEARCH.blocking_key(row.class_code, row.values)).consume()
    if row.created_at is not None:
        tx.run(SET_CREATED_AT, part_no=row.part_no, at=row.created_at).consume()


@pytest.fixture
def searchable(clean_neo4j: Neo4jClient) -> tuple[Neo4jProductRepo, InMemoryProductRepo]:
    """part_search 시험 표(PARTS)를 넣은 Neo4j와 같은 표의 메모리 저장소. 일부는 검토 건이 만든 것으로 둔다."""
    loader.sync(clean_neo4j, SEARCH, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    memory = memory_repo(SEARCH)
    for index, row in enumerate(PARTS):
        if row.class_code not in SEARCH.classes:  # 계열 없는 Spacer는 컴파일이 막아 그래프에 없다
            continue
        review = (REVIEW_A if index % 2 == 0 else REVIEW_B) if row.part_no.startswith("T-B") else None
        clean_neo4j.write(lambda tx, row=row, review=review: _put(tx, row, review))
        memory.master.parts[row.part_no].created_by_review = review
    return Neo4jProductRepo(clean_neo4j, fmt=part_no_format()), memory


def operators(plan: dict[str, Any]) -> list[tuple[str, str]]:
    own = [(plan["operatorType"], str(plan.get("args", {}).get("Details", "")))]
    return own + [op for child in plan.get("children", []) for op in operators(child)]


# ---------------------------------------------------------------- 값별 개수


PROP_KEYS = ["threadSize", "length", "material", "surfaceTreatment", "strengthGrade", "widthAcrossFlats", "flangeDiameter", "noSuchProp"]
SCOPES = [["HexBolt"], ["HexFlangeBolt"], ["HexBolt", "HexFlangeBolt"], ["Standoff"], list(SEARCH.descendants("Fastener")), []]


@pytest.mark.parametrize("prop_key", PROP_KEYS)
@pytest.mark.parametrize("class_codes", SCOPES, ids=lambda c: "+".join(c) or "none")
def test_value_counts_equals_the_memory_repo(searchable: tuple[Neo4jProductRepo, InMemoryProductRepo],
                                             class_codes: list[str], prop_key: str) -> None:
    neo, mem = searchable
    assert dict(neo.value_counts(class_codes, prop_key)) == dict(mem.value_counts(class_codes, prop_key))


def test_value_counts_counts_missing_values_as_none(searchable: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    neo, _ = searchable
    counts = dict(neo.value_counts(["HexBolt"], "length"))
    assert counts[None] == 1 and counts[30.0] == 2  # T-B6은 길이가 없다
    assert sum(counts.values()) == 5 and all(isinstance(n, int) for n in counts.values())


def test_value_counts_query_starts_from_the_class_code_index(searchable: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    neo, _ = searchable
    ops = neo.client.read(lambda tx: operators(tx.run("PROFILE " + q.VALUE_COUNTS, class_codes=["HexBolt"], prop_key="material")
                                                .consume().profile))
    # 계획기가 데이터 규모에 따라 NodeUniqueIndexSeek 또는 NodeIndexScan(+필터)을 고른다. 둘 다 Class(code) 인덱스에서 출발한다
    assert any(op.startswith(("NodeUniqueIndexSeek", "NodeIndexScan")) and "pc:Class(code)" in details for op, details in ops), ops
    assert not any(op.startswith(("NodeByLabelScan", "AllNodesScan")) for op, _ in ops), ops


def test_value_counts_binds_the_property_key_as_a_parameter(searchable: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    """속성 키는 쿼리 문자열에 들어가지 않는다(원칙 12): 주입 문자열은 '없는 속성'일 뿐이고 아무것도 바꾸지 않는다."""
    neo, _ = searchable
    before = neo.client.read(lambda tx: tx.run("MATCH (p:Part) RETURN count(p) AS n").single()["n"])
    hostile = "x'}) DETACH DELETE p //"
    assert neo.value_counts(["HexBolt"], hostile) == [(None, 5)]
    assert neo.client.read(lambda tx: tx.run("MATCH (p:Part) RETURN count(p) AS n").single()["n"]) == before


@pytest.mark.parametrize(("class_code", "criteria"), REQUESTS)
def test_part_search_value_counts_equals_the_memory_repo(searchable: tuple[Neo4jProductRepo, InMemoryProductRepo], settings: Settings,
                                                         class_code: str, criteria: list[Any]) -> None:
    """조건이 있는 값별 개수가 Neo4j와 메모리 저장소에서 같고, 같은 조건 search의 값 분포와도 같다."""
    neo, mem = searchable
    used = {c.prop_key for c in criteria}
    group = next(p["prop_key"] for p in ps.search_properties(SEARCH, class_code) if p["prop_key"] not in used)
    from_neo = ps.value_counts(SEARCH, neo, class_code, group, criteria, settings)
    assert from_neo == ps.value_counts(SEARCH, mem, class_code, group, criteria, settings)
    searched = ps.search(SEARCH, neo, request(class_code, criteria, "all"), settings)
    assert from_neo.total == searched.total
    assert dict(from_neo.counts) == {v: sum(1 for i in searched.items if i["values"].get(group) == v)
                                     for v in {i["values"].get(group) for i in searched.items}}


def test_part_search_value_counts_without_criteria_equals_the_memory_repo(searchable: tuple[Neo4jProductRepo, InMemoryProductRepo],
                                                                          settings: Settings) -> None:
    neo, mem = searchable
    for class_code in ("MechanicalPart", "Fastener", "Bolt", "HexBolt", "Standoff"):
        for prop in ps.search_properties(SEARCH, class_code):
            key = prop["prop_key"]
            assert ps.value_counts(SEARCH, neo, class_code, key, [], settings) == ps.value_counts(SEARCH, mem, class_code, key, [], settings)


# ---------------------------------------------------------------- 일괄 상세 읽기


def test_get_part_details_equals_one_by_one_and_the_memory_repo(seeded: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    neo, mem = seeded
    wanted = ["P-00000000003", "P-00000000001", "NOPE", "P-00000000002", "P-00000000003"]
    batch = neo.get_part_details(wanted)
    assert set(batch) == {"P-00000000001", "P-00000000002", "P-00000000003"}  # 없는 품번은 키가 없다
    for part_no, detail in batch.items():
        assert detail == neo.get_part_detail(part_no)
        assert {k: v for k, v in detail.items() if k != "created_at"} == {k: v for k, v in mem.get_part_detail(part_no).items() if k != "created_at"}
    assert batch["P-00000000001"]["supplier_parts"] == [
        {"supplier": "SupplierB", "supplier_name": "가상 협력사 B", "supplier_part_no": "HB-0830", "source": "seed"}]
    assert neo.get_part_details([]) == {} and neo.get_part_details(["NOPE"]) == {}


def test_get_part_details_collects_each_parts_own_suppliers_and_documents(seeded: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    """UNWIND로 여러 품번을 한 번에 읽어도 협력사 품번·연결 문서가 부품끼리 섞이지 않는다."""
    neo, _ = seeded

    def link(tx: Any) -> None:
        tx.run(q.LINK_SUPPLIER_PART, part_no="P-00000000002", supplier="SupplierA", key="SupplierA|A100", supplier_part_no="A-100",
               source="input", review_id=REVIEW_A).consume()
        tx.run(q.LINK_SOURCE_DOC, doc_id="01JBX3K7Q2M4V8N6R1T5Y9W0Z1", part_no="P-00000000002").consume()
        tx.run(q.LINK_SOURCE_DOC, doc_id="01JBX3K7Q2M4V8N6R1T5Y9W0Z2", part_no="P-00000000003").consume()

    neo.client.write(link)
    batch = neo.get_part_details(["P-00000000001", "P-00000000002", "P-00000000003"])
    assert [s["supplier_part_no"] for s in batch["P-00000000001"]["supplier_parts"]] == ["HB-0830"]
    assert [s["supplier_part_no"] for s in batch["P-00000000002"]["supplier_parts"]] == ["A-100"]
    assert batch["P-00000000003"]["supplier_parts"] == []
    assert batch["P-00000000002"]["doc_ids"] == ["01JBX3K7Q2M4V8N6R1T5Y9W0Z1"] and batch["P-00000000003"]["doc_ids"] == ["01JBX3K7Q2M4V8N6R1T5Y9W0Z2"]
    for part_no, detail in batch.items():
        assert detail == neo.get_part_detail(part_no)


# ---------------------------------------------------------------- 검토 건이 만든 부품


def test_part_nos_created_by_review_equals_the_memory_repo(searchable: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    neo, mem = searchable
    a, b = neo.part_nos_created_by(REVIEW_A), neo.part_nos_created_by(REVIEW_B)
    assert a == mem.part_nos_created_by(REVIEW_A) and b == mem.part_nos_created_by(REVIEW_B)
    assert a and b and not set(a) & set(b) and a == sorted(a)
    assert {"T-N1", "T-N2"}.isdisjoint(a + b)  # 시드·검토 건 없는 품목은 빠진다
    assert neo.part_nos_created_by("01JBX3K7Q2M4V8N6R1T5Y9W0ZZ") == []


# ---------------------------------------------------------------- 협력사별 부품 수


def test_supplier_part_counts_equals_the_memory_repo_and_counts_distinct_parts(seeded: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    neo, mem = seeded
    assert neo.supplier_part_counts() == mem.supplier_part_counts() == [
        {"supplier": "SupplierA", "name": "가상 협력사 A", "supplier_part_count": 0, "part_count": 0},
        {"supplier": "SupplierB", "name": "가상 협력사 B", "supplier_part_count": 1, "part_count": 1}]

    def link(tx: Any) -> None:
        for key, no, part_no in (("SupplierB|HB0831", "HB-0831", "P-00000000001"), ("SupplierA|A100", "A-100", "P-00000000002")):
            tx.run(q.LINK_SUPPLIER_PART, part_no=part_no, supplier=key.split("|")[0], key=key, supplier_part_no=no, source="input",
                   review_id=REVIEW_A).consume()

    neo.client.write(link)
    for key, no, part_no in (("SupplierB|HB0831", "HB-0831", "P-00000000001"), ("SupplierA|A100", "A-100", "P-00000000002")):
        mem.master.supplier_parts[key] = part_no
        mem.master.supplier_part_refs[key] = {"supplier": key.split("|")[0], "supplier_part_no": no, "source": "input"}
    rows = neo.supplier_part_counts()
    assert rows == mem.supplier_part_counts()
    assert {r["supplier"]: (r["supplier_part_count"], r["part_count"]) for r in rows} == {"SupplierA": (1, 1), "SupplierB": (2, 1)}
    assert "HB-0830" not in str(rows) and "A-100" not in str(rows)  # 협력사 품번 값은 읽지 않는다
