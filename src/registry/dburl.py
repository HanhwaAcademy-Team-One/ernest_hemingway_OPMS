"""운영 DB URL의 판별·연결 인자·가린 표기(CR-009 G3·G9·G17·G36).

방언(sqlite·postgresql)을 보는 곳은 이 모듈, SqlOpsRepo의 엔진 생성, context.py 조립, schema.py뿐이다(G17).
운영 DB 메서드는 방언을 보지 않는다.

- 받는 드라이버 이름은 둘이다: `sqlite`(단위·gold·데모·평가 기본·Studio)와 `postgresql+psycopg`(개발·운영, psycopg 3).
  드라이버를 적지 않은 `postgresql://`은 SQLAlchemy 판에 따라 기본 드라이버가 달라지므로 받지 않는다(G3).
- 연결 옵션 묶음은 셋이고 여기서만 만든다(G9, v2.1): ⓐ 운영 ⓑ 체크포인터 실행 ⓒ 체크포인터 setup.
- 비밀번호는 로그·출력·예외 메시지에 넣지 않는다. 사람에게 보이는 URL은 shown()만 쓴다(G36).
  psycopg 연결 문자열(psycopg_conninfo)은 메모리에서만 만들고 로그에 남기지 않는다.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from sqlalchemy.engine import URL

    from registry.config import PostgresSettings

# sqlalchemy는 함수 안에서만 읽는다: config.py가 이 모듈을 읽으므로 맨 위 import는 registry.config를 읽는 모든 모듈(노드 포함)에
# sqlalchemy를 싣는다(CLAUDE.md 원칙 9의 경계, tests/unit/test_import_boundaries.py)

Backend = Literal["sqlite", "postgresql"]
# pg_stat_activity에서 누구의 연결인지 보이게 한다(G9). registry-migrate는 세션 시한을 푸는 긴 명령용이다
ApplicationName = Literal["registry-api", "registry-cli", "registry-eval", "registry-migrate"]

_DRIVERS: dict[str, Backend] = {"sqlite": "sqlite", "postgresql+psycopg": "postgresql"}
_RESERVED_QUERY = frozenset({"options", "application_name"})  # 설정(postgres 절)이 정하는 연결 인자


def parse(url: str) -> URL:
    """SQLAlchemy URL로 읽는다. 읽을 수 없으면 ValueError(메시지에 원문을 넣지 않는다: 비밀번호가 있을 수 있다)."""
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    try:
        return make_url(url)
    except ArgumentError:
        raise ValueError("DB URL을 읽을 수 없다(형식: sqlite:///<경로> 또는 postgresql+psycopg://<사용자>@<호스트>:<포트>/<DB>)") from None


def backend(url: str) -> Backend:
    """URL의 방언. 받는 드라이버 이름(sqlite, postgresql+psycopg)이 아니면 ValueError(G3)."""
    parsed = parse(url)
    found = _DRIVERS.get(parsed.drivername)
    if found is None:
        raise ValueError(f"DB URL의 드라이버 {parsed.drivername!r}는 쓰지 않는다. "
                         f"sqlite 또는 postgresql+psycopg만 받는다(URL: {shown(url)})")
    return found


def is_postgres(url: str) -> bool:
    return backend(url) == "postgresql"


def shown(url: str) -> str:
    """사람에게 보이는 URL. 비밀번호를 가린다(G36). 읽을 수 없는 URL은 원문 대신 자리 표시를 돌려준다."""
    try:
        return parse(url).render_as_string(hide_password=True)
    except ValueError:
        return "<읽을 수 없는 DB URL>"


OPS_SCHEMA = "public"  # 운영 표(G6)
CHECKPOINT_SCHEMA = "langgraph"  # 체크포인터 표(G6). 스키마를 만드는 곳은 schema.py(G29)
API_APP: ApplicationName = "registry-api"  # 서버 조립(운영 DB·체크포인터)
CLI_APP: ApplicationName = "registry-cli"  # CLI 조립(run·resume·retry·reconcile·제안 명령·ping)
MIGRATE_APP: ApplicationName = "registry-migrate"


def _options(search_path: str, timeouts: dict[str, int]) -> str:
    """psycopg 연결 인자 options('-c 이름=값' 나열). 값은 코드 상수와 설정의 정수뿐이다(사람 입력을 넣지 않는다)."""
    return " ".join([f"-c search_path={search_path}", *(f"-c {name}={value}" for name, value in timeouts.items())])


def _all_timeouts(pg: PostgresSettings) -> dict[str, int]:
    return {"lock_timeout": pg.lock_timeout_ms, "statement_timeout": pg.statement_timeout_ms,
            "idle_in_transaction_session_timeout": pg.idle_in_transaction_timeout_ms}


def ops_connect_args(pg: PostgresSettings, *, application_name: ApplicationName) -> dict[str, str]:
    """G9 ⓐ 운영 연결: search_path=public + 시한 셋. SqlOpsRepo 엔진의 connect_args다.

    긴 명령(registry-migrate)은 같은 묶음으로 열고 트랜잭션 첫머리의 SET LOCAL로 statement·idle 시한만 푼다(G9).
    """
    return {"options": _options(OPS_SCHEMA, _all_timeouts(pg)), "application_name": application_name}


def checkpointer_connect_args(pg: PostgresSettings, *, application_name: ApplicationName) -> dict[str, str]:
    """G9 ⓑ 체크포인터 실행 연결(G19의 psycopg 풀): search_path=langgraph + 운영과 같은 시한 셋."""
    return {"options": _options(CHECKPOINT_SCHEMA, _all_timeouts(pg)), "application_name": application_name}


def setup_connect_args(pg: PostgresSettings) -> dict[str, str]:
    """G9 ⓒ 체크포인터 setup() 연결(자동 커밋): search_path=langgraph + lock_timeout만, application_name은 registry-migrate.

    자동 커밋 연결에서는 SET LOCAL이 먹지 않으므로 statement·idle 시한을 처음부터 넣지 않는다(CREATE INDEX CONCURRENTLY가
    시한에 끊기지 않게).
    """
    return {"options": _options(CHECKPOINT_SCHEMA, {"lock_timeout": pg.lock_timeout_ms}), "application_name": MIGRATE_APP}


def psycopg_conninfo(url: str, connect_args: dict[str, str]) -> str:
    """psycopg(체크포인터 풀·setup 연결)가 받는 key=value 연결 문자열. 드라이버 이름을 떼고 connect_args(위 세 묶음 중 하나)를 더한다.

    URL 질의의 다른 인자(sslmode 등)는 그대로 옮긴다. options·application_name은 설정이 정하므로 URL에 있으면 거부한다.
    돌려준 문자열에는 비밀번호가 들어 있다. 로그·출력에 쓰지 않는다(G36).
    """
    from psycopg.conninfo import make_conninfo  # 필요한 곳에서만 읽는다(SQLite만 쓰는 실행은 psycopg를 읽지 않는다)

    if backend(url) != "postgresql":
        raise ValueError(f"PostgreSQL URL이 아니다: {shown(url)}")
    parsed = parse(url)
    reserved = _RESERVED_QUERY & set(parsed.query)
    if reserved:
        raise ValueError(f"DB URL 질의에 {sorted(reserved)}를 두지 않는다(settings.yaml postgres 절이 정한다): {shown(url)}")
    query: dict[str, str] = {}
    for key, value in parsed.query.items():
        if not isinstance(value, str):
            raise ValueError(f"DB URL 질의 {key!r}가 여러 번 나온다: {shown(url)}")
        query[key] = value
    parts = {"host": parsed.host, "port": parsed.port, "dbname": parsed.database,
             "user": parsed.username, "password": parsed.password}
    present = {key: value for key, value in parts.items() if value is not None}
    return make_conninfo("", **present, **query, **connect_args)
