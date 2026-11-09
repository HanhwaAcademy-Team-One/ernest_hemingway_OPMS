"""품번 예약 모델 D20(번호마다 노드 하나)과 이전 명령. 동시 예약, 고유 제약, migrate, DDL 멱등."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Any

import neo4j.exceptions
import pytest
from neo4j import Driver, GraphDatabase
from neo4j.exceptions import Neo4jError

from registry.config import PROJECT_ROOT
from registry.ontology import ddl, loader
from registry.part_no import PartNoExhausted, PartNoFormatMismatch, PartNoFormatUnrecorded
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import RESERVE_SCAN_WINDOW, Neo4jProductRepo, RegisterRequest, ReservationWindowFull
from registry.stores.reservation_migration import migrate_reservations
from tests.conftest import Neo4jTestDB, part_no_format
from tests.ontology_util import BASE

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
    repo = Neo4jProductRepo(db, fmt=part_no_format())
    db.write(lambda tx: tx.run("MERGE (s:Sequence {name: 'part'}) SET s.next = 1").consume())
    first = repo.reserve_part_no("R1")
    assert repo.reserve_part_no("R1") == first == repo.fmt.format(1)
    repo.void_active_reservation("R1", "part_no_collision")
    second = repo.reserve_part_no("R1")
    assert second == repo.fmt.format(2)
    rows = reservations(db, "R1")
    assert [(r["part_no"], r["status"], r["void_reason"]) for r in rows] == [
        (repo.fmt.format(1), "void", "part_no_collision"), (repo.fmt.format(2), "active", None)]
    keys = db.read(lambda tx: tx.run("MATCH (s:Sequence {name: 'part'}) RETURN keys(s) AS k").single()["k"])
    assert set(keys) == {"name", "next", "prefix", "digits"}  # 잠금용 속성은 남지 않는다(형식 기록은 CR-001 5절)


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
    """현재 형식의 1번부터 count개를 void로 예약해 두고 순번을 sequence로 되돌린다."""
    fmt = part_no_format()  # 형식이 기록된 :Sequence(CR-001 5절. 기록 없이 발급 이력이 있으면 예약을 거부한다)
    rows = [{"n": n, "part_no": fmt.format(n)} for n in range(1, count + 1)]
    client.write(lambda tx: tx.run(
        "UNWIND $rows AS row "
        "CREATE (:PartReservation {part_no: row.part_no, review_id: 'R-old-' + toString(row.n), "
        "status: 'void', created_at: datetime(), voided_at: datetime(), void_reason: 'part_no_collision'})",
        rows=rows).consume())
    client.write(lambda tx: tx.run(
        "MERGE (s:Sequence {name: 'part'}) SET s.next = $n, s.prefix = $prefix, s.digits = $digits",
        n=sequence, prefix=fmt.prefix, digits=fmt.digits).consume())


def sequence_next(client: Neo4jClient) -> int:
    return int(client.read(lambda tx: tx.run("MATCH (s:Sequence {name: 'part'}) RETURN s.next AS n").single()["n"]))


def test_large_sequence_reset_is_one_transaction(db: Neo4jClient) -> None:
    """예약 200개, 순번 1: 쓰기 트랜잭션 하나, 쿼리 수는 건너뛴 번호 수와 무관(잠금·active·빈 번호·순번·생성 5개)."""
    seed_reserved(db, 200, 1)
    counting = CountingClient(db)
    repo = Neo4jProductRepo(counting, fmt=part_no_format())  # type: ignore[arg-type]  # 같은 read·write를 가진 감싼 클라이언트
    assert repo.reserve_part_no("R-new") == repo.fmt.format(201)
    assert (counting.writes, counting.runs) == (1, 5)
    assert sequence_next(db) == 202
    assert [(r["part_no"], r["status"]) for r in reservations(db, "R-new")] == [(repo.fmt.format(201), "active")]
    assert repo.reserve_part_no("R-other") == repo.fmt.format(202)


def test_reserve_stops_when_scan_window_is_full(db: Neo4jClient) -> None:
    """순번부터 창 전체가 예약돼 있으면 예약하지 않고 트랜잭션을 끝낸다(순번·예약 노드 그대로)."""
    seed_reserved(db, RESERVE_SCAN_WINDOW, 1)
    repo = Neo4jProductRepo(db, fmt=part_no_format())
    with pytest.raises(ReservationWindowFull, match="Sequence"):
        repo.reserve_part_no("R-new")
    assert sequence_next(db) == 1 and reservations(db, "R-new") == []


def test_void_reason_must_be_in_void_reasons(db: Neo4jClient) -> None:
    repo = Neo4jProductRepo(db, fmt=part_no_format())
    repo.reserve_part_no("R1")
    with pytest.raises(ValueError, match="폐기 사유"):
        repo.void_active_reservation("R1", "because")
    assert [r["status"] for r in reservations(db, "R1")] == ["active"]


@pytest.mark.parametrize("round_no", range(5))
def test_concurrent_reserve_for_same_review_gives_one_active(db: Neo4jClient, round_no: int) -> None:
    """두 세션이 같은 review_id로 동시에 예약해도 active는 하나이고 두 반환값이 같다. 시작만 Event로 맞춘다(sleep 없음)."""
    review_id = f"R-concurrent-{round_no}"
    repo = Neo4jProductRepo(db, fmt=part_no_format())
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
    create = "CREATE (:PartReservation {part_no: $p, review_id: $r, status: 'active', created_at: datetime()})"
    part_no = part_no_format().format(9)
    db.write(lambda tx: tx.run(create, p=part_no, r="R1").consume())
    with pytest.raises(neo4j.exceptions.ConstraintError):
        db.write(lambda tx: tx.run(create, p=part_no, r="R2").consume())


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
    legacy = [  # 옛 모양은 CR-001 이전 데이터라 품번도 그때 형식(6자리) 그대로 둔다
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


# ---------------------------------------------------------------------------- CR-001 상태 기계(T1~T7, D-b, R2, 형식 판단)

SEED_DIR = PROJECT_ROOT / "data" / "seed"
CLEAN = loader.GitState(commit="0" * 40, dirty=False)


@pytest.fixture
def seeded(db: Neo4jClient) -> Neo4jClient:
    """sync + seed load를 마친 DB(register_part가 규칙 버전과 클래스를 확인한다)."""
    loader.sync(db, BASE, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(db, BASE, SEED_DIR, fmt=part_no_format())
    return db


def request(review_id: str, part_no: str, *, link: bool = False, dry_run: bool = False,
            doc_id: str | None = None) -> RegisterRequest:
    """검사를 모두 통과하는 최소 등록 요청(중복 재판정·재검증은 빈 결과). doc_id를 주면 같은 문서의 다른 검토 건을 흉내 낸다."""
    return RegisterRequest(
        review_id=review_id, doc_id=doc_id or f"doc-{review_id}", part_no=part_no, class_code="HexBolt", link=link,
        values={"threadSize": "M12", "length": 50.0}, concepts=[], concept_props=[], blocking_key="Bolt|threadSize=M12",
        lock_key="Bolt|threadSize=M12", class_codes=["HexBolt"], supplier_part=None, pinned_version=BASE.version,
        dry_run=dry_run, rescore=lambda _candidates: [], revalidate=lambda _cls, _values: [])


def states(client: Neo4jClient, review_id: str) -> list[tuple[str, str, str | None, str | None]]:
    """그 검토 건의 (part_no, status, origin, void_reason)."""
    return client.read(lambda tx: [(r["part_no"], r["status"], r["origin"], r["void_reason"]) for r in tx.run(
        "MATCH (r:PartReservation {review_id: $review_id}) "
        "RETURN r.part_no AS part_no, r.status AS status, r.origin AS origin, r.void_reason AS void_reason "
        "ORDER BY part_no", review_id=review_id)])


def part_exists(client: Neo4jClient, part_no: str) -> bool:
    return bool(client.read(lambda tx: tx.run("RETURN EXISTS { MATCH (:Part {part_no: $p}) } AS e", p=part_no)
                            .single()["e"]))


def sequence(client: Neo4jClient) -> dict[str, Any]:
    return client.read(lambda tx: tx.run("MATCH (s:Sequence {name: 'part'}) "
                                         "RETURN s.next AS next, s.prefix AS prefix, s.digits AS digits").single().data())


def test_t3_used_on_commit_and_dry_run_rolls_back(seeded: Neo4jClient) -> None:
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    part_no = repo.reserve_part_no("R1")
    assert repo.register_part(request("R1", part_no, dry_run=True)).outcome == "dry_run"
    assert states(seeded, "R1") == [(part_no, "active", "review", None)] and not part_exists(seeded, part_no)
    assert repo.register_part(request("R1", part_no)).outcome == "committed"
    assert states(seeded, "R1") == [(part_no, "used", "review", None)]
    assert seeded.read(lambda tx: tx.run("MATCH (r:PartReservation {part_no: $p}) RETURN r.used_at IS NOT NULL AS u",
                                         p=part_no).single()["u"])
    assert repo.register_part(request("R1", part_no)).outcome == "committed"  # 재실행(ALREADY_REGISTERED)
    before = sequence(seeded)["next"]
    assert repo.reserve_part_no("R1") == part_no and sequence(seeded)["next"] == before  # T7(D-c)
    assert states(seeded, "R1") == [(part_no, "used", "review", None)]


def test_t4_link_voids_active_as_linked_and_dry_run_rolls_back(seeded: Neo4jClient) -> None:
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    part_no = repo.reserve_part_no("R1")
    assert repo.register_part(request("R1", "P-00000000001", link=True, dry_run=True)).outcome == "dry_run"
    assert states(seeded, "R1") == [(part_no, "active", "review", None)]
    assert repo.register_part(request("R1", "P-00000000001", link=True)).outcome == "committed"
    assert states(seeded, "R1") == [(part_no, "void", "review", "linked")]
    assert repo.register_part(request("R2", "P-00000000001", link=True)).outcome == "committed"  # active가 없으면 그대로
    assert states(seeded, "R2") == []


def test_m15_link_to_a_part_a_sibling_already_linked_voids_the_reservation(seeded: Neo4jClient) -> None:
    """CR-012 M15: (doc_id, part_no) 등록 확인이 맞는 '이미 등록됨' 경로에서도 연결이면 이 검토 건의 active 예약을 void(linked)로 바꾼다.
    같은 문서의 다른 검토 건(R1)이 먼저 그 품번을 잇고, R2는 신규 품번을 예약해 둔 채 같은 품번에 연결한다."""
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    linked = "P-00000000001"
    assert repo.register_part(request("R1", linked, link=True, doc_id="docX")).outcome == "committed"
    reserved = repo.reserve_part_no("R2")
    # dry_run이면 되돌아가 예약이 그대로 active다
    assert repo.register_part(request("R2", linked, link=True, dry_run=True, doc_id="docX")).outcome == "dry_run"
    assert states(seeded, "R2") == [(reserved, "active", "review", None)]
    result = repo.register_part(request("R2", linked, link=True, doc_id="docX"))
    assert result.outcome == "committed" and result.final_values == repo.get_part(linked)["values"]  # type: ignore[index]
    assert states(seeded, "R2") == [(reserved, "void", "review", "linked")]
    assert not part_exists(seeded, reserved)
    assert repo.register_part(request("R2", linked, link=True, doc_id="docX")).outcome == "committed"  # 진짜 재실행은 그대로
    assert states(seeded, "R2") == [(reserved, "void", "review", "linked")]


def test_m15_rerun_of_a_new_registration_keeps_the_used_reservation(seeded: Neo4jClient) -> None:
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    part_no = repo.reserve_part_no("R1")
    assert repo.register_part(request("R1", part_no, doc_id="docX")).outcome == "committed"
    assert repo.register_part(request("R1", part_no, doc_id="docX")).outcome == "committed"
    assert states(seeded, "R1") == [(part_no, "used", "review", None)]


def test_register_without_active_reservation_rolls_back(seeded: Neo4jClient) -> None:
    """D-b: 예약이 없거나 void면 part_no_collision(reason=reservation_not_active)으로 롤백하고 :Part를 만들지 않는다."""
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    unreserved = repo.fmt.format(sequence(seeded)["next"])  # 시드 다음, 아직 아무도 예약하지 않은 번호
    result = repo.register_part(request("R1", unreserved))
    assert (result.outcome, result.code, result.data) == ("rolled_back", "part_no_collision",
                                                          {"part_no": unreserved, "reason": "reservation_not_active"})
    assert not part_exists(seeded, unreserved)
    part_no = repo.reserve_part_no("R2")
    assert repo.void_active_reservation("R2", "rejected") == part_no  # T6(review 노드가 부른다)
    assert repo.void_active_reservation("R2", "rejected") is None
    assert repo.register_part(request("R2", part_no)).code == "part_no_collision"
    assert states(seeded, "R2") == [(part_no, "void", "review", "rejected")] and not part_exists(seeded, part_no)


def test_used_is_not_voided(seeded: Neo4jClient) -> None:
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    part_no = repo.reserve_part_no("R1")
    repo.register_part(request("R1", part_no))
    assert repo.void_active_reservation("R1", "part_no_collision") is None
    assert states(seeded, "R1") == [(part_no, "used", "review", None)]


def test_new_number_skips_part_without_reservation(db: Neo4jClient) -> None:
    """R2: 예약 노드 없이 :Part만 있는 번호는 건너뛴다."""
    repo = Neo4jProductRepo(db, fmt=part_no_format())
    taken = repo.fmt.format(1)
    db.write(lambda tx: tx.run("CREATE (:Part {part_no: $p})", p=taken).consume())
    assert repo.reserve_part_no("R1") == repo.fmt.format(2)
    assert sequence(db)["next"] == 3


def test_new_sequence_records_the_format(db: Neo4jClient) -> None:
    repo = Neo4jProductRepo(db, fmt=part_no_format())
    repo.reserve_part_no("R1")
    assert sequence(db) == {"next": 2, "prefix": repo.fmt.prefix, "digits": repo.fmt.digits}


def test_unrecorded_sequence_without_history_records_the_format(db: Neo4jClient) -> None:
    db.write(lambda tx: tx.run("CREATE (:Sequence {name: 'part', next: 1})").consume())
    repo = Neo4jProductRepo(db, fmt=part_no_format())
    assert repo.reserve_part_no("R1") == repo.fmt.format(1)
    assert sequence(db) == {"next": 2, "prefix": repo.fmt.prefix, "digits": repo.fmt.digits}


@pytest.mark.parametrize("legacy", [
    "CREATE (:Sequence {name: 'part', next: 1}) "
    "CREATE (:PartReservation {part_no: 'X-1', review_id: 'R-old', status: 'void', created_at: datetime()})",
    "CREATE (:Sequence {name: 'part', next: 5})",
])
def test_unrecorded_sequence_with_history_refuses(db: Neo4jClient, legacy: str) -> None:
    db.write(lambda tx: tx.run(legacy).consume())
    before = (sequence(db), reservations(db))
    with pytest.raises(PartNoFormatUnrecorded, match="eval prepare"):
        Neo4jProductRepo(db, fmt=part_no_format()).reserve_part_no("R1")
    assert (sequence(db), reservations(db)) == before


def test_seed_reservation_is_not_issue_history(db: Neo4jClient) -> None:
    """형식 기록 판단의 '발급 이력'은 origin이 review이거나 없는 예약뿐이다(시드 예약은 세지 않는다)."""
    db.write(lambda tx: tx.run(
        "CREATE (:Sequence {name: 'part', next: 1}) "
        "CREATE (:PartReservation {part_no: 'P-SEED', origin: 'seed', status: 'used', created_at: datetime()})"
    ).consume())
    repo = Neo4jProductRepo(db, fmt=part_no_format())
    assert repo.reserve_part_no("R1") == repo.fmt.format(1)


@pytest.mark.parametrize("recorded", ["s.prefix = $prefix", "s.digits = $digits", "s.prefix = 'Q-', s.digits = $digits",
                                      "s.prefix = $prefix, s.digits = $digits + 1"])
def test_format_mismatch_refuses(db: Neo4jClient, recorded: str) -> None:
    fmt = part_no_format()
    db.write(lambda tx: tx.run("CREATE (s:Sequence {name: 'part', next: 1}) SET " + recorded,  # 테스트가 고른 고정 문장
                               prefix=fmt.prefix, digits=fmt.digits).consume())
    before = sequence(db)
    with pytest.raises(PartNoFormatMismatch):
        Neo4jProductRepo(db, fmt=part_no_format()).reserve_part_no("R1")
    assert sequence(db) == before and reservations(db) == []


def test_reserve_stops_at_the_format_max(db: Neo4jClient) -> None:
    repo = Neo4jProductRepo(db, fmt=part_no_format())
    db.write(lambda tx: tx.run("CREATE (:Sequence {name: 'part', next: $n, prefix: $prefix, digits: $digits})",
                               n=repo.fmt.max, prefix=repo.fmt.prefix, digits=repo.fmt.digits).consume())
    assert repo.reserve_part_no("R-last") == repo.fmt.format(repo.fmt.max)
    with pytest.raises(PartNoExhausted):
        repo.reserve_part_no("R-over")
    assert sequence(db)["next"] == repo.fmt.max + 1 and reservations(db, "R-over") == []


class ExplicitTxClient:
    """write를 timeout이 있는 명시적 트랜잭션 하나로 연다(관리 트랜잭션의 재시도 없음). timeout은 잠금 대기를 끊는 데만 쓴다."""

    def __init__(self, driver: Driver, timeout: float) -> None:
        self.driver, self.timeout = driver, timeout

    def write(self, fn: Any) -> Any:
        with self.driver.session() as session:
            tx = session.begin_transaction(timeout=self.timeout)
            try:
                result = fn(tx)
                tx.commit()
                return result
            finally:
                if not tx.closed():
                    tx.close()


def test_sequence_lock_orders_reservations(db: Neo4jClient, neo4j: Neo4jTestDB) -> None:
    """동시성 1(결정적): tx1이 예약 트랜잭션(:Sequence 잠금)을 연 채로 있으면 tx2의 예약은 잠금을 기다리다 timeout으로 끝나고
    아무것도 쓰지 않는다. tx1을 커밋한 뒤 tx2를 다시 하면 다음 번호를 받는다. 순서는 테스트가 정한다."""
    repo = Neo4jProductRepo(db, fmt=part_no_format())
    first = repo.reserve_part_no("R0")  # :Sequence를 만들어 둔다
    with GraphDatabase.driver(neo4j.uri, auth=(neo4j.user, neo4j.password)) as driver:
        blocked = Neo4jProductRepo(ExplicitTxClient(driver, timeout=2.0), fmt=repo.fmt)  # type: ignore[arg-type]
        with driver.session() as session:
            tx1 = session.begin_transaction()
            held = repo.reserve_in(tx1, "R1")  # 잠금을 쥔 채 커밋하지 않는다
            with pytest.raises(Neo4jError):
                blocked.reserve_part_no("R2")
            tx1.commit()
        assert reservations(db, "R2") == []
        second = blocked.reserve_part_no("R2")
    assert (first, held, second) == (repo.fmt.format(1), repo.fmt.format(2), repo.fmt.format(3))
    assert sequence_next(db) == 4


@pytest.mark.parametrize("round_no", range(5))
def test_concurrent_reserve_for_different_reviews_keeps_invariants(db: Neo4jClient, round_no: int) -> None:
    """동시성 3(보조 스트레스): 서로 다른 검토 건 N개가 동시에 예약해도 번호 N개가 서로 다르고 active N개, 순번은 시작 + N.
    시작만 Event로 맞추고 sleep은 쓰지 않는다. 어느 검토 건이 어떤 번호를 받았는지(순서)는 단정하지 않는다."""
    n = 4
    repo = Neo4jProductRepo(db, fmt=part_no_format())
    db.write(lambda tx: tx.run("CREATE (:Sequence {name: 'part', next: 1, prefix: $prefix, digits: $digits})",
                               prefix=repo.fmt.prefix, digits=repo.fmt.digits).consume())
    start = threading.Event()
    results: dict[str, str] = {}
    errors: list[BaseException] = []

    def worker(review_id: str) -> None:
        start.wait()
        try:
            results[review_id] = repo.reserve_part_no(review_id)
        except BaseException as exc:  # noqa: BLE001  # 스레드 예외를 본 스레드로 옮긴다
            errors.append(exc)

    review_ids = [f"R-{round_no}-{i}" for i in range(n)]
    threads = [threading.Thread(target=worker, args=(rid,)) for rid in review_ids]
    for t in threads:
        t.start()
    start.set()
    for t in threads:
        t.join()
    assert errors == []
    assert len(set(results.values())) == n
    rows = reservations(db)
    assert sorted(r["part_no"] for r in rows if r["status"] == "active") == sorted(results.values())
    assert sequence_next(db) == 1 + n
