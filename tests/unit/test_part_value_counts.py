"""챗봇 부품 읽기 통로의 저장소·코어 함수(KAN-130): part_search.value_counts, ProductRepo의 value_counts·get_part_details·
part_nos_created_by·supplier_part_counts(메모리 구현). Neo4j 구현과 같은 의미는 tests/integration/test_chat_reads_neo4j.py가 맞춰 본다."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from registry import part_search as ps
from registry.config import Settings
from registry.stores.memory_product_repo import InMemoryProductRepo
from tests.conftest import part_no_format
from tests.ontology_util import BASE
from tests.part_search_util import PARTS, REQUESTS, eq, memory_repo, request, rng, search_snapshot, with_search

SEARCH = search_snapshot()
SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
BIG = 100  # 검색 쪽 크기(테스트 데이터 전부가 한 쪽에 들어온다)


@pytest.fixture
def repo() -> InMemoryProductRepo:
    return memory_repo(SEARCH)


@pytest.fixture
def seeded() -> InMemoryProductRepo:
    return InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format())


def expected(class_codes: set[str], prop_key: str) -> dict[Any, int]:
    """독립 기대값: PARTS 표에서 직접 센다(저장소·검색 코드를 거치지 않는다)."""
    return dict(Counter(row.values.get(prop_key) for row in PARTS if row.class_code in class_codes and row.class_code in SEARCH.classes))


# ---------------------------------------------------------------- part_search.value_counts: 조건 없음(저장소 집계)


def test_counts_without_criteria_group_by_stored_value_and_count_missing_as_none(repo: InMemoryProductRepo, settings: Settings) -> None:
    found = ps.value_counts(SEARCH, repo, "HexBolt", "length", [], settings)
    assert dict(found.counts) == expected({"HexBolt"}, "length")
    assert dict(found.counts)[None] == 1  # T-B6은 길이가 없다
    assert found.total == sum(n for _, n in found.counts) == 5 and (found.class_code, found.prop_key) == ("HexBolt", "length")


def test_counts_include_descendant_classes(repo: InMemoryProductRepo, settings: Settings) -> None:
    family = set(SEARCH.descendants("Fastener"))
    found = ps.value_counts(SEARCH, repo, "Fastener", "material", [], settings)
    assert dict(found.counts) == expected(family, "material") and found.total == sum(expected(family, "material").values())


def test_counts_are_sorted_by_count_then_value_with_missing_last_among_equals(repo: InMemoryProductRepo, settings: Settings) -> None:
    found = ps.value_counts(SEARCH, repo, "HexBolt", "length", [], settings)
    assert [n for _, n in found.counts] == sorted((n for _, n in found.counts), reverse=True)
    ones = [v for v, n in found.counts if n == 1]
    assert ones[-1] is None and [v for v in ones if v is not None] == sorted(v for v in ones if v is not None)


def test_counts_unknown_property_or_class_are_errors(repo: InMemoryProductRepo, settings: Settings) -> None:
    with pytest.raises(ps.CriteriaInvalid) as caught:
        ps.value_counts(SEARCH, repo, "HexBolt", "noSuchProp", [], settings)
    assert caught.value.errors[0]["reason"] == "unknown_property"
    with pytest.raises(ps.ClassNotFound):
        ps.value_counts(SEARCH, repo, "NoSuchClass", "material", [], settings)
    with pytest.raises(ps.CriteriaInvalid):  # 그 클래스의 검색 칸에 없는 속성(플랜지 지름은 HexBolt에 없다)
        ps.value_counts(SEARCH, repo, "HexBolt", "flangeDiameter", [], settings)


# ---------------------------------------------------------------- part_search.value_counts: 조건 있음(search와 같은 일치 판단)


@pytest.mark.parametrize(("class_code", "criteria"), REQUESTS)
def test_counts_with_criteria_equal_the_values_of_the_matching_search_items(repo: InMemoryProductRepo, settings: Settings,
                                                                           class_code: str, criteria: list[Any]) -> None:
    """불변식: 조건이 있는 값별 개수 = 같은 조건 search(mode=all)가 남긴 부품의 값 분포(허용오차·개념 펼침 포함)."""
    searched = ps.search(SEARCH, repo, request(class_code, criteria, "all", BIG), settings)
    used = {c.prop_key for c in criteria}
    group = next(p["prop_key"] for p in ps.search_properties(SEARCH, class_code) if p["prop_key"] not in used)
    found = ps.value_counts(SEARCH, repo, class_code, group, criteria, settings)
    assert dict(found.counts) == dict(Counter(item["values"].get(group) for item in searched.items)) and found.total == searched.total


def test_counts_with_a_range_criterion_include_the_boundary(repo: InMemoryProductRepo, settings: Settings) -> None:
    found = ps.value_counts(SEARCH, repo, "HexBolt", "material", [rng("length", "30", "40")], settings)
    assert dict(found.counts) == dict(Counter(r.values["material"] for r in PARTS if r.class_code == "HexBolt" and 30 <= r.values.get("length", -1) <= 40))


def test_counts_with_criteria_stop_at_the_scan_limit_instead_of_cutting(repo: InMemoryProductRepo, settings: Settings) -> None:
    tight = with_search(settings, max_scan=2)
    with pytest.raises(ps.SearchTooBroad):
        ps.value_counts(SEARCH, repo, "Fastener", "material", [eq("threadSize", "M8")], tight)


def test_counts_without_criteria_do_not_depend_on_the_scan_limit(repo: InMemoryProductRepo, settings: Settings) -> None:
    tight = with_search(settings, max_scan=1)
    found = ps.value_counts(SEARCH, repo, "Fastener", "material", [], tight)  # 후보를 읽지 않으니 max_scan에 걸리지 않는다
    assert found.total == sum(expected(set(SEARCH.descendants("Fastener")), "material").values())


def test_counts_with_invalid_criteria_raise_like_search(repo: InMemoryProductRepo, settings: Settings) -> None:
    with pytest.raises(ps.CriteriaInvalid) as caught:
        ps.value_counts(SEARCH, repo, "HexBolt", "material", [eq("noSuchProp", "x")], settings)
    assert caught.value.errors[0]["reason"] == "unknown_property"


def test_search_still_returns_the_same_pages_after_the_refactor(repo: InMemoryProductRepo, settings: Settings) -> None:
    """search를 _kept_rows로 나눴어도 기존 동작이 같다: 쪽 자르기·total·scanned."""
    whole = ps.search(SEARCH, repo, request("HexBolt", [eq("threadSize", "M8")], "all", BIG), settings)
    page = ps.search(SEARCH, repo, request("HexBolt", [eq("threadSize", "M8")], "all", 2), settings)
    assert page.total == whole.total == 3 and [i["part_no"] for i in page.items] == [i["part_no"] for i in whole.items][:2]
    assert page.size == 2 and page.scanned >= page.total


# ---------------------------------------------------------------- ProductRepo(메모리) 읽기 함수


def test_repo_value_counts_matches_the_table(repo: InMemoryProductRepo) -> None:
    assert dict(repo.value_counts(["HexBolt", "HexFlangeBolt"], "material")) == expected({"HexBolt", "HexFlangeBolt"}, "material")
    assert repo.value_counts([], "material") == [] and repo.value_counts(["HexBolt"], "noSuchProp") == [(None, 5)]


def test_repo_get_part_details_matches_one_by_one_and_skips_missing(seeded: InMemoryProductRepo) -> None:
    wanted = ["P-00000000003", "NOPE", "P-00000000001", "P-00000000003"]
    batch = seeded.get_part_details(wanted)
    assert list(batch) == ["P-00000000003", "P-00000000001"]  # 요청 순서·중복 없음·없는 품번은 키가 없다
    assert all(batch[no] == seeded.get_part_detail(no) for no in batch) and seeded.get_part_details([]) == {}


def test_repo_part_nos_created_by_review(seeded: InMemoryProductRepo) -> None:
    seeded.master.parts["P-00000000002"].created_by_review = "01JBX3K7Q2M4V8N6R1T5Y9W0ZA"
    seeded.master.parts["P-00000000001"].created_by_review = "01JBX3K7Q2M4V8N6R1T5Y9W0ZA"
    assert seeded.part_nos_created_by("01JBX3K7Q2M4V8N6R1T5Y9W0ZA") == ["P-00000000001", "P-00000000002"]
    assert seeded.part_nos_created_by("01JBX3K7Q2M4V8N6R1T5Y9W0ZB") == []


def test_repo_supplier_part_counts_are_counts_only(seeded: InMemoryProductRepo) -> None:
    rows = seeded.supplier_part_counts()
    assert rows == [{"supplier": "SupplierA", "name": "가상 협력사 A", "supplier_part_count": 0, "part_count": 0},
                    {"supplier": "SupplierB", "name": "가상 협력사 B", "supplier_part_count": 1, "part_count": 1}]
    assert "HB-0830" not in str(rows)  # 협력사 품번 값은 담지 않는다


def test_repo_supplier_part_counts_count_distinct_parts(seeded: InMemoryProductRepo) -> None:
    """한 부품에 협력사 품번이 둘 연결되면 협력사 품번 수는 2, 부품 수는 1이다."""
    seeded.master.supplier_parts["SupplierB|HB0831"] = "P-00000000001"
    seeded.master.supplier_part_refs["SupplierB|HB0831"] = {"supplier": "SupplierB", "supplier_part_no": "HB-0831", "source": "input"}
    seeded.master.supplier_parts["SupplierA|X1"] = "P-00000000002"
    seeded.master.supplier_part_refs["SupplierA|X1"] = {"supplier": "SupplierA", "supplier_part_no": "X-1", "source": "input"}
    by_supplier = {r["supplier"]: r for r in seeded.supplier_part_counts()}
    assert (by_supplier["SupplierB"]["supplier_part_count"], by_supplier["SupplierB"]["part_count"]) == (2, 1)
    assert (by_supplier["SupplierA"]["supplier_part_count"], by_supplier["SupplierA"]["part_count"]) == (1, 1)
