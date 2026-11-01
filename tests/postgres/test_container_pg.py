"""PostgreSQL 테스트 골격(CR-009 C9-U0): 컨테이너가 compose와 같은 이미지·로캘이고, dburl의 연결 옵션 묶음이 서버에 먹는다."""

from __future__ import annotations

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from registry import dburl
from registry.config import Settings
from tests.conftest import compose_postgres_image
from tests.postgres.conftest import PostgresTestDB

pytestmark = pytest.mark.postgres


def test_server_version_matches_compose_image(clean_postgres: Engine) -> None:
    with clean_postgres.connect() as conn:
        version = conn.execute(text("SHOW server_version")).scalar_one()
    tag = compose_postgres_image().split(":", 1)[1].split("-", 1)[0]  # postgres:18.4-bookworm → 18.4
    assert version.split(" ", 1)[0] == tag


def test_database_uses_builtin_c_utf8_locale(clean_postgres: Engine) -> None:
    """G14: initdb 인자가 테스트 컨테이너에도 들어가 데이터베이스가 builtin C.UTF-8이다(바이트 순서 정렬)."""
    with clean_postgres.connect() as conn:
        row = conn.execute(text("SELECT datlocprovider, datlocale FROM pg_database WHERE datname = current_database()"))
        assert tuple(row.one()) == ("b", "C.UTF-8")
        ordered = conn.execute(text("SELECT v FROM (VALUES ('b'), ('B'), ('a-1'), ('a:1'), ('가'), ('A'), ('1')) t(v) ORDER BY v"))
        assert [r[0] for r in ordered] == sorted(["b", "B", "a-1", "a:1", "가", "A", "1"])  # 코드 포인트 순서


@pytest.mark.parametrize("bundle", ["ops", "checkpointer", "setup"])
def test_connect_option_bundles_apply_on_server(postgres: PostgresTestDB, settings: Settings, bundle: str) -> None:
    """G9: 연결 옵션 묶음 셋이 서버 세션 값으로 먹는다. setup 묶음은 statement·idle 시한이 없다(서버 기본 0)."""
    pg = settings.postgres
    args = {"ops": dburl.ops_connect_args(pg, application_name="registry-api"),
            "checkpointer": dburl.checkpointer_connect_args(pg, application_name="registry-api"),
            "setup": dburl.setup_connect_args(pg)}[bundle]
    with psycopg.connect(dburl.psycopg_conninfo(postgres.url, args), autocommit=True) as conn:
        shown = {name: conn.execute("SELECT current_setting(%s)", (name,)).fetchone()[0]  # type: ignore[index]
                 for name in ("search_path", "lock_timeout", "statement_timeout",
                              "idle_in_transaction_session_timeout", "application_name")}
    expected_timeouts = {"ops": ("5s", "30s", "1min"), "checkpointer": ("5s", "30s", "1min"), "setup": ("5s", "0", "0")}
    assert shown["search_path"] == ("public" if bundle == "ops" else "langgraph")
    assert (shown["lock_timeout"], shown["statement_timeout"],
            shown["idle_in_transaction_session_timeout"]) == expected_timeouts[bundle]
    assert shown["application_name"] == ("registry-migrate" if bundle == "setup" else "registry-api")
