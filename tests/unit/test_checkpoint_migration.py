"""migrate checkpoints의 비교·복사(CR-009 G31)를 SQLite 원본 → 메모리 저장기 대상으로 확인한다(Docker 없이).

PostgresSaver 대상(풀·스키마 langgraph, put 인자 모양, 재시작 뒤 재개)은 tests/postgres/test_migrate_checkpoints.py가 본다.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry import checkpoint_migration as cm
from registry.context import RegistryContext, open_graph_at
from registry.graph import build_graph
from registry.stores.ops_db_migration import MigrationArgError

REJECT = {"action": "reject", "reviewer": "lee", "reject_reason": "OTHER"}
APPROVE = {"action": "approve", "reviewer": "kim"}


@pytest.fixture
def spec(tmp_path: Path) -> Path:
    path = tmp_path / "spec.md"
    path.write_text("BOLT, HEX M8-30 SUS304", encoding="utf-8")
    return path


@pytest.fixture
def source(tmp_path: Path, clean_ctx: RegistryContext, spec: Path) -> tuple[Path, list[str]]:
    """검토 대기(interrupt) 하나 + 반려로 끝난 하나가 든 SQLite 체크포인트 파일."""
    path = tmp_path / "checkpoints.sqlite"
    with open_graph_at(path) as graph:
        waiting = service.start_run(graph, clean_ctx, spec)
        rejected = service.start_run(graph, clean_ctx, spec)
        assert service.resume_run(graph, clean_ctx, rejected.review_id, REJECT).status == "rejected"
    assert waiting.status == "in_review"
    return path, [waiting.review_id, rejected.review_id]


@pytest.fixture
def opened(source: tuple[Path, list[str]]) -> Iterator[tuple[service.Graph, cm.SourceIndex]]:
    with cm.open_source_graph(cm.source_checkpoint_path(str(source[0]))) as pair:
        yield pair


def _target() -> service.Graph:
    return build_graph().compile(checkpointer=InMemorySaver())


def test_dry_run_lists_pending_threads_and_writes_nothing(opened: tuple[service.Graph, cm.SourceIndex],
                                                          source: tuple[Path, list[str]]) -> None:
    graph, index = opened
    target = _target()
    outcome = cm.migrate(graph, index, target, apply=False)
    assert sorted(r.thread_id for r in outcome.results) == sorted(source[1])
    assert {r.state for r in outcome.results} == {"pending"} and all(r.checkpoints > 1 for r in outcome.results)
    assert (outcome.copied, outcome.problems, outcome.wrote) == ([], [], False)
    assert all(not by_ns for by_ns in target.checkpointer.storage.values())  # type: ignore[union-attr]  # 읽기만 했다


def test_apply_copies_and_the_interrupt_resumes_on_the_target(opened: tuple[service.Graph, cm.SourceIndex],
                                                              source: tuple[Path, list[str]],
                                                              clean_ctx: RegistryContext) -> None:
    graph, index = opened
    target = _target()
    outcome = cm.migrate(graph, index, target, apply=True)
    assert outcome.problems == [] and sorted(outcome.copied) == sorted(source[1])
    waiting, rejected = source[1]
    for thread_id in source[1]:
        assert cm.fingerprint(target, thread_id) == cm.fingerprint(graph, thread_id)
    state = target.get_state({"configurable": {"thread_id": waiting}})
    assert state.next == ("review",) and state.interrupts
    assert target.get_state({"configurable": {"thread_id": rejected}}).next == ()
    assert service.resume_run(target, clean_ctx, waiting, APPROVE).status == "registered"


def test_rerun_reports_complete_and_copies_nothing(opened: tuple[service.Graph, cm.SourceIndex]) -> None:
    graph, index = opened
    target = _target()
    cm.migrate(graph, index, target, apply=True)
    again = cm.migrate(graph, index, target, apply=True)
    assert {r.state for r in again.results} == {"complete"} and again.copied == [] and again.problems == []


class _Stops(Exception):
    pass


def test_a_partial_thread_is_reported_and_blocks_apply(opened: tuple[service.Graph, cm.SourceIndex],
                                                       source: tuple[Path, list[str]],
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """중간에 멈춘 이전(put마다 커밋)은 thread 일부만 남긴다. 건너뛰지 않고 원본과 비교해 부분 이전으로 보고하고 --apply를 거부한다."""
    graph, index = opened
    target = _target()
    saver = target.checkpointer
    assert isinstance(saver, InMemorySaver)
    calls = {"put": 0}
    real_put = saver.put

    def stop_on_third(*args: Any, **kwargs: Any) -> Any:
        calls["put"] += 1
        if calls["put"] == 3:
            raise _Stops
        return real_put(*args, **kwargs)

    monkeypatch.setattr(saver, "put", stop_on_third)
    with pytest.raises(_Stops):
        cm.migrate(graph, index, target, apply=True)
    monkeypatch.setattr(saver, "put", real_put)
    first = sorted(source[1])[0]
    dry = cm.migrate(graph, index, target, apply=False)
    assert {r.thread_id: r.state for r in dry.results} == {first: "partial", sorted(source[1])[1]: "pending"}
    assert dry.problems and "부분 이전" in dry.problems[0]
    refused = cm.migrate(graph, index, target, apply=True)
    assert refused.wrote is False and refused.copied == [] and refused.problems
    assert cm.fingerprint(target, sorted(source[1])[1]).chain == ()  # 거부하면 다른 thread도 옮기지 않는다


def test_puts_carry_the_parent_namespace_versions_and_task_path(opened: tuple[service.Graph, cm.SourceIndex],
                                                                 source: tuple[Path, list[str]],
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """put 인자 모양(db R5): configurable에 원본 thread_id·checkpoint_ns·부모 checkpoint_id, new_versions = channel_versions 전체,
    put_writes에 원본 writes 표의 task_path."""
    graph, index = opened
    target = _target()
    saver = target.checkpointer
    assert isinstance(saver, InMemorySaver)
    puts: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    writes: list[tuple[dict[str, Any], str, str]] = []
    real_put, real_writes = saver.put, saver.put_writes

    def put(config: Any, checkpoint: Any, metadata: Any, new_versions: Any) -> Any:
        puts.append((dict(config["configurable"]), checkpoint, dict(new_versions)))
        return real_put(config, checkpoint, metadata, new_versions)

    def put_writes(config: Any, w: Any, task_id: str, task_path: str = "") -> None:
        writes.append((dict(config["configurable"]), task_id, task_path))
        real_writes(config, w, task_id, task_path)

    monkeypatch.setattr(saver, "put", put)
    monkeypatch.setattr(saver, "put_writes", put_writes)
    cm.migrate(graph, index, target, apply=True)
    conn = sqlite3.connect(source[0])
    parents = dict(conn.execute("SELECT checkpoint_id, parent_checkpoint_id FROM checkpoints").fetchall())
    paths = {(cid, task): path for cid, task, path in conn.execute("SELECT checkpoint_id, task_id, task_path FROM writes")}
    conn.close()
    assert len(puts) == len(parents)
    for configurable, checkpoint, versions in puts:
        assert configurable.get("checkpoint_id") == parents[checkpoint["id"]]
        assert set(configurable) <= {"thread_id", "checkpoint_ns", "checkpoint_id"} and configurable["checkpoint_ns"] == ""
        assert versions == checkpoint["channel_versions"]
    assert writes and {(c["checkpoint_id"], task): path for c, task, path in writes} == paths
    assert any(path for path in paths.values())  # task_path가 실제로 있는 표본


def test_source_file_is_not_changed(source: tuple[Path, list[str]]) -> None:
    before = hashlib.sha256(source[0].read_bytes()).hexdigest()
    with cm.open_source_graph(cm.source_checkpoint_path(str(source[0]))) as (graph, index):
        cm.migrate(graph, index, _target(), apply=True)
    assert hashlib.sha256(source[0].read_bytes()).hexdigest() == before


def test_source_must_be_a_checkpoint_file(tmp_path: Path) -> None:
    with pytest.raises(MigrationArgError, match="없다"):
        cm.source_checkpoint_path(str(tmp_path / "nope.sqlite"))
    text_file = tmp_path / "notes.txt"
    text_file.write_text("not sqlite " * 100, encoding="utf-8")
    with pytest.raises(MigrationArgError, match="SQLite 파일이 아니다"):
        cm.source_checkpoint_path(str(text_file))
    other = tmp_path / "ops.sqlite"
    sqlite3.connect(other).execute("CREATE TABLE t (a)").connection.close()
    with pytest.raises(MigrationArgError, match="체크포인트 파일이 아니다"):
        cm.source_checkpoint_path(str(other))


def test_report_lines() -> None:
    report = cm.CheckpointsReport("cp.sqlite", "postgresql+psycopg://u:***@h/db", threads=(
        cm.ThreadResult("a", 3, "pending"), cm.ThreadResult("b", 2, "partial")), problems=("부분 이전",))
    lines = "\n".join(report.lines())
    assert "thread 2개, 체크포인트 5개" in lines and "부분 이전: b" in lines and "거부(쓰지 않음)" in lines
