"""운영 DB 스키마 명령(CR-009 G11·G29·G43). `registry migrate schema`·`registry ping`과 테스트가 쓴다.

방언을 보는 파일(G17) 중 하나다. PostgreSQL 운영 DB의 스키마는 여기서 Alembic(registry/migrations)으로만 바꾼다.
SQLite는 지금처럼 SqlOpsRepo의 엔진 생성(create_all + 고정 DDL)이 맞추므로 할 일이 없다(Alembic은 어긋남 검사 테스트에서만 돈다).

`--apply`의 순서(G29):
  ① Alembic upgrade head: registry-migrate 연결, 트랜잭션 첫머리에 세션 시한 해제(SET LOCAL, G9)와 쓰기 잠금(G7) → 커밋·연결 반환
  ② 체크포인터 단계(C9-U2, G19·G29 ③): 별도 setup 연결(자동 커밋, dburl.setup_connect_args: search_path=langgraph,
     lock_timeout·application_name만, 시한 없음)에서 세션 advisory 잠금(CHECKPOINTER_SETUP_LOCK_KEY, 시도만 하고 기다리지 않는다)
     → CREATE SCHEMA IF NOT EXISTS langgraph → PostgresSaver.setup() → langgraph 인덱스의 pg_index.indisvalid 확인
     (INVALID가 있으면 문제로 보고, 종료 코드 1). 잠금은 동시에 돈 두 apply가 checkpoint_migrations에 같은 v를 넣거나
     같은 CREATE INDEX CONCURRENTLY를 겹쳐 INVALID를 남기지 않게 한다(C9-U2 db 검토 R1). 쥐지 못하면 setup을 건너뛰고 문제로 보고한다.
     setup()의 CREATE INDEX CONCURRENTLY는 같은 DB의 다른 열린 트랜잭션을 기다리므로 ①의 연결을 돌려준 뒤에만 부른다
  ③ 표지 표(운영 registry_ops_marker, 평가 registry_eval_marker. G43·G32): 없으면 만들고 한 행(instance_id ULID, created_at)
①의 첫 트랜잭션은 로캘과 함께 표지 표를 먼저 본다. 다른 표지(운영 DB에 평가 표지 등)가 있으면 개정도 적용하지 않는다(C9-U1 검토 R2).
체크포인터 setup()은 앱 시작이 아니라 여기서만 부른다(G19). 앱·CLI는 context.open_graph_at에서 체크포인터 개정만 확인한다.
표지 표는 Alembic 밖의 고정 DDL이고 어긋남 검사에서 뺀다(include_object). 모델 밖 표시 번호 고유 인덱스 둘(ops_repo._UNIQUE_INDEXES)도
기준 개정이 만들지만 모델에 없어 비교에서 뺀다.
비밀번호는 출력하지 않는다(dburl.shown만, G36).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import Connection, Engine, create_engine, inspect, text
from sqlalchemy.pool import NullPool
from registry import dburl
from registry.ids import new_ulid
from registry.migrations import HEAD, SCRIPT_DIR
from registry.stores import ops_repo

if TYPE_CHECKING:
    from alembic.config import Config

    from registry.config import PostgresSettings

Marker = Literal["registry_ops_marker", "registry_eval_marker"]
OPS_MARKER: Marker = "registry_ops_marker"  # 운영 DB 표지(G43). eval prepare는 이 표가 있는 DB를 무조건 거부한다(C9-U5)
EVAL_MARKER: Marker = "registry_eval_marker"  # 평가 DB 표지(G32, C9-U5가 만든다)
MARKER_TABLES: tuple[Marker, ...] = (OPS_MARKER, EVAL_MARKER)
# 표지 표의 고정 DDL·문장(조립 없음, 원칙 12). 두 표는 같은 모양이다
_MARKER_DDL: Mapping[Marker, str] = {
    OPS_MARKER: "CREATE TABLE IF NOT EXISTS registry_ops_marker (instance_id VARCHAR(26) PRIMARY KEY, created_at VARCHAR NOT NULL)",
    EVAL_MARKER: "CREATE TABLE IF NOT EXISTS registry_eval_marker (instance_id VARCHAR(26) PRIMARY KEY, created_at VARCHAR NOT NULL)",
}
_MARKER_COUNT: Mapping[Marker, str] = {
    OPS_MARKER: "SELECT count(*) FROM registry_ops_marker",
    EVAL_MARKER: "SELECT count(*) FROM registry_eval_marker",
}
_MARKER_INSERT: Mapping[Marker, str] = {
    OPS_MARKER: "INSERT INTO registry_ops_marker (instance_id, created_at) VALUES (:instance_id, :created_at)",
    EVAL_MARKER: "INSERT INTO registry_eval_marker (instance_id, created_at) VALUES (:instance_id, :created_at)",
}
# 모델 밖 인덱스(표시 번호 고유 인덱스, CR-008 P20). 기준 개정이 만들지만 모델에는 없다(어긋남 검사 허용 목록)
UNMODELED_INDEXES = frozenset(name for name, _column, _ddl in ops_repo._UNIQUE_INDEXES)
# 긴 명령(registry-migrate)의 트랜잭션 첫머리(G9). SET LOCAL은 트랜잭션 안에서만 먹는다. lock_timeout은 그대로 둔다
_RELEASE_SESSION_TIMEOUTS = ("SET LOCAL statement_timeout = 0", "SET LOCAL idle_in_transaction_session_timeout = 0")
# 체크포인터(G6·G19·G29). 스키마를 한정한 고정 문장이라 연결의 search_path와 상관없이 같은 곳을 본다.
# 바인드 인자가 없어 psycopg·SQLAlchemy 연결에서 같이 쓴다(조립 없음, 원칙 12)
CHECKPOINT_TABLES = ("checkpoint_blobs", "checkpoint_migrations", "checkpoint_writes", "checkpoints")  # PostgresSaver의 표
_CREATE_CHECKPOINT_SCHEMA = "CREATE SCHEMA IF NOT EXISTS langgraph"
_CHECKPOINT_MIGRATIONS_EXISTS = "SELECT to_regclass('langgraph.checkpoint_migrations') IS NOT NULL"
_CHECKPOINT_VERSION = "SELECT max(v) FROM langgraph.checkpoint_migrations"
_INVALID_CHECKPOINT_INDEXES = (
    "SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
    "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'langgraph' AND NOT i.indisvalid ORDER BY c.relname"
)
Fetch = Callable[[str], list[tuple[Any, ...]]]  # 고정 문장 하나를 돌려 행(튜플) 목록을 돌려준다(드라이버마다 감싼다)
MIGRATE_SCHEMA_NOTE = "서버·CLI를 끄고 실행한다(켜 둔 쓰기는 잠금 대기 {seconds:g}초에서 실패한다)"  # G29 첫 줄(db 사소 7)
# 둘째 줄(C9-U2 db 검토 사소 1): setup 연결의 lock_timeout은 CREATE INDEX CONCURRENTLY가 앞선 트랜잭션을 기다리는 데에도 걸린다
MIGRATE_SCHEMA_INVALID_NOTE = ("서버·CLI가 켜져 있어 긴 트랜잭션이 있으면 체크포인터 인덱스 만들기가 {seconds:g}초 뒤 끊겨 "
                               "INVALID로 남을 수 있다(그때는 안내대로 지우고 다시 실행한다)")
# 체크포인터 setup 직렬화 키(C9-U2 db 검토 R1). 운영 쓰기 잠금(ops_repo.OPS_WRITE_LOCK_KEY)과 다른 키다: 같은 키면 setup을 쥔 쪽의
# CREATE INDEX CONCURRENTLY가 그 키를 기다리는 다른 apply의 열린 트랜잭션(①)을 기다리고, 그쪽은 이 잠금을 기다려 교착이 된다.
# 기다리지 않고 pg_try_advisory_lock만 한다(기다리는 문장도 열린 트랜잭션이라 CIC가 그것을 기다린다). 잠금은 DB마다 따로다
CHECKPOINTER_SETUP_LOCK_KEY = 0x7265672D73657475  # 'reg-setu'
_TRY_SETUP_LOCK = "SELECT pg_try_advisory_lock(%s)"
_SETUP_UNLOCK = "SELECT pg_advisory_unlock(%s)"


# ---------------------------------------------------------------- Alembic 설정(env.py가 쓴다)


def include_object(obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any) -> bool:
    """어긋남 검사에서 뺄 것: 표지 표 둘(Alembic 밖)과 모델 밖 표시 번호 고유 인덱스 둘(G11 ③)."""
    if type_ == "table" and reflected and name in MARKER_TABLES:
        return False
    return not (type_ == "index" and reflected and compare_to is None and name in UNMODELED_INDEXES)


def alembic_options(connection: Connection) -> dict[str, Any]:
    """env.py의 context.configure 옵션. SQLite는 batch 모드(ALTER TABLE로 제약 추가·열 변경을 못 한다, db R3)."""
    return {"include_object": include_object, "compare_type": True,
            "render_as_batch": connection.dialect.name == "sqlite"}


def alembic_config(connection: Connection | None = None) -> Config:
    """프로그램으로 만든 Alembic 설정(alembic.ini 없음). env.py는 attributes["connection"]만 쓴다."""
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(SCRIPT_DIR))
    if connection is not None:
        config.attributes["connection"] = connection
    return config


def script_heads() -> tuple[str, ...]:
    """스크립트 디렉터리의 head(하나여야 한다, G41)."""
    from alembic.script import ScriptDirectory

    return tuple(ScriptDirectory.from_config(alembic_config()).get_heads())


def current_revisions(connection: Connection) -> tuple[str, ...]:
    """DB의 alembic_version(없으면 빈 튜플)."""
    from alembic.runtime.migration import MigrationContext

    return tuple(MigrationContext.configure(connection).get_current_heads())


def pending_revisions(current: tuple[str, ...]) -> tuple[str, ...]:
    """current에서 head까지 적용할 개정(오래된 것부터). head가 하나라는 전제(G41, test_migrations)라 current[0]만 본다.
    DB에 개정이 둘 이상이면 전제가 깨진 것이고, 엔진 생성(postgres_schema_problems)이 SchemaOutdated로 먼저 막는다."""
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(alembic_config())
    lower = current[0] if current else "base"
    return tuple(rev.revision for rev in reversed(list(script.iterate_revisions("heads", lower))))


def upgrade_head(connection: Connection) -> None:
    """연 연결(트랜잭션 안)에서 upgrade head. 커밋은 부른 쪽이 한다(Alembic은 바깥 트랜잭션을 쓴다)."""
    from alembic import command

    command.upgrade(alembic_config(connection), "head")


def check(connection: Connection) -> None:
    """`alembic check`: 모델(Base.metadata)과 DB 스키마의 차이가 있으면 AutogenerateDiffsDetected(G11 ③)."""
    from alembic import command

    command.check(alembic_config(connection))


# ---------------------------------------------------------------- PostgreSQL 연결


def migrate_engine(url: str, pg: PostgresSettings) -> Engine:
    """긴 명령(migrate schema·ops-db·checkpoints·eval prepare)의 엔진: application_name=registry-migrate, 풀 없음(G9)."""
    return create_engine(url, poolclass=NullPool,
                         connect_args=dburl.ops_connect_args(pg, application_name=dburl.MIGRATE_APP))


@contextmanager
def migrate_transaction(engine: Engine) -> Iterator[Connection]:
    """긴 명령의 트랜잭션: 첫머리에 세션 시한 해제(SET LOCAL, G9)와 운영 DB 쓰기 잠금(G7). 커밋은 블록을 나갈 때."""
    with engine.begin() as conn:
        for statement in _RELEASE_SESSION_TIMEOUTS:
            conn.execute(text(statement))
        conn.execute(ops_repo.WRITE_LOCK_SQL, {"key": ops_repo.OPS_WRITE_LOCK_KEY})
        yield conn


def _locale(conn: Connection) -> tuple[str, str]:
    row = conn.execute(text("SELECT datlocprovider, datlocale FROM pg_database WHERE datname = current_database()")).one()
    return str(row[0]), str(row[1])


def _markers(conn: Connection) -> tuple[Marker, ...]:
    tables = set(inspect(conn).get_table_names())
    return tuple(m for m in MARKER_TABLES if m in tables)


# ---------------------------------------------------------------- 체크포인터(스키마 langgraph, G6·G19·G29)


@dataclass(frozen=True)
class CheckpointerStatus:
    """체크포인터 표의 상태. version은 langgraph.checkpoint_migrations의 최대 v(표가 없으면 None), expected는 설치된
    langgraph-checkpoint-postgres의 len(PostgresSaver.MIGRATIONS) - 1이다(라이브러리를 올리면 바뀐다, R7)."""

    version: int | None
    expected: int
    invalid_indexes: tuple[str, ...] = ()
    busy: bool = False  # 다른 apply가 setup 잠금을 쥐고 있어 이번에는 setup을 하지 않았다(C9-U2 db 검토 R1)

    def version_problems(self) -> list[str]:
        """open_graph_at이 보는 것(G19): 표가 있고 개정이 코드와 같은가."""
        if self.version is None:
            return ["체크포인터 표(스키마 langgraph)가 없다. `registry migrate schema --apply`를 먼저 한다"]
        if self.version != self.expected:
            return [f"체크포인터 표 개정이 {self.version}이고 코드(langgraph-checkpoint-postgres)는 {self.expected}다. "
                    "`registry migrate schema --apply`를 먼저 한다"]
        return []

    def problems(self) -> list[str]:
        """migrate schema --apply·ping이 보는 것: 개정 + INVALID 인덱스(db v2 R1)."""
        found = self.version_problems()
        if self.busy:
            found.append("다른 `registry migrate schema --apply`(또는 eval prepare)가 같은 DB에서 체크포인터 setup 중이라 "
                         "이번에는 setup을 하지 않았다. 그것이 끝난 뒤 다시 실행한다")
        if self.invalid_indexes:
            found.append(f"스키마 langgraph에 INVALID 인덱스 {', '.join(self.invalid_indexes)}가 있다(끊긴 CREATE INDEX "
                         "CONCURRENTLY). 관리자가 DROP INDEX로 지우고 `registry migrate schema --apply`를 다시 실행한다")
        return found

    def note(self) -> str:
        shown = "(없음)" if self.version is None else str(self.version)
        invalid = f", INVALID 인덱스 {len(self.invalid_indexes)}개" if self.invalid_indexes else ""
        return f"체크포인터 표(스키마 langgraph): 개정 {shown}, 코드 {self.expected}{invalid}"


def expected_checkpointer_version() -> int:
    """설치된 PostgresSaver가 기대하는 체크포인터 표 개정(MIGRATIONS의 마지막 번호)."""
    from langgraph.checkpoint.postgres import PostgresSaver

    return len(PostgresSaver.MIGRATIONS) - 1


def checkpointer_status(fetch: Fetch) -> CheckpointerStatus:
    """고정 문장 셋으로 체크포인터 표의 상태를 읽는다. fetch는 SQLAlchemy 연결(ping·plan)이나 psycopg 연결(open_graph_at·setup)을 감싼다."""
    exists = bool(fetch(_CHECKPOINT_MIGRATIONS_EXISTS)[0][0])
    raw = fetch(_CHECKPOINT_VERSION)[0][0] if exists else None
    invalid = tuple(str(row[0]) for row in fetch(_INVALID_CHECKPOINT_INDEXES))
    return CheckpointerStatus(version=None if raw is None else int(raw), expected=expected_checkpointer_version(),
                              invalid_indexes=invalid)


def sqlalchemy_fetch(conn: Connection) -> Fetch:
    return lambda statement: [tuple(row) for row in conn.execute(text(statement))]


def psycopg_fetch(conn: Any) -> Fetch:
    """psycopg 연결. 연결의 행 모양(dict_row 등)과 상관없이 튜플 커서로 읽는다."""
    from psycopg.rows import tuple_row

    def fetch(statement: str) -> list[tuple[Any, ...]]:
        with conn.cursor(row_factory=tuple_row) as cur:
            return list(cur.execute(statement).fetchall())

    return fetch


# ---------------------------------------------------------------- 명령


@dataclass(frozen=True)
class SchemaReport:
    """migrate schema(dry run·apply)의 결과. problems가 있으면 CLI는 종료 코드 1."""

    backend: dburl.Backend
    url: str  # 비밀번호를 가린 URL
    applied: bool = False
    current: tuple[str, ...] = ()
    pending: tuple[str, ...] = ()
    markers: tuple[Marker, ...] = ()
    marker_created: bool = False
    problems: tuple[str, ...] = ()
    notes: tuple[str, ...] = field(default=())

    def lines(self) -> list[str]:
        if self.backend == "sqlite":
            return [f"운영 DB: {self.url}", "할 일 없음(SQLite는 엔진 생성 때 갱신)"]
        mode = "적용" if self.applied else "dry run(쓰지 않음)"
        lines = [f"운영 DB: {self.url}", f"{mode}: 현재 개정 {', '.join(self.current) or '(없음)'}, 코드 {HEAD}"]
        if self.pending:
            lines.append(f"  {'적용한' if self.applied else '적용할'} 개정: {' → '.join(self.pending)}")
        else:
            lines.append("  적용할 개정 없음")
        lines.append(f"  표지 표: {', '.join(self.markers) or '(없음)'}" + (" (이번에 만듦)" if self.marker_created else ""))
        lines.extend(f"  {note}" for note in self.notes)
        lines.extend(f"문제: {problem}" for problem in self.problems)
        return lines


def plan(url: str, pg: PostgresSettings) -> SchemaReport:
    """dry run: 현재 개정·적용할 개정·표지 표·로캘. 쓰지 않는다."""
    if not dburl.is_postgres(url):
        return SchemaReport(backend="sqlite", url=dburl.shown(url))
    engine = migrate_engine(url, pg)
    try:
        with engine.connect() as conn:
            current = current_revisions(conn)
            locale = _locale(conn)
            markers = _markers(conn)
            checkpointer = checkpointer_status(sqlalchemy_fetch(conn))
    finally:
        engine.dispose()
    return SchemaReport(backend="postgresql", url=dburl.shown(url), current=current, pending=pending_revisions(current),
                        markers=markers, problems=tuple(_locale_problems(locale)), notes=(checkpointer.note(),))


def apply(url: str, pg: PostgresSettings, *, marker: Marker = OPS_MARKER) -> SchemaReport:
    """--apply(G29 ①~③). 로캘이 G14와 다르거나 다른 표지 표(운영 DB에 평가 표지 등)가 있으면 아무것도 하지 않는다
    (그 DB에 표를 만들면 정렬이 SQLite와 갈리고, 운영 DB와 평가 DB가 섞인다. C9-U1 검토 R2).
    체크포인터 표의 개정이 맞지 않거나 INVALID 인덱스가 남으면 문제로 보고한다(종료 코드 1)."""
    if not dburl.is_postgres(url):
        return SchemaReport(backend="sqlite", url=dburl.shown(url))
    engine = migrate_engine(url, pg)
    try:
        with migrate_transaction(engine) as conn:  # ① 개정(G7 잠금·시한 해제 아래). 블록을 나가면 커밋하고 연결을 돌려준다
            refused = _locale_problems(_locale(conn)) + _other_marker_problems(conn, marker)
            before = current_revisions(conn)
            found_markers = _markers(conn)
            if not refused:
                upgrade_head(conn)
        if refused:
            return SchemaReport(backend="postgresql", url=dburl.shown(url), current=before,
                                pending=pending_revisions(before), markers=found_markers, problems=tuple(refused))
        checkpointer = _checkpointer_step(url, pg)  # ② ①의 연결을 돌려준 뒤(NullPool이라 닫혔다)
        with migrate_transaction(engine) as conn:  # ③ 표지 표
            created, marker_problems = _ensure_marker(conn, marker)
            markers = _markers(conn)
            after = current_revisions(conn)
    finally:
        engine.dispose()
    return SchemaReport(backend="postgresql", url=dburl.shown(url), applied=True, current=after,
                        pending=pending_revisions(before), markers=markers, marker_created=created,
                        problems=tuple(checkpointer.problems() + marker_problems), notes=(checkpointer.note(),))


def _locale_problems(locale: tuple[str, str]) -> list[str]:
    if locale == ops_repo.PG_LOCALE:
        return []
    return [f"데이터베이스 로캘이 {locale}이고 {ops_repo.PG_LOCALE}(builtin C.UTF-8)이어야 한다(G14). "
            "볼륨을 docker-compose.yml의 POSTGRES_INITDB_ARGS로 다시 만든다(볼륨을 처음 만들 때만 먹는다)"]


def _other_marker_problems(conn: Connection, marker: Marker) -> list[str]:
    others = [m for m in _markers(conn) if m != marker]
    if not others:
        return []
    return [f"이 DB에는 {', '.join(others)}가 있어 {marker}를 만들지 않았다(운영 DB와 평가 DB를 섞지 않는다). 개정도 적용하지 않았다"]


def _ensure_marker(conn: Connection, marker: Marker) -> tuple[bool, list[str]]:
    """표지 표가 없으면 만들고 한 행을 넣는다. 다른 표지 표가 있으면 만들지 않는다(운영·평가 DB를 섞지 않는다).
    apply는 ①에서 이미 걸렀지만 ①과 ③ 사이에 다른 표지가 생겨도 섞지 않게 다시 본다."""
    others = _other_marker_problems(conn, marker)
    if others:
        return False, others
    conn.execute(text(_MARKER_DDL[marker]))
    if conn.execute(text(_MARKER_COUNT[marker])).scalar_one():
        return False, []
    conn.execute(text(_MARKER_INSERT[marker]),
                 {"instance_id": new_ulid(), "created_at": datetime.now(UTC).isoformat(timespec="seconds")})
    return True, []


def _checkpointer_step(url: str, pg: PostgresSettings) -> CheckpointerStatus:
    """G29 ②(G19, v2.1): 별도 setup 연결(자동 커밋, dburl.setup_connect_args: search_path=langgraph, 시한 없음)에서
    세션 advisory 잠금을 시도하고(C9-U2 db 검토 R1), 쥐었으면 스키마 langgraph를 만든 뒤 PostgresSaver.setup()을 부르고 같은 연결에서
    상태(개정·INVALID 인덱스)를 읽는다. 다른 apply가 잠금을 쥐고 있으면 기다리지 않고 busy로 돌려준다(문제로 보고, 종료 코드 1).
    CREATE SCHEMA IF NOT EXISTS도 동시에 두 번 돌면 pg_namespace 고유 키 충돌이 날 수 있어 잠금 안에 둔다(구현 중 정함. 설계 G29 ②는
    SQLAlchemy 자동 커밋 연결이었다. 스키마 한정 고정 문장이라 어느 연결이든 같다).
    부르는 쪽은 열린 트랜잭션이 없어야 한다(setup의 CREATE INDEX CONCURRENTLY가 기다린다).
    setup은 이미 적용한 MIGRATIONS를 건너뛰므로 다시 불러도 된다."""
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg import Connection as PgConnection
    from psycopg.rows import dict_row

    conninfo = dburl.psycopg_conninfo(url, dburl.setup_connect_args(pg))
    with PgConnection.connect(conninfo, autocommit=True, prepare_threshold=0, row_factory=dict_row) as setup_conn:
        if not _try_setup_lock(setup_conn):
            return dataclasses.replace(checkpointer_status(psycopg_fetch(setup_conn)), busy=True)
        try:
            setup_conn.execute(_CREATE_CHECKPOINT_SCHEMA)
            PostgresSaver(setup_conn).setup()
            return checkpointer_status(psycopg_fetch(setup_conn))
        finally:
            _release_setup_lock(setup_conn)


def _try_setup_lock(conn: Any) -> bool:
    """setup 연결(자동 커밋)에서 세션 advisory 잠금을 시도한다. 세션 잠금은 연결이 닫히면 함께 풀린다."""
    from psycopg.rows import tuple_row

    with conn.cursor(row_factory=tuple_row) as cur:
        row = cur.execute(_TRY_SETUP_LOCK, (CHECKPOINTER_SETUP_LOCK_KEY,)).fetchone()
    return bool(row and row[0])


def _release_setup_lock(conn: Any) -> None:
    if conn.closed:  # 끊긴 연결은 잠금도 이미 풀렸다
        return
    with conn.cursor() as cur:
        cur.execute(_SETUP_UNLOCK, (CHECKPOINTER_SETUP_LOCK_KEY,))


def ops_db_status(url: str, pg: PostgresSettings) -> dict[str, Any]:
    """registry ping의 운영 DB 점검(G29): 연결, 개정이 HEAD인지, 로캘(G11 ①), 표지 표, 체크포인터 표(개정·INVALID 인덱스).
    SQLite는 연결하지 않는다(파일을 만들지 않게. 스키마는 엔진 생성 때 맞춘다). 오류 메시지에 비밀번호를 넣지 않는다."""
    shown = dburl.shown(url)
    if not dburl.is_postgres(url):
        return {"url": shown, "backend": "sqlite", "ok": True}
    status: dict[str, Any] = {"url": shown, "backend": "postgresql", "head": HEAD}
    engine = create_engine(url, poolclass=NullPool, connect_args=dburl.ops_connect_args(pg, application_name=dburl.CLI_APP))
    try:
        with engine.connect() as conn:
            problems = ops_repo.postgres_schema_problems(conn)
            status["revision"] = list(current_revisions(conn))
            status["locale"] = list(_locale(conn))
            markers = _markers(conn)
            checkpointer = checkpointer_status(sqlalchemy_fetch(conn))
            status["checkpointer"] = {"version": checkpointer.version, "expected": checkpointer.expected,
                                      "invalid_indexes": list(checkpointer.invalid_indexes)}
            problems.extend(checkpointer.problems())
    except Exception as exc:  # 연결 실패 등은 그대로 보여 주고 ping을 계속한다
        return {**status, "ok": False, "error": _safe_error(exc, url)}
    finally:
        engine.dispose()
    if OPS_MARKER not in markers:
        problems.append(f"운영 DB 표지 표 {OPS_MARKER}가 없다. `registry migrate schema --apply`를 먼저 한다")
    return {**status, "markers": list(markers), "ok": not problems, "problems": problems}


def _safe_error(exc: Exception, url: str) -> str:
    """예외 메시지(첫 줄). 혹시 비밀번호가 들어 있으면 가린다(G36). psycopg의 연결 실패 메시지는 비밀번호를 담지 않지만
    연결 문자열 구문 오류는 그 조각을 되풀이할 수 있어 치환을 남긴다(C9-U1 검토 사소 2: 짧은 비밀번호면 다른 글자도 가려질 수 있고,
    누출은 아니다)."""
    message = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"
    password = dburl.parse(url).password
    return message.replace(password, "***") if password else message
