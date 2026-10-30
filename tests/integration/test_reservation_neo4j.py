"""품번 예약 모델 D20(번호마다 노드 하나)과 이전 명령. 동시 예약, 고유 제약, migrate, DDL 멱등."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Any

import neo4j.exceptions
import pytest

from registry.ontology import ddl
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import RESERVE_SCAN_WINDOW, Neo4jProductRepo, ReservationWindowFull
from registry.stores.reservation_migration import migrate_reservations

pytestmark = pytest.mark.neo4j

# 예전 모델의 스키마(D20 전). 이전 테스트가 예전 상태를 재현할 때만 쓴다
LEGACY_SCHEMA = (
    "DROP INDEX part_reservation_review_id IF EXISTS",
    "DROP CONSTRAINT part_reservation_part_no IF EXISTS",
    "CREATE CONSTRAINT part_reservation_review IF NOT EXISTS FOR (n:PartReservation) REQUIRE n.review_id IS UNIQUE",
)


@pytest.fixture
def db(clean_neo4j: Neo4jClient) -> Iterator[Neo4jClient]:
    clean_neo4j.schema(ddl.ALL)
    yield clean_neo4j
    clean_neo4j.schema(ddl.ALL)  # 예전 스키마로 바꾼 테스트가 실패해도 다음 테스트는 새 스키마로


def reservations(client: Neo4jClient, review_id: str | None = None) -> list[dict[str, Any]]:
    return client.read(lambda tx: [r.data() for r in tx.run(
        "MATCH (r:PartReservation) WHERE $review_id IS NULL OR r.review_id = $review_id "
        "RETURN r.review_id AS review_id, r.part_no AS part_no, r.status AS status, "
        "r.void_reason AS void_reason, r.migrated_at IS NOT NULL AS migrated, r.voided AS voided "
        "ORDER BY part_no", review_id=review_id)])


def schema(client: Neo4jClient) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    def read(tx: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        constraints = [r.data() for r in tx.run(
            "SHOW CONSTRAINTS YIELD name, type, labelsOrTypes, properties RETURN * ORDER BY name")]
        indexes = [r.data() for r in tx.run(
            "SHOW INDEXES YIELD name, type, state, labelsOrTypes, properties, owningConstraint RETURN * ORDER BY name")]
        return constraints, indexes
    return client.read(read)


def test_reserve_void_and_new_number(db: Neo4jClient) -> None:
    repo = Neo4jProductRepo(db)
    db.write(lambda tx: tx.run("MERGE (s:Sequence {name: 'part'}) SET s.next = 1").consume())
    first = repo.reserve_part_no("R1")
    assert repo.reserve_part_no("R1") == first == "P-000001"
    repo.void_reservation("R1", first, "part_no_collision")
    second = repo.reserve_part_no("R1")
    assert second == "P-000002"
    rows = reservations(db, "R1")
    assert [(r["part_no"], r["status"], r["void_reason"]) for r in rows] == [
        ("P-000001", "void", "part_no_collision"), ("P-000002", "active", None)]
    keys = db.read(lambda tx: tx.run("MATCH (s:Sequence {name: 'part'}) RETURN keys(s) AS k").single()["k"])
    assert set(keys) == {"name", "next"}  # 잠금용 속성은 남지 않는다


class CountingClient:
    """Neo4jClient를 감싸 쓰기 트랜잭션 수와 그 안의 쿼리 수를 센다."""

    def __init__(self, client: Neo4jClient) -> None:
        self.client, self.writes, self.runs = client, 0, 0

    def read(self, fn: Any, **kwargs: Any) -> Any:
        return self.client.read(fn, **kwargs)

    def write(self, fn: Any, **kwargs: Any) -> Any:
        self.writes += 1

        def counted(tx: Any) -> Any:
            outer = self

            class Tx:
                def run(self, *args: Any, **kw: Any) -> Any:
                    outer.runs += 1
                    return tx.run(*args, **kw)
            return fn(Tx())
        return self.client.write(counted, **kwargs)


def seed_reserved(client: Neo4jClient, count: int, sequence: int) -> None:
    """P-000001부터 count개를 void로 예약해 두고 순번을 sequence로 되돌린다."""
    client.write(lambda tx: tx.run(
        "UNWIND range(1, $count) AS n "
        "CREATE (:PartReservation {part_no: 'P-' + right('000000' + toString(n), 6), review_id: 'R-old-' + toString(n), "
        "status: 'void', created_at: datetime(), voided_at: datetime(), void_reason: 'part_no_collision'})",
        count=count).consume())
    client.write(lambda tx: tx.run("MERGE (s:Sequence {name: 'part'}) SET s.next = $n", n=sequence).consume())


def sequence_next(client: Neo4jClient) -> int:
    return int(client.read(lambda tx: tx.run("MATCH (s:Sequence {name: 'part'}) RETURN s.next AS n").single()["n"]))


def test_large_sequence_reset_is_one_transaction(db: Neo4jClient) -> None:
    """예약 200개, 순번 1: 쓰기 트랜잭션 하나, 쿼리 수는 건너뛴 번호 수와 무관(잠금·active·빈 번호·순번·생성 5개)."""
    seed_reserved(db, 200, 1)
    counting = CountingClient(db)
    repo = Neo4jProductRepo(counting)  # type: ignore[arg-type]  # 같은 read·write를 가진 감싼 클라이언트
    assert repo.reserve_part_no("R-new") == "P-000201"
    assert (counting.writes, counting.runs) == (1, 5)
    assert sequence_next(db) == 202
    assert [(r["part_no"], r["status"]) for r in reservations(db, "R-new")] == [("P-000201", "active")]
    assert repo.reserve_part_no("R-other") == "P-000202"


def test_reserve_stops_when_scan_window_is_full(db: Neo4jClient) -> None:
    """순번부터 창 전체가 예약돼 있으면 예약하지 않고 트랜잭션을 끝낸다(순번·예약 노드 그대로)."""
    seed_reserved(db, RESERVE_SCAN_WINDOW, 1)
    repo = Neo4jProductRepo(db)
    with pytest.raises(ReservationWindowFull, match="Sequence"):
        repo.reserve_part_no("R-new")
    assert sequence_next(db) == 1 and reservations(db, "R-new") == []


def test_void_reason_must_be_an_issue_code(db: Neo4jClient) -> None:
    repo = Neo4jProductRepo(db)
    part_no = repo.reserve_part_no("R1")
    with pytest.raises(ValueError, match="이슈 코드"):
        repo.void_reservation("R1", part_no, "because")
    assert [r["status"] for r in reservations(db, "R1")] == ["active"]


@pytest.mark.parametrize("round_no", range(5))
def test_concurrent_reserve_for_same_review_gives_one_active(db: Neo4jClient, round_no: int) -> None:
    """두 세션이 같은 review_id로 동시에 예약해도 active는 하나이고 두 반환값이 같다. 시작만 Event로 맞춘다(sleep 없음)."""
    review_id = f"R-concurrent-{round_no}"
    repo = Neo4jProductRepo(db)
    start = threading.Event()
    results: list[str] = []
    errors: list[BaseException] = []

    def worker() -> None:
        start.wait()
        try:
            results.append(repo.reserve_part_no(review_id))
        except BaseException as exc:  # noqa: BLE001  # 스레드 예외를 본 스레드로 옮긴다
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    start.set()
    for t in threads:
        t.join()
    assert errors == []
    assert len(results) == 2 and results[0] == results[1]
    rows = reservations(db, review_id)
    assert [r["status"] for r in rows] == ["active"] and rows[0]["part_no"] == results[0]


def test_part_no_is_unique(db: Neo4jClient) -> None:
    create = "CREATE (:PartReservation {part_no: 'P-000009', review_id: $r, status: 'active', created_at: datetime()})"
    db.write(lambda tx: tx.run(create, r="R1").consume())
    with pytest.raises(neo4j.exceptions.ConstraintError):
        db.write(lambda tx: tx.run(create, r="R2").consume())


def test_ddl_is_idempotent(db: Neo4jClient) -> None:
    before = schema(db)
    db.schema(ddl.ALL)
    db.schema(ddl.ALL)
    assert schema(db) == before
    constraints, indexes = before
    names = {c["name"] for c in constraints}
    assert "part_reservation_part_no" in names and "part_reservation_review" not in names
    review_index = [i for i in indexes if i["name"] == "part_reservation_review_id"]
    assert review_index == [{"name": "part_reservation_review_id", "type": "RANGE", "state": "ONLINE",
                             "labelsOrTypes": ["PartReservation"], "properties": ["review_id"], "owningConstraint": None}]


def test_migrate_reservations_from_legacy_shape(db: Neo4jClient) -> None:
    db.schema(LEGACY_SCHEMA)
    legacy = [
        # 폐기 2번 뒤 새 번호가 active
        "CREATE (:PartReservation {review_id: 'R1', part_no: 'P-000003', status: 'active', created_at: datetime(), "
        "voided: ['P-000001', 'P-000002']})",
        # 폐기만 하고 새 예약이 없던 노드(자기 번호가 voided에 있다)
        "CREATE (:PartReservation {review_id: 'R2', part_no: 'P-000004', status: 'void', created_at: datetime(), "
        "voided: ['P-000004']})",
        # 폐기한 적 없는 노드(voided 빈 목록)
        "CREATE (:PartReservation {review_id: 'R3', part_no: 'P-000005', status: 'active', created_at: datetime(), "
        "voided: []})",
    ]
    db.write(lambda tx: [tx.run(stmt).consume() for stmt in legacy])
    before = reservations(db)

    dry = migrate_reservations(db, apply=False)
    assert reservations(db) == before  # dry run은 쓰지 않는다
    assert [r["review_id"] for r in dry.legacy] == ["R1", "R2", "R3"]
    assert dry.new_void_nodes == [("R1", "P-000001"), ("R1", "P-000002")] and dry.changes == 5

    applied = migrate_reservations(db, apply=True)
    assert applied.new_void_nodes == dry.new_void_nodes
    after = reservations(db)
    assert [(r["review_id"], r["part_no"], r["status"], r["migrated"], r["voided"]) for r in after] == [
        ("R1", "P-000001", "void", True, None),
        ("R1", "P-000002", "void", True, None),
        ("R1", "P-000003", "active", False, None),
        ("R2", "P-000004", "void", False, None),
        ("R3", "P-000005", "active", False, None),
    ]
    assert all(r["void_reason"] is None for r in after)
    names = {c["name"] for c in schema(db)[0]}
    assert "part_reservation_part_no" in names and "part_reservation_review" not in names

    again = migrate_reservations(db, apply=True)
    assert again.changes == 0 and reservations(db) == after
