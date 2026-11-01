"""운영 DB·저장소 동시성(CR-008 U1, BUG-004·D3·D4·D5·D9). 파일 SQLite는 tmp_path, Neo4j·LLM 없이.

순서가 중요한 단언은 Event로 순서를 정한다(sleep 없음). Event.wait의 시간 제한은 실패 판정용이다.
부하 확인(보조)은 순서와 무관한 결과(고유성)만 본다.
"""

from __future__ import annotations

import ast
import logging
import sqlite3
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, event, select, text
from sqlalchemy.exc import IntegrityError, OperationalError

import registry.stores
from registry.ids import new_ulid
from registry.stores import ops_repo
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import (
    BEGIN_WRITE, IdSequenceRow, ReviewTaskRow, SqlOpsRepo, insert_or_ignore,
)
from registry.stores.product_repo import RegisterRequest
from tests.conftest import part_no_format
from tests.ontology_util import BASE

WAIT = 10.0  # Event·join 시간 제한(초). 실패 판정용이고 순서는 Event가 정한다
STORES_DIR = Path(registry.stores.__file__).resolve().parent
SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"


def _url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "ops.sqlite"


@pytest.fixture
def repo(db: Path) -> Iterator[SqlOpsRepo]:
    ops = SqlOpsRepo(_url(db))
    yield ops
    ops.close()


def _other(db: Path) -> sqlite3.Connection:
    """다른 연결(다른 프로세스 흉내). 바쁘면 기다리지 않는다(timeout=0)."""
    return sqlite3.connect(str(db), timeout=0, isolation_level=None)


def add_task(ops: SqlOpsRepo, status: str = "uploaded", *, review_no: str | None = None,
             doc_no: str | None = None) -> str:
    review_id, doc_id = new_ulid(), new_ulid()
    ops.add_source_doc(doc_id=doc_id, doc_no=doc_no or ops.next_display_no("doc"), filename="x.md", path="x.md",
                       sha256="0" * 64, size_bytes=1, supplier=None)
    ops.create_review_task(review_id=review_id, review_no=review_no or ops.next_display_no("rv"), doc_id=doc_id,
                           status=status)  # type: ignore[arg-type]
    return review_id


class Statements:
    """엔진이 낸 SQL 문장을 스레드 이름과 함께 모은다(before_cursor_execute)."""

    def __init__(self, engine: Engine) -> None:
        self.rows: list[tuple[str, str]] = []
        self.engine = engine
        event.listen(engine, "before_cursor_execute", self._seen)

    def _seen(self, _conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        self.rows.append((threading.current_thread().name, " ".join(statement.split())))

    def of(self, call: Callable[[], object]) -> list[str]:
        self.rows.clear()
        call()
        return [s for _, s in self.rows]

    def close(self) -> None:
        event.remove(self.engine, "before_cursor_execute", self._seen)


# ---------------------------------------------------------------------------- WAL·잠금


def test_file_db_is_wal_with_default_busy_timeout(repo: SqlOpsRepo) -> None:
    with repo.read_session() as s:
        assert s.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert s.execute(text("PRAGMA busy_timeout")).scalar() == 5000  # pysqlite 기본 timeout 5초(새 설정 없음)
    assert not repo.shares_one_connection


def test_memory_db_is_left_as_is_and_shares_one_connection() -> None:
    ops = SqlOpsRepo("sqlite://")
    with ops.read_session() as s:
        assert s.execute(text("PRAGMA journal_mode")).scalar() == "memory"
    assert ops.shares_one_connection
    ops.close()


def test_write_session_holds_the_write_lock_from_the_start(repo: SqlOpsRepo, db: Path) -> None:
    repo.next_display_no("rv")
    other = _other(db)
    try:
        with repo.write_session() as s:
            s.get(IdSequenceRow, "rv")  # 읽기만 한 상태에서도 이미 쓰기 잠금이다(잠금 승격 없음)
            with pytest.raises(sqlite3.OperationalError, match="database is locked"):
                other.execute("BEGIN IMMEDIATE")
            assert other.execute("SELECT next_value FROM id_sequence").fetchone() == (2,)  # 읽기는 된다(WAL)
        other.execute("BEGIN IMMEDIATE")  # 커밋 뒤에는 잡힌다
        other.execute("ROLLBACK")
    finally:
        other.close()


def test_read_session_does_not_take_the_write_lock(repo: SqlOpsRepo, db: Path) -> None:
    repo.next_display_no("rv")
    other = _other(db)
    try:
        with repo.read_session() as s:
            assert s.get(IdSequenceRow, "rv") is not None
            other.execute("BEGIN IMMEDIATE")
            other.execute("UPDATE id_sequence SET next_value = 9")
            other.execute("COMMIT")
            assert s.scalar(select(IdSequenceRow.next_value)) == 2  # 읽기 트랜잭션은 스냅샷 하나
    finally:
        other.close()


@pytest.mark.parametrize("method", ["next_display_no", "save_draft_edits", "take_draft_edits_into_action",
                                    "discard_draft_edits"])
def test_read_modify_write_methods_begin_immediate_before_reading(repo: SqlOpsRepo, method: str) -> None:
    """첫 문장이 BEGIN IMMEDIATE이고 순번·검토 건·저장분 SELECT가 그 뒤다(D1·D3)."""
    review_id = add_task(repo, "in_review")
    repo.record_review_action(action_id="ra-1", review_id=review_id, review_round=1, reviewer="나", action="reject",
                              payload={})
    repo.save_draft_edits(review_id, 1, {"length": 30}, "나")
    calls: dict[str, Callable[[], object]] = {
        "next_display_no": lambda: repo.next_display_no("rv"),
        "save_draft_edits": lambda: repo.save_draft_edits(review_id, 1, {"length": 40}, "나"),
        "take_draft_edits_into_action": lambda: repo.take_draft_edits_into_action(
            review_id, action_id="a-1", review_round=1, request={}),
        "discard_draft_edits": lambda: repo.discard_draft_edits(review_id, "ra-1"),
    }
    table = "id_sequence" if method == "next_display_no" else "draft_edit"
    seen = Statements(repo.engine)
    try:
        statements = seen.of(calls[method])
    finally:
        seen.close()
    assert statements[0] == BEGIN_WRITE
    reads = [i for i, s in enumerate(statements) if s.startswith("SELECT") and f"FROM {table}" in s]
    assert reads and min(reads) > 0
    if method != "next_display_no":  # 부모 행(검토 건)을 먼저 읽는다(PostgreSQL에서는 행 잠금, P7)
        assert "FROM review_task" in statements[1]


# ---------------------------------------------------------------------------- BUG-004 next_display_no


def test_next_display_no_interleaved_callers_get_different_numbers(repo: SqlOpsRepo) -> None:
    """A가 순번을 읽은 직후 멈춘 동안 B가 들어온다. B는 BEGIN IMMEDIATE에서 기다리고, A가 커밋한 뒤 다음 번호를 읽는다.
    고치기 전에는 B가 A와 같은 next_value를 읽어 같은 번호를 받았다(BUG-004)."""
    repo.next_display_no("rv")
    a_read, b_begins, release = threading.Event(), threading.Event(), threading.Event()

    def hook(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        name = threading.current_thread().name
        if name == "A" and statement.startswith("SELECT") and "id_sequence" in statement:
            a_read.set()
            assert release.wait(WAIT)
        if name == "B" and statement == BEGIN_WRITE:
            b_begins.set()

    out: dict[str, str] = {}
    event.listen(repo.engine, "before_cursor_execute", hook)
    try:
        a = threading.Thread(target=lambda: out.__setitem__("A", repo.next_display_no("rv")), name="A")
        b = threading.Thread(target=lambda: out.__setitem__("B", repo.next_display_no("rv")), name="B")
        a.start()
        assert a_read.wait(WAIT)
        b.start()
        assert b_begins.wait(WAIT)  # B는 쓰기 잠금을 청했다(A가 쥐고 있어 기다린다)
        release.set()
        a.join(WAIT)
        b.join(WAIT)
    finally:
        release.set()
        event.remove(repo.engine, "before_cursor_execute", hook)
    assert out == {"A": "rv-0002", "B": "rv-0003"}


def test_next_display_no_is_unique_under_load(repo: SqlOpsRepo) -> None:
    """부하(보조, 순서와 무관): 스레드 8 × 60 = 480회가 모두 고유하다. 고치기 전 코드는 77~85개였다."""
    threads, calls = 8, 60
    repo.next_display_no("rv")
    start = threading.Barrier(threads)
    out: list[str] = []
    errors: list[BaseException] = []

    def run() -> None:
        start.wait()
        try:
            for _ in range(calls):
                out.append(repo.next_display_no("rv"))
        except BaseException as exc:  # 스레드 안의 실패를 본 스레드에서 단언한다
            errors.append(exc)

    workers = [threading.Thread(target=run) for _ in range(threads)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(WAIT * 6)
    assert errors == []
    assert len(out) == threads * calls == len(set(out))


def test_next_display_no_retries_once_when_the_first_row_collides(repo: SqlOpsRepo,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """첫 행 INSERT가 IntegrityError(PostgreSQL에서 첫 행이 동시에 들어온 경우)면 한 번 다시 한다."""
    real = repo._bump_sequence
    attempts: list[str] = []

    def collide_once(name: Any) -> int:
        attempts.append(name)
        if len(attempts) == 1:
            raise IntegrityError("INSERT INTO id_sequence", {}, Exception("UNIQUE constraint failed"))
        return real(name)

    monkeypatch.setattr(repo, "_bump_sequence", collide_once)
    assert repo.next_display_no("doc") == "doc-0001"
    assert attempts == ["doc", "doc"]


def test_next_display_no_gives_up_after_the_second_collision(repo: SqlOpsRepo,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    def collide(_name: Any) -> int:
        raise IntegrityError("INSERT INTO id_sequence", {}, Exception("UNIQUE constraint failed"))

    monkeypatch.setattr(repo, "_bump_sequence", collide)
    with pytest.raises(IntegrityError):
        repo.next_display_no("doc")


# ---------------------------------------------------------------------------- D3 저장분 유실


def test_save_during_take_is_not_lost(repo: SqlOpsRepo) -> None:
    """A-12(반영)가 저장분을 읽은 직후 멈춘 동안 A-05(저장)가 들어온다. 저장은 반영이 커밋할 때까지 기다렸다가 남는다.
    고치기 전에는 저장이 먼저 커밋되고 반영의 DELETE가 그것까지 지웠다(D3)."""
    review_id = add_task(repo, "in_review")
    repo.save_draft_edits(review_id, 1, {"length": 30}, "나")
    a_read, b_begins, release = threading.Event(), threading.Event(), threading.Event()

    def hook(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        name = threading.current_thread().name
        if name == "take" and statement.startswith("SELECT") and "FROM draft_edit" in statement:
            a_read.set()
            assert release.wait(WAIT)
        if name == "save" and statement == BEGIN_WRITE:
            b_begins.set()

    out: dict[str, Any] = {}
    event.listen(repo.engine, "before_cursor_execute", hook)
    try:
        take = threading.Thread(name="take", target=lambda: out.__setitem__("action", repo.take_draft_edits_into_action(
            review_id, action_id="a-1", review_round=1, request={})))
        save = threading.Thread(name="save", target=lambda: repo.save_draft_edits(review_id, 1, {"material": "SUS304"},
                                                                                   "다른 사람"))
        take.start()
        assert a_read.wait(WAIT)
        save.start()
        assert b_begins.wait(WAIT)
        release.set()
        take.join(WAIT)
        save.join(WAIT)
    finally:
        release.set()
        event.remove(repo.engine, "before_cursor_execute", hook)
    action, created = out["action"]
    assert created and action["request"]["edits"] == {"length": 30}
    assert {k: d["value"] for k, d in repo.list_draft_edits(review_id).items()} == {"material": "SUS304"}


# ---------------------------------------------------------------------------- transition_review_task


def test_transition_review_task_is_conditional(repo: SqlOpsRepo) -> None:
    review_id = add_task(repo, "uploaded")
    before = repo.get_review_task(review_id)
    assert before is not None
    assert repo.transition_review_task(review_id, from_={"uploaded", "failed"}, to="processing")
    assert not repo.transition_review_task(review_id, from_={"uploaded", "failed"}, to="processing")  # 이미 바뀜
    assert repo.transition_review_task(review_id, from_={"processing"}, to="failed", failed_reason="boom")
    task = repo.get_review_task(review_id)
    assert task is not None and (task["status"], task["failed_reason"]) == ("failed", "boom")
    assert task["updated_at"] >= before["updated_at"]
    assert repo.transition_review_task(review_id, from_={"failed"}, to="processing", failed_reason=None)
    task = repo.get_review_task(review_id)
    assert task is not None and (task["status"], task["failed_reason"]) == ("processing", None)
    assert not repo.transition_review_task(new_ulid(), from_={"uploaded"}, to="processing")  # 없는 검토 건


def test_transition_review_task_rejects_unknown_columns_and_statuses(repo: SqlOpsRepo) -> None:
    review_id = add_task(repo, "uploaded")
    with pytest.raises(KeyError, match="nope"):
        repo.transition_review_task(review_id, from_={"uploaded"}, to="processing", nope=1)
    with pytest.raises(KeyError, match="status"):
        repo.transition_review_task(review_id, from_={"uploaded"}, to="processing", status="failed")
    with pytest.raises(ValueError):
        repo.transition_review_task(review_id, from_=set(), to="processing")
    with pytest.raises(ValueError):
        repo.transition_review_task(review_id, from_={"uploaded"}, to="nope")  # type: ignore[arg-type]
    task = repo.get_review_task(review_id)
    assert task is not None and task["status"] == "uploaded"


# ---------------------------------------------------------------------------- D4 엔진 하나


def test_engine_is_created_once_when_first_accesses_overlap(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A가 create_engine 안에서 멈춘 동안 B가 engine에 접근한다(잠금 앞까지 온 것을 Event로 확인). 놓으면 엔진은 하나다."""
    real = ops_repo.create_engine
    created: list[Engine] = []
    entered, release = threading.Event(), threading.Event()

    def held(*args: Any, **kwargs: Any) -> Engine:
        entered.set()
        assert release.wait(WAIT)
        created.append(real(*args, **kwargs))
        return created[-1]

    monkeypatch.setattr(ops_repo, "create_engine", held)
    ops = SqlOpsRepo(_url(db))
    lock = ops._engine_lock
    b_at_lock = threading.Event()

    class Watched:
        def __enter__(self) -> None:
            if threading.current_thread().name == "B":
                b_at_lock.set()
            lock.acquire()

        def __exit__(self, *_: object) -> None:
            lock.release()

    ops._engine_lock = Watched()  # type: ignore[assignment]
    got: dict[str, Engine] = {}
    a = threading.Thread(name="A", target=lambda: got.__setitem__("A", ops.engine))
    b = threading.Thread(name="B", target=lambda: got.__setitem__("B", ops.engine))
    try:
        a.start()
        assert entered.wait(WAIT)
        b.start()
        assert b_at_lock.wait(WAIT)  # B는 첫 확인(엔진 없음)을 지나 잠금에 왔다
        release.set()
        a.join(WAIT)
        b.join(WAIT)
    finally:
        release.set()
        ops._engine_lock = lock
        ops.close()
    assert len(created) == 1
    assert got["A"] is got["B"] is created[0]


# ---------------------------------------------------------------------------- 읽기 세션 쓰기 금지


def test_read_session_refuses_writes(repo: SqlOpsRepo, db: Path) -> None:
    review_id = add_task(repo)
    with repo.read_session() as s:
        with pytest.raises(RuntimeError, match="write_session"):
            s.add(IdSequenceRow(name="x", next_value=1))
        with pytest.raises(RuntimeError, match="write_session"):
            s.flush()
        with pytest.raises(RuntimeError, match="write_session"):
            s.commit()
        row = s.get(ReviewTaskRow, review_id)
        assert row is not None
        row.status = "failed"  # 고쳐도 쿼리가 autoflush하지 않는다
        assert s.scalar(select(ReviewTaskRow.status).where(ReviewTaskRow.review_id == review_id)) == "uploaded"
        with pytest.raises(RuntimeError, match="write_session"):
            s.execute(ReviewTaskRow.__table__.update().values(status="failed"))
    other = _other(db)
    try:
        assert other.execute("SELECT status FROM review_task").fetchall() == [("uploaded",)]
        assert other.execute("SELECT count(*) FROM id_sequence WHERE name = 'x'").fetchone() == (0,)
    finally:
        other.close()


# ---------------------------------------------------------------------------- 저장점(insert_or_ignore)


@pytest.mark.parametrize("url_of", [_url, lambda _db: "sqlite://"], ids=["file", "memory"])
def test_insert_or_ignore_keeps_earlier_writes_of_the_same_transaction(db: Path, url_of: Callable[[Path], str]) -> None:
    """같은 키가 있으면 저장점만 되돌리고 False. 같은 트랜잭션의 앞선 쓰기는 커밋된다(파일 DB는 BEGIN IMMEDIATE 아래 SAVEPOINT)."""
    ops = SqlOpsRepo(url_of(db))
    try:
        ops.next_display_no("rv")
        with ops.write_session() as s:
            s.add(IdSequenceRow(name="a", next_value=7))  # 앞선 쓰기
            assert not insert_or_ignore(s, IdSequenceRow(name="rv", next_value=99))  # 이미 있는 키
            assert insert_or_ignore(s, IdSequenceRow(name="b", next_value=8))
        with ops.read_session() as s:
            rows = {name: value for name, value in s.execute(select(IdSequenceRow.name, IdSequenceRow.next_value))}
        assert rows == {"rv": 2, "a": 7, "b": 8}
    finally:
        ops.close()


def test_insert_or_ignore_rows_roll_back_with_the_outer_transaction(repo: SqlOpsRepo) -> None:
    """파일 DB: 저장점이 트랜잭션의 첫 쓰기여도 바깥 트랜잭션에 묶인다(롤백하면 남지 않는다)."""
    with pytest.raises(LookupError), repo.write_session() as s:
        assert insert_or_ignore(s, IdSequenceRow(name="x", next_value=1))
        raise LookupError("바깥 트랜잭션 실패")
    with repo.read_session() as s:
        assert s.get(IdSequenceRow, "x") is None


# ---------------------------------------------------------------------------- WAL 전환 실패


def test_wal_switch_failure_is_tolerated_and_retried_on_the_next_connection(
        db: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """다른 연결이 잠금을 쥔 동안 새 연결의 WAL 전환이 실패한다. 경고만 남기고 그 연결을 쓰며, 다음 새 연결이 다시 시도한다."""
    real = ops_repo.create_engine
    monkeypatch.setattr(ops_repo, "create_engine",
                        lambda url, **kw: real(url, connect_args={"timeout": 0}, **kw))  # 5초 기다리지 않게
    ops = SqlOpsRepo(_url(db))
    holder = _other(db)
    try:
        review_id = add_task(ops)
        ops.engine.dispose()  # 연결을 모두 닫는다(다음 접근은 새 연결)
        assert holder.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
        holder.execute("BEGIN")
        holder.execute("SELECT count(*) FROM review_task").fetchone()  # 공유 잠금: WAL 전환(배타 잠금)을 막는다
        with caplog.at_level(logging.WARNING, logger=ops_repo.__name__):
            assert ops.get_review_task(review_id) is not None  # 연결은 그대로 쓴다
        assert any("WAL" in r.getMessage() for r in caplog.records)
        holder.execute("COMMIT")
        ops.update_review_task(review_id, status="failed")  # 잠금이 풀리면 같은 연결로 쓰기도 된다
        with ops.read_session() as s:
            assert s.execute(text("PRAGMA journal_mode")).scalar() == "delete"
        ops.engine.dispose()  # 다음 새 연결이 다시 시도한다
        with ops.read_session() as s:
            assert s.execute(text("PRAGMA journal_mode")).scalar() == "wal"
    finally:
        holder.close()
        ops.close()


# ---------------------------------------------------------------------------- 고유 인덱스(BUG-004 방어)


DISPLAY_NUMBER_INDEXES = frozenset(name for name, _, _ in ops_repo._UNIQUE_INDEXES)  # CR-006 uq_source_doc_storage_key는 뺀다


def _unique_indexes(db: Path) -> set[str]:
    """표시 번호 고유 인덱스(P20) 중 파일에 있는 것."""
    conn = sqlite3.connect(str(db))
    try:
        return {row[1] for table in ("review_task", "source_doc")
                for row in conn.execute(f"PRAGMA index_list({table})") if row[2] == 1 and row[1] in DISPLAY_NUMBER_INDEXES}
    finally:
        conn.close()


def test_new_db_gets_the_unique_indexes(repo: SqlOpsRepo, db: Path) -> None:
    review_id = add_task(repo)
    assert _unique_indexes(db) == {"uq_review_task_review_no", "uq_source_doc_doc_no"}
    task = repo.get_review_task(review_id)
    assert task is not None
    with pytest.raises(IntegrityError):
        add_task(repo, review_no=task["review_no"])
    with pytest.raises(IntegrityError):
        repo.add_source_doc(doc_id=new_ulid(), doc_no=task["doc_no"], filename="y.md", path="y.md", sha256="1" * 64,
                            size_bytes=1, supplier=None)


def test_duplicates_block_the_index_with_a_warning_until_cleaned(db: Path, caplog: pytest.LogCaptureFixture) -> None:
    ops = SqlOpsRepo(_url(db))
    with ops.write_session() as s:  # 고치기 전에 생긴 중복을 흉내 낸다
        s.execute(text("DROP INDEX uq_review_task_review_no"))
        s.execute(text("DROP INDEX uq_source_doc_doc_no"))
    first = add_task(ops, review_no="rv-0007", doc_no="doc-0007")
    second = add_task(ops, review_no="rv-0007", doc_no="doc-0007")
    add_task(ops)
    ops.close()

    ops = SqlOpsRepo(_url(db))
    with caplog.at_level(logging.WARNING, logger=ops_repo.__name__):
        assert ops.get_review_task(first) is not None  # 시작은 된다
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("uq_review_task_review_no" in w and "검사 11" in w for w in warnings)
    assert any("uq_source_doc_doc_no" in w for w in warnings)
    assert _unique_indexes(db) == set()
    found = ops.duplicate_display_numbers()
    assert found["review_no"] == [{"no": "rv-0007", "review_id": rid} for rid in sorted([first, second])]
    docs = {ops.get_review_task(r)["doc_id"] for r in (first, second)}  # type: ignore[index]
    assert found["doc_no"] == [{"no": "doc-0007", "doc_id": d} for d in sorted(docs)]
    ops.update_review_task(second, review_no="rv-0099")  # 사람이 정리한다
    with ops.write_session() as s:
        s.execute(text("UPDATE source_doc SET doc_no = 'doc-0099' WHERE doc_id = :d"),
                  {"d": ops.get_review_task(second)["doc_id"]})  # type: ignore[index]
    assert ops.duplicate_display_numbers() == {"review_no": [], "doc_no": []}
    ops.close()

    again = SqlOpsRepo(_url(db))
    assert again.get_review_task(first) is not None
    again.close()
    assert _unique_indexes(db) == {"uq_review_task_review_no", "uq_source_doc_doc_no"}


# ---------------------------------------------------------------------------- 열 추가의 다시 살펴보기


def test_add_missing_columns_tolerates_a_column_added_meanwhile(repo: SqlOpsRepo,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """처음 확인 때는 없던 열을 다른 연결이 먼저 더했다(duplicate column). 다시 살펴보고 있으면 넘어간다."""
    engine = repo.engine
    real = ops_repo._has_column
    checks: list[str] = []

    def stale_first(eng: Engine, table: str, column: str) -> bool:
        checks.append(column)
        return False if len(checks) == 1 else real(eng, table, column)

    monkeypatch.setattr(ops_repo, "_has_column", stale_first)
    ops_repo._add_missing_columns(engine, engine.execution_options(**{ops_repo.WRITE_OPTION: True}))
    later = [column for _, column, _ in ops_repo._ADD_COLUMNS[1:]]  # CR-006이 더한 열은 이미 있어 한 번씩만 본다
    assert checks == ["supplier_part_no", "supplier_part_no", *later]


def test_add_missing_columns_reraises_when_the_column_is_still_missing(repo: SqlOpsRepo,
                                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    engine = repo.engine
    monkeypatch.setattr(ops_repo, "_ADD_COLUMNS", (("source_doc", "nope", "ALTER TABLE no_such_table ADD COLUMN nope"),))
    with pytest.raises(OperationalError):
        ops_repo._add_missing_columns(engine, engine.execution_options(**{ops_repo.WRITE_OPTION: True}))


# ---------------------------------------------------------------------------- 정적: 세션은 두 도우미로만(8.4절 규칙 1)

# 운영 DB 코드 파일과 그 안에서 세션·연결·트랜잭션을 직접 열어도 되는 함수(8.4절 규칙 1). 새 파일은 여기에 더한다
OPS_DB_FILES: dict[str, frozenset[str]] = {
    "ops_repo.py": frozenset({"read_session", "write_session", "_create_engines", "_tune_sqlite_file",
                              "_add_missing_columns", "_ensure_unique_indexes"}),
    "proposal_store.py": frozenset(),
}
FORBIDDEN_NAMES = frozenset({"Session", "_ReadOnlySession", "sessionmaker"})  # 호출하면 세션을 만든다
FORBIDDEN_ATTRS = frozenset({"begin", "connect", "exec_driver_sql"})  # 정확히 이 이름만(begin_nested는 저장점이라 허용)


def forbidden_calls(source: str, allowed: frozenset[str]) -> list[tuple[str, str]]:
    """allowed 함수 밖의 금지 호출 [(둘러싼 함수, 호출 이름)]."""
    found: list[tuple[str, str]] = []

    def visit(node: ast.AST, stack: tuple[str, ...]) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            stack = (*stack, node.name)
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) and func.id in FORBIDDEN_NAMES else \
                func.attr if isinstance(func, ast.Attribute) and func.attr in FORBIDDEN_ATTRS | FORBIDDEN_NAMES else None
            if name is not None and not allowed.intersection(stack):
                found.append((".".join(stack) or "<module>", name))
        for child in ast.iter_child_nodes(node):
            visit(child, stack)

    visit(ast.parse(source), ())
    return found


def _imports_sqlalchemy(path: Path) -> bool:
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "sqlalchemy":
            return True
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "sqlalchemy" for a in node.names):
            return True
    return False


def test_every_sqlalchemy_file_under_stores_is_listed() -> None:
    assert {p.name for p in STORES_DIR.glob("*.py") if _imports_sqlalchemy(p)} == set(OPS_DB_FILES)


@pytest.mark.parametrize("name", sorted(OPS_DB_FILES))
def test_sessions_are_opened_only_by_the_two_helpers(name: str) -> None:
    source = (STORES_DIR / name).read_text(encoding="utf-8")
    assert forbidden_calls(source, OPS_DB_FILES[name]) == []


def test_static_check_flags_direct_calls_but_not_savepoints() -> None:
    source = (
        "def bad(self, engine):\n"
        "    with Session(engine) as s, s.begin():\n"
        "        engine.connect()\n"
        "        s.connection().exec_driver_sql('x')\n"
        "def ok(s):\n"
        "    with s.begin_nested():\n"
        "        pass\n"
        "def write_session(self):\n"
        "    return Session(self.engine).begin()\n"
    )
    assert forbidden_calls(source, frozenset({"write_session"})) == [
        ("bad", "Session"), ("bad", "begin"), ("bad", "connect"), ("bad", "exec_driver_sql")]


# ---------------------------------------------------------------------------- 데모 제품 저장소(D9)


@pytest.fixture
def memory_repo() -> InMemoryProductRepo:
    return InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format())


def _request(review_id: str, part_no: str, *, values: dict[str, Any] | None = None,
             rescore: Callable[[list[dict[str, Any]]], list[Any]] = lambda _c: []) -> RegisterRequest:
    return RegisterRequest(
        review_id=review_id, doc_id=f"doc-{review_id}", part_no=part_no, class_code="HexBolt", link=False,
        values=values or {"threadSize": "M12", "length": 50.0}, concepts=[], concept_props=[],
        blocking_key="Bolt|threadSize=M12", lock_key="Bolt|threadSize=M12", class_codes=["HexBolt"],
        supplier_part=None, pinned_version=BASE.version, dry_run=False, rescore=rescore,
        revalidate=lambda _cls, _values: [])


@pytest.mark.parametrize("method", ["register_part", "reserve_part_no", "void_active_reservation"])
def test_memory_repo_methods_run_entirely_under_the_lock(method: str) -> None:
    """본문 전체가 with self._lock: 문장 하나다(깊은 복사와 예약 전환이 잠금 밖에 있지 않다)."""
    tree = ast.parse((STORES_DIR / "memory_product_repo.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "InMemoryProductRepo")
    func = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == method)
    body = [n for n in func.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    assert len(body) == 1 and isinstance(body[0], ast.With)
    assert ast.unparse(body[0].items[0].context_expr) == "self._lock"


def test_memory_register_holds_the_lock_while_rechecking(memory_repo: InMemoryProductRepo) -> None:
    """다시 판정(rescore) 중에는 다른 스레드가 잠금을 잡지 못한다(교체만 감싸면 두 등록이 같은 옛 master를 복사한다)."""
    taken: list[bool] = []

    def rescore(_candidates: list[dict[str, Any]]) -> list[Any]:
        probe = threading.Thread(target=lambda: taken.append(memory_repo._lock.acquire(blocking=False)))
        probe.start()
        probe.join(WAIT)
        return []

    part_no = memory_repo.reserve_part_no("R1")
    assert memory_repo.register_part(_request("R1", part_no, rescore=rescore)).outcome == "committed"
    assert taken == [False]


def test_memory_repo_concurrent_reserve_and_register_keep_everything(memory_repo: InMemoryProductRepo) -> None:
    """보조(순서와 무관): 두 스레드가 Barrier로 함께 예약·등록한다. 번호가 모두 다르고 등록이 모두 마스터에 있다."""
    per_thread = 20
    start = threading.Barrier(2)
    numbers: dict[str, list[str]] = {"A": [], "B": []}
    errors: list[BaseException] = []

    def run(name: str) -> None:
        start.wait()
        try:
            for i in range(per_thread):
                review_id = f"{name}{i}"
                part_no = memory_repo.reserve_part_no(review_id)
                numbers[name].append(part_no)
                result = memory_repo.register_part(_request(review_id, part_no, values={"length": float(i)}))
                assert result.outcome == "committed"
        except BaseException as exc:
            errors.append(exc)

    workers = [threading.Thread(target=run, args=(n,)) for n in numbers]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(WAIT * 3)
    assert errors == []
    every = numbers["A"] + numbers["B"]
    assert len(every) == len(set(every)) == 2 * per_thread
    assert set(every) <= set(memory_repo.parts)
