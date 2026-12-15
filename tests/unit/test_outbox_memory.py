"""ERP 연동 준비의 outbox 이벤트(KAN-supplier-price 7절). InMemoryProductRepo로 본다.
Neo4j판과의 동치·MERGE 멱등·동시 쓰기는 tests/integration/test_outbox_neo4j.py.

- 이벤트 세 종류의 생성 조건: supplier.created(supplier add가 새로 만들 때), supply.created(단가를 처음 쓸 때),
  supply.price_changed(accept_change로 값이 바뀔 때)
- 이벤트가 없는 경우: 같은 단가 재등록(keep), price_conflict·dry_run·재검증 실패·협력사 없음 롤백, 시드로 만든 협력사·부품
- 같은 검토 건의 재시도는 같은 event_id, 다른 검토 건의 변경은 새 이벤트
- payload는 JSON 문자열에서 풀린 dict이고 단가는 문자열이다. list_outbox_events의 커서·limit·종류 필터
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from registry import outbox
from registry.ids import new_ulid
from registry.outbox import InvalidOutboxRead
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.product_repo import SupplierNameConflict, SupplyWrite
from registry.supply import InvalidSupplyValue
from tests.conftest import part_no_format
from tests.ontology_util import BASE
from tests.outbox_util import SEED_NO, keys, price, request

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
ALL = (None, 1000, None)


@pytest.fixture
def repo() -> InMemoryProductRepo:
    return InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format())


def events(repo: InMemoryProductRepo) -> list[dict]:
    return repo.list_outbox_events(*ALL)


def register(repo: InMemoryProductRepo, review_id: str, supplies: SupplyWrite | None, **kwargs: object):  # type: ignore[no-untyped-def]
    return repo.register_part(request(review_id, SEED_NO, supplies=supplies, **kwargs))  # type: ignore[arg-type]


# ---------------------------------------------------------------------------- 이벤트가 생기는 경우


def test_supply_created_event_has_key_origin_and_string_price(repo: InMemoryProductRepo) -> None:
    assert events(repo) == []  # 시드 협력사·부품·관계는 이벤트가 없다
    assert register(repo, new_ulid(), price("SupplierA", "120.00", "krw")).outcome == "committed"
    [event] = events(repo)
    outbox.check_event_id(event["event_id"])  # ULID
    assert event["event_key"] == f"supply.created:SupplierA|{SEED_NO}"
    assert (event["type"], event["record_origin"]) == ("supply.created", "review")
    assert event["occurred_at"].endswith("+00:00")
    assert event["payload"] == {"supplier_code": "SupplierA", "part_no": SEED_NO, "unit_price": "120", "currency": "KRW"}
    assert isinstance(event["payload"]["unit_price"], str)  # float·정규화 키가 아니라 정규형 문자열


def test_new_part_registration_with_supply_emits_supply_created_with_the_new_part_no(repo: InMemoryProductRepo) -> None:
    review_id = new_ulid()
    part_no = repo.reserve_part_no(review_id)
    assert repo.register_part(request(review_id, part_no, link=False, supplies=price("SupplierB", "12.50", "usd"))).outcome == "committed"
    [event] = events(repo)
    assert event["event_key"] == f"supply.created:SupplierB|{part_no}"
    assert event["payload"]["part_no"] == part_no and event["payload"]["unit_price"] == "12.5"


def test_price_change_emits_price_changed_with_previous_and_new_values(repo: InMemoryProductRepo) -> None:
    register(repo, new_ulid(), price("SupplierA", "120", "KRW"))
    changer = new_ulid()
    assert register(repo, changer, price("SupplierA", "130.5", "usd", accept=True)).outcome == "committed"
    created, changed = events(repo)
    assert created["type"] == "supply.created"  # 처음 값 그대로. 이벤트는 고치지 않는다
    assert created["payload"]["unit_price"] == "120"
    assert changed["event_key"] == f"supply.price_changed:SupplierA|{SEED_NO}:{changer}"
    assert (changed["type"], changed["record_origin"]) == ("supply.price_changed", "review")
    assert changed["payload"] == {"supplier_code": "SupplierA", "part_no": SEED_NO, "unit_price": "130.5", "currency": "USD",
                                  "previous_unit_price": "120", "previous_currency": "KRW"}


def test_supplier_created_event_only_when_supplier_add_makes_a_new_supplier(repo: InMemoryProductRepo) -> None:
    assert repo.create_supplier("NewCo", " 신규 협력사 ") is True
    [event] = events(repo)
    assert event["event_key"] == "supplier.created:NewCo"
    assert (event["type"], event["record_origin"]) == ("supplier.created", "admin")  # 검토 건이 만든 기록이 아니다
    assert event["payload"] == {"supplier_code": "NewCo", "supplier_name": "신규 협력사"}  # 이름은 다듬은 값, 원래 표기
    assert repo.create_supplier("NewCo", "신규 협력사") is False  # 멱등: 이벤트 없음
    assert [e["event_id"] for e in events(repo)] == [event["event_id"]]


def test_failed_supplier_creation_emits_nothing(repo: InMemoryProductRepo) -> None:
    with pytest.raises(SupplierNameConflict):
        repo.create_supplier("SupplierA", "바꾼 이름")  # 시드 협력사의 이름 충돌
    for code, name in (("", "x"), ("A|B", "x"), ("ok", "  ")):
        with pytest.raises(InvalidSupplyValue):
            repo.create_supplier(code, name)
    assert events(repo) == []


# ---------------------------------------------------------------------------- 이벤트가 없는 경우


def test_same_value_again_emits_nothing_and_keeps_the_event(repo: InMemoryProductRepo) -> None:
    first = new_ulid()
    register(repo, first, price())
    before = events(repo)
    for review_id in (first, new_ulid()):  # 같은 검토 건의 재실행, 다른 검토 건의 같은 값
        assert register(repo, review_id, SupplyWrite.of("SupplierA", "120.0", "krw", accept_change=True)).outcome == "committed"
    assert events(repo) == before  # keep: 이벤트 하나, event_id 그대로


def test_price_conflict_rolls_back_with_no_event(repo: InMemoryProductRepo) -> None:
    register(repo, new_ulid(), price())
    before = events(repo)
    result = register(repo, new_ulid(), price(value="130"))
    assert (result.outcome, result.code) == ("rolled_back", "price_conflict")
    assert events(repo) == before


def test_dry_run_emits_nothing_for_create_and_for_update(repo: InMemoryProductRepo) -> None:
    assert register(repo, new_ulid(), price(), dry_run=True).outcome == "dry_run"
    assert events(repo) == []
    register(repo, new_ulid(), price())
    before = events(repo)
    assert register(repo, new_ulid(), price(value="130", accept=True), dry_run=True).outcome == "dry_run"
    assert events(repo) == before


def test_revalidation_failure_and_unknown_supplier_emit_nothing(repo: InMemoryProductRepo) -> None:
    review_id = new_ulid()
    part_no = repo.reserve_part_no(review_id)
    result = repo.register_part(request(review_id, part_no, link=False, supplies=price(), revalidate_errors=True))
    assert (result.outcome, result.code) == ("rolled_back", "revalidation_failed")
    assert register(repo, new_ulid(), price("NoSuchSupplier")).code == "revalidation_failed"
    assert events(repo) == []


def test_registration_without_supplies_emits_nothing(repo: InMemoryProductRepo) -> None:
    assert register(repo, new_ulid(), None).outcome == "committed"
    assert events(repo) == []


def test_seeded_suppliers_and_parts_have_no_events(repo: InMemoryProductRepo) -> None:
    """시드는 이벤트를 만들지 않는다. 시드 품목에 검토 건이 단가를 쓰면 그 단가의 이벤트는 review 출처다."""
    assert repo.list_suppliers() and repo.parts and events(repo) == []
    register(repo, new_ulid(), price("SupplierB", "5", "KRW"))
    assert {e["record_origin"] for e in events(repo)} == {"review"}


def test_a_rolled_back_registration_keeps_earlier_events_and_a_supplier_event(repo: InMemoryProductRepo) -> None:
    """이벤트는 master 안이라 등록 롤백(복사본 버림)이 앞선 이벤트를 지우지 않는다."""
    repo.create_supplier("NewCo", "신규 협력사")
    register(repo, new_ulid(), price("NewCo", "7"))
    before = events(repo)
    assert len(before) == 2
    register(repo, new_ulid(), price("NewCo", "8"))  # price_conflict
    assert events(repo) == before


# ---------------------------------------------------------------------------- 멱등·검토 건 단위


def test_retry_of_the_same_review_keeps_the_same_event_id(repo: InMemoryProductRepo) -> None:
    """같은 검토 건이 다시 갱신해도(앞 변경이 뒤 검토 건에 덮인 뒤) price_changed는 새로 만들어지지 않는다(event_key MERGE)."""
    register(repo, new_ulid(), price("SupplierA", "120"))
    r2, r3 = new_ulid(), new_ulid()
    register(repo, r2, price("SupplierA", "130", accept=True))
    after_r2 = events(repo)
    register(repo, r3, price("SupplierA", "140", accept=True))
    assert len(events(repo)) == 3
    register(repo, r2, price("SupplierA", "130", accept=True))  # r2 재시도: 값은 다시 130이 되지만 r2의 이벤트는 이미 있다
    again = events(repo)
    assert len(again) == 3
    assert [e for e in again if e["event_key"].endswith(f":{r2}")] == [e for e in after_r2 if e["event_key"].endswith(f":{r2}")]


def test_another_review_changing_the_same_pair_makes_a_new_event(repo: InMemoryProductRepo) -> None:
    register(repo, new_ulid(), price("SupplierA", "120"))
    r2, r3 = new_ulid(), new_ulid()
    register(repo, r2, price("SupplierA", "130", accept=True))
    register(repo, r3, price("SupplierA", "140", accept=True))
    changed = [e for e in events(repo) if e["type"] == "supply.price_changed"]
    assert {e["event_key"] for e in changed} == {f"supply.price_changed:SupplierA|{SEED_NO}:{r2}",
                                                 f"supply.price_changed:SupplierA|{SEED_NO}:{r3}"}
    by_key = {e["event_key"]: e["payload"] for e in changed}
    assert by_key[f"supply.price_changed:SupplierA|{SEED_NO}:{r3}"]["previous_unit_price"] == "130"
    assert len({e["event_id"] for e in events(repo)}) == 3  # event_id는 모두 다르다


def test_already_registered_path_emits_the_event_of_another_review(repo: InMemoryProductRepo) -> None:
    """같은 문서의 다른 검토 건이 먼저 이 품번을 이었어도(ALREADY_REGISTERED) 이 건의 단가 이벤트가 생기고, 재실행은 늘리지 않는다."""
    register(repo, new_ulid(), price("SupplierA", "120"), doc_id="shared")
    other = new_ulid()
    assert register(repo, other, price("SupplierB", "99", "USD"), doc_id="shared").outcome == "committed"
    assert sorted(keys(events(repo))) == [("supply.created", f"supply.created:SupplierA|{SEED_NO}"),
                                          ("supply.created", f"supply.created:SupplierB|{SEED_NO}")]
    before = events(repo)
    assert register(repo, other, price("SupplierB", "99", "USD"), doc_id="shared").outcome == "committed"
    assert events(repo) == before
    dry = register(repo, new_ulid(), price("SupplierA", "5", accept=True), doc_id="shared", dry_run=True)
    assert dry.outcome == "dry_run" and events(repo) == before


# ---------------------------------------------------------------------------- payload 모양


def test_payload_is_one_json_string_with_only_the_agreed_fields(repo: InMemoryProductRepo) -> None:
    repo.create_supplier("NewCo", "신규 협력사")
    register(repo, new_ulid(), price("SupplierA", "120"))
    register(repo, new_ulid(), price("SupplierA", "1.5", "EUR", accept=True))
    fields = {e["type"]: set(e["payload"]) for e in events(repo)}
    assert fields == {"supplier.created": {"supplier_code", "supplier_name"},
                      "supply.created": {"supplier_code", "part_no", "unit_price", "currency"},
                      "supply.price_changed": {"supplier_code", "part_no", "unit_price", "currency", "previous_unit_price",
                                               "previous_currency"}}
    # 저장은 JSON 문자열 하나다(Neo4j 속성은 중첩 맵을 못 가진다). 키 순서가 고정된 한 줄이다
    for stored in repo.master.outbox.values():
        assert isinstance(stored["payload"], str) and "\n" not in stored["payload"]
        assert stored["payload"] == json.dumps(json.loads(stored["payload"]), ensure_ascii=False, sort_keys=True,
                                               separators=(",", ":"))


def test_draft_rejects_an_unknown_type_or_origin() -> None:
    with pytest.raises(ValueError):
        outbox.OutboxDraft("k", "supply.deleted", "review", "{}")
    with pytest.raises(ValueError):
        outbox.OutboxDraft("k", "supply.created", "seed", "{}")


# ---------------------------------------------------------------------------- list_outbox_events


def seeded_events(repo: InMemoryProductRepo) -> list[dict]:
    repo.create_supplier("NewCo", "신규 협력사")
    register(repo, new_ulid(), price("SupplierA", "120"))
    register(repo, new_ulid(), price("SupplierB", "9", "USD"))
    register(repo, new_ulid(), price("SupplierA", "130", accept=True))
    return events(repo)


def test_events_come_in_event_id_order(repo: InMemoryProductRepo) -> None:
    rows = seeded_events(repo)
    assert len(rows) == 4
    assert [e["event_id"] for e in rows] == sorted(e["event_id"] for e in rows)


def test_since_is_an_exclusive_cursor_and_pages_do_not_overlap(repo: InMemoryProductRepo) -> None:
    rows = seeded_events(repo)
    assert repo.list_outbox_events(None, 2, None) == rows[:2]
    assert repo.list_outbox_events(rows[1]["event_id"], 2, None) == rows[2:]
    assert repo.list_outbox_events(rows[-1]["event_id"], 10, None) == []  # 끝에서는 빈 목록
    assert repo.list_outbox_events("0" * 26, 10, None) == rows  # 처음 커서 아래는 전부
    pages, cursor = [], None
    while page := repo.list_outbox_events(cursor, 3, None):
        pages += page
        cursor = page[-1]["event_id"]
    assert pages == rows


def test_type_filter_and_limit_combine(repo: InMemoryProductRepo) -> None:
    rows = seeded_events(repo)
    created = [e for e in rows if e["type"] == "supply.created"]
    assert repo.list_outbox_events(None, 10, "supply.created") == created
    assert repo.list_outbox_events(created[0]["event_id"], 10, "supply.created") == created[1:]
    assert repo.list_outbox_events(None, 1, "supply.created") == created[:1]
    assert repo.list_outbox_events(None, 10, "supplier.created") == [e for e in rows if e["type"] == "supplier.created"]


@pytest.mark.parametrize(("since", "limit", "event_type"), [
    ("not-a-ulid", 10, None), ("01arz3ndektsv4rrffq69g5fav", 10, None),  # 대문자 정규형이 아니다
    (None, 0, None), (None, -1, None), (None, True, None), (None, 10, "supply.deleted")])
def test_invalid_read_conditions_are_refused(repo: InMemoryProductRepo, since: str | None, limit: int,
                                             event_type: str | None) -> None:
    with pytest.raises(InvalidOutboxRead):
        repo.list_outbox_events(since, limit, event_type)


def test_listing_does_not_change_anything(repo: InMemoryProductRepo) -> None:
    seeded_events(repo)
    before = repo.list_outbox_events(*ALL)
    repo.list_outbox_events(None, 1, "supply.created")
    assert repo.list_outbox_events(*ALL) == before
    assert before[0]["payload"] is not None
    before[0]["payload"]["unit_price"] = "tampered"  # 돌려준 dict를 바꿔도 저장소는 그대로다
    assert repo.list_outbox_events(*ALL)[0]["payload"].get("unit_price") != "tampered"


def test_check_event_id_normalizes_case_and_blanks() -> None:
    ulid = new_ulid()
    assert outbox.check_event_id(f" {ulid.lower()} ") == ulid
    for bad in ("", "x", ulid[:-1], ulid + "0", "I" * 26, None):  # I·L·O·U는 ULID 문자가 아니다
        with pytest.raises(InvalidOutboxRead):
            outbox.check_event_id(bad)  # type: ignore[arg-type]
