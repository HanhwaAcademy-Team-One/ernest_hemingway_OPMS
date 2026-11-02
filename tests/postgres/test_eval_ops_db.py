"""평가 PostgreSQL 준비(CR-009 C9-U5, G32·G43): `registry eval prepare`의 세 겹 거부와 평가 DB 안에서만 비우기, --ops-db eval의 target.

testcontainers PostgreSQL만 쓴다(사용자 compose 컨테이너·.env를 읽지 않는다). 컨테이너의 기본 DB(registry)를 '운영 DB'로
(clean_postgres: HEAD + registry_ops_marker), 같은 컨테이너에 따로 만든 DB(registry_eval_t)를 '평가 DB'로 쓴다.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool
from typer.testing import CliRunner

from eval.target import TargetDeps, run_target
from registry import cli, dburl, schema
from registry.config import PostgresSettings, Settings, load_settings
from registry.migrations import HEAD
from registry.stores import eval_ops_db
from registry.stores.eval_ops_db import EvalOpsRefused
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV
from tests.postgres.conftest import TEST_PASSWORD, PostgresTestDB
from tests.unit.test_target_isolation import EXAMPLES, deps

pytestmark = pytest.mark.postgres

EVAL_DB = "registry_eval_t"  # 테스트 컨테이너 안에서만 만든다
SQLITE_OPS = "sqlite:///data/ops-never-opened.sqlite"  # 운영 DB가 SQLite인 경우(URL 비교로는 막히지 않는다)


def _scalar(engine: Engine, statement: str) -> Any:
    with engine.connect() as conn:
        return conn.execute(text(statement)).scalar()


def _respelled(url: str) -> str:
    """같은 서버의 다른 표기(localhost ↔ 127.0.0.1). 다른 호스트면 그대로 둔다."""
    parsed = dburl.parse(url)
    other = {"localhost": "127.0.0.1", "127.0.0.1": "localhost"}.get(parsed.host or "", parsed.host)
    return parsed.set(host=other).render_as_string(hide_password=False)


def _ops_snapshot(engine: Engine) -> dict[str, Any]:
    """운영 DB가 그대로인지 보는 값: 개정, 표지 행, public·langgraph의 표 목록, 표시 번호 행."""
    with engine.connect() as conn:
        tables = conn.execute(text(
            "SELECT table_schema || '.' || table_name FROM information_schema.tables "
            "WHERE table_schema IN ('public', 'langgraph') ORDER BY 1")).scalars().all()
        return {"revision": conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all(),
                "marker": conn.execute(text("SELECT instance_id FROM registry_ops_marker")).scalars().all(),
                "tables": tables,
                "id_sequence": conn.execute(text("SELECT count(*) FROM id_sequence")).scalar_one()}


@pytest.fixture
def ops_db(clean_postgres: Engine, pg_settings: PostgresSettings, postgres: PostgresTestDB) -> Engine:
    """HEAD + 운영 표지 + 행 하나(표시 번호)가 있는 '운영 DB'."""
    repo = SqlOpsRepo(postgres.url, pg=pg_settings)
    try:
        assert repo.next_display_no("rv") == "rv-0001"
    finally:
        repo.close()
    return clean_postgres


@pytest.fixture
def eval_url(postgres: PostgresTestDB) -> Iterator[str]:
    """같은 컨테이너의 빈 평가 DB(template1을 복사하므로 initdb의 builtin C.UTF-8 로캘을 이어받는다)."""
    admin = create_engine(postgres.url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text("DROP DATABASE IF EXISTS registry_eval_t WITH (FORCE)"))
        conn.execute(text("CREATE DATABASE registry_eval_t"))
    yield dburl.parse(postgres.url).set(database=EVAL_DB).render_as_string(hide_password=False)
    with admin.connect() as conn:
        conn.execute(text("DROP DATABASE IF EXISTS registry_eval_t WITH (FORCE)"))
    admin.dispose()


@pytest.fixture
def eval_engine(eval_url: str) -> Iterator[Engine]:
    engine = create_engine(eval_url, poolclass=NullPool)
    yield engine
    engine.dispose()


def _settings(**env: str) -> Settings:
    return load_settings(environ={**TEST_ENV, **env}, dotenv_path=None)


# ---------------------------------------------------------------- 거부(운영 DB를 지우지 않는다)


@pytest.mark.parametrize("respell", [False, True])
def test_prepare_against_an_ops_marked_db_refuses_and_leaves_it_untouched(
        postgres: PostgresTestDB, ops_db: Engine, pg_settings: PostgresSettings, respell: bool) -> None:
    """G43(db R6): 운영 표지가 있으면 URL 표기와 상관없이 거부한다. alembic_version·표지·표·행이 그대로다."""
    before = _ops_snapshot(ops_db)
    target = _respelled(postgres.url) if respell else postgres.url
    with pytest.raises(EvalOpsRefused, match=schema.OPS_MARKER) as refused:
        eval_ops_db.prepare(target, SQLITE_OPS, pg_settings)
    assert TEST_PASSWORD not in str(refused.value)
    assert _ops_snapshot(ops_db) == before and before["revision"] == [HEAD]


def test_cli_eval_prepare_against_an_ops_marked_db_refuses_before_neo4j(
        postgres: PostgresTestDB, ops_db: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI: 평가 PostgreSQL 거부는 Neo4j 평가 DB를 비우기 전에 난다(종료 코드 1, 비밀번호 없음, 운영 DB 그대로)."""
    before = _ops_snapshot(ops_db)

    class NoNeo4j:
        @staticmethod
        def from_conn(_conn: Any) -> Any:
            raise AssertionError("Neo4j에 붙지 않아야 한다")

    monkeypatch.setattr(cli, "get_settings", lambda: _settings(EVAL_DATABASE_URL=_respelled(postgres.url)))
    monkeypatch.setattr(cli, "Neo4jClient", NoNeo4j)
    result = CliRunner().invoke(cli.app, ["eval", "prepare"])
    assert result.exit_code == 1 and schema.OPS_MARKER in result.output
    assert TEST_PASSWORD not in result.output
    assert _ops_snapshot(ops_db) == before


def test_prepare_refuses_when_the_eval_url_is_the_ops_url(postgres: PostgresTestDB, ops_db: Engine,
                                                          pg_settings: PostgresSettings) -> None:
    before = _ops_snapshot(ops_db)
    with pytest.raises(EvalOpsRefused, match="같은 DB"):
        eval_ops_db.prepare(postgres.url, postgres.url, pg_settings)
    assert _ops_snapshot(ops_db) == before


def test_prepare_refuses_tables_without_the_eval_marker(eval_url: str, eval_engine: Engine,
                                                        pg_settings: PostgresSettings) -> None:
    with eval_engine.begin() as conn:
        conn.execute(text("CREATE TABLE someone_elses (id integer)"))
    with pytest.raises(EvalOpsRefused, match="평가 표지 표"):
        eval_ops_db.prepare(eval_url, SQLITE_OPS, pg_settings)
    assert _scalar(eval_engine, "SELECT to_regclass('public.someone_elses') IS NOT NULL") is True


def test_ops_marker_outside_public_also_refuses(eval_url: str, eval_engine: Engine,
                                                pg_settings: PostgresSettings) -> None:
    with eval_engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA other"))
        conn.execute(text("CREATE TABLE other.registry_ops_marker (instance_id varchar(26))"))
        conn.execute(text(schema._MARKER_DDL[schema.EVAL_MARKER]))
    with pytest.raises(EvalOpsRefused, match="other.registry_ops_marker"):
        eval_ops_db.prepare(eval_url, SQLITE_OPS, pg_settings)
    assert _scalar(eval_engine, "SELECT to_regclass('other.registry_ops_marker') IS NOT NULL") is True


def test_guard_runs_again_inside_the_reset_transaction(eval_url: str, eval_engine: Engine, pg_settings: PostgresSettings,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """미리 보기 뒤에 운영 표지가 생겨도(미리 보기를 건너뛰게 해 흉내 낸다) 쓰기 잠금 아래에서 다시 보고 롤백한다."""
    with eval_engine.begin() as conn:
        conn.execute(text(schema._MARKER_DDL[schema.OPS_MARKER]))
        conn.execute(text("CREATE TABLE keep_me (id integer)"))
    monkeypatch.setattr(eval_ops_db, "preflight", lambda *_a: None)
    with pytest.raises(EvalOpsRefused, match=schema.OPS_MARKER):
        eval_ops_db.prepare(eval_url, SQLITE_OPS, pg_settings)
    assert _scalar(eval_engine, "SELECT to_regclass('public.keep_me') IS NOT NULL") is True


# ---------------------------------------------------------------- 비우기(평가 DB 안에서만)


def test_prepare_an_empty_db_then_reset_an_eval_marked_one(postgres: PostgresTestDB, ops_db: Engine, eval_url: str,
                                                           eval_engine: Engine, pg_settings: PostgresSettings) -> None:
    """빈 DB → HEAD + 체크포인터 표 + 평가 표지만(운영 표지 없음). 다시 하면 평가가 남긴 행·표를 모두 지우고 같은 모양.
    운영 DB(DATABASE_URL)는 그대로다."""
    ops_before = _ops_snapshot(ops_db)
    first = eval_ops_db.prepare(eval_url, postgres.url, pg_settings)
    assert not first.problems and first.marker_created and first.dropped == 0
    assert TEST_PASSWORD not in "\n".join(first.lines())
    assert eval_ops_db.check(eval_url, postgres.url, pg_settings) == []
    with eval_engine.connect() as conn:
        assert schema.current_revisions(conn) == (HEAD,)
        assert conn.execute(text("SELECT to_regclass('public.registry_ops_marker')")).scalar() is None
        assert conn.execute(text("SELECT count(*) FROM registry_eval_marker")).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM langgraph.checkpoint_migrations")).scalar_one() == \
            schema.expected_checkpointer_version() + 1

    repo = SqlOpsRepo(eval_url, pg=pg_settings)  # 평가가 남긴 행
    try:
        assert repo.next_display_no("rv") == "rv-0001"
    finally:
        repo.close()
    with eval_engine.begin() as conn:
        conn.execute(text("CREATE TABLE leftover (id integer)"))

    second = eval_ops_db.prepare(eval_url, postgres.url, pg_settings)
    assert not second.problems and not second.marker_created and second.dropped > 0
    with eval_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM id_sequence")).scalar_one() == 0
        assert conn.execute(text("SELECT to_regclass('public.leftover')")).scalar() is None
        assert schema.current_revisions(conn) == (HEAD,)
        assert conn.execute(text("SELECT count(*) FROM registry_eval_marker")).scalar_one() == 1
    assert _ops_snapshot(ops_db) == ops_before


def test_check_reports_an_ops_db_and_an_unprepared_db(postgres: PostgresTestDB, ops_db: Engine, eval_url: str,
                                                      pg_settings: PostgresSettings) -> None:
    on_ops = eval_ops_db.check(postgres.url, SQLITE_OPS, pg_settings)
    assert any(schema.OPS_MARKER in p for p in on_ops) and any(schema.EVAL_MARKER in p for p in on_ops)
    on_empty = eval_ops_db.check(eval_url, postgres.url, pg_settings)
    assert any(schema.EVAL_MARKER in p for p in on_empty) and any("개정" in p for p in on_empty)


def test_target_runs_on_the_eval_postgres(eval_url: str, eval_engine: Engine, pg_settings: PostgresSettings,
                                          tmp_path: Any) -> None:
    """--ops-db eval: 준비한 평가 PostgreSQL을 target 운영 DB로 같이 쓴다. 첫 검토 값이 gold 정답과 같다(체크포인터는 InMemorySaver)."""
    eval_ops_db.prepare(eval_url, SQLITE_OPS, pg_settings)
    shared = SqlOpsRepo(eval_url, pg=pg_settings, application_name=eval_ops_db.EVAL_APP, pool="server")
    try:
        base = deps(tmp_path)
        pg_deps = TargetDeps(settings=base.settings, ontology=base.ontology, products=base.products, llm=base.llm,
                             work_dir=tmp_path, shared_ops=shared)
        e = EXAMPLES["spec_03_bom_sts"]
        out = run_target(e["inputs"], pg_deps)
        assert out["class_code"] == e["outputs"]["class_code"] and out["props"] == e["outputs"]["props"]
        assert out["ops_db"].startswith("postgresql+psycopg://") and TEST_PASSWORD not in out["ops_db"]
        assert shared.get_review_task(out["review_id"]) is not None
    finally:
        shared.close()
    assert _scalar(eval_engine, "SELECT count(*) FROM review_task") == 1
