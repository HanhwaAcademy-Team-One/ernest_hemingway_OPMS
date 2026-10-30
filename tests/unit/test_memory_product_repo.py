"""시드 검사(plan_seed)와 InMemoryProductRepo(PRD 10.6절). Neo4j 없이."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.seed import SeedError, plan_seed
from tests.ontology_util import BASE, edit_yaml

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"


@pytest.fixture
def repo() -> InMemoryProductRepo:
    return InMemoryProductRepo.from_seed(BASE, SEED_DIR)


@pytest.fixture
def seed(tmp_path: Path) -> Path:
    return Path(shutil.copytree(SEED_DIR, tmp_path / "seed"))


def test_find_by_supplier_part_uses_comparison_key(repo: InMemoryProductRepo) -> None:
    for text in ("HB-0830", "hb0830", "hb 0830"):
        assert repo.find_by_supplier_part("SupplierB", text) == "B-10234"
    assert repo.find_by_supplier_part("SupplierA", "HB-0830") is None


def test_find_candidates_filters_by_class_codes_and_blocking_key(repo: InMemoryProductRepo) -> None:
    family = BASE.descendants("Bolt")
    assert [c["part_no"] for c in repo.find_candidates(family, "Bolt|threadSize=M8")] == ["B-10234", "F-2001"]
    assert [c["part_no"] for c in repo.find_candidates(family, None)] == ["B-10234", "B-10235", "F-2001"]
    assert [c["part_no"] for c in repo.find_candidates(["HexBolt"], "Bolt|threadSize=M8")] == ["B-10234"]
    assert repo.find_candidates(family, "Bolt|threadSize=M12") == []


def test_get_part_returns_canonical_values(repo: InMemoryProductRepo) -> None:
    part = repo.get_part("F-2001")
    assert part == {"part_no": "F-2001", "class_code": "HexFlangeBolt",
                    "values": {"threadSize": "M8", "length": 25.0, "material": "SUS304", "surfaceTreatment": "ZincPlated",
                               "strengthGrade": "A2-70", "flangeDiameter": 17.0}}
    assert repo.get_part("B-99999") is None


def test_reservation_is_idempotent_and_void_gives_new_number(repo: InMemoryProductRepo) -> None:
    first = repo.reserve_part_no("01REVIEW")
    assert first == "P-000001"
    assert repo.reserve_part_no("01REVIEW") == first  # 같은 review_id면 같은 번호
    assert repo.reserve_part_no("01OTHER") == "P-000002"
    repo.void_reservation("01REVIEW", first)
    assert repo.reserve_part_no("01REVIEW") == "P-000003"  # 폐기한 번호는 다시 쓰지 않는다
    assert [r.status for r in repo.reservations["01REVIEW"]] == ["void", "active"]


def test_seed_plan_rows(seed: Path) -> None:
    plan = plan_seed(BASE, seed)
    b10234 = next(r for r in plan.parts if r.part_no == "B-10234")
    assert b10234.blocking_key == "Bolt|threadSize=M8"
    assert b10234.concepts == [{"prop": "material", "code": "SUS304"}, {"prop": "surfaceTreatment", "code": "ZincPlated"}]
    assert b10234.supplier_parts == [{"supplier": "SupplierB", "supplier_part_no": "HB-0830", "key": "SupplierB|HB0830"}]
    assert plan.suppliers == {"SupplierA": "가상 협력사 A", "SupplierB": "가상 협력사 B"}


def test_seed_with_unknown_supplier_fails(seed: Path) -> None:
    edit_yaml(seed / "parts.yaml", lambda d: d["parts"][0]["supplier_parts"][0].__setitem__("supplier", "SupplierZ"))
    with pytest.raises(SeedError, match="SupplierZ"):
        plan_seed(BASE, seed)


def test_seed_that_fails_validation_fails(seed: Path) -> None:
    edit_yaml(seed / "parts.yaml", lambda d: d["parts"][1]["props"].__setitem__("material", "Stainless"))
    with pytest.raises(SeedError, match="not_in_allowed"):
        plan_seed(BASE, seed)


def test_seed_with_non_leaf_class_fails(seed: Path) -> None:
    edit_yaml(seed / "parts.yaml", lambda d: d["parts"][1].__setitem__("class", "Bolt"))
    with pytest.raises(SeedError, match="리프 클래스가 아니다"):
        plan_seed(BASE, seed)
