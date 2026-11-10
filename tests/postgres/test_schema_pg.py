"""`registry migrate schema`·`registry ping`의 PostgreSQL 단계(CR-009 C9-U1, G9·G11·G29·G43)와 PostgreSQL 어긋남 검사(alembic check)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool
from typer.testing import CliRunner

from registry import cli, dburl, schema
from registry.config import PostgresSettings, Settings, load_settings
from registry.migrations import HEAD
from registry.stores import ops_repo
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV
from tests.postgres.conftest import PostgresTestDB

pytestmark = pytest.mark.postgres
REVISIONS = ("0001_baseline", "0002_job", "0003_doc_plan", "0004_auth")  # 빈 DB에서 적용할 개정(오래된 것부터). 개정을 더하면 함께 고친다

OTHER_DB = "registry_libc_locale"  # 로캘이 다른 데이터베이스(테스트 컨테이너 안에서만 만든다)


def _settings(url: str) -> Settings:
    return load_settings(environ={**TEST_ENV, "DATABASE_URL": url}, dotenv_path=None)


def _marker_rows(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM registry_ops_marker")).scalar_one())


def test_alembic_check_is_clean_on_postgres(clean_postgres: Engine) -> None:
    """G11 ③·4.3절 완료 기준: upgrade head 스키마와 모델의 차이가 없다(표지 표·모델 밖 인덱스는 허용 목록)."""
    with clean_postgres.connect() as conn:
        assert schema.current_revisions(conn) == (HEAD,)
        schema.check(conn)


def test_plan_then_apply_then_apply_again(postgres: PostgresTestDB, empty_postgres: Engine,
                                          pg_settings: PostgresSettings) -> None:
    planned = schema.plan(postgres.url, pg_settings)
    assert (planned.applied, planned.current, planned.pending, planned.markers) == (False, (), REVISIONS, ())
    with empty_postgres.connect() as conn:  # dry run은 쓰지 않는다
        assert conn.execute(text("SELECT to_regclass('public.alembic_version')")).scalar_one() is None

    applied = schema.apply(postgres.url, pg_settings)
    assert (applied.applied, applied.current, applied.pending, applied.marker_created) == (True, (HEAD,), REVISIONS, True)
    assert applied.markers == (schema.OPS_MARKER,) and not applied.problems
    again = schema.apply(postgres.url, pg_settings)
    assert (again.current, again.pending, again.marker_created, again.problems) == ((HEAD,), (), False, ())
    assert _marker_rows(empty_postgres) == 1
    assert "password" not in " ".join(again.lines()) and "registry-test-pw" not in " ".join(again.lines())

    repo = SqlOpsRepo(postgres.url, pg=pg_settings)
    try:
        assert repo.next_display_no("rv") == "rv-0001"  # HEAD면 엔진이 열린다
    finally:
        repo.close()


def test_apply_refuses_ops_marker_on_an_eval_db(postgres: PostgresTestDB, empty_postgres: Engine,
                                                pg_settings: PostgresSettings) -> None:
    with empty_postgres.begin() as conn:
        conn.execute(text(schema._MARKER_DDL[schema.EVAL_MARKER]))
    report = schema.apply(postgres.url, pg_settings)
    assert report.problems and schema.EVAL_MARKER in report.problems[0]
    assert not report.applied and report.markers == (schema.EVAL_MARKER,)
    with empty_postgres.connect() as conn:
        assert conn.execute(text("SELECT to_regclass('public.registry_ops_marker')")).scalar_one() is None
        # C9-U1 검토 R2: 표지가 맞지 않는 DB는 개정·체크포인터 표도 건드리지 않는다
        assert conn.execute(text("SELECT to_regclass('public.alembic_version')")).scalar_one() is None
        assert conn.execute(text("SELECT to_regnamespace('langgraph')")).scalar_one() is None


def test_apply_refuses_eval_marker_on_an_ops_db_before_touching_the_revision(
        postgres: PostgresTestDB, clean_postgres: Engine, pg_settings: PostgresSettings) -> None:
    """반대 방향(운영 표지가 있는 DB에 평가 apply): alembic_version 그대로, 평가 표지 없음.
    개정 행을 지워 두면 upgrade가 돌았을 때 행이 다시 생기므로(또는 표가 이미 있어 실패하므로) '돌지 않았음'이 보인다."""
    with clean_postgres.begin() as conn:
        conn.execute(text("DELETE FROM alembic_version"))
    report = schema.apply(postgres.url, pg_settings, marker=schema.EVAL_MARKER)
    assert not report.applied and report.problems and schema.OPS_MARKER in report.problems[0]
    with clean_postgres.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM alembic_version")).scalar_one() == 0
        assert conn.execute(text("SELECT to_regclass('public.registry_eval_marker')")).scalar_one() is None


def test_migrate_transaction_releases_session_timeouts_only_inside(postgres: PostgresTestDB, clean_postgres: Engine,
                                                                   pg_settings: PostgresSettings) -> None:
    """G9(db R2): registry-migrate 연결은 트랜잭션 안에서만 statement·idle 시한이 0이고 lock_timeout은 그대로다."""
    engine = schema.migrate_engine(postgres.url, pg_settings)
    names = ("statement_timeout", "idle_in_transaction_session_timeout", "lock_timeout", "application_name")
    try:
        with schema.migrate_transaction(engine) as conn:
            inside = [conn.execute(text(f"SHOW {n}")).scalar_one() for n in names]
            held = conn.execute(text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND granted"
                                     " AND pid = pg_backend_pid()")).scalar_one()
        with engine.connect() as conn:
            outside = [conn.execute(text(f"SHOW {n}")).scalar_one() for n in names]
    finally:
        engine.dispose()
    assert inside == ["0", "0", "5s", "registry-migrate"] and held == 1
    assert outside == ["30s", "1min", "5s", "registry-migrate"]


@pytest.fixture
def libc_db(postgres: PostgresTestDB, clean_postgres: Engine) -> Iterator[str]:
    """builtin이 아닌 로캘(libc C)로 만든 데이터베이스(기존 볼륨이 기본 로캘인 경우를 흉내 낸다, db R4)."""
    admin = create_engine(postgres.url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text("DROP DATABASE IF EXISTS registry_libc_locale"))
        conn.execute(text("CREATE DATABASE registry_libc_locale TEMPLATE template0 LOCALE_PROVIDER libc LOCALE 'C'"))
    url = dburl.parse(postgres.url).set(database=OTHER_DB).render_as_string(hide_password=False)
    yield url
    with admin.connect() as conn:
        conn.execute(text("DROP DATABASE IF EXISTS registry_libc_locale WITH (FORCE)"))
    admin.dispose()


def test_wrong_locale_is_refused_by_apply_engine_and_ping(libc_db: str, pg_settings: PostgresSettings) -> None:
    """G11 ①·G14(db R4): 로캘이 builtin C.UTF-8이 아니면 migrate schema는 아무것도 하지 않고, 엔진·ping은 거부한다."""
    report = schema.apply(libc_db, pg_settings)
    assert not report.applied and report.problems and "builtin C.UTF-8" in report.problems[0]
    with pytest.raises(ops_repo.SchemaOutdated, match="로캘"):
        _ = SqlOpsRepo(libc_db, pg=pg_settings).engine
    status = schema.ops_db_status(libc_db, pg_settings)
    assert status["ok"] is False and any("로캘" in p for p in status["problems"])


def test_ping_status_before_and_after_apply(postgres: PostgresTestDB, empty_postgres: Engine,
                                            pg_settings: PostgresSettings) -> None:
    before = schema.ops_db_status(postgres.url, pg_settings)
    assert before["ok"] is False and before["revision"] == []
    assert any("registry migrate schema --apply" in p for p in before["problems"])
    schema.apply(postgres.url, pg_settings)
    after = schema.ops_db_status(postgres.url, pg_settings)
    assert after == {"url": dburl.shown(postgres.url), "backend": "postgresql", "head": HEAD, "revision": [HEAD],
                     "locale": ["b", "C.UTF-8"], "markers": [schema.OPS_MARKER], "ok": True, "problems": [],
                     "checkpointer": {"version": schema.expected_checkpointer_version(),
                                      "expected": schema.expected_checkpointer_version(), "invalid_indexes": []}}


def test_cli_migrate_schema(postgres: PostgresTestDB, empty_postgres: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """`registry migrate schema`(dry run → --apply): 첫 줄 안내, 비밀번호 없음, 다음 명령 안내."""
    monkeypatch.setattr(cli, "get_settings", lambda: _settings(postgres.url))
    dry = CliRunner().invoke(cli.app, ["migrate", "schema"])
    assert dry.exit_code == 0, dry.output
    assert dry.stdout.splitlines()[0] == "서버·CLI를 끄고 실행한다(켜 둔 쓰기는 잠금 대기 5초에서 실패한다)"
    assert f"적용할 개정: {' → '.join(REVISIONS)}" in dry.stdout and "쓰려면 --apply" in dry.stdout
    applied = CliRunner().invoke(cli.app, ["migrate", "schema", "--apply"])
    assert applied.exit_code == 0, applied.output
    assert "registry_ops_marker (이번에 만듦)" in applied.stdout
    assert "다음: `registry migrate reservations --apply`" in applied.stdout
    assert "registry-test-pw" not in dry.stdout + applied.stdout
    assert _marker_rows(empty_postgres) == 1
