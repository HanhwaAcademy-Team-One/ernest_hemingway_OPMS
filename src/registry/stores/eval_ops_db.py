"""평가 PostgreSQL(EVAL_DATABASE_URL)의 준비와 확인(CR-009 G32·G43, C9-U5). `registry eval prepare`와 eval/run_eval.py만 쓴다.

비우기는 평가 DB 안에서만 한다. 지우기 전에 세 겹으로 막는다:
  ① URL: EVAL_DATABASE_URL이 PostgreSQL(postgresql+psycopg)이고 운영 DATABASE_URL과 (호스트, 포트, DB 이름)이 다르다(보조 검사.
     같은 서버의 다른 표기 127.0.0.1·localhost·::1은 문자열로는 다르다고 판정되므로 ②가 실제 보호다)
  ② 서버 쪽 사실: 대상 DB의 어느 스키마에든 운영 표지 표 registry_ops_marker(G43)가 있으면 무조건 거부한다
  ③ 대상에 평가 표지 표 registry_eval_marker(public)가 있거나, public·langgraph 스키마에 표가 하나도 없을 때만 비운다
     (Neo4j 평가 DB의 (:EvalMarker) 규칙과 같다, eval_db.py)
②·③은 미리 보기(preflight, 읽기만)와 비우는 트랜잭션 안(쓰기 잠금 G7 아래)에서 두 번 본다. 그 사이에 표지가 생겨도 지우지 않는다.

비우기 = registry-migrate 연결, schema.migrate_transaction(세션 시한 해제 + 쓰기 잠금) 아래 고정 DDL
`DROP SCHEMA IF EXISTS langgraph CASCADE` → `DROP SCHEMA IF EXISTS public CASCADE` → `CREATE SCHEMA public` → 평가 표지 표를 같은
트랜잭션에서 다시 만든다 → 커밋 → schema.apply(marker=registry_eval_marker)(Alembic upgrade head + 체크포인터 표).
표지를 비우기와 같은 트랜잭션에서 다시 만드는 것은 apply가 중간에 실패해도(체크포인터 setup 등) 다음 prepare가 '표지 없음 + 표 있음'으로
막히지 않게 하려는 것이다(구현 중 정함). 표 목록을 조립하는 TRUNCATE·DROP TABLE은 쓰지 않는다(원칙 12).
`CREATE SCHEMA public`이 만든 public의 소유자는 접속 사용자다(PostgreSQL 15+ 새 DB의 기본은 pg_database_owner). 평가 DB는 사용자
하나라 권한 차이는 없다. public에 확장(extension)이 있었다면 CASCADE로 함께 지워진다(평가 DB에는 두지 않는다, db 사소 5).
비밀번호는 출력하지 않는다(dburl.shown, schema._safe_error, G36).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from registry import dburl, schema
from registry.migrations import HEAD

if TYPE_CHECKING:
    from registry.config import PostgresSettings

EVAL_APP: dburl.ApplicationName = "registry-eval"  # 확인(check·preflight) 연결. 비우기·개정은 registry-migrate(schema.migrate_engine)
_DEFAULT_PG_PORT = 5432
# 고정 문장(조립 없음, 원칙 12). 표지 표는 스키마와 상관없이 찾는다(운영 표지가 public 밖에 있어도 막는다)
_MARKER_TABLES = (
    "SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE c.relkind IN ('r', 'p') AND c.relname IN ('registry_ops_marker', 'registry_eval_marker') ORDER BY 1, 2"
)
# 비울 스키마 둘의 표·뷰(시퀀스·인덱스는 표에 딸려 있어 세지 않는다)
_TABLES = (
    "SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname IN ('public', 'langgraph') ORDER BY 1, 2"
)
RESET_SCHEMAS = (
    "DROP SCHEMA IF EXISTS langgraph CASCADE",
    "DROP SCHEMA IF EXISTS public CASCADE",
    "CREATE SCHEMA public",
)
_SHOWN_TABLES = 5  # 거부 메시지에 보이는 표 이름 수


class EvalOpsRefused(RuntimeError):
    """평가 PostgreSQL이 아니거나 표지가 맞지 않아 비우지 않는다(연결 실패 포함). 메시지에 비밀번호가 없다."""


@dataclass(frozen=True)
class Inspection:
    """대상 DB에서 읽은 사실. markers는 (스키마, 표) 목록, tables는 public·langgraph의 (스키마, 표) 목록."""

    markers: tuple[tuple[str, str], ...]
    tables: tuple[tuple[str, str], ...]

    @property
    def ops_marked(self) -> bool:
        return any(name == schema.OPS_MARKER for _ns, name in self.markers)

    @property
    def eval_marked(self) -> bool:
        return ("public", schema.EVAL_MARKER) in self.markers


def _target(url: str) -> tuple[str, int, str]:
    parsed = dburl.parse(url)
    return ((parsed.host or "").lower(), parsed.port or _DEFAULT_PG_PORT, parsed.database or "")


def url_problems(eval_url: str, ops_url: str) -> list[str]:
    """① URL 검사(접속 전). 비어 있지 않은 목록이면 거부한다."""
    if not eval_url:
        return ["EVAL_DATABASE_URL이 비어 있다"]
    if not dburl.is_postgres(eval_url):
        return [f"EVAL_DATABASE_URL이 PostgreSQL(postgresql+psycopg)이 아니다: {dburl.shown(eval_url)}"]
    if eval_url == ops_url or (ops_url and dburl.is_postgres(ops_url) and _target(eval_url) == _target(ops_url)):
        return [f"EVAL_DATABASE_URL이 운영 DATABASE_URL과 같은 DB를 가리킨다: {dburl.shown(eval_url)}"]
    return []


def guard_problem(found: Inspection, shown: str) -> str | None:
    """②·③ 표지 검사. None이면 비워도 된다."""
    if found.ops_marked:
        where = ", ".join(f"{ns}.{name}" for ns, name in found.markers if name == schema.OPS_MARKER)
        return f"{shown}: 운영 DB 표지 표({where})가 있다. 운영 DB는 평가 준비로 지우지 않는다(G43)"
    if not found.eval_marked and found.tables:
        names = ", ".join(f"{ns}.{name}" for ns, name in found.tables[:_SHOWN_TABLES])
        more = f" 외 {len(found.tables) - _SHOWN_TABLES}개" if len(found.tables) > _SHOWN_TABLES else ""
        return (f"{shown}: 평가 표지 표({schema.EVAL_MARKER})가 없고 표가 {len(found.tables)}개 있다({names}{more}). "
                "평가 DB가 아니면 비우지 않는다")
    return None


def inspect_target(conn: Connection) -> Inspection:
    def rows(statement: str) -> tuple[tuple[str, str], ...]:
        return tuple((str(r[0]), str(r[1])) for r in conn.execute(text(statement)))

    return Inspection(markers=rows(_MARKER_TABLES), tables=rows(_TABLES))


def _check_engine(url: str, pg: PostgresSettings) -> Engine:
    return create_engine(url, poolclass=NullPool, connect_args=dburl.ops_connect_args(pg, application_name=EVAL_APP))


@contextmanager
def _connection_errors(url: str) -> Iterator[None]:
    try:
        yield
    except OperationalError as exc:
        raise EvalOpsRefused(f"평가 PostgreSQL {dburl.shown(url)}에 연결하지 못했거나 잠금을 얻지 못했다: "
                             f"{schema._safe_error(exc, url)}") from None


def preflight(eval_url: str, ops_url: str, pg: PostgresSettings) -> Inspection:
    """읽기만 하는 미리 보기(①②③). registry eval prepare가 Neo4j 평가 DB를 비우기 전에 부른다. 거부면 EvalOpsRefused."""
    problems = url_problems(eval_url, ops_url)
    if problems:
        raise EvalOpsRefused(" / ".join(problems))
    engine = _check_engine(eval_url, pg)
    try:
        with _connection_errors(eval_url), engine.connect() as conn:
            found = inspect_target(conn)
    finally:
        engine.dispose()
    problem = guard_problem(found, dburl.shown(eval_url))
    if problem:
        raise EvalOpsRefused(problem)
    return found


@dataclass(frozen=True)
class OpsPrepareReport:
    url: str  # 가린 URL
    dropped: int  # 비운 표·뷰 수(public·langgraph)
    marker_created: bool
    schema_report: schema.SchemaReport

    @property
    def problems(self) -> tuple[str, ...]:
        return self.schema_report.problems

    def lines(self) -> list[str]:
        head = (f"평가 PostgreSQL 준비: {self.url}, 표 {self.dropped}개 삭제(스키마 public·langgraph)"
                f"{', 표지 새로 만듦' if self.marker_created else ''}")
        return [head, *(f"  {line}" for line in self.schema_report.lines()[1:])]


def prepare(eval_url: str, ops_url: str, pg: PostgresSettings) -> OpsPrepareReport:
    """평가 PostgreSQL을 비우고 HEAD + 체크포인터 표 + 평가 표지로 맞춘다. 거부면 EvalOpsRefused(아무것도 지우지 않는다)."""
    preflight(eval_url, ops_url, pg)
    shown = dburl.shown(eval_url)
    engine = schema.migrate_engine(eval_url, pg)
    try:
        with _connection_errors(eval_url), schema.migrate_transaction(engine) as conn:
            found = inspect_target(conn)  # 쓰기 잠금 아래에서 다시 본다(미리 보기 뒤에 표지가 생겼을 수 있다)
            problem = guard_problem(found, shown)
            if problem:
                raise EvalOpsRefused(problem)  # 블록을 예외로 나가 롤백한다(아무것도 지우지 않았다)
            for statement in RESET_SCHEMAS:
                conn.execute(text(statement))
            schema._ensure_marker(conn, schema.EVAL_MARKER)
    finally:
        engine.dispose()
    report = schema.apply(eval_url, pg, marker=schema.EVAL_MARKER)
    dropped = [t for t in found.tables if t != ("public", schema.EVAL_MARKER)]  # 다시 만든 표지 표는 세지 않는다(db 사소 6)
    return OpsPrepareReport(url=shown, dropped=len(dropped), marker_created=not found.eval_marked,
                            schema_report=report)


def check(eval_url: str, ops_url: str, pg: PostgresSettings) -> list[str]:
    """run_eval.py --ops-db eval이 시작할 때 본다: ① URL(prepare와 같은 url_problems, 접속 전, db R5) ② 평가 표지가 있고 운영 표지가
    없으며 개정이 HEAD다. 비어 있으면 평가해도 된다."""
    problems = url_problems(eval_url, ops_url)
    if problems:
        return problems
    engine = _check_engine(eval_url, pg)
    try:
        with _connection_errors(eval_url), engine.connect() as conn:
            found = inspect_target(conn)
            revisions = schema.current_revisions(conn)
    finally:
        engine.dispose()
    problems = []
    if found.ops_marked:
        problems.append(f"운영 DB 표지 표({schema.OPS_MARKER})가 있다. 평가 DB가 아니다")
    if not found.eval_marked:
        problems.append(f"평가 표지 표({schema.EVAL_MARKER})가 없다")
    if revisions != (HEAD,):
        problems.append(f"개정이 {', '.join(revisions) or '(없음)'}이고 코드는 {HEAD}다")
    return problems
