"""ERP 연동 준비의 outbox 이벤트의 Neo4j판(KAN-supplier-price 7절). testcontainers Neo4j.

- :OutboxEvent의 event_key 고유 제약, MERGE 멱등(event_id 불변), 저장 모양(payload는 JSON 문자열 하나)
- 롤백(dry_run·price_conflict·재검증 실패·협력사 없음)은 이벤트를 남기지 않고, seed load는 이벤트를 만들지 않는다
- InMemoryProductRepo와 같은 작업 순서를 돌려 이벤트(종류·event_key·payload·출처)와 list_outbox_events의 의미가 같다
- 같은 쌍·같은 협력사의 동시 쓰기는 순서와 무관한 불변식만 단언한다(이벤트 수, 변경 사슬)
"""

from __future__ import annotations

import json
import threading
from typing import Any

import pytest
from neo4j.exceptions import ConstraintError

from registry import outbox
from registry.config import PROJECT_ROOT
from registry.ontology import ddl, loader
from registry.outbox import InvalidOutboxRead
from registry.stores import product_queries as q
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo, RegisterResult, SupplierNameConflict
from tests.conftest import part_no_format
from tests.ontology_util import BASE
from tests.outbox_util import SEED_NO, comparable, keys, price, request

pytestmark = pytest.mark.neo4j

SEED_DIR = PROJECT_ROOT / "data" / "seed"
CLEAN = loader.GitState(commit="0" * 40, dirty=False)
Repos = tuple[Neo4jProductRepo, InMemoryProductRepo]


@pytest.fixture
def seeded(clean_neo4j: Neo4jClient) -> Neo4jClient:
    clean_neo4j.schema(ddl.ALL)
    loader.sync(clean_neo4j, BASE, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, BASE, SEED_DIR, fmt=part_no_format())
    return clean_neo4j


@pytest.fixture
def repos(seeded: Neo4jClient) -> Repos:
    return (Neo4jProductRepo(seeded, fmt=part_no_format()),
            InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format()))


def one(client: Neo4jClient, query: str, **params: Any) -> Any:
    record = client.read(lambda tx: tx.run(query, **params).single())
    return None if record is None else record[0]


def event_count(client: Neo4jClient) -> int:
    return int(one(client, "MATCH (e:OutboxEvent) RETURN count(e)"))


def all_events(repo: Neo4jProductRepo | InMemoryProductRepo) -> list[dict[str, Any]]:
    return repo.list_outbox_events(None, 1000, None)


# ---------------------------------------------------------------------------- 제약·모양·멱등


def test_event_key_unique_constraint_exists_and_refuses_a_duplicate(seeded: Neo4jClient) -> None:
    names = seeded.read(lambda tx: [r["name"] for r in tx.run("SHOW CONSTRAINTS")])
    assert "outbox_event_key" in names
    seeded.schema(ddl.ALL)  # IF NOT EXISTS라 다시 적용해도 멱등
    seeded.write(lambda tx: tx.run("CREATE (:OutboxEvent {event_key: 'k1', event_id: 'A'})").consume())
    with pytest.raises(ConstraintError):
        seeded.write(lambda tx: tx.run("CREATE (:OutboxEvent {event_key: 'k1', event_id: 'B'})").consume())
    assert event_count(seeded) == 1


def test_stored_event_has_the_agreed_properties_and_a_json_string_payload(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    neo.register_part(request("R1", SEED_NO, supplies=price("SupplierA", "120.00", "krw")))
    props = one(seeded, "MATCH (e:OutboxEvent) RETURN properties(e)")
    assert set(props) == {"event_key", "event_id", "type", "occurred_at", "payload", "record_origin"}
    assert props["event_key"] == f"supply.created:SupplierA|{SEED_NO}"
    assert isinstance(props["payload"], str)  # 중첩 맵이 아니라 JSON 문자열 하나
    assert json.loads(props["payload"]) == {"supplier_code": "SupplierA", "part_no": SEED_NO, "unit_price": "120", "currency": "KRW"}
    outbox.check_event_id(props["event_id"])
    assert (props["type"], props["record_origin"]) == ("supply.created", "review")
    assert "\n" not in props["payload"] and "R1" not in props["payload"]  # 검토 건 번호·문서 정보는 담지 않는다


def test_merge_is_idempotent_and_event_id_never_changes(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    draft = outbox.supply_created("SupplierA", SEED_NO, "120", "KRW")
    for _ in range(3):  # 같은 event_key를 다시 써도(재개·재시도) 노드는 하나, event_id·시각·payload는 처음 그대로
        seeded.write(lambda tx: neo._emit(tx, draft))
    [event] = all_events(neo)
    other = outbox.supply_created("SupplierA", SEED_NO, "999", "USD")  # 같은 키, 다른 payload: 처음 것이 남는다
    seeded.write(lambda tx: neo._emit(tx, other))
    assert all_events(neo) == [event] and event_count(seeded) == 1


def test_same_review_retry_after_a_later_change_keeps_its_first_event(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    neo.register_part(request("R1", SEED_NO, supplies=price("SupplierA", "120")))
    neo.register_part(request("R2", SEED_NO, supplies=price("SupplierA", "130", accept=True)))
    first = {e["event_key"]: e for e in all_events(neo)}
    neo.register_part(request("R3", SEED_NO, supplies=price("SupplierA", "140", accept=True)))
    neo.register_part(request("R2", SEED_NO, supplies=price("SupplierA", "130", accept=True)))  # 재시도
    after = {e["event_key"]: e for e in all_events(neo)}
    r2_key = f"supply.price_changed:SupplierA|{SEED_NO}:R2"
    assert len(after) == 3 and after[r2_key] == first[r2_key]  # event_id 불변


# ---------------------------------------------------------------------------- 롤백·시드


@pytest.mark.parametrize("kind", ["dry_run_create", "dry_run_update", "conflict", "revalidation", "unknown_supplier"])
def test_rollbacks_leave_no_event(seeded: Neo4jClient, repos: Repos, kind: str) -> None:
    neo, _ = repos
    if kind in ("dry_run_update", "conflict"):
        neo.register_part(request("R0", SEED_NO, supplies=price()))
    before = all_events(neo)
    if kind == "dry_run_create":
        assert neo.register_part(request("R1", SEED_NO, supplies=price(), dry_run=True)).outcome == "dry_run"
    elif kind == "dry_run_update":
        assert neo.register_part(request("R1", SEED_NO, supplies=price(value="130", accept=True), dry_run=True)).outcome == "dry_run"
    elif kind == "conflict":
        result = neo.register_part(request("R1", SEED_NO, supplies=price(value="130")))
        assert (result.outcome, result.code) == ("rolled_back", "price_conflict")
    elif kind == "revalidation":
        part_no = neo.reserve_part_no("R1")
        result = neo.register_part(request("R1", part_no, link=False, supplies=price(), revalidate_errors=True))
        assert (result.outcome, result.code) == ("rolled_back", "revalidation_failed")
    else:
        assert neo.register_part(request("R1", SEED_NO, supplies=price("NoSuchSupplier"))).code == "revalidation_failed"
    assert all_events(neo) == before


def test_same_value_again_creates_no_event(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    neo.register_part(request("R1", SEED_NO, supplies=price()))
    before = all_events(neo)
    for review_id in ("R1", "R2"):
        assert neo.register_part(request(review_id, SEED_NO, supplies=price("SupplierA", "120.0", "krw", accept=True))).outcome == "committed"
    assert all_events(neo) == before and len(before) == 1


def test_seed_load_makes_no_events_even_twice(seeded: Neo4jClient) -> None:
    assert event_count(seeded) == 0
    loader.seed_load(seeded, BASE, SEED_DIR, fmt=part_no_format())
    assert event_count(seeded) == 0


# ---------------------------------------------------------------------------- 협력사 생성


def test_supplier_created_event_only_for_a_new_supplier(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    assert neo.create_supplier("NewCo", "신규 협력사") is True
    [event] = all_events(neo)
    assert event["event_key"] == "supplier.created:NewCo" and (event["type"], event["record_origin"]) == ("supplier.created", "admin")
    assert event["payload"] == {"supplier_code": "NewCo", "supplier_name": "신규 협력사"}
    assert neo.create_supplier("NewCo", " 신규 협력사 ") is False
    with pytest.raises(SupplierNameConflict):
        neo.create_supplier("NewCo", "다른 이름")
    with pytest.raises(SupplierNameConflict):
        neo.create_supplier("SupplierA", "바꾼 이름")  # 시드 협력사
    assert all_events(neo) == [event]


def test_nameless_supplier_gets_its_name_without_an_event(seeded: Neo4jClient, repos: Repos) -> None:
    """협력사 품번 연결이 이름 없이 만든 노드는 '새로 만든 협력사'가 아니다(create_supplier가 False). 이벤트도 없다."""
    neo, _ = repos
    seeded.write(lambda tx: tx.run("MERGE (:Supplier {code: 'Bare'})").consume())
    assert neo.create_supplier("Bare", "이름 채움") is False
    assert all_events(neo) == []


def test_concurrent_supplier_creation_leaves_one_event(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    barrier, errors = threading.Barrier(6), []

    def work() -> None:
        barrier.wait()
        try:
            neo.create_supplier("RaceCo", "경합 협력사")
        except Exception as exc:  # noqa: BLE001 - 순서와 무관한 단언을 위해 모은다
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert errors == []
    assert one(seeded, "MATCH (s:Supplier {code: 'RaceCo'}) RETURN count(s)") == 1
    assert keys(all_events(neo)) == [("supplier.created", "supplier.created:RaceCo")]  # event_key 고유 제약 아래 하나


# ---------------------------------------------------------------------------- 두 구현의 동치


def script(repo: Neo4jProductRepo | InMemoryProductRepo) -> list[tuple[str, str | None]]:
    repo.create_supplier("NewCo", "신규 협력사")
    repo.create_supplier("NewCo", "신규 협력사")
    steps = [
        request("R1", SEED_NO, supplies=price("SupplierA", "120")),
        request("R2", SEED_NO, supplies=price("SupplierA", "120.0", "krw")),  # keep
        request("R3", SEED_NO, supplies=price("SupplierA", "130")),  # 충돌
        request("R4", SEED_NO, supplies=price("SupplierA", "125", accept=True)),  # price_changed
        request("R5", SEED_NO, supplies=price("SupplierA", "125", "USD", accept=True)),  # price_changed(통화만)
        request("R6", SEED_NO, supplies=price("SupplierB", "9.5", "USD")),
        request("R7", SEED_NO, supplies=price("NewCo", "1"), dry_run=True),  # 이벤트 없음
        request("R8", SEED_NO, supplies=price("NoSuchSupplier")),  # 이벤트 없음
        request("R9", SEED_NO, supplies=price("NewCo", "7"), doc_id="shared"),
        request("R10", SEED_NO, supplies=price("NewCo", "8", accept=True), doc_id="shared"),  # 재실행 경로의 price_changed
        request("R11", SEED_NO, supplies=None),
    ]
    out = [(r.outcome, r.code) for r in (repo.register_part(step) for step in steps)]
    part_no = repo.reserve_part_no("R12")
    result = repo.register_part(request("R12", part_no, link=False, supplies=price("SupplierB", "3.50", "usd")))
    out.append((result.outcome, result.code))
    part_no = repo.reserve_part_no("R13")
    result = repo.register_part(request("R13", part_no, link=False, supplies=price("SupplierB", "3"), revalidate_errors=True))
    out.append((result.outcome, result.code))
    return out


def cursor_reads(repo: Neo4jProductRepo | InMemoryProductRepo) -> list[dict[str, Any]]:
    """한 저장소 안에서 커서·limit·종류 필터가 서로 맞는지 단언하고 이벤트 전부를 돌려준다."""
    rows = all_events(repo)
    assert [e["event_id"] for e in rows] == sorted(e["event_id"] for e in rows)
    assert repo.list_outbox_events(None, 3, None) == rows[:3]
    assert repo.list_outbox_events(rows[2]["event_id"], 2, None) == rows[3:5]  # since는 포함하지 않는다
    assert repo.list_outbox_events(rows[-1]["event_id"], 5, None) == []
    for kind in outbox.EVENT_TYPES:
        same = [e for e in rows if e["type"] == kind]
        assert repo.list_outbox_events(None, 1000, kind) == same
        assert repo.list_outbox_events(None, 1, kind) == same[:1]
        if same:
            assert repo.list_outbox_events(same[0]["event_id"], 1000, kind) == same[1:]
    pages, cursor = [], None
    while page := repo.list_outbox_events(cursor, 2, None):
        pages += page
        cursor = page[-1]["event_id"]
    assert pages == rows
    return rows


def test_neo4j_and_memory_agree_on_events_and_reads(repos: Repos) -> None:
    neo, mem = repos
    assert script(neo) == script(mem)
    neo_rows, mem_rows = cursor_reads(neo), cursor_reads(mem)
    assert comparable(neo_rows) == comparable(mem_rows)
    at_seed_part = [(e["type"], e["event_key"]) for e in neo_rows if e["payload"].get("part_no") in (None, SEED_NO)]
    assert sorted(at_seed_part) == sorted([
        ("supplier.created", "supplier.created:NewCo"),
        ("supply.created", f"supply.created:SupplierA|{SEED_NO}"),
        ("supply.price_changed", f"supply.price_changed:SupplierA|{SEED_NO}:R4"),
        ("supply.price_changed", f"supply.price_changed:SupplierA|{SEED_NO}:R5"),
        ("supply.created", f"supply.created:SupplierB|{SEED_NO}"),
        ("supply.created", f"supply.created:NewCo|{SEED_NO}"),
        ("supply.price_changed", f"supply.price_changed:NewCo|{SEED_NO}:R10")])
    assert len(neo_rows) == 8  # 새 부품 R12의 supply.created 하나가 더 있다(R13은 재검증 실패로 롤백)


@pytest.mark.parametrize(("since", "limit", "event_type"), [
    ("not-a-ulid", 10, None), (None, 0, None), (None, -1, None), (None, 10, "supply.deleted")])
def test_invalid_read_conditions_raise_in_both(repos: Repos, since: str | None, limit: int, event_type: str | None) -> None:
    for repo in repos:
        with pytest.raises(InvalidOutboxRead):
            repo.list_outbox_events(since, limit, event_type)


def test_listing_is_read_only_and_uses_the_index_order(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    script(neo)
    nodes, rels = one(seeded, "MATCH (n) RETURN count(n)"), one(seeded, "MATCH ()-[r]->() RETURN count(r)")
    before = all_events(neo)
    neo.list_outbox_events(None, 1, "supply.created")
    assert all_events(neo) == before
    assert (one(seeded, "MATCH (n) RETURN count(n)"), one(seeded, "MATCH ()-[r]->() RETURN count(r)")) == (nodes, rels)
    assert "FROM" not in q.LIST_OUTBOX_EVENTS and "<>" not in q.LIST_OUTBOX_EVENTS  # 커서 비교는 >만
    names = seeded.read(lambda tx: [r["name"] for r in tx.run("SHOW INDEXES")])
    assert "outbox_event_id" in names


# ---------------------------------------------------------------------------- 동시 쓰기


def run_threads(count: int, work: Any) -> None:
    barrier = threading.Barrier(count)

    def wrapped(i: int) -> None:
        barrier.wait()
        work(i)

    threads = [threading.Thread(target=wrapped, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)


def test_concurrent_first_writes_of_one_pair_create_exactly_one_event(seeded: Neo4jClient, repos: Repos) -> None:
    """같은 쌍에 다른 값을 동시에 쓰면 하나만 이긴다. 이벤트는 supply.created 하나이고 이긴 값과 같다(price_changed는 없다)."""
    neo, _ = repos
    values = ["120", "130", "140", "120", "130", "140"]
    results: dict[int, RegisterResult] = {}

    def work(i: int) -> None:
        results[i] = neo.register_part(request(f"RC{i}", SEED_NO, supplies=price(value=values[i])))

    run_threads(len(values), work)
    assert len(results) == len(values)
    final = neo.find_supply("SupplierA", SEED_NO)
    assert final is not None
    [event] = all_events(neo)
    assert event["type"] == "supply.created" and event["payload"]["unit_price"] == final["unit_price"]
    assert one(seeded, "MATCH (e:OutboxEvent) RETURN count(e)") == 1


def test_concurrent_accepted_changes_form_one_chain_of_events(seeded: Neo4jClient, repos: Repos) -> None:
    """서로 다른 검토 건이 같은 쌍을 동시에 바꾸면 변경마다 price_changed 하나씩이고, 이전→새 값이 120에서 최종값까지 이어진다."""
    neo, _ = repos
    neo.register_part(request("R0", SEED_NO, supplies=price("SupplierA", "120")))
    values = ["130", "140", "150", "160"]

    def work(i: int) -> None:
        assert neo.register_part(request(f"RA{i}", SEED_NO, supplies=price(value=values[i], accept=True))).outcome == "committed"

    run_threads(len(values), work)
    changed = [e for e in all_events(neo) if e["type"] == "supply.price_changed"]
    assert len(changed) == len(values) and {e["event_key"].rsplit(":", 1)[1] for e in changed} == {f"RA{i}" for i in range(4)}
    step = {e["payload"]["previous_unit_price"]: e["payload"]["unit_price"] for e in changed}
    assert len(step) == len(values)  # 이전 값이 모두 다르다(한 줄 사슬)
    cursor, chain = "120", []
    while cursor in step:
        cursor = step[cursor]
        chain.append(cursor)
    final = neo.find_supply("SupplierA", SEED_NO)
    assert final is not None and len(chain) == len(values) and chain[-1] == final["unit_price"]
    assert sum(1 for e in all_events(neo) if e["type"] == "supply.created") == 1
