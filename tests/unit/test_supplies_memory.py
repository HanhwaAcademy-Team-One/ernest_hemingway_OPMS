"""(협력사, 부품) 단가 SUPPLIES의 저장소 동작(KAN-supplier-price 6절). InMemoryProductRepo로 본다.
Neo4j판은 tests/integration/test_supplies_neo4j.py(같은 의미인지 동치로 비교한다).

- 같은 쌍에 같은 값이면 무변경(멱등), 다르면 accept_change가 거짓일 때 price_conflict로 롤백하고 아무것도 쓰지 않는다
- accept_change면 값만 바꾸고 source·review_id는 처음 값을 둔다(이력 없음)
- dry_run·재검증 실패는 단가와 함께 되돌린다. 협력사가 없으면 만들지 않고 롤백한다
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry import service
from registry.context import RegistryContext
from registry.ids import new_ulid
from registry.state import Issue
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.product_repo import RegisterRequest, RegisterResult, SupplierNameConflict, SupplyWrite
from registry.supply import InvalidSupplyValue
from tests.conftest import part_no_format
from tests.ontology_util import BASE

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
SEED_NO = "P-00000000001"  # 시드 품목(SupplierB의 HB-0830이 연결돼 있다)


@pytest.fixture
def repo() -> InMemoryProductRepo:
    return InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format())


def error_issue() -> list[Issue]:
    return [Issue(stage="register", level="error", prop_key="length", code="x", message="x", data=None)]


def request(review_id: str, part_no: str, *, supplies: SupplyWrite | None, link: bool = True, doc_id: str | None = None,
            dry_run: bool = False, revalidate_errors: bool = False) -> RegisterRequest:
    return RegisterRequest(
        review_id=review_id, doc_id=doc_id or f"doc-{review_id}", part_no=part_no, class_code="HexBolt", link=link,
        values={"threadSize": "M12", "length": 50.0}, concepts=[], concept_props=[], blocking_key="Bolt|threadSize=M12",
        lock_key="Bolt|threadSize=M12", class_codes=["HexBolt"], supplier_part=None, pinned_version=BASE.version,
        dry_run=dry_run, rescore=lambda _candidates: [],
        revalidate=lambda _cls, _values: error_issue() if revalidate_errors else [], supplies=supplies)


def price(supplier: str = "SupplierA", value: str = "120", currency: str = "KRW", *, accept: bool = False) -> SupplyWrite:
    return SupplyWrite.of(supplier, value, currency, accept_change=accept)


def register(repo: InMemoryProductRepo, review_id: str, supplies: SupplyWrite | None, **kwargs: Any) -> RegisterResult:
    return repo.register_part(request(review_id, SEED_NO, supplies=supplies, **kwargs))


# ---------------------------------------------------------------------------- 쓰기·읽기


def test_register_writes_one_supply_per_pair_and_reads_it_back(repo: InMemoryProductRepo) -> None:
    review_id = new_ulid()
    assert register(repo, review_id, price()).outcome == "committed"
    assert repo.find_supply("SupplierA", SEED_NO) == {
        "supplier": "SupplierA", "part_no": SEED_NO, "unit_price": "120", "currency": "KRW", "source": "document",
        "review_id": review_id}
    assert repo.find_supply("SupplierB", SEED_NO) is None and repo.find_supply("SupplierA", "P-00000000002") is None
    # 가격은 부품 속성이 아니다(3절): 부품 값·상세에 나오지 않는다
    part = repo.get_part(SEED_NO)
    assert part is not None and "unit_price" not in part["values"] and "unitPrice" not in part["values"]


def test_default_request_writes_no_supply(repo: InMemoryProductRepo) -> None:
    """supplies의 기본값은 None이다(기존 호출처는 그대로). 쓰지 않는다."""
    assert register(repo, new_ulid(), None).outcome == "committed"
    assert repo.list_supplies(None, None, 1, 10) == ([], 0)


def test_new_registration_writes_supply_with_the_new_part(repo: InMemoryProductRepo) -> None:
    review_id = new_ulid()
    part_no = repo.reserve_part_no(review_id)
    assert repo.register_part(request(review_id, part_no, link=False, supplies=price("SupplierB", "12.50", "usd"))).outcome == "committed"
    assert repo.find_supply("SupplierB", part_no) == {
        "supplier": "SupplierB", "part_no": part_no, "unit_price": "12.5", "currency": "USD", "source": "document",
        "review_id": review_id}


def test_input_source_is_kept_on_create(repo: InMemoryProductRepo) -> None:
    write = SupplyWrite.of("SupplierA", "5", "KRW", source="input")
    assert register(repo, new_ulid(), write).outcome == "committed"
    found = repo.find_supply("SupplierA", SEED_NO)
    assert found is not None and found["source"] == "input"


# ---------------------------------------------------------------------------- 멱등·충돌·갱신


def test_same_value_again_is_a_no_op_and_keeps_first_origin(repo: InMemoryProductRepo) -> None:
    first = new_ulid()
    register(repo, first, price())
    before = repo.find_supply("SupplierA", SEED_NO)
    for review_id in (first, new_ulid()):  # 같은 검토 건의 재실행, 다른 검토 건의 같은 값
        assert register(repo, review_id, SupplyWrite.of("SupplierA", "120.0", "krw", source="input")).outcome == "committed"
        assert repo.find_supply("SupplierA", SEED_NO) == before  # source·review_id도 처음 그대로
    assert repo.list_supplies(None, None, 1, 10)[1] == 1  # 같은 쌍에 하나


@pytest.mark.parametrize(("value", "currency"), [("130", "KRW"), ("120", "USD"), ("130", "USD")])
def test_different_value_rolls_back_with_price_conflict_and_writes_nothing(repo: InMemoryProductRepo, value: str,
                                                                          currency: str) -> None:
    register(repo, new_ulid(), price())
    before = repo.find_supply("SupplierA", SEED_NO)
    result = register(repo, new_ulid(), price(value=value, currency=currency))
    assert (result.outcome, result.code) == ("rolled_back", "price_conflict")
    assert result.data == {"supplier": "SupplierA", "part_no": SEED_NO, "existing_unit_price": "120",
                           "existing_currency": "KRW", "unit_price": value, "currency": currency}
    assert repo.find_supply("SupplierA", SEED_NO) == before


def test_conflict_rolls_back_the_whole_registration(repo: InMemoryProductRepo) -> None:
    """같은 트랜잭션이라 새 부품·문서 연결·예약 전환도 함께 되돌아간다."""
    first = new_ulid()
    part_no = repo.reserve_part_no(first)
    assert repo.register_part(request(first, part_no, link=False, supplies=price())).outcome == "committed"
    second = new_ulid()
    other_no = repo.reserve_part_no(second)
    # 같은 부품 번호에 연결하는 척: 둘째는 첫 부품에 연결(link)하며 다른 단가를 준다. 신규 부품은 만들지 않는다
    result = repo.register_part(request(second, part_no, link=True, supplies=price(value="999"), doc_id="doc-other"))
    assert (result.outcome, result.code) == ("rolled_back", "price_conflict")
    assert "doc-other" not in repo.master.source_docs
    assert other_no not in repo.parts and [r.status for r in repo.reservations[second]] == ["active"]
    assert repo.find_supply("SupplierA", part_no)["unit_price"] == "120"  # type: ignore[index]


def test_accept_change_updates_value_but_keeps_first_source_and_review(repo: InMemoryProductRepo) -> None:
    first = new_ulid()
    register(repo, first, price())
    changed = register(repo, new_ulid(), SupplyWrite.of("SupplierA", "130", "usd", accept_change=True, source="input"))
    assert changed.outcome == "committed"
    assert repo.find_supply("SupplierA", SEED_NO) == {
        "supplier": "SupplierA", "part_no": SEED_NO, "unit_price": "130", "currency": "USD", "source": "document",
        "review_id": first}


def test_accept_change_without_difference_changes_nothing(repo: InMemoryProductRepo) -> None:
    register(repo, new_ulid(), price())
    before = repo.find_supply("SupplierA", SEED_NO)
    assert register(repo, new_ulid(), price(accept=True)).outcome == "committed"
    assert repo.find_supply("SupplierA", SEED_NO) == before


def test_pairs_are_independent(repo: InMemoryProductRepo) -> None:
    register(repo, new_ulid(), price("SupplierA", "120"))
    assert register(repo, new_ulid(), price("SupplierB", "99", "USD")).outcome == "committed"  # 다른 협력사는 충돌이 아니다
    other = repo.reserve_part_no("R9")
    assert repo.register_part(request("R9", other, link=False, supplies=price("SupplierA", "1"))).outcome == "committed"
    assert repo.list_supplies(None, None, 1, 10)[1] == 3


# ---------------------------------------------------------------------------- 롤백


def test_dry_run_writes_nothing(repo: InMemoryProductRepo) -> None:
    result = register(repo, new_ulid(), price(), dry_run=True)
    assert result.outcome == "dry_run"
    assert repo.find_supply("SupplierA", SEED_NO) is None


def test_dry_run_does_not_change_an_existing_supply_either(repo: InMemoryProductRepo) -> None:
    register(repo, new_ulid(), price())
    result = register(repo, new_ulid(), price(value="130", accept=True), dry_run=True)
    assert result.outcome == "dry_run"
    found = repo.find_supply("SupplierA", SEED_NO)
    assert found is not None and found["unit_price"] == "120"


def test_revalidation_failure_rolls_the_supply_back(repo: InMemoryProductRepo) -> None:
    review_id = new_ulid()
    part_no = repo.reserve_part_no(review_id)
    result = repo.register_part(request(review_id, part_no, link=False, supplies=price(), revalidate_errors=True))
    assert (result.outcome, result.code) == ("rolled_back", "revalidation_failed")
    assert part_no not in repo.parts and repo.list_supplies(None, None, 1, 10) == ([], 0)


def test_unknown_supplier_is_not_created_and_rolls_back(repo: InMemoryProductRepo) -> None:
    result = register(repo, new_ulid(), price("NoSuchSupplier"))
    assert (result.outcome, result.code) == ("rolled_back", "revalidation_failed")
    assert result.data == {"props": [], "reason": "supplier_missing", "supplier": "NoSuchSupplier"}
    assert "NoSuchSupplier" not in repo.suppliers and repo.list_supplies(None, None, 1, 10) == ([], 0)
    assert repo.master.source_docs == {}  # 문서 연결도 없다


def test_supplier_created_by_supplier_add_can_have_a_supply(repo: InMemoryProductRepo) -> None:
    assert repo.create_supplier("NewCo", "신규 협력사") is True
    assert register(repo, new_ulid(), price("NewCo", "7")).outcome == "committed"


# ---------------------------------------------------------------------------- 재실행 경로(ALREADY_REGISTERED)


def test_already_registered_path_still_writes_the_supply_of_another_review(repo: InMemoryProductRepo) -> None:
    """같은 문서의 다른 검토 건이 이 품번을 먼저 잇었어도(M15) 이 건의 단가(다른 협력사)는 쓴다. 쓰기는 멱등이다."""
    assert register(repo, "R1", price("SupplierA", "120"), doc_id="shared-doc").outcome == "committed"
    assert register(repo, "R2", price("SupplierB", "99", "USD"), doc_id="shared-doc").outcome == "committed"
    assert repo.find_supply("SupplierB", SEED_NO) == {
        "supplier": "SupplierB", "part_no": SEED_NO, "unit_price": "99", "currency": "USD", "source": "document",
        "review_id": "R2"}
    assert register(repo, "R2", price("SupplierB", "99", "USD"), doc_id="shared-doc").outcome == "committed"  # 재실행
    assert repo.list_supplies(None, None, 1, 10)[1] == 2


def test_already_registered_path_reports_conflict_and_dry_run(repo: InMemoryProductRepo) -> None:
    register(repo, "R1", price(), doc_id="shared-doc")
    conflict = register(repo, "R2", price(value="130"), doc_id="shared-doc")
    assert (conflict.outcome, conflict.code) == ("rolled_back", "price_conflict")
    dry = register(repo, "R3", price("SupplierB", "5"), doc_id="shared-doc", dry_run=True)
    assert dry.outcome == "dry_run" and repo.find_supply("SupplierB", SEED_NO) is None


def test_already_registered_path_without_supplies_is_unchanged(repo: InMemoryProductRepo) -> None:
    register(repo, "R1", price(), doc_id="shared-doc")
    assert register(repo, "R2", None, doc_id="shared-doc").outcome == "committed"
    assert repo.list_supplies(None, None, 1, 10)[1] == 1


# ---------------------------------------------------------------------------- list_supplies


def test_list_supplies_filters_sorts_and_pages(repo: InMemoryProductRepo) -> None:
    for review_id, supplier, value in (("R1", "SupplierB", "2"), ("R2", "SupplierA", "1")):
        register(repo, review_id, price(supplier, value))
    other = repo.reserve_part_no("R3")
    repo.register_part(request("R3", other, link=False, supplies=price("SupplierA", "3")))
    rows, total = repo.list_supplies(None, None, 1, 10)
    assert total == 3 and [(r["supplier"], r["part_no"]) for r in rows] == [
        ("SupplierA", SEED_NO), ("SupplierA", other), ("SupplierB", SEED_NO)]  # 협력사 코드·품번순
    assert [r["supplier"] for r in repo.list_supplies("SupplierB", None, 1, 10)[0]] == ["SupplierB"]
    assert repo.list_supplies(None, SEED_NO, 1, 10)[1] == 2
    assert repo.list_supplies("SupplierA", SEED_NO, 1, 10)[1] == 1
    page2, total2 = repo.list_supplies(None, None, 2, 2)
    assert total2 == 3 and [(r["supplier"], r["part_no"]) for r in page2] == [("SupplierB", SEED_NO)]
    assert repo.list_supplies("NoSuch", None, 1, 10) == ([], 0)


# ---------------------------------------------------------------------------- create_supplier


def test_create_supplier_is_idempotent_and_never_overwrites(repo: InMemoryProductRepo) -> None:
    assert repo.create_supplier("NewCo", "신규 협력사") is True
    assert repo.create_supplier("NewCo", " 신규 협력사 ") is False  # 같은 이름(공백은 뗀다)
    with pytest.raises(SupplierNameConflict) as exc:
        repo.create_supplier("NewCo", "다른 이름")
    assert (exc.value.code, exc.value.existing, exc.value.given) == ("NewCo", "신규 협력사", "다른 이름")
    assert dict((s["code"], s["name"]) for s in repo.list_suppliers())["NewCo"] == "신규 협력사"
    with pytest.raises(SupplierNameConflict):  # 시드 협력사의 이름도 덮어쓰지 않는다
        repo.create_supplier("SupplierA", "바꾼 이름")


@pytest.mark.parametrize(("code", "name"), [("", "x"), ("A B", "x"), ("A|B", "x"), ("ok", "  ")])
def test_create_supplier_refuses_bad_input_and_writes_nothing(repo: InMemoryProductRepo, code: str, name: str) -> None:
    before = repo.list_suppliers()
    with pytest.raises(InvalidSupplyValue):
        repo.create_supplier(code, name)
    assert repo.list_suppliers() == before


def test_check_supplier_accepts_a_supplier_made_by_supplier_add(ctx: RegistryContext) -> None:
    assert isinstance(ctx.products, InMemoryProductRepo)
    with pytest.raises(service.UnknownSupplier):
        service.check_supplier(ctx, "NewCo")
    ctx.products.create_supplier("NewCo", "신규 협력사")
    assert service.check_supplier(ctx, "NewCo") == "NewCo"  # UNKNOWN_SUPPLIER 검사는 고칠 필요가 없다
