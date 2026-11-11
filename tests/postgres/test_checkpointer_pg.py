"""PostgreSQL 체크포인터(CR-009 C9-U2, G6·G18·G19·G29): setup 위치·순서·연결, INVALID 인덱스, 개정 확인, 잠금 회귀,
재시작을 넘는 interrupt → 재개(서비스·CLI), 두 저장기 인스턴스가 같은 표를 쓰는 경우, 닫은 뒤 연결 정리(R13).

testcontainers PostgreSQL만 쓴다(사용자 compose 컨테이너·.env를 읽지 않는다). LLM·Neo4j 없이 가짜 모델(FakeLLM.clean_sample)과
메모리 제품 저장소(clean_ctx)로 그래프를 돌린다.
"""

from __future__ import annotations

import dataclasses
import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy import Engine, text
from typer.testing import CliRunner

from registry import cli, schema, service
from registry.config import PostgresSettings, Settings, load_settings
from registry.context import PgCheckpointLocation, RegistryContext, checkpoint_location, open_graph_at
from registry.stores.ops_repo import SchemaOutdated, SqlOpsRepo
from tests.conftest import TEST_ENV
from tests.postgres.conftest import PostgresTestDB

pytestmark = pytest.mark.postgres


def _settings(url: str) -> Settings:
    return load_settings(environ={**TEST_ENV, "DATABASE_URL": url}, dotenv_path=None)


def _location(postgres: PostgresTestDB, *, server: bool = False) -> PgCheckpointLocation:
    location = checkpoint_location(_settings(postgres.url), server=server)
    assert isinstance(location, PgCheckpointLocation)
    return location


def _scalar(engine: Engine, statement: str, **params: Any) -> Any:
    with engine.connect() as conn:
        return conn.execute(text(statement), params).scalar_one()


def _app_connections(engine: Engine, name: str) -> int:
    return int(_scalar(engine, "SELECT count(*) FROM pg_stat_activity WHERE application_name = :name", name=name))


# ---------------------------------------------------------------- setup: 위치·멱등·순서·연결(G19·G29)


def test_apply_creates_the_checkpointer_tables_only_in_langgraph(clean_postgres: Engine) -> None:
    """db v2 D1: 표 이름에 스키마 한정자가 없으므로 setup 연결의 search_path=langgraph가 위치를 정한다. public에는 없다."""
    with clean_postgres.connect() as conn:
        rows = conn.execute(text("SELECT table_schema, table_name FROM information_schema.tables "
                                 "WHERE table_name LIKE 'checkpoint%' ORDER BY table_name")).all()
    assert [tuple(r) for r in rows] == [("langgraph", name) for name in schema.CHECKPOINT_TABLES]


def test_setup_is_idempotent(postgres: PostgresTestDB, clean_postgres: Engine, pg_settings: PostgresSettings) -> None:
    expected = schema.expected_checkpointer_version()
    again = schema.apply(postgres.url, pg_settings)
    assert again.applied and not again.problems
    assert again.notes == (f"체크포인터 표(스키마 langgraph): 개정 {expected}, 코드 {expected}",)
    assert _scalar(clean_postgres, "SELECT count(*) FROM langgraph.checkpoint_migrations") == expected + 1
    assert schema.plan(postgres.url, pg_settings).notes == again.notes


def test_plan_shows_the_missing_checkpointer_tables(postgres: PostgresTestDB, empty_postgres: Engine,
                                                    pg_settings: PostgresSettings) -> None:
    planned = schema.plan(postgres.url, pg_settings)
    assert planned.notes == (f"체크포인터 표(스키마 langgraph): 개정 (없음), 코드 {schema.expected_checkpointer_version()}",)
    assert _scalar(empty_postgres, "SELECT to_regnamespace('langgraph')") is None  # dry run은 쓰지 않는다


def test_setup_runs_on_its_own_connection_after_the_alembic_transaction(
        postgres: PostgresTestDB, empty_postgres: Engine, pg_settings: PostgresSettings,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """G29 ③·db R2·db v2 R1: setup()은 Alembic 트랜잭션을 커밋하고 연결을 돌려준 뒤, search_path=langgraph·시한 없음·
    registry-migrate인 별도 자동 커밋 연결에서 돈다. 그때 같은 DB에 열린 트랜잭션이 없다(CREATE INDEX CONCURRENTLY가 기다리지 않는다)."""
    original = PostgresSaver.setup
    seen: list[dict[str, Any]] = []

    def recording_setup(self: PostgresSaver) -> None:
        conn = self.conn
        names = ("statement_timeout", "idle_in_transaction_session_timeout", "lock_timeout", "search_path",
                 "application_name")
        with conn.cursor() as cur:
            shown = {name: cur.execute(f"SHOW {name}").fetchone()[name] for name in names}  # type: ignore[index]
            open_xacts = cur.execute(
                "SELECT pid, application_name, state FROM pg_stat_activity WHERE datname = current_database() "
                "AND backend_type = 'client backend' AND pid <> pg_backend_pid() AND xact_start IS NOT NULL").fetchall()
        seen.append({**shown, "autocommit": conn.autocommit, "open_xacts": open_xacts})
        original(self)

    monkeypatch.setattr(PostgresSaver, "setup", recording_setup)
    report = schema.apply(postgres.url, pg_settings)
    assert report.applied and not report.problems, report.lines()
    assert seen == [{"statement_timeout": "0", "idle_in_transaction_session_timeout": "0", "lock_timeout": "5s",
                     "search_path": "langgraph", "application_name": "registry-migrate", "autocommit": True,
                     "open_xacts": []}]


# ---------------------------------------------------------------- setup 직렬화(C9-U2 db 검토 R1)

_HOLDS_SETUP_LOCK = ("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND granted AND pid = {pid} "
                     "AND classid = {hi} AND objid = {lo} AND objsubid = 1")


def _holds_setup_lock_sql(pid: str) -> str:
    key = schema.CHECKPOINTER_SETUP_LOCK_KEY
    return _HOLDS_SETUP_LOCK.format(pid=pid, hi=key >> 32, lo=key & 0xFFFFFFFF)  # 테스트 전용 확인 문장(상수만)


def test_setup_runs_under_the_session_setup_lock(postgres: PostgresTestDB, clean_postgres: Engine,
                                                 pg_settings: PostgresSettings, monkeypatch: pytest.MonkeyPatch) -> None:
    """setup()이 도는 동안 그 연결이 세션 advisory 잠금(CHECKPOINTER_SETUP_LOCK_KEY)을 쥐고 있고, 끝나면 놓는다(pg_locks)."""
    original = PostgresSaver.setup
    held: list[int] = []

    def recording_setup(self: PostgresSaver) -> None:
        with self.conn.cursor() as cur:
            held.append(cur.execute(_holds_setup_lock_sql("pg_backend_pid()")).fetchone()["count"])  # type: ignore[index]
        original(self)

    monkeypatch.setattr(PostgresSaver, "setup", recording_setup)
    report = schema.apply(postgres.url, pg_settings)
    assert not report.problems and held == [1]
    assert _scalar(clean_postgres, "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'") == 0


def test_apply_skips_setup_while_another_apply_holds_the_lock(postgres: PostgresTestDB, clean_postgres: Engine,
                                                              pg_settings: PostgresSettings,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """다른 apply가 setup 중이면(잠금을 테스트 연결이 쥐어 흉내 낸다) 기다리지 않고 setup을 건너뛰어 문제로 보고한다.
    기다리는 문장은 열린 트랜잭션이라 상대의 CREATE INDEX CONCURRENTLY가 그것을 기다려 교착이 되기 때문이다. 놓으면 다시 된다."""
    calls: list[str] = []
    original = PostgresSaver.setup

    def counting_setup(self: PostgresSaver) -> None:
        calls.append("setup")
        original(self)

    monkeypatch.setattr(PostgresSaver, "setup", counting_setup)
    holder = clean_postgres.execution_options(isolation_level="AUTOCOMMIT").connect()
    try:
        holder.execute(text("SELECT pg_advisory_lock(:key)"), {"key": schema.CHECKPOINTER_SETUP_LOCK_KEY})
        pid = holder.execute(text("SELECT pg_backend_pid()")).scalar_one()
        assert _scalar(clean_postgres, _holds_setup_lock_sql(str(pid))) == 1
        busy = schema.apply(postgres.url, pg_settings)
        assert calls == [] and len(busy.problems) == 1 and "setup 중" in busy.problems[0]
        assert _scalar(clean_postgres, "SELECT count(*) FROM langgraph.checkpoint_migrations") ==             schema.expected_checkpointer_version() + 1
        holder.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": schema.CHECKPOINTER_SETUP_LOCK_KEY})
    finally:
        holder.close()
    again = schema.apply(postgres.url, pg_settings)
    assert calls == ["setup"] and not again.problems


def test_two_concurrent_applies_do_not_collide(postgres: PostgresTestDB, empty_postgres: Engine,
                                               pg_settings: PostgresSettings) -> None:
    """빈 DB에 apply 둘을 함께 시작한다. 예외가 없고, 문제는 '다른 apply가 setup 중'(겹쳤을 때)과 그에 딸린 개정 문제뿐이며,
    checkpoint_migrations는 한 벌이고(기본 키 충돌 없음) INVALID 인덱스가 없다. 어느 쪽이 먼저인지는 정하지 않는다."""
    barrier = threading.Barrier(2)
    reports: list[schema.SchemaReport] = []
    errors: list[BaseException] = []

    def run() -> None:
        barrier.wait()
        try:
            reports.append(schema.apply(postgres.url, pg_settings))
        except BaseException as exc:  # noqa: BLE001  # 스레드 예외를 본 스레드로 옮긴다
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and len(reports) == 2
    for r in reports:  # 건너뛴 쪽은 'setup 중'과, 상대가 아직 끝내지 않았으면 체크포인터 표 개정 문제를 함께 보고한다.
        # 상대가 CREATE INDEX CONCURRENTLY를 하는 중이면 그 인덱스가 아직 INVALID라 그 문제도 함께 나온다(상대가 끝나면 사라지는 일시 상태다.
        # 겹치는 순서에 따라 나오거나 안 나오므로 허용 목록에 둔다. 끝난 뒤의 INVALID 없음은 아래 쿼리와 final.apply가 확인한다)
        assert not r.problems or (any("setup 중" in p for p in r.problems)
                                  and all("setup 중" in p or "체크포인터 표" in p or "INVALID 인덱스" in p for p in r.problems)), r.problems
    assert any(not r.problems for r in reports)
    assert _scalar(empty_postgres, "SELECT count(*) FROM langgraph.checkpoint_migrations") ==         schema.expected_checkpointer_version() + 1
    assert _scalar(empty_postgres, "SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                                   "JOIN pg_namespace n ON n.oid = c.relnamespace "
                                   "WHERE n.nspname = 'langgraph' AND NOT i.indisvalid") == 0
    final = schema.apply(postgres.url, pg_settings)
    assert not final.problems, final.lines()


@pytest.fixture
def invalid_index(clean_postgres: Engine) -> str:
    """끊긴 CREATE INDEX CONCURRENTLY가 남긴 INVALID 인덱스를 흉내 낸다(테스트 컨테이너의 슈퍼 사용자만 할 수 있는 카탈로그 수정)."""
    with clean_postgres.begin() as conn:
        conn.execute(text("UPDATE pg_index SET indisvalid = false "
                          "WHERE indexrelid = 'langgraph.checkpoints_thread_id_idx'::regclass"))
    return "checkpoints_thread_id_idx"


def test_invalid_index_fails_apply_ping_and_cli(postgres: PostgresTestDB, invalid_index: str,
                                                pg_settings: PostgresSettings, monkeypatch: pytest.MonkeyPatch) -> None:
    """db v2 R1: IF NOT EXISTS가 INVALID 인덱스를 건너뛰므로 setup을 다시 해도 남는다. apply·ping·CLI가 실패로 보고한다."""
    report = schema.apply(postgres.url, pg_settings)
    assert any(invalid_index in p and "DROP INDEX" in p for p in report.problems)
    status = schema.ops_db_status(postgres.url, pg_settings)
    assert status["ok"] is False and status["checkpointer"]["invalid_indexes"] == [invalid_index]
    monkeypatch.setattr(cli, "get_settings", lambda: _settings(postgres.url))
    result = CliRunner().invoke(cli.app, ["migrate", "schema", "--apply"])
    assert result.exit_code == 1 and invalid_index in result.stdout
    assert "registry-test-pw" not in result.stdout


# ---------------------------------------------------------------- open_graph_at: 개정 확인(G19)


def test_open_graph_at_refuses_before_apply(postgres: PostgresTestDB, empty_postgres: Engine) -> None:
    with pytest.raises(SchemaOutdated, match="체크포인터 표") as exc:
        with open_graph_at(_location(postgres)):
            pass
    assert "registry-test-pw" not in str(exc.value)
    assert _app_connections(empty_postgres, "registry-cli") == 0  # 실패해도 풀을 닫는다


def test_open_graph_at_refuses_an_older_checkpointer_revision(postgres: PostgresTestDB, clean_postgres: Engine) -> None:
    with clean_postgres.begin() as conn:
        conn.execute(text("DELETE FROM langgraph.checkpoint_migrations "
                          "WHERE v = (SELECT max(v) FROM langgraph.checkpoint_migrations)"))
    with pytest.raises(SchemaOutdated, match="개정"):
        with open_graph_at(_location(postgres)):
            pass


def test_open_graph_at_opens_a_postgres_saver_after_apply(postgres: PostgresTestDB, clean_postgres: Engine) -> None:
    with open_graph_at(_location(postgres, server=True)) as graph:
        saver = graph.checkpointer
        assert isinstance(saver, PostgresSaver) and isinstance(saver.conn, ConnectionPool)
        assert saver.conn.max_size == _settings(postgres.url).postgres.checkpointer_pool_size
        assert saver.get_tuple({"configurable": {"thread_id": "t-1", "checkpoint_ns": ""}}) is None
        assert _app_connections(clean_postgres, "registry-api") >= 1
    assert _app_connections(clean_postgres, "registry-api") == 0  # R13: 닫으면 풀의 연결이 모두 닫힌다


# ---------------------------------------------------------------- 잠금 회귀(G19, CR-008 P5와 같은 모양)


class RecordingPool(ConnectionPool):  # type: ignore[type-arg]
    """연결을 빌릴 때 저장기 잠금을 쥐고 있었는지 기록한다(PostgresSaver._cursor가 잠금 안에서 연결을 빌리는가)."""

    saver: PostgresSaver | None = None
    held: list[bool]

    @contextmanager
    def connection(self, timeout: float | None = None) -> Iterator[Any]:
        assert self.saver is not None
        self.held.append(self.saver.lock.locked())
        with super().connection(timeout) as conn:
            yield conn


def test_postgres_saver_cursor_runs_under_its_lock(postgres: PostgresTestDB, clean_postgres: Engine) -> None:
    """작업 스레드가 PostgresSaver 하나를 같이 쓰는 판단의 근거(api/runner.py 머리말): put·put_writes·get_tuple·list가 매번
    저장기 잠금을 쥔 채 풀에서 연결을 빌린다. list()는 잠금을 쥔 채 yield한다(끝까지 읽기 규칙).
    langgraph-checkpoint-postgres를 올렸을 때 이 테스트가 깨지면 G19를 다시 판단한다."""
    location = _location(postgres)
    pool = RecordingPool(location.conninfo, min_size=1, max_size=location.pool_size, open=False,
                         kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row})
    pool.held = []
    pool.open(wait=True)
    try:
        saver = PostgresSaver(pool)
        pool.saver = saver
        config: Any = {"configurable": {"thread_id": "t-1", "checkpoint_ns": ""}}
        saved = saver.put(config, empty_checkpoint(), {"source": "input", "step": -1, "parents": {}}, {})
        saver.put_writes(saved, [("status", "processing")], task_id="task-1")
        found: list[Any] = []
        other = threading.Thread(target=lambda: found.append(saver.get_tuple(saved)))  # 다른 스레드에서도 같은 저장기
        other.start()
        other.join(30)
        assert found and found[0] is not None and found[0].pending_writes
        listing = saver.list({"configurable": {"thread_id": "t-1"}})
        next(listing)
        assert saver.lock.locked()  # 끝까지 읽지 않으면 잠금이 남는다
        assert list(listing) == [] and not saver.lock.locked()
        assert pool.held == [True, True, True, True] and not saver.lock.locked()
    finally:
        pool.close()


# ---------------------------------------------------------------- 그래프: 재시작을 넘는 interrupt → 재개


@pytest.fixture
def spec(tmp_path: Path) -> Path:
    path = tmp_path / "spec.md"
    path.write_text("BOLT, HEX M8-30 SUS304", encoding="utf-8")
    return path


@pytest.fixture
def pg_ctx(clean_ctx: RegistryContext, pg_ops: SqlOpsRepo) -> RegistryContext:
    """clean_ctx(가짜 모델·메모리 제품 저장소)에 PostgreSQL 운영 DB(서버 조립과 같은 옵션)를 붙인다."""
    return dataclasses.replace(clean_ctx, ops=pg_ops)


def test_interrupt_then_resume_across_new_saver_instances(postgres: PostgresTestDB, pg_ctx: RegistryContext,
                                                          spec: Path, clean_postgres: Engine) -> None:
    """spec 하나를 interrupt까지 → 저장기·풀을 닫고 새로 연 뒤 승인 재개 → registered(재시작을 넘는 체크포인트)."""
    location = _location(postgres)
    with open_graph_at(location) as graph:
        first = service.start_run(graph, pg_ctx, spec)
    assert first.status == "in_review" and first.payload is not None
    # CLI가 풀을 닫아도 서버의 pg_stat_activity에서 연결이 사라지기까지 잠깐 걸린다. 순서가 아니라 관찰이라 마감 시각까지 다시 본다
    deadline = time.monotonic() + 10
    while _app_connections(clean_postgres, "registry-cli") and time.monotonic() < deadline:
        time.sleep(0.1)
    assert _app_connections(clean_postgres, "registry-cli") == 0
    with open_graph_at(location) as graph:
        assert graph.get_state({"configurable": {"thread_id": first.review_id}}).next == ("review",)
        done = service.resume_run(graph, pg_ctx, first.review_no, {"action": "approve", "reviewer": "kim"})
    assert done.status == "registered"
    assert pg_ctx.ops is not None
    task = pg_ctx.ops.get_review_task(first.review_id)
    assert task is not None and task["status"] == "registered" and task["part_no"] == done.state["part_no"]
    assert _scalar(clean_postgres, "SELECT count(DISTINCT thread_id) FROM langgraph.checkpoints") == 1
    assert _app_connections(clean_postgres, "registry-cli") == 0  # R13


def test_two_saver_instances_share_the_tables(postgres: PostgresTestDB, pg_ctx: RegistryContext, spec: Path) -> None:
    """서버와 CLI는 다른 풀·다른 저장기로 같은 표를 쓴다(5.2절). 한쪽에서 시작한 건을 다른 쪽에서 재개한다."""
    with open_graph_at(_location(postgres, server=True)) as server, open_graph_at(_location(postgres)) as cli_graph:
        a = service.start_run(server, pg_ctx, spec)
        b = service.start_run(cli_graph, pg_ctx, spec)
        assert (a.status, b.status) == ("in_review", "in_review")
        done_a = service.resume_run(cli_graph, pg_ctx, a.review_id, {"action": "approve", "reviewer": "kim"})
        done_b = service.resume_run(server, pg_ctx, b.review_id,
                                    {"action": "reject", "reviewer": "lee", "reject_reason": "OTHER"})
    assert (done_a.status, done_b.status) == ("registered", "rejected")


def test_cli_run_then_resume_on_postgres(postgres: PostgresTestDB, pg_ctx: RegistryContext, spec: Path,
                                         clean_postgres: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """C9-U2 완료 기준(데모 구현으로): DATABASE_URL이 PostgreSQL이면 CLI _pipeline이 같은 DB의 체크포인터를 연다.
    `registry run` → in_review, 다른 CLI 호출(새 풀)에서 `registry resume … --action approve` → registered."""
    monkeypatch.setattr(cli, "get_settings", lambda: _settings(postgres.url))
    monkeypatch.setattr(cli, "build_context", lambda _settings, **_kw: pg_ctx)
    runner = CliRunner()
    ran = runner.invoke(cli.app, ["run", str(spec)])
    assert ran.exit_code == 0, ran.output
    started = json.loads(ran.stdout)
    assert started["status"] == "in_review"
    resumed = runner.invoke(cli.app, ["resume", started["review_no"], "--action", "approve", "--reviewer", "kim"])
    assert resumed.exit_code == 0, resumed.output
    assert json.loads(resumed.stdout)["status"] == "registered"
    assert _scalar(clean_postgres, "SELECT count(*) FROM langgraph.checkpoints WHERE thread_id = :rid",
                   rid=started["review_id"]) > 0
    assert _app_connections(clean_postgres, "registry-cli") == 0
