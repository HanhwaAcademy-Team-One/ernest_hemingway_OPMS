"""SQLite 체크포인트 → PostgreSQL 체크포인터 한 번 옮기기(CR-009 G31). `registry migrate checkpoints --from <경로> [--apply]`가 쓴다.

- 원본(data/checkpoints.sqlite)은 읽기 전용 연결(sqlite3 URI mode=ro)의 SqliteSaver로 읽는다. 이 명령이 그 저장기의 유일한 사용자라
  list()를 thread마다 **끝까지** 읽는다(끝까지 읽지 않으면 저장기 잠금이 남는다). 저장기의 setup()(PRAGMA journal_mode=WAL,
  CREATE TABLE, task_path 열 더하기)은 돌리지 않는다: 읽기 전용 연결에서 WAL이 아닌 파일(백업 사본 등)·task_path 없는 옛 파일은
  그 쓰기가 실패한다(db R2). 표가 있는지는 source_checkpoint_path가 먼저 보고, task_path 유무는 SourceIndex가 본다.
- 대상은 운영 DB와 같은 PostgreSQL의 스키마 langgraph다. context.open_graph_at(PgCheckpointLocation)으로 연다(풀·개정 확인이 같다).
  연결 이름만 registry-migrate다(G9). 대상에 운영 표지 표 registry_ops_marker가 있어야 한다(G43).
- 옮기기: thread마다 오래된 체크포인트부터 PostgresSaver.put(config = 원본의 thread_id·checkpoint_ns·부모 checkpoint_id,
  new_versions = 그 체크포인트의 channel_versions 전체) → put_writes(task별 쓰기, 원본 writes 표의 task_path).
- PostgresSaver는 put마다 커밋되므로 중단된 이전은 thread 일부만 남긴다. 그래서 대상에 같은 thread가 이미 있으면 건너뛰지 않고
  원본과 비교한다: 체크포인트 목록(ns·id·부모·쓰기 수), 체크포인트별 쓰기(task_id·channel), get_state의 values·next·interrupts가
  같으면 '완료', 원본의 체크포인트와 쓰기를 대상이 모두 갖고 더 있으면 '대상이 앞섬', 그 밖은 '부분 이전'.
  부분 이전이 하나라도 있으면 --apply를 거부한다(지우는 방법은 운영 문서의 관리자 SQL로만, 명령으로 두지 않는다). 옮긴 뒤에도 thread마다
  같은 비교를 한다.
- 순서: migrate ops-db → migrate checkpoints → reconcile. 서버는 두 이전 명령을 마친 뒤 켠다(사이에 켜면 in_review 건의 승인이
  체크포인트가 없어 실패한다).
비밀번호는 출력하지 않는다(dburl.shown, G36).
"""

from __future__ import annotations

import logging
import sqlite3
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from langchain_core.runnables import RunnableConfig
from sqlalchemy import inspect

from registry import dburl, schema
from registry.context import PgCheckpointLocation, open_graph_at
from registry.stores.ops_db_migration import MigrationArgError, require_postgres_target

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver, CheckpointTuple

    from registry.config import PostgresSettings
    from registry.service import Graph

log = logging.getLogger(__name__)

# 옮길 것, 완료(원본과 같음), 대상이 앞섬(원본 체크포인트와 그 쓰기를 모두 갖고 더 진행됨: 서버가 켜진 뒤 다시 돌린 경우, db 사소 3.
# 실패한 재개처럼 새 체크포인트 없이 쓰기만 는 경우도 포함),
# 부분 이전(대상에 있으나 다름)
ThreadState = Literal["pending", "complete", "ahead", "partial"]
# 원본 SQLite(SqliteSaver의 표)를 읽는 고정 문장(조립 없음)
_HAS_CHECKPOINTS = "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name IN ('checkpoints', 'writes')"
_THREAD_IDS = "SELECT DISTINCT thread_id FROM checkpoints ORDER BY thread_id"
_WRITES_COLUMNS = "SELECT name FROM pragma_table_info('writes')"
_TASK_PATHS = ("SELECT DISTINCT task_id, task_path FROM writes "
               "WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?")
MIGRATE_NOTE = "서버·CLI를 끄고 실행한다(SQLite 원본은 읽기만 한다). 서버는 migrate ops-db·migrate checkpoints를 마친 뒤 켠다"


# ---------------------------------------------------------------- 인자·원본


def source_checkpoint_path(source: str) -> Path:
    """--from 경로(SQLite 체크포인트 파일). 없거나 SqliteSaver의 표(checkpoints·writes)가 없으면 MigrationArgError(대상에 붙기 전에)."""
    path = Path(source)
    if not path.is_file():
        raise MigrationArgError(f"원본 체크포인트 파일이 없다: {path}")
    path = path.resolve()
    try:
        conn = _read_only(path)
        try:
            tables = conn.execute(_HAS_CHECKPOINTS).fetchone()[0]
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise MigrationArgError(f"SQLite 파일이 아니다: {path} ({type(exc).__name__})") from None
    if tables != 2:
        raise MigrationArgError(f"체크포인트 파일이 아니다(checkpoints·writes 표가 없다): {path}")
    return path


def _read_only(path: Path) -> sqlite3.Connection:
    """원본 읽기 전용 연결(URI mode=ro). 파일을 만들거나 고치지 않는다."""
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, check_same_thread=False)


class SourceIndex:
    """원본 SQLite 연결에서 thread 목록과 쓰기의 task_path를 읽는다(SqliteSaver의 CheckpointTuple에는 task_path가 없다)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self.has_task_path = "task_path" in {row[0] for row in conn.execute(_WRITES_COLUMNS)}

    def thread_ids(self) -> list[str]:
        return [str(row[0]) for row in self._conn.execute(_THREAD_IDS)]

    def task_paths(self, thread_id: str, checkpoint_ns: str, checkpoint_id: str) -> dict[str, str]:
        if not self.has_task_path:
            return {}
        rows = self._conn.execute(_TASK_PATHS, (thread_id, checkpoint_ns, checkpoint_id))
        return {str(task_id): str(task_path) for task_id, task_path in rows}


@contextmanager
def open_source_graph(path: Path) -> Iterator[tuple[Graph, SourceIndex]]:
    """원본 체크포인트 파일(source_checkpoint_path로 확인한 것)을 읽기 전용으로 열어 compile한 그래프(get_state 비교용)와 색인."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    from registry.graph import build_graph

    conn = _read_only(path)
    try:
        index = SourceIndex(conn)
        yield build_graph().compile(checkpointer=_read_only_saver(SqliteSaver(conn), index)), index
    finally:
        conn.close()


def _read_only_saver(saver: Any, index: SourceIndex) -> Any:
    """setup()을 건너뛴 SqliteSaver(db R2). is_setup을 미리 참으로, 옛 파일이면 _has_task_path를 거짓으로 둔다(setup이 읽기 전용
    옛 파일에서 정하는 값과 같다). 둘 다 라이브러리 속성이라 langgraph-checkpoint-sqlite를 올릴 때
    tests/unit/test_checkpoint_migration.py의 DELETE 저널·옛 스키마 원본 테스트가 회귀 항목이다(DECISIONS '업그레이드 확인')."""
    saver.is_setup = True
    saver._has_task_path = index.has_task_path
    return saver


def target_location(url: str, pg: PostgresSettings) -> PgCheckpointLocation:
    """대상 체크포인터 위치: context.checkpoint_location과 같고 연결 이름만 registry-migrate(G9)."""
    args = dburl.checkpointer_connect_args(pg, application_name=dburl.MIGRATE_APP)
    return PgCheckpointLocation(conninfo=dburl.psycopg_conninfo(url, args), pool_size=pg.checkpointer_pool_size,
                                timeout_seconds=pg.pool_timeout_seconds, shown=dburl.shown(url))


def marker_problems(url: str, pg: PostgresSettings) -> list[str]:
    """대상에 운영 표지 표가 있어야 한다(G43: 운영 DB로 준비된 곳에만 옮긴다)."""
    engine = schema.migrate_engine(url, pg)
    try:
        with engine.connect() as conn:
            present = inspect(conn).has_table(schema.OPS_MARKER)
    finally:
        engine.dispose()
    if present:
        return []
    return [f"대상에 운영 DB 표지 표 {schema.OPS_MARKER}가 없다. `registry migrate schema --apply`를 먼저 한다"]


# ---------------------------------------------------------------- 비교·복사(저장기 종류와 무관)


def _thread(thread_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": thread_id}}


@dataclass
class Fingerprint:
    """thread 하나의 비교 값(== 로 비교, values는 해시할 수 없어 frozen이 아니다). chain은 (ns, checkpoint_id, 부모 id, 쓰기 수)를
    ns·id 순으로. writes는 같은 순서로 체크포인트마다 쓰기의 (task_id, channel) 정렬 목록(앞섬 판정에 쓴다)."""

    chain: tuple[tuple[str, str, str | None, int], ...]
    writes: tuple[tuple[tuple[str, str], ...], ...] = ()
    values: Any = None
    next: tuple[str, ...] = ()
    interrupts: tuple[Any, ...] = ()


def _link(tup: CheckpointTuple) -> tuple[str, str, str | None, int]:
    conf = tup.config["configurable"]
    parent = tup.parent_config["configurable"].get("checkpoint_id") if tup.parent_config else None
    return str(conf.get("checkpoint_ns", "")), str(conf["checkpoint_id"]), parent, len(tup.pending_writes or [])


def _write_keys(tup: CheckpointTuple) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((str(task_id), str(channel)) for task_id, channel, _value in tup.pending_writes or []))


def fingerprint(graph: Graph, thread_id: str) -> Fingerprint:
    saver = _saver(graph)
    tuples = sorted(((_link(tup), _write_keys(tup)) for tup in list(saver.list(_thread(thread_id)))),
                    key=lambda pair: pair[0])  # 끝까지 읽는다(저장기 잠금)
    if not tuples:
        return Fingerprint(chain=())
    snapshot = graph.get_state(_thread(thread_id))
    return Fingerprint(chain=tuple(link for link, _ in tuples), writes=tuple(keys for _, keys in tuples),
                       values=snapshot.values, next=tuple(snapshot.next), interrupts=tuple(snapshot.interrupts))


def _saver(graph: Graph) -> BaseCheckpointSaver[Any]:
    saver = graph.checkpointer
    if saver is None or isinstance(saver, bool):
        raise RuntimeError("체크포인터가 없는 그래프다")
    return saver


def copy_thread(source: Graph, index: SourceIndex, target: BaseCheckpointSaver[Any], thread_id: str) -> int:
    """thread 하나를 오래된 체크포인트부터 옮긴다. 옮긴 체크포인트 수."""
    tuples = list(_saver(source).list(_thread(thread_id)))  # 새것부터(checkpoint_id 내림차순), 끝까지 읽는다
    for tup in reversed(tuples):
        conf = tup.config["configurable"]
        ns, checkpoint_id = str(conf.get("checkpoint_ns", "")), str(conf["checkpoint_id"])
        parent = tup.parent_config["configurable"].get("checkpoint_id") if tup.parent_config else None
        put_config: RunnableConfig = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ns,
                                                       **({"checkpoint_id": parent} if parent else {})}}
        target.put(put_config, tup.checkpoint, tup.metadata, dict(tup.checkpoint["channel_versions"]))
        paths = index.task_paths(thread_id, ns, checkpoint_id)
        written: RunnableConfig = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ns,
                                                    "checkpoint_id": checkpoint_id}}
        for task_id, writes in _by_task(tup.pending_writes or []):
            target.put_writes(written, writes, task_id, paths.get(task_id, ""))
    return len(tuples)


def _by_task(pending: Sequence[tuple[str, str, Any]]) -> list[tuple[str, list[tuple[str, Any]]]]:
    """(task_id, channel, value) 목록을 task별로(원래 순서). put_writes는 task 하나의 쓰기를 한 번에 받는다(idx 순서)."""
    grouped: dict[str, list[tuple[str, Any]]] = {}
    for task_id, channel, value in pending:
        grouped.setdefault(task_id, []).append((channel, value))
    return list(grouped.items())


@dataclass(frozen=True)
class ThreadResult:
    thread_id: str
    checkpoints: int
    state: ThreadState


@dataclass(frozen=True)
class CheckpointsReport:
    source: str
    target: str  # 비밀번호를 가린 URL
    applied: bool = False
    threads: tuple[ThreadResult, ...] = ()
    copied: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()
    notes: tuple[str, ...] = field(default=())

    def lines(self) -> list[str]:
        mode = "적용(옮김)" if self.applied else ("거부(쓰지 않음)" if self.problems else "dry run(쓰지 않음)")
        by_state = {state: [t for t in self.threads if t.state == state]
                    for state in ("pending", "complete", "ahead", "partial")}
        lines = [f"원본(읽기 전용): {self.source}", f"대상: {self.target} (스키마 {dburl.CHECKPOINT_SCHEMA})", f"{mode}.",
                 f"  thread {len(self.threads)}개, 체크포인트 {sum(t.checkpoints for t in self.threads)}개",
                 f"  옮길 것 {len(by_state['pending'])}, 완료(대상이 원본과 같음) {len(by_state['complete'])}, "
                 f"부분 이전 {len(by_state['partial'])}"]
        if by_state["ahead"]:
            lines.append(f"  대상이 앞섬(원본 뒤로 더 진행됨, 옮기지 않음) {len(by_state['ahead'])}개: "
                         + ", ".join(t.thread_id for t in by_state["ahead"]))
        if self.applied:
            lines.append(f"  이번에 옮김 {len(self.copied)}개 thread(옮긴 뒤 원본과 비교해 같음)")
        lines.extend(f"  부분 이전: {t.thread_id}" for t in by_state["partial"])
        lines.extend(f"  참고: {note}" for note in self.notes)
        lines.extend(f"문제: {problem}" for problem in self.problems)
        return lines


@dataclass
class Outcome:
    results: list[ThreadResult]
    copied: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    wrote: bool = False  # --apply가 쓰기 단계까지 갔는가(부분 이전이 있으면 False)


def _writes_by_link(fp: Fingerprint) -> dict[tuple[str, str, str | None], Counter[tuple[str, str]]]:
    return {link[:3]: Counter(keys) for link, keys in zip(fp.chain, fp.writes, strict=True)}


def _state_of(found: Fingerprint, want: Fingerprint) -> ThreadState:
    if not found.chain:
        return "pending"
    if found == want:
        return "complete"
    # 앞섬: 원본의 체크포인트(ns, id, 부모)와 그 쓰기를 대상이 모두 갖고 체크포인트나 쓰기가 더 있다. 실패한 재개는 새 체크포인트 없이
    # 쓰기(재개 값·오류)만 늘린다. 원본 쓰기가 하나라도 없으면 put_writes 전에 멈춘 이전이라 부분 이전이다.
    have, need = _writes_by_link(found), _writes_by_link(want)
    covers = all(link in have and keys <= have[link] for link, keys in need.items())
    if covers and have != need:
        return "ahead"
    return "partial"


def migrate(source: Graph, index: SourceIndex, target: Graph, *, apply: bool) -> Outcome:
    """thread마다 대상과 비교한다. 부분 이전이 있으면 쓰지 않는다. --apply면 옮길 thread를 옮기고 다시 비교한다(다르면 문제)."""
    expected: dict[str, Fingerprint] = {}
    results: list[ThreadResult] = []
    for thread_id in index.thread_ids():
        want = expected[thread_id] = fingerprint(source, thread_id)
        state = _state_of(fingerprint(target, thread_id), want)
        results.append(ThreadResult(thread_id, len(want.chain), state))
    partial = [r.thread_id for r in results if r.state == "partial"]
    if partial:
        return Outcome(results, problems=[f"대상에 원본과 다른 thread {len(partial)}개(부분 이전)가 있어 옮기지 않았다. "
                                          "운영 문서의 관리자 SQL로 그 thread를 지운 뒤 다시 실행한다"])
    if not apply:
        return Outcome(results)
    outcome = Outcome(results, wrote=True)
    for i, result in enumerate(results):
        if result.state != "pending":
            continue
        copy_thread(source, index, _saver(target), result.thread_id)
        same = fingerprint(target, result.thread_id) == expected[result.thread_id]
        results[i] = ThreadResult(result.thread_id, result.checkpoints, "complete" if same else "partial")
        if same:
            outcome.copied.append(result.thread_id)
        else:
            outcome.problems.append(f"thread {result.thread_id}: 옮긴 뒤 원본과 다르다(부분 이전으로 남았다)")
    return outcome


def migrate_checkpoints(source: str, url: str, pg: PostgresSettings, *, apply: bool) -> CheckpointsReport:
    """dry run(기본)·--apply. 인자 오류는 MigrationArgError, 대상 체크포인터 개정이 다르면 SchemaOutdated(open_graph_at)."""
    path = source_checkpoint_path(source)
    require_postgres_target(url)
    shown = dburl.shown(url)
    refused = marker_problems(url, pg)
    if refused:
        return CheckpointsReport(str(path), shown, problems=tuple(refused))
    with open_source_graph(path) as (source_graph, index), open_graph_at(target_location(url, pg)) as target_graph:
        outcome = migrate(source_graph, index, target_graph, apply=apply)
    if outcome.problems:
        log.warning("migrate checkpoints: %s", " / ".join(outcome.problems))
    return CheckpointsReport(str(path), shown, applied=outcome.wrote, threads=tuple(outcome.results),
                             copied=tuple(outcome.copied), problems=tuple(outcome.problems))
