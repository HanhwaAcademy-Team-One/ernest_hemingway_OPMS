"""운영 DB URL 판별·연결 옵션 묶음·가린 표기(CR-009 G3·G9·G36)."""

from __future__ import annotations

import pytest
from psycopg.conninfo import conninfo_to_dict

from registry import dburl
from registry.config import Settings

SECRET = "pw-SENTINEL-9f3"
PG_URL = f"postgresql+psycopg://registry:{SECRET}@127.0.0.1:5432/registry"


@pytest.mark.parametrize(("url", "expected"), [
    ("sqlite://", "sqlite"),
    ("sqlite:///data/ops.sqlite", "sqlite"),
    (PG_URL, "postgresql"),
])
def test_backend_accepts_sqlite_and_psycopg(url: str, expected: str) -> None:
    assert dburl.backend(url) == expected
    assert dburl.is_postgres(url) is (expected == "postgresql")


@pytest.mark.parametrize("url", [
    f"postgresql://registry:{SECRET}@127.0.0.1/registry",  # 드라이버를 적지 않음(G3)
    f"postgresql+psycopg2://registry:{SECRET}@127.0.0.1/registry",
    f"postgresql+asyncpg://registry:{SECRET}@127.0.0.1/registry",
    "sqlite+aiosqlite:///data/ops.sqlite",
    f"mysql://registry:{SECRET}@127.0.0.1/registry",
])
def test_backend_rejects_other_drivers_without_leaking_password(url: str) -> None:
    with pytest.raises(ValueError, match=r"sqlite 또는 postgresql\+psycopg") as info:
        dburl.backend(url)
    assert SECRET not in str(info.value)


def test_unparsable_url_is_rejected_without_echo() -> None:
    with pytest.raises(ValueError) as info:
        dburl.backend(f"::{SECRET}::")
    assert SECRET not in str(info.value)
    assert SECRET not in dburl.shown(f"::{SECRET}::")


def test_shown_hides_password() -> None:
    assert dburl.shown(PG_URL) == "postgresql+psycopg://registry:***@127.0.0.1:5432/registry"
    assert dburl.shown("sqlite:///data/ops.sqlite") == "sqlite:///data/ops.sqlite"


def _options(args: dict[str, str]) -> dict[str, str]:
    """'-c 이름=값' 나열을 사전으로."""
    tokens = args["options"].split()
    assert tokens[::2] == ["-c"] * (len(tokens) // 2), args["options"]
    return dict(token.split("=", 1) for token in tokens[1::2])


def test_ops_bundle_has_public_search_path_and_three_timeouts(settings: Settings) -> None:
    """G9 ⓐ 운영: search_path=public + lock·statement·idle 시한 + application_name."""
    args = dburl.ops_connect_args(settings.postgres, application_name="registry-cli")
    assert args["application_name"] == "registry-cli"
    assert _options(args) == {"search_path": "public", "lock_timeout": "5000", "statement_timeout": "30000",
                              "idle_in_transaction_session_timeout": "60000"}


def test_checkpointer_bundle_has_langgraph_search_path_and_same_timeouts(settings: Settings) -> None:
    """G9 ⓑ 체크포인터 실행: search_path=langgraph + 운영과 같은 시한 셋."""
    args = dburl.checkpointer_connect_args(settings.postgres, application_name="registry-api")
    ops = _options(dburl.ops_connect_args(settings.postgres, application_name="registry-api"))
    assert args["application_name"] == "registry-api"
    assert _options(args) == {**ops, "search_path": "langgraph"}


def test_setup_bundle_has_only_lock_timeout(settings: Settings) -> None:
    """G9 ⓒ setup(자동 커밋): search_path=langgraph + lock_timeout만, application_name은 registry-migrate.
    자동 커밋 연결에서는 SET LOCAL이 먹지 않으므로 statement·idle 시한을 넣지 않는다."""
    args = dburl.setup_connect_args(settings.postgres)
    assert args["application_name"] == "registry-migrate"
    assert _options(args) == {"search_path": "langgraph", "lock_timeout": "5000"}


def test_bundles_follow_settings_values(settings: Settings) -> None:
    pg = settings.postgres.model_copy(update={"lock_timeout_ms": 1234, "statement_timeout_ms": 777,
                                              "idle_in_transaction_timeout_ms": 999})
    assert _options(dburl.ops_connect_args(pg, application_name="registry-eval")) == {
        "search_path": "public", "lock_timeout": "1234", "statement_timeout": "777",
        "idle_in_transaction_session_timeout": "999"}
    assert _options(dburl.setup_connect_args(pg)) == {"search_path": "langgraph", "lock_timeout": "1234"}


def test_psycopg_conninfo_drops_driver_and_adds_bundle(settings: Settings) -> None:
    args = dburl.checkpointer_connect_args(settings.postgres, application_name="registry-api")
    conninfo = dburl.psycopg_conninfo(PG_URL + "?sslmode=disable", args)
    assert conninfo_to_dict(conninfo) == {"host": "127.0.0.1", "port": "5432", "dbname": "registry",
                                          "user": "registry", "password": SECRET, "sslmode": "disable", **args}
    assert "psycopg" not in conninfo.replace(SECRET, "")


def test_psycopg_conninfo_keeps_special_characters_in_password(settings: Settings) -> None:
    url = "postgresql+psycopg://registry:p%20w%27x%40y@db.local/registry"  # 비밀번호 p w'x@y
    info = conninfo_to_dict(dburl.psycopg_conninfo(url, dburl.setup_connect_args(settings.postgres)))
    assert info["password"] == "p w'x@y"
    assert info["host"] == "db.local" and "port" not in info


@pytest.mark.parametrize("query", ["?options=-csearch_path%3Dx", "?application_name=other"])
def test_psycopg_conninfo_rejects_reserved_query(settings: Settings, query: str) -> None:
    args = dburl.ops_connect_args(settings.postgres, application_name="registry-api")
    with pytest.raises(ValueError, match="postgres 절") as info:
        dburl.psycopg_conninfo(PG_URL + query, args)
    assert SECRET not in str(info.value)


def test_psycopg_conninfo_rejects_sqlite(settings: Settings) -> None:
    with pytest.raises(ValueError, match="PostgreSQL URL이 아니다"):
        dburl.psycopg_conninfo("sqlite://", dburl.setup_connect_args(settings.postgres))
