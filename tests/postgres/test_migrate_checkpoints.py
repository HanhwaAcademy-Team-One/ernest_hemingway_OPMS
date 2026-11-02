"""`registry migrate checkpoints`(CR-009 G31): SQLite 체크포인트 → PostgreSQL 스키마 langgraph. testcontainers PostgreSQL만 쓴다.

ops-db → checkpoints 순서로 옮긴 뒤 PostgreSQL에서 검토 대기 건을 승인해 registered, thread마다 values·next·interrupts 같음,
부분 이전 보고와 --apply 거부, 다시 돌리면 완료, put 인자 모양(부모 checkpoint_id·checkpoint_ns·task_path) 회귀.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError
from typer.testing import CliRunner

from registry import checkpoint_migration as cm
from registry import cli, service
from registry.config import PostgresSettings, load_settings
from registry.context import RegistryContext, open_graph_at
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV
from tests.migration_util import FlowSource, make_flow_source
from tests.postgres.conftest import PostgresTestDB

pytestmark = pytest.mark.postgres


def _migrate(monkeypatch: pytest.MonkeyPatch, url: str, command: str, source: str, *, apply: bool = False) -> Result:
    settings = load_settings(environ={**TEST_ENV, "DATABASE_URL": url}, dotenv_path=None)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    return CliRunner().invoke(cli.app, ["migrate", command, "--from", source, *(["--apply"] if apply else [])])


@pytest.fixture
def flow(tmp_path: Path, clean_ctx: RegistryContext) -> FlowSource:
    return make_flow_source(tmp_path, clean_ctx)


@pytest.fixture
def ops_moved(postgres: PostgresTestDB, clean_postgres: Engine, flow: FlowSource,
              monkeypatch: pytest.MonkeyPatch) -> FlowSource:
    moved = _migrate(monkeypatch, postgres.url, "ops-db", flow.ops_url, apply=True)
    assert moved.exit_code == 0, moved.output
    return flow


def _thread_count(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT count(DISTINCT thread_id) FROM langgraph.checkpoints")).scalar_one())


def test_migrate_then_approve_the_waiting_review_on_postgres(postgres: PostgresTestDB, clean_postgres: Engine,
                                                             ops_moved: FlowSource, pg_settings: PostgresSettings,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    flow = ops_moved
    dry = _migrate(monkeypatch, postgres.url, "checkpoints", str(flow.checkpoints))
    assert dry.exit_code == 0, dry.output
    assert "thread 3개" in dry.output and "옮길 것 3, 완료(대상이 원본과 같음) 0, 부분 이전 0" in dry.output
    assert _thread_count(clean_postgres) == 0  # dry run은 쓰지 않는다
    applied = _migrate(monkeypatch, postgres.url, "checkpoints", str(flow.checkpoints), apply=True)
    assert applied.exit_code == 0, applied.output
    assert "이번에 옮김 3개 thread" in applied.output and "registry-test-pw" not in applied.output
    location = cm.target_location(postgres.url, pg_settings)
    with cm.open_source_graph(flow.checkpoints) as (source, _index), open_graph_at(location) as target:
        for thread_id in (flow.registered, flow.rejected, flow.waiting):
            assert cm.fingerprint(target, thread_id) == cm.fingerprint(source, thread_id)
        state = target.get_state({"configurable": {"thread_id": flow.waiting}})
        assert state.next == ("review",) and state.interrupts
    pg_ops = SqlOpsRepo(postgres.url, pg=pg_settings, application_name="registry-cli", pool="cli")
    try:
        ctx = dataclasses.replace(flow.waiting_ctx, ops=pg_ops)
        with open_graph_at(location) as graph:  # 새 풀(재시작)
            done = service.resume_run(graph, ctx, flow.waiting, {"action": "approve", "reviewer": "kim"})
        assert done.status == "registered"
        task = pg_ops.get_review_task(flow.waiting)
        assert task is not None and task["status"] == "registered"
    finally:
        pg_ops.close()


def test_rerun_reports_complete(postgres: PostgresTestDB, clean_postgres: Engine, ops_moved: FlowSource,
                                monkeypatch: pytest.MonkeyPatch) -> None:
    source = str(ops_moved.checkpoints)
    assert _migrate(monkeypatch, postgres.url, "checkpoints", source, apply=True).exit_code == 0
    again = _migrate(monkeypatch, postgres.url, "checkpoints", source, apply=True)
    assert again.exit_code == 0, again.output
    assert "옮길 것 0, 완료(대상이 원본과 같음) 3, 부분 이전 0" in again.output and "이번에 옮김 0개" in again.output


def test_partial_migration_is_reported_and_apply_is_refused(postgres: PostgresTestDB, clean_postgres: Engine,
                                                            ops_moved: FlowSource,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    """PostgresSaver는 put마다 커밋한다. 중간에 멈춘 이전은 thread 일부만 남기고, 다음 실행이 그 thread를 부분 이전으로 보고한다."""
    source = str(ops_moved.checkpoints)
    real_put = PostgresSaver.put
    calls = {"n": 0}

    def put_then_stop(self: PostgresSaver, *args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 4:
            raise ConnectionError("이전 중 끊김")
        return real_put(self, *args, **kwargs)

    monkeypatch.setattr(PostgresSaver, "put", put_then_stop)
    stopped = _migrate(monkeypatch, postgres.url, "checkpoints", source, apply=True)
    assert stopped.exit_code == 1 and "이전하지 않음: ConnectionError" in stopped.output  # 끊긴 연결은 한 줄 보고
    monkeypatch.setattr(PostgresSaver, "put", real_put)
    assert _thread_count(clean_postgres) == 1
    dry = _migrate(monkeypatch, postgres.url, "checkpoints", source)
    assert dry.exit_code == 1 and "부분 이전 1" in dry.output and "부분 이전: " in dry.output
    refused = _migrate(monkeypatch, postgres.url, "checkpoints", source, apply=True)
    assert refused.exit_code == 1 and "거부(쓰지 않음)" in refused.output and "관리자 SQL" in refused.output
    assert _thread_count(clean_postgres) == 1  # 다른 thread도 옮기지 않았다



class _FailingReviewWrite:
    """review 노드의 운영 DB 쓰기만 실패하는 운영 저장소(lock_timeout 같은 일시 오류)."""

    def __init__(self, inner: SqlOpsRepo) -> None:
        self._inner = inner

    def record_review_action(self, **kwargs: Any) -> None:
        raise OperationalError("UPDATE", {}, Exception("canceling statement due to lock timeout"))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def test_rerun_after_a_failed_resume_is_ahead_not_partial(postgres: PostgresTestDB, clean_postgres: Engine,
                                                          ops_moved: FlowSource, pg_settings: PostgresSettings,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """db 사소 3: 서버를 켠 뒤 다시 돌려도 안전하다. 대상에서 재개가 첫 노드에서 실패해 쓰기만 는 thread는 '대상이 앞섬'이고
    부분 이전이 아니다(관리자 SQL로 지우라고 하지 않고 종료 코드 0)."""
    source = str(ops_moved.checkpoints)
    assert _migrate(monkeypatch, postgres.url, "checkpoints", source, apply=True).exit_code == 0
    pg_ops = SqlOpsRepo(postgres.url, pg=pg_settings, application_name="registry-cli", pool="cli")
    try:
        ctx = dataclasses.replace(ops_moved.waiting_ctx, ops=_FailingReviewWrite(pg_ops))
        with open_graph_at(cm.target_location(postgres.url, pg_settings)) as graph:
            with pytest.raises(OperationalError):
                service.resume_run(graph, ctx, ops_moved.waiting, {"action": "approve", "reviewer": "kim"})
    finally:
        pg_ops.close()
    again = _migrate(monkeypatch, postgres.url, "checkpoints", source, apply=True)
    assert again.exit_code == 0, again.output
    assert "부분 이전 0" in again.output and f"대상이 앞섬(원본 뒤로 더 진행됨, 옮기지 않음) 1개: {ops_moved.waiting}"         in again.output and "관리자 SQL" not in again.output


def test_rows_keep_parent_namespace_and_task_path(postgres: PostgresTestDB, clean_postgres: Engine,
                                                  ops_moved: FlowSource, monkeypatch: pytest.MonkeyPatch) -> None:
    """put 인자 모양 회귀(db R5): 대상 표의 (thread, ns, id, 부모)와 쓰기의 (id, task_id, task_path, channel)가 원본과 같다.
    라이브러리 판을 올려 인자 뜻이 바뀌면 여기서 드러난다."""
    assert _migrate(monkeypatch, postgres.url, "checkpoints", str(ops_moved.checkpoints), apply=True).exit_code == 0
    conn = sqlite3.connect(ops_moved.checkpoints)
    try:
        src_links = set(conn.execute(
            "SELECT thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id FROM checkpoints").fetchall())
        src_writes = set(conn.execute(
            "SELECT thread_id, checkpoint_id, task_id, task_path, channel FROM writes").fetchall())
    finally:
        conn.close()
    with clean_postgres.connect() as pg:
        dst_links = {tuple(r) for r in pg.execute(text(
            "SELECT thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id FROM langgraph.checkpoints"))}
        dst_writes = {tuple(r) for r in pg.execute(text(
            "SELECT thread_id, checkpoint_id, task_id, task_path, channel FROM langgraph.checkpoint_writes"))}
    assert dst_links == src_links
    assert dst_writes == src_writes and any(row[3] for row in src_writes)


def test_target_without_the_ops_marker_is_refused(postgres: PostgresTestDB, clean_postgres: Engine, flow: FlowSource,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    with clean_postgres.begin() as conn:
        conn.execute(text("DROP TABLE registry_ops_marker"))
    result = _migrate(monkeypatch, postgres.url, "checkpoints", str(flow.checkpoints), apply=True)
    assert result.exit_code == 1 and "registry_ops_marker" in result.output
    assert _thread_count(clean_postgres) == 0
