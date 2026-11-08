"""SQLite 운영 DB → PostgreSQL 한 번 옮기기(CR-009 G30·G43). `registry migrate ops-db --from <SQLite> [--apply]`가 쓴다.

전제: 서버·CLI가 꺼져 있고, 대상(DATABASE_URL)은 PostgreSQL이며 HEAD·로캘이 맞고 운영 표지 표 registry_ops_marker가 있고
운영 표(Base.metadata의 모든 표)가 **모두 비어 있다**. 다시 돌리면 '대상이 비어 있지 않음'으로 거부한다(멱등 대신 일회성).

- 원본은 create_all·WAL 전환 없이 읽기 전용 연결(sqlite3 URI mode=ro)로만 읽는다(SqlOpsRepo를 쓰지 않는다).
  읽기 전체가 원본 트랜잭션 하나(BEGIN)라 검사와 복사가 같은 스냅숏을 본다.
- 표는 Base.metadata.sorted_tables(부모 먼저)를 차례로 돈다. 표 이름으로 분기하지 않아 새 표(C9-U3의 job 등)는 저절로 따라온다.
  표마다 다른 것은 '진행 중인 건' 규칙(_IN_FLIGHT) 하나뿐이다. 모델에 없는 표가 원본에 행을 가지면 거부한다(조용히 버리지 않는다).
- 낡은 원본(이 코드의 SqlOpsRepo가 아직 열지 않은 파일)에 없는 표는 0행, 없는 널 허용 열은 NULL, 없는 NOT NULL 열 중 DB 기본값
  (server_default)이 있는 것은 그 기본값으로 옮긴다(SqlOpsRepo의 create_all·_ADD_COLUMNS가 그 파일에 만드는 것과 같다).
- 사전 검사(dry run과 --apply가 같다, 하나라도 있으면 --apply 거부): 원본에 없는 NOT NULL 열(DB 기본값이 없는 것), 모델에 없는 열·표의 행, 진행 중인 건
  (processing 검토 건, queued·running api_action·제안·작업 행), 고아 행(모든 외래 키, ontology_proposal_decision → ontology_proposal
  포함), 표시 번호 중복(검사 11과 같은 판정: ops_repo._UNIQUE_INDEXES), String(n) 초과·NUL 포함·형이 다른 값·읽을 수 없는 JSON.
  값은 조용히 바꾸지 않는다(G15). 보고에는 키(ULID 등)만 넣고 값(문서에서 온 글)은 넣지 않는다.
- --apply: schema.migrate_engine(registry-migrate) + schema.migrate_transaction(SET LOCAL 시한 해제 + G7 advisory 잠금) 트랜잭션
  하나에서 대상 검사 → 표마다 묶음 읽기·쓰기 → 정수 자동 증가 기본 키의 시퀀스 setval(max) → 표마다 행 수와
  '기본 키로 정렬한 행의 정규 JSON SHA-256'을 원본과 비교한다. 다르면 CopyMismatch로 롤백한다.
- 값은 그대로 옮긴다. 시각 열은 문자열 그대로라(형식을 다시 만들지 않는다) 초 단위·마이크로초 단위 고정 폭이 원본과 같다.
  JSON 열은 원문을 읽어 SQL NULL과 JSON null을 구분해 옮긴다(해시도 둘을 구분한다).
- 대상을 지우는 코드는 없다(실패는 롤백). 표를 비우는 테스트 픽스처는 reversed(sorted_tables) 순서를 쓴다(G13).
비밀번호는 출력하지 않는다(dburl.shown, G36). Cypher·SQL 문자열을 조립하지 않는다(SQLAlchemy 식과 고정 문장, 원칙 12).
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON, Boolean, Column, Connection, Engine, Float, Integer, MetaData, String, Table, Text, cast, create_engine, event, exists, func,
    insert, inspect, null, select, table, text, type_coerce,
)
from sqlalchemy.pool import NullPool
from sqlalchemy.sql.elements import ColumnElement

from registry import dburl, schema
from registry.proposals.records import IN_FLIGHT_STATUSES
from registry.stores import ops_repo
from registry.stores.job_store import LIVE_STATUSES
from registry.stores.ops_repo import Base

if TYPE_CHECKING:
    from registry.config import PostgresSettings

log = logging.getLogger(__name__)

# 진행 중인 건(G30): 메모리 큐 시절의 queued·running에는 작업 행이 없어 옮기면 영원히 돌지 않는다. (표, 열, 상태). 모델에 없는 표는 건너뛴다.
# job은 job_store의 '살아 있는 작업' 상태 묶음(LIVE_STATUSES) 하나를 쓴다
_IN_FLIGHT: tuple[tuple[str, str, frozenset[str]], ...] = (
    ("review_task", "status", frozenset({"processing"})),
    ("api_action", "status", frozenset({"queued", "running"})),
    ("ontology_proposal", "status", IN_FLIGHT_STATUSES),
    ("job", "status", frozenset(LIVE_STATUSES)),  # 살아 있는 작업 판정 하나(CR-009 G27 ①, job_store.is_live)
)
_SQLITE_OWN_TABLES = frozenset({"sqlite_sequence", "sqlite_stat1", "sqlite_stat4"})  # SQLite가 만드는 표(옮기지 않는다)
_BATCH_ROWS = 500  # 묶음 읽기·쓰기 크기(메모리 상한). 결과에 영향 없는 구현 상수
_SAMPLE_KEYS = 3  # 문제 보고에 보이는 키 수
_SOURCE_BEGIN = "BEGIN"  # 원본 읽기 트랜잭션(스냅숏 하나)
MIGRATE_NOTE = "서버·CLI를 끄고 실행한다(SQLite 원본은 읽기만 한다. 대상은 비어 있는 PostgreSQL 운영 DB여야 한다)"


class MigrationArgError(ValueError):
    """인자 오류(원본이 SQLite 파일이 아니거나 없음, 대상이 PostgreSQL이 아님). CLI는 종료 코드 2."""


class CopyMismatch(RuntimeError):
    """옮긴 뒤 행 수·해시가 원본과 다르다. 대상 트랜잭션을 롤백한다."""


# ---------------------------------------------------------------- 인자


def source_sqlite_path(source: str) -> Path:
    """--from 값(sqlite:///<경로> 또는 경로)을 원본 파일 경로로. 파일이 없거나 SQLite가 아니면 MigrationArgError."""
    if "://" in source:
        try:
            backend = dburl.backend(source)
        except ValueError as exc:
            raise MigrationArgError(f"--from은 SQLite 운영 DB여야 한다: {exc}") from None
        if backend != "sqlite":
            raise MigrationArgError(f"--from은 SQLite 운영 DB여야 한다(받은 값: {dburl.shown(source)})")
        database = dburl.parse(source).database
        if database in (None, "", ":memory:"):
            raise MigrationArgError("--from은 SQLite 파일이어야 한다(메모리 DB는 옮길 것이 없다)")
        path = Path(str(database))
    else:
        path = Path(source)
    if not path.is_file():
        raise MigrationArgError(f"원본 SQLite 파일이 없다: {path}")
    return path.resolve()


def require_postgres_target(url: str) -> None:
    """대상(DATABASE_URL)은 PostgreSQL이어야 한다(아니면 MigrationArgError)."""
    try:
        is_pg = dburl.is_postgres(url)
    except ValueError as exc:
        raise MigrationArgError(str(exc)) from None
    if not is_pg:
        raise MigrationArgError(f"대상 DATABASE_URL이 PostgreSQL이 아니다({dburl.shown(url)}). "
                                "postgresql+psycopg://… 로 바꾼 뒤 `registry migrate schema --apply`를 먼저 한다")


def read_only_sqlite_engine(path: Path) -> Engine:
    """원본 SQLite 읽기 전용 엔진(mode=ro, WAL 전환·create_all 없음). 연결마다 첫 문장에서 BEGIN(스냅숏 하나)."""
    uri = path.as_uri() + "?mode=ro"

    def connect() -> sqlite3.Connection:
        conn = sqlite3.connect(uri, uri=True)
        conn.isolation_level = None  # pysqlite의 암묵 BEGIN을 끄고 아래 begin 이벤트가 낸다(ops_repo와 같은 방식)
        return conn

    engine = create_engine("sqlite://", creator=connect, poolclass=NullPool)

    @event.listens_for(engine, "begin")
    def _begin(conn: Connection) -> None:
        conn.exec_driver_sql(_SOURCE_BEGIN)

    return engine


# ---------------------------------------------------------------- 표 읽기(원본·대상 공통)


def _is_json(column: Column[Any]) -> bool:
    return isinstance(column.type, JSON)


Shape = Mapping[str, frozenset[str]]  # 원본에 있는 모델 표 → 원본에 있는 열


def _read_columns(model: Table, have: frozenset[str] | None) -> list[ColumnElement[Any]]:
    """JSON 열은 SQL에서 텍스트로 바꿔 원문을 읽는다: SQL NULL(None)과 JSON null('null')을 구분한다.
    (psycopg는 json 열을 스스로 풀어 돌려주므로 SQLAlchemy 쪽 형 바꾸기로는 원문을 얻지 못한다)
    have(원본에 있는 열)에 없는 열은 널 허용이면 NULL, 아니면 DB 기본값으로 읽는다(낡은 파일, inspect_source가 둘 중 하나인지 먼저 본다)."""
    return [_missing_value(c) if have is not None and c.name not in have
            else cast(c, Text).label(c.name) if _is_json(c) else c for c in model.columns]


def _missing_value(column: Column[Any]) -> ColumnElement[Any]:
    """원본에 없는 열의 값: 널 허용이면 NULL, 아니면 server_default(SqlOpsRepo가 낡은 파일에 열을 더할 때 채우는 값)."""
    if column.nullable or column.server_default is None:
        return null().label(column.name)
    default = column.server_default.arg  # type: ignore[attr-defined]  # DefaultClause
    return type_coerce(default if isinstance(default, ColumnElement) else text(default), column.type).label(column.name)


def _rows(conn: Connection, model: Table, have: frozenset[str] | None = None) -> Iterator[list[dict[str, Any]]]:
    """기본 키 순으로 묶음(_BATCH_ROWS)씩. 두 방언 모두 문자열을 바이트 순서로 정렬한다(SQLite BINARY, PostgreSQL C.UTF-8, G14)."""
    stmt = select(*_read_columns(model, have)).order_by(*model.primary_key.columns)
    result = conn.execution_options(yield_per=_BATCH_ROWS).execute(stmt)
    for part in result.mappings().partitions(_BATCH_ROWS):
        yield [dict(row) for row in part]


def _refuse_constant(name: str) -> Any:
    """json.loads의 parse_constant: NaN·Infinity·-Infinity는 표준 JSON이 아니고 PostgreSQL json이 거부한다(db R3)."""
    raise ValueError(f"표준 JSON이 아닌 상수 {name}")


def _decode_json(raw: Any) -> tuple[bool, Any]:
    """(읽었는가, 값). None은 SQL NULL. JSON 값은 ('j', 값)으로 감싸 JSON null과 구분한다.
    NaN·Infinity는 읽지 못한 것으로 본다(dry run이 '읽을 수 없는 JSON'으로 보고하고 --apply를 거부한다. 그대로 두면 쓰기가
    PostgreSQL에서 DataError로 중간에 롤백된다)."""
    if raw is None:
        return True, None
    try:
        return True, {"j": json.loads(raw, parse_constant=_refuse_constant)}
    except (TypeError, ValueError):
        return False, None


_NUL = chr(0)  # 소스에 보이지 않는 문자를 두지 않으려고 코드 값으로 만든다


def _has_nul(value: Any) -> bool:
    """JSON 값(풀어 낸 것) 안의 문자열·키에 NUL이 있는가(db 사소 2)."""
    if isinstance(value, str):
        return _NUL in value
    if isinstance(value, dict):
        return any(_has_nul(k) or _has_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_nul(v) for v in value)
    return False


def _canonical(model: Table, row: Mapping[str, Any]) -> bytes:
    """행의 정규 JSON(열 순서, 키 정렬, ASCII 아님). 원본·대상이 같은 함수를 쓴다."""
    cells = [_decode_json(row[c.name])[1] if _is_json(c) else row[c.name] for c in model.columns]
    return json.dumps(cells, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


@dataclass
class TableDigest:
    rows: int = 0
    sha256: str = ""


def _digest(batches: Iterable[list[dict[str, Any]]], model: Table) -> TableDigest:
    hasher = hashlib.sha256()
    count = 0
    for batch in batches:
        for row in batch:
            hasher.update(_canonical(model, row))
            hasher.update(b"\n")
            count += 1
    return TableDigest(rows=count, sha256=hasher.hexdigest())


# ---------------------------------------------------------------- 원본 검사


@dataclass
class _Problems:
    """(표.열, 종류) → (건수, 보이는 키)."""

    found: dict[tuple[str, str], tuple[int, list[str]]] = field(default_factory=dict)

    def add(self, where: str, kind: str, key: str) -> None:
        count, keys = self.found.get((where, kind), (0, []))
        if len(keys) < _SAMPLE_KEYS:
            keys.append(key)
        self.found[(where, kind)] = (count + 1, keys)

    def lines(self) -> list[str]:
        return [f"{where}: {kind} {count}행(키 {', '.join(keys)}{' …' if count > len(keys) else ''})"
                for (where, kind), (count, keys) in sorted(self.found.items())]


def _key_of(model: Table, row: Mapping[str, Any]) -> str:
    return "/".join(str(row[c.name]) for c in model.primary_key.columns)


def _check_value(model: Table, column: Column[Any], value: Any) -> str | None:
    """PostgreSQL이 받지 않거나 조용히 바꿀 값이면 그 까닭(G15). None이면 괜찮다."""
    if value is None:
        return None
    if _is_json(column):
        return None if _decode_json(value)[0] else "읽을 수 없는 JSON"
    if isinstance(column.type, Boolean):
        return None if isinstance(value, bool) else "참거짓이 아닌 값"
    if isinstance(column.type, Integer):
        return None if type(value) is int else "정수가 아닌 값"
    if isinstance(column.type, Float):
        return None if type(value) in (int, float) else "수가 아닌 값"
    if isinstance(column.type, String):  # Text도 String의 하위 형
        if not isinstance(value, str):
            return "문자열이 아닌 값"
        if "\x00" in value:
            return "NUL(0x00) 포함"
        length = column.type.length
        if length is not None and len(value) > length:
            return f"길이 {length} 초과"
    return None


@dataclass(frozen=True)
class SourceFindings:
    """원본 검사 결과. problems가 하나라도 있으면 --apply를 거부한다."""

    counts: dict[str, int]
    problems: tuple[str, ...]
    notes: tuple[str, ...] = ()


def source_shape(conn: Connection) -> dict[str, frozenset[str]]:
    """원본에 있는 모델 표와 그 열."""
    present = set(inspect(conn).get_table_names())
    return {m.name: frozenset(c["name"] for c in inspect(conn).get_columns(m.name))
            for m in Base.metadata.sorted_tables if m.name in present}


def inspect_source(conn: Connection) -> SourceFindings:
    """원본 SQLite를 읽기만 해서 행 수와 문제를 모은다(dry run·--apply 공통).
    낡은 파일(이 코드의 SqlOpsRepo가 아직 열지 않은 파일)에 없는 표는 0행, 없는 널 허용 열은 NULL로 옮긴다: SqlOpsRepo가 그 파일을 열 때
    create_all·_ADD_COLUMNS로 만드는 것과 같은 결과다. 없는 NOT NULL 열은 값을 지어낼 수 없어 문제다."""
    shape = source_shape(conn)
    problems: list[str] = []
    notes: list[str] = []
    counts: dict[str, int] = {}
    readable: list[Table] = []
    for model in Base.metadata.sorted_tables:
        have = shape.get(model.name)
        if have is None:
            counts[model.name] = 0
            notes.append(f"원본에 표 {model.name}가 없다(0행으로 본다)")
            continue
        lacking = [c for c in model.columns if c.name not in have]
        required = [c.name for c in lacking if not c.nullable and c.server_default is None]
        optional = [c.name for c in lacking if c.nullable]
        defaulted = [c.name for c in lacking if not c.nullable and c.server_default is not None]
        extra = sorted(have - {c.name for c in model.columns})
        if optional:
            notes.append(f"원본 {model.name}에 열 {', '.join(optional)}가 없다"
                         "(NULL로 옮긴다. 이 코드가 낡은 SQLite 파일에 더하는 열과 같다)")
        if defaulted:
            notes.append(f"원본 {model.name}에 NOT NULL 열 {', '.join(defaulted)}가 없다"
                         "(DB 기본값으로 옮긴다. 이 코드가 낡은 SQLite 파일에 더하는 열과 같다)")
        if required:
            problems.append(f"원본 {model.name}에 NOT NULL 열 {', '.join(required)}가 없다(옮길 값이 없다)")
        if extra:
            problems.append(f"원본 {model.name}에 모델에 없는 열 {', '.join(extra)}가 있다(옮기면 잃는다)")
        if required:
            counts[model.name] = _count(conn, table(model.name))
            continue
        readable.append(model)
    problems.extend(_unknown_table_problems(conn, set(inspect(conn).get_table_names())))
    values, nul_json = _Problems(), _Problems()
    for model in readable:
        counts[model.name] = _scan_values(conn, model, shape[model.name], values, nul_json)
    problems.extend(values.lines())
    notes.extend(f"{line}. 그대로 옮긴다(PostgreSQL json은 받는다). 앱이 그 값을 TEXT 열에 옮겨 쓰면 그때 DataError다(G15)"
                 for line in nul_json.lines())
    problems.extend(_in_flight_problems(conn, shape))
    problems.extend(_orphan_problems(conn, shape))
    problems.extend(_display_number_problems(conn, shape))
    return SourceFindings(counts=counts, problems=tuple(problems), notes=tuple(notes))


def _count(conn: Connection, source: Any) -> int:
    return int(conn.execute(select(func.count()).select_from(source)).scalar_one())


def _unknown_table_problems(conn: Connection, present: set[str]) -> list[str]:
    known = set(Base.metadata.tables) | _SQLITE_OWN_TABLES | {"alembic_version"}
    found: list[str] = []
    for name in sorted(present - known):
        rows = _count(conn, table(name))
        if rows:
            found.append(f"원본에 모델에 없는 표 {name}({rows}행)가 있다(옮기지 않으면 잃는다)")
    return found


def _scan_values(conn: Connection, model: Table, have: frozenset[str], problems: _Problems,
                 nul_json: _Problems) -> int:
    """값 검사(문제는 problems), JSON 안의 NUL 문자열은 참고(nul_json, 거부하지 않는다)."""
    count = 0
    for batch in _rows(conn, model, have):
        for row in batch:
            count += 1
            for column in model.columns:
                kind = _check_value(model, column, row[column.name])
                if kind is not None:
                    problems.add(f"{model.name}.{column.name}", kind, _key_of(model, row))
                elif _is_json(column) and _has_nul(_decode_json(row[column.name])[1]):
                    nul_json.add(f"{model.name}.{column.name}", "JSON 안 NUL(0x00) 문자열", _key_of(model, row))
    return count


def _in_flight_problems(conn: Connection, shape: Shape) -> list[str]:
    found: list[str] = []
    for name, column_name, statuses in _IN_FLIGHT:
        model = Base.metadata.tables.get(name)
        if model is None or column_name not in shape.get(name, frozenset()):
            continue
        column = model.columns[column_name]
        keys = list(conn.execute(select(*model.primary_key.columns).where(column.in_(sorted(statuses)))
                                 .order_by(*model.primary_key.columns)).all())
        if keys:
            shown = ", ".join("/".join(str(v) for v in key) for key in keys[:_SAMPLE_KEYS])
            found.append(f"진행 중인 건: {name} {column_name} {'·'.join(sorted(statuses))} {len(keys)}행(키 {shown}"
                         f"{' …' if len(keys) > _SAMPLE_KEYS else ''}). 서버를 켜 끝내거나 "
                         "registry retry·registry ontology proposal reset으로 정리한 뒤 다시 한다")
    return found


def _orphan_problems(conn: Connection, shape: Shape) -> list[str]:
    """모든 외래 키(표에서 읽는다: review_task → source_doc, review_payload·ontology_proposal → review_task,
    ontology_proposal_decision → ontology_proposal 등)의 부모 없는 행. PostgreSQL은 외래 키를 강제한다(G13).
    원본에 없는 자식 열은 NULL로 옮기므로 고아가 아니다. 부모 표·열이 원본에 없으면 NULL이 아닌 자식 행이 모두 고아다."""
    found: list[str] = []
    for model in Base.metadata.sorted_tables:
        have = shape.get(model.name)
        if have is None:
            continue
        for constraint in sorted(model.foreign_key_constraints, key=lambda c: str(c.name)):
            parent = constraint.referred_table
            pairs = [(e.parent, e.column) for e in constraint.elements]
            child_cols = [child for child, _ in pairs]
            if any(child.name not in have for child in child_cols):
                continue
            not_null = [child.is_not(None) for child in child_cols]
            if all(ref.name in shape.get(parent.name, frozenset()) for _, ref in pairs):
                matched = exists().where(*[ref == child for child, ref in pairs])
                stmt = select(*model.primary_key.columns).where(*not_null, ~matched)
            else:
                stmt = select(*model.primary_key.columns).where(*not_null)
            keys = list(conn.execute(stmt.order_by(*model.primary_key.columns)).all())
            if keys:
                shown = ", ".join("/".join(str(v) for v in key) for key in keys[:_SAMPLE_KEYS])
                cols = ", ".join(c.name for c in child_cols)
                found.append(f"고아 행: {model.name}({cols}) → {parent.name} 부모 없음 {len(keys)}행(키 {shown}"
                             f"{' …' if len(keys) > _SAMPLE_KEYS else ''})")
    return found


def _display_number_problems(conn: Connection, shape: Shape) -> list[str]:
    """표시 번호 중복(reconcile 검사 11과 같은 판정, ops_repo._UNIQUE_INDEXES). 대상의 고유 인덱스가 받지 않는다."""
    found: list[str] = []
    for _name, attribute, _ddl in ops_repo._UNIQUE_INDEXES:
        column = attribute.property.columns[0]
        if column.name not in shape.get(column.table.name, frozenset()):
            continue
        repeated = list(conn.execute(select(column).group_by(column).having(func.count() > 1).order_by(column)).scalars())
        if repeated:
            found.append(f"표시 번호 중복: {column.table.name}.{column.name} {len(repeated)}개({', '.join(map(str, repeated[:_SAMPLE_KEYS]))}"
                         f"{' …' if len(repeated) > _SAMPLE_KEYS else ''}). registry reconcile 검사 11 참고")
    return found


# ---------------------------------------------------------------- 대상 검사


@dataclass(frozen=True)
class TargetFindings:
    counts: dict[str, int]
    problems: tuple[str, ...]


def inspect_target(conn: Connection) -> TargetFindings:
    """대상: HEAD·로캘(PostgreSQL, G11 ①)을 먼저 보고, 맞으면 운영 표지 표·빈 표(prepared_target_findings)."""
    problems = ops_repo.postgres_schema_problems(conn)
    if problems:
        return TargetFindings(counts={}, problems=tuple(problems))
    return prepared_target_findings(conn)


def prepared_target_findings(conn: Connection) -> TargetFindings:
    """운영 표지 표 registry_ops_marker가 있는가(G43), 운영 표(Base.metadata 전부)가 모두 비어 있는가. 방언을 보지 않는다."""
    problems: list[str] = []
    if not inspect(conn).has_table(schema.OPS_MARKER):
        problems.append(f"대상에 운영 DB 표지 표 {schema.OPS_MARKER}가 없다(운영 DB로 준비된 곳에만 옮긴다). "
                        "`registry migrate schema --apply`를 먼저 한다")
    counts = {model.name: _count(conn, model) for model in Base.metadata.sorted_tables}
    filled = [f"{name} {rows}행" for name, rows in counts.items() if rows]
    if filled:
        problems.append(f"대상이 비어 있지 않다({', '.join(filled)}). 이 명령은 빈 운영 DB에 한 번만 옮긴다")
    return TargetFindings(counts=counts, problems=tuple(problems))


# ---------------------------------------------------------------- 복사


def _copy_table(model: Table) -> Table:
    """쓰기용 표 사본: JSON 열은 none_as_null=True(None = SQL NULL, JSON null은 JSON.NULL로 넘긴다)."""
    columns = [Column(c.name, JSON(none_as_null=True) if _is_json(c) else c.type, primary_key=c.primary_key)
               for c in model.columns]
    return Table(model.name, MetaData(), *columns)


def _write_value(column: Column[Any], value: Any) -> Any:
    if not _is_json(column) or value is None:
        return value
    decoded = _decode_json(value)[1]["j"]
    return JSON.NULL if decoded is None else decoded


def copy_tables(source: Connection, target: Connection) -> dict[str, TableDigest]:
    """sorted_tables 순서(부모 먼저)로 표마다 묶음 읽기·쓰기. 원본 쪽 행 수·해시를 돌려준다."""
    digests: dict[str, TableDigest] = {}
    shape = source_shape(source)
    for model in Base.metadata.sorted_tables:
        have = shape.get(model.name)
        if have is None:
            digests[model.name] = TableDigest(rows=0, sha256=hashlib.sha256().hexdigest())
            continue
        digests[model.name] = _digest(_copied(source, target, model, have), model)
    return digests


def _copied(source: Connection, target: Connection, model: Table,
            have: frozenset[str]) -> Iterator[list[dict[str, Any]]]:
    writer = _copy_table(model)
    for batch in _rows(source, model, have):
        insert_batch(target, writer, [{c.name: _write_value(c, row[c.name]) for c in model.columns} for row in batch])
        yield batch


def insert_batch(target: Connection, writer: Table, rows: list[dict[str, Any]]) -> None:
    if rows:
        target.execute(insert(writer), rows)


def reset_sequences(target: Connection) -> dict[str, int | None]:
    """정수 자동 증가 기본 키(new_part_event.id 등)의 시퀀스를 max로(setval, 함수 호출·바인드 인자).
    빈 표면 max가 NULL이라 setval(strict)이 아무 일도 하지 않는다(시퀀스 그대로). 표 → 맞춘 값(빈 표 None)."""
    done: dict[str, int | None] = {}
    for model in Base.metadata.sorted_tables:
        column = model.autoincrement_column
        if column is None:
            continue
        sequence = func.pg_get_serial_sequence(model.name, column.name)
        latest = select(func.max(column)).scalar_subquery()
        value = target.execute(select(func.setval(sequence, latest))).scalar_one()
        done[model.name] = None if value is None else int(value)
    return done


def verify(target: Connection, expected: Mapping[str, TableDigest]) -> None:
    """대상의 표마다 행 수·해시를 원본과 비교. 다르면 CopyMismatch(부른 쪽 트랜잭션이 롤백)."""
    different: list[str] = []
    for model in Base.metadata.sorted_tables:
        found = _digest(_rows(target, model), model)
        want = expected[model.name]
        if (found.rows, found.sha256) != (want.rows, want.sha256):
            different.append(f"{model.name}(원본 {want.rows}행, 대상 {found.rows}행)")
    if different:
        raise CopyMismatch(f"옮긴 뒤 행 수·해시가 원본과 다르다: {', '.join(different)}")


# ---------------------------------------------------------------- 명령


@dataclass(frozen=True)
class OpsDbReport:
    source: str
    target: str  # 비밀번호를 가린 URL
    applied: bool
    counts: dict[str, int]
    problems: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    sequences: dict[str, int | None] = field(default_factory=dict)

    def lines(self) -> list[str]:
        mode = "적용(옮김)" if self.applied else ("거부(쓰지 않음)" if self.problems else "dry run(쓰지 않음)")
        lines = [f"원본(읽기 전용): {self.source}", f"대상: {self.target}", f"{mode}. 표마다 원본 행 수:"]
        for model in Base.metadata.sorted_tables:
            lines.append(f"  {model.name} {self.counts.get(model.name, 0)}{self._sequence_note(model)}")
        if self.applied:
            lines.append("검증: 표마다 행 수·SHA-256(기본 키 순 정규 JSON)이 원본과 같다")
        lines.extend(f"  참고: {note}" for note in self.notes)
        lines.extend(f"문제: {problem}" for problem in self.problems)
        return lines

    def _sequence_note(self, model: Table) -> str:
        column = model.autoincrement_column
        if column is None:
            return ""
        if not self.counts.get(model.name, 0):
            return " (빈 표: 시퀀스 그대로)"
        if self.applied:
            return f" (시퀀스 {column.name}를 {self.sequences.get(model.name)}로 맞춤)"
        return f" (시퀀스 {column.name}를 max로 맞춘다)"


def migrate_ops_db(source: str, target_url: str, pg: PostgresSettings, *, apply: bool) -> OpsDbReport:
    """dry run(기본)·--apply. 인자 오류는 MigrationArgError. 연결 오류 등 DB 예외는 그대로 올린다(대상은 롤백)."""
    path = source_sqlite_path(source)
    require_postgres_target(target_url)
    source_engine = read_only_sqlite_engine(path)
    target_engine = schema.migrate_engine(target_url, pg)
    shown = dburl.shown(target_url)
    try:
        with source_engine.connect() as src:
            found = inspect_source(src)
            if not apply:
                with target_engine.connect() as tgt:
                    target = inspect_target(tgt)
                return OpsDbReport(str(path), shown, False, found.counts, found.problems + target.problems, found.notes)
            return _apply(src, target_engine, found, str(path), shown)
    finally:
        source_engine.dispose()
        target_engine.dispose()


def _apply(src: Connection, target_engine: Engine, found: SourceFindings, path: str, shown: str) -> OpsDbReport:
    try:
        with schema.migrate_transaction(target_engine) as tgt:  # 대상 트랜잭션 하나(시한 해제 + 쓰기 잠금)
            target = inspect_target(tgt)
            refused = found.problems + target.problems
            if refused:
                return OpsDbReport(path, shown, False, found.counts, refused, found.notes)
            digests = copy_tables(src, tgt)
            sequences = reset_sequences(tgt)
            verify(tgt, digests)
    except CopyMismatch as exc:
        log.error("migrate ops-db 롤백: %s", exc)
        return OpsDbReport(path, shown, False, found.counts, (str(exc), "대상 트랜잭션을 롤백했다(대상은 비어 있다)"),
                           found.notes)
    counts = {name: digest.rows for name, digest in digests.items()}
    return OpsDbReport(path, shown, True, counts, (), found.notes, sequences)
