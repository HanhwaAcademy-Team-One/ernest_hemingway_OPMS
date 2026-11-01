"""운영 DB(PostgreSQL) 방언 차이와 경합(CR-009 C9-U1, G7~G15·G36). 순서는 Event·Barrier와 pg_locks로 맞추고 sleep에 기대지 않는다."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest
from sqlalchemy import Engine, event, select, text
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError, OperationalError

from registry import dburl, schema
from registry.config import PostgresSettings
from registry.ids import new_ulid
from registry.stores import ops_repo
from registry.stores.ops_repo import NewPartEventRow, SourceDocRow, SqlOpsRepo
from tests.postgres.conftest import PostgresTestDB

pytestmark = pytest.mark.postgres

WAIT = 20.0  # 조건을 기다리는 최대 시간(초). 넘으면 실패(교착 대신)


def wait_until(predicate: Callable[[], bool], what: str) -> None:
    """DB 상태가 맞을 때까지 다시 본다(잠들지 않는다). WAIT를 넘으면 실패."""
    deadline = time.monotonic() + WAIT
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"기다린 상태가 오지 않았다: {what}")


def advisory_waiters(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"))
                   .scalar_one())


def add_task(ops: SqlOpsRepo, status: str = "uploaded") -> str:
    review_id, doc_id = new_ulid(), new_ulid()
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename="a.txt", path="a.txt", sha256="0" * 64,
                       size_bytes=1, supplier=None)
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id,
                           status=status)  # type: ignore[arg-type]
    return review_id


def short_lock_repo(url: str, pg: PostgresSettings) -> SqlOpsRepo:
    """lock_timeout을 짧게 준 저장소(잠금 대기 실패 경로를 빨리 보려고. settings.yaml 값은 바꾸지 않는다)."""
    return SqlOpsRepo(url, pg=pg.model_copy(update={"lock_timeout_ms": 300}), pool="cli")


class Holder:
    """다른 스레드에서 write_session을 열어 쥐고 있다가 블록을 나갈 때 커밋한다. 세션은 첫 문장에서 연결을 빌리고 잠금을 잡으므로
    body는 문장을 하나 이상 낸다(기본 SELECT 1)."""

    def __init__(self, ops: SqlOpsRepo, body: Callable[[Any], Any] = lambda s: s.execute(select(1))) -> None:
        self.entered, self._release = threading.Event(), threading.Event()
        self.error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, args=(ops, body), daemon=True)

    def _run(self, ops: SqlOpsRepo, body: Callable[[Any], None]) -> None:
        try:
            with ops.write_session() as s:
                body(s)
                self.entered.set()
                self._release.wait(WAIT)
        except BaseException as exc:  # 주 스레드가 확인한다
            self.error = exc
            self.entered.set()

    def __enter__(self) -> Holder:
        self._thread.start()
        assert self.entered.wait(WAIT)
        assert self.error is None, self.error
        return self

    def __exit__(self, *exc: object) -> None:
        self._release.set()
        self._thread.join(WAIT)
        assert self.error is None, self.error


# ---------------------------------------------------------------- 엔진·연결


def test_connection_options_are_the_settings(pg_ops: SqlOpsRepo) -> None:
    """G9: 운영 연결의 세션 값. 읽기 세션에서 SHOW가 된다(G8)."""
    with pg_ops.read_session() as s:
        shown = {name: s.execute(text(f"SHOW {name}")).scalar_one() for name in (
            "lock_timeout", "statement_timeout", "idle_in_transaction_session_timeout", "application_name", "search_path")}
    assert shown == {"lock_timeout": "5s", "statement_timeout": "30s", "idle_in_transaction_session_timeout": "1min",
                     "application_name": "registry-api", "search_path": "public"}


def test_cli_pool_and_application_name(postgres: PostgresTestDB, clean_postgres: Engine,
                                       pg_settings: PostgresSettings) -> None:
    """G10: CLI 조립은 cli_pool_size·overflow 0, application_name registry-cli(context.ops_repo)."""
    from registry.context import ops_repo as assemble
    from tests.conftest import TEST_ENV
    from registry.config import load_settings

    settings = load_settings(environ={**TEST_ENV, "DATABASE_URL": postgres.url}, dotenv_path=None)
    repo = assemble(settings)
    try:
        pool = repo.engine.pool
        assert (pool.size(), pool._max_overflow) == (pg_settings.cli_pool_size, 0)  # type: ignore[attr-defined]
        with repo.read_session() as s:
            assert s.execute(text("SHOW application_name")).scalar_one() == "registry-cli"
    finally:
        repo.close()
    server = assemble(settings, server=True)
    try:
        assert server.engine.pool.size() == pg_settings.pool_size  # type: ignore[attr-defined]
    finally:
        server.close()


def test_isolation_levels_do_not_leak_between_sessions(postgres: PostgresTestDB, clean_postgres: Engine,
                                                       pg_settings: PostgresSettings) -> None:
    """G7·G8(25 R4): 쓰기 = read committed·읽기 가능, 읽기 = repeatable read·read only. 연결 둘짜리 풀에서 번갈아 빌려도 섞이지 않는다."""
    repo = SqlOpsRepo(postgres.url, pg=pg_settings, pool="cli")
    pids: dict[str, set[int]] = {"write": set(), "read": set()}

    def facts(s: Any) -> tuple[str, str, int]:
        return (s.execute(text("SHOW transaction_isolation")).scalar_one(),
                s.execute(text("SHOW transaction_read_only")).scalar_one(),
                s.execute(text("SELECT pg_backend_pid()")).scalar_one())

    try:
        for _ in range(4):
            with repo.write_session() as s:
                isolation, read_only, pid = facts(s)
                assert (isolation, read_only) == ("read committed", "off")
                pids["write"].add(pid)
            with repo.read_session() as s:
                isolation, read_only, pid = facts(s)
                assert (isolation, read_only) == ("repeatable read", "on")
                pids["read"].add(pid)
    finally:
        repo.close()
    assert pids["write"] & pids["read"]  # 같은 연결을 쓰기·읽기가 번갈아 빌렸다(그래도 섞이지 않았다)


def test_engine_refuses_a_db_that_is_not_at_head(postgres: PostgresTestDB, empty_postgres: Engine,
                                                 pg_settings: PostgresSettings) -> None:
    """G11 ①: 개정이 없으면 SchemaOutdated이고 표를 만들지 않는다(create_all 없음)."""
    repo = SqlOpsRepo(postgres.url, pg=pg_settings)
    with pytest.raises(ops_repo.SchemaOutdated, match="registry migrate schema --apply"):
        _ = repo.engine
    with empty_postgres.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")
                            ).scalar_one() == 0


# ---------------------------------------------------------------- 쓰기 직렬(G7, I2)


def test_second_writer_waits_for_the_advisory_lock_and_reads_do_not(pg_ops: SqlOpsRepo, clean_postgres: Engine) -> None:
    order: list[str] = []
    done = threading.Event()

    def second() -> None:
        pg_ops.next_display_no("rv")
        order.append("B")
        done.set()

    with Holder(pg_ops):
        thread = threading.Thread(target=second, daemon=True)
        thread.start()
        wait_until(lambda: advisory_waiters(clean_postgres) == 1, "B가 advisory 잠금을 기다림")
        assert pg_ops.get_review_task("none") is None  # 읽기는 막히지 않는다
        assert not done.is_set()
        order.append("A")
    thread.join(WAIT)
    assert order == ["A", "B"]


def test_waiting_writer_fails_at_lock_timeout(postgres: PostgresTestDB, pg_ops: SqlOpsRepo,
                                              pg_settings: PostgresSettings) -> None:
    impatient = short_lock_repo(postgres.url, pg_settings)
    try:
        with Holder(pg_ops), pytest.raises(OperationalError) as caught:
            impatient.next_display_no("rv")
        assert isinstance(caught.value.orig, psycopg.errors.LockNotAvailable)
    finally:
        impatient.close()


def test_nested_write_session_on_another_connection_fails(postgres: PostgresTestDB, clean_postgres: Engine,
                                                          pg_settings: PostgresSettings) -> None:
    """5.1절 '중첩 쓰기': 같은 스레드가 쓰기 세션 안에서 또 쓰기 세션을 열면 잠금을 기다리다 lock_timeout에 실패한다."""
    repo = short_lock_repo(postgres.url, pg_settings)
    try:
        with repo.write_session() as s:
            s.execute(select(1))  # 첫 문장에서 연결을 빌리고 잠금을 잡는다
            with pytest.raises(OperationalError):
                repo.next_display_no("rv")
    finally:
        repo.close()


def test_every_write_transaction_starts_with_the_lock(pg_ops: SqlOpsRepo) -> None:
    """G7 첫 문장: 대표 쓰기 메서드의 트랜잭션마다 첫 문장이 pg_advisory_xact_lock이다(저장점은 다시 잡지 않는다)."""
    engine = pg_ops.engine
    transactions: list[list[str]] = [[]]  # 쓰기 연결의 문장을 커밋·롤백마다 끊는다

    def on_end(conn: Any) -> None:
        if conn.get_execution_options().get(ops_repo.WRITE_OPTION):
            transactions.append([])

    def on_execute(conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        if conn.get_execution_options().get(ops_repo.WRITE_OPTION):
            transactions[-1].append(statement)

    event.listen(engine, "commit", on_end)
    event.listen(engine, "rollback", on_end)
    event.listen(engine, "before_cursor_execute", on_execute)
    try:
        review_id = add_task(pg_ops)
        assert pg_ops.transition_review_task(review_id, from_={"uploaded"}, to="processing")
        pg_ops.record_payload(review_id, 1, {"x": 1}, queue_group="ready")
        pg_ops.save_draft_edits(review_id, 1, {"threadSize": "M12"}, "kim")
        pg_ops.transition_review_task(review_id, from_={"processing"}, to="in_review")
        pg_ops.create_action(action_id="act-1", review_id=review_id, review_round=1, kind="approve", request={},
                             claim={"in_review"})
        pg_ops.record_registration(review_id, "P-00000000001", {"threadSize": "M12"}, [], new_part={
            "class_code": "HexBolt", "family_root": "Bolt", "blocking_key": None, "ontology_version": "v1"})
    finally:
        event.remove(engine, "commit", on_end)
        event.remove(engine, "rollback", on_end)
        event.remove(engine, "before_cursor_execute", on_execute)
    transactions = [t for t in transactions if t]
    assert len(transactions) >= 9
    assert all(statements and "pg_advisory_xact_lock" in statements[0] for statements in transactions), transactions
    assert all(sum("pg_advisory_xact_lock" in st for st in statements) == 1 for statements in transactions)


# ---------------------------------------------------------------- 읽기 스냅샷(G8, I7)


def test_read_session_is_one_snapshot(pg_ops: SqlOpsRepo) -> None:
    pg_ops.next_display_no("rv")
    query = text("SELECT next_value FROM id_sequence WHERE name = 'rv'")
    with pg_ops.read_session() as s:
        first = s.execute(query).scalar_one()
        pg_ops.next_display_no("rv")  # 다른 연결의 쓰기가 커밋된다
        second = s.execute(query).scalar_one()
    with pg_ops.read_session() as s:
        third = s.execute(query).scalar_one()
    assert first == second == 2 and third == 3


def test_read_session_refuses_writes_and_side_effect_functions(pg_ops: SqlOpsRepo) -> None:
    with pg_ops.read_session() as s, pytest.raises(DBAPIError) as caught:
        s.execute(text("SELECT nextval(pg_get_serial_sequence('new_part_event', 'id'))"))  # READ ONLY가 막는다
    assert isinstance(caught.value.orig, psycopg.errors.ReadOnlySqlTransaction)
    with pg_ops.read_session() as s, pytest.raises(RuntimeError, match="읽기 세션"):
        s.execute(text("UPDATE id_sequence SET next_value = 1"))  # 문장 검사가 막는다


# ---------------------------------------------------------------- 표시 번호·조건부 전이·워터마크


def test_display_numbers_are_unique_under_threads(pg_ops: SqlOpsRepo) -> None:
    """BUG-004: 스레드 8 × 60 → 480개 고유(순서와 무관한 단언)."""
    threads, per_thread = 8, 60
    start = threading.Barrier(threads)
    numbers: list[str] = []
    errors: list[BaseException] = []
    guard = threading.Lock()

    def run() -> None:
        start.wait()
        try:
            got = [pg_ops.next_display_no("rv") for _ in range(per_thread)]
        except BaseException as exc:
            errors.append(exc)
            return
        with guard:
            numbers.extend(got)

    workers = [threading.Thread(target=run, daemon=True) for _ in range(threads)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(WAIT * 3)
    assert errors == []
    assert len(numbers) == len(set(numbers)) == threads * per_thread


def test_only_one_conditional_transition_wins(pg_ops: SqlOpsRepo) -> None:
    review_id = add_task(pg_ops)
    start = threading.Barrier(2)
    results: list[bool] = []

    def run() -> None:
        start.wait()
        results.append(pg_ops.transition_review_task(review_id, from_={"uploaded"}, to="processing"))

    workers = [threading.Thread(target=run, daemon=True) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(WAIT)
    assert sorted(results) == [False, True]


def test_watermark_never_sees_a_late_commit_with_a_smaller_id(pg_ops: SqlOpsRepo, clean_postgres: Engine) -> None:
    """S18: A가 사건을 넣고(id n) 커밋 전 멈춘 동안 B는 잠금을 기다리고, A 커밋 뒤 B의 id > n이고 B 커밋이 뒤다."""
    first_id: list[int] = []
    review_b = add_task(pg_ops, status="in_review")

    def insert_a(s: Any) -> None:
        row = NewPartEventRow(review_id=new_ulid(), part_no="P-00000000001", class_code="HexBolt", family_root="Bolt",
                              blocking_key=None, ontology_version="v1")
        s.add(row)
        s.flush()
        first_id.append(row.id)

    finished = threading.Event()

    def register_b() -> None:
        pg_ops.record_registration(review_b, "P-00000000002", {}, [], new_part={
            "class_code": "HexBolt", "family_root": "Bolt", "blocking_key": None, "ontology_version": "v1"})
        finished.set()

    with Holder(pg_ops, insert_a):
        thread = threading.Thread(target=register_b, daemon=True)
        thread.start()
        wait_until(lambda: advisory_waiters(clean_postgres) == 1, "B가 잠금을 기다림")
        assert pg_ops.new_part_watermark() == 0  # A는 아직 커밋 전
        assert not finished.is_set()
    thread.join(WAIT)
    with pg_ops.read_session() as s:
        b_id = s.execute(select(NewPartEventRow.id).where(NewPartEventRow.review_id == review_b)).scalar_one()
    assert b_id > first_id[0] and pg_ops.new_part_watermark() == b_id


def test_new_part_event_sequence_cache_is_one(pg_ops: SqlOpsRepo) -> None:
    """G12·PRD #ops-db: 시퀀스 CACHE 1(id 순서가 발급 순서에서 크게 어긋나지 않게)."""
    with pg_ops.read_session() as s:
        cache = s.execute(text("SELECT cache_size FROM pg_sequences WHERE sequencename = 'new_part_event_id_seq'")
                          ).scalar_one()
    assert cache == 1


def test_insert_or_ignore_savepoint_keeps_the_outer_transaction(pg_ops: SqlOpsRepo) -> None:
    """같은 review_id 사건을 두 번 기록해도 저장점만 되돌리고 등록 기록은 커밋된다(PostgreSQL 저장점)."""
    review_id = add_task(pg_ops, status="in_review")
    new_part = {"class_code": "HexBolt", "family_root": "Bolt", "blocking_key": None, "ontology_version": "v1"}
    pg_ops.record_registration(review_id, "P-00000000003", {}, [], new_part=new_part)
    pg_ops.record_registration(review_id, "P-00000000003", {"threadSize": "M12"}, [], new_part=new_part)
    assert pg_ops.row_counts()["new_part_event"] == 1
    assert "threadSize" in pg_ops.get_evidence(review_id)


# ---------------------------------------------------------------- 외래 키·정렬·NUL·길이(G13~G15)


def test_foreign_keys_are_enforced(pg_ops: SqlOpsRepo) -> None:
    """G13: 검토 건 없는 payload는 IntegrityError(SQLite는 통과한다: tests/unit/test_migrations.py)."""
    with pytest.raises(IntegrityError):
        pg_ops.record_payload(new_ulid(), 1, {"x": 1})


ORDER_SAMPLE = ["b", "B", "a-1", "a:1", "가", "A", "1", "a1", "Z-9", "z_0", "나다", "-x", ":y", "ab", "aB"]


def test_order_by_matches_sqlite(pg_ops: SqlOpsRepo, tmp_path: Path) -> None:
    """G14: 대소문자·한글·숫자·문장 부호가 섞인 값의 ORDER BY가 SQLite와 같다(바이트 순서)."""
    lite = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    try:
        results = []
        for repo in (pg_ops, lite):
            for i, name in enumerate(ORDER_SAMPLE):
                repo.add_source_doc(doc_id=f"{i:026d}", doc_no=f"doc-{i}", filename=name, path=name, sha256="0" * 64,
                                    size_bytes=1, supplier=None)
            with repo.read_session() as s:
                results.append(list(s.execute(select(SourceDocRow.filename).order_by(SourceDocRow.filename)).scalars()))
    finally:
        lite.close()
    assert results[0] == results[1] == sorted(ORDER_SAMPLE)
    with pg_ops.read_session() as s:
        assert s.execute(text("SELECT datlocprovider FROM pg_database WHERE datname = current_database()")
                         ).scalar_one() == "b"


NUL = chr(0)


@pytest.mark.parametrize(("field", "value"), [
    ("filename", f"a{NUL}b.txt"),  # NUL은 TEXT·VARCHAR에 못 들어간다
    ("doc_id", "D" * 27),  # String(26) 초과
])
def test_nul_and_too_long_values_fail_loudly(pg_ops: SqlOpsRepo, field: str, value: str) -> None:
    """G15: 조용히 바꾸지 않는다. DataError로 실패하고 아무것도 저장되지 않는다(재시도 대상도 아니다)."""
    from registry import retry

    doc = {"doc_id": new_ulid(), "doc_no": "doc-1", "filename": "a.txt", "path": "a.txt", "sha256": "0" * 64,
           "size_bytes": 1, "supplier": None, field: value}
    with pytest.raises(DataError) as caught:
        pg_ops.add_source_doc(**doc)
    assert not retry.is_transient(caught.value)
    assert pg_ops.row_counts()["source_doc"] == 0


# ---------------------------------------------------------------- 비밀 값(G36)

SECRET = "wrong-pw-marker-7f3a"


def test_wrong_password_never_shows_the_secret(postgres: PostgresTestDB, pg_settings: PostgresSettings,
                                               caplog: pytest.LogCaptureFixture) -> None:
    url = dburl.parse(postgres.url).set(password=SECRET).render_as_string(hide_password=False)
    caplog.set_level(logging.DEBUG)
    status = schema.ops_db_status(url, pg_settings)
    assert status["ok"] is False and "error" in status
    repo = SqlOpsRepo(url, pg=pg_settings)
    with pytest.raises(OperationalError) as caught:
        _ = repo.engine
    repo.close()
    assert SECRET not in repr(status) and SECRET not in str(caught.value) and SECRET not in caplog.text
