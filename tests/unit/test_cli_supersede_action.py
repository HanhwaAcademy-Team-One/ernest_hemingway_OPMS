"""CLI 넘겨받기(supersede_for_cli)와 웹 재개 작업의 api_action(b3-fd, opms-16 유지보수 검토의 재현 D).

넘겨받은 작업 행만 failed(superseded_by_cli)로 바꾸고 그 api_action을 queued로 두면, GET /actions가 끝나지 않고(검사 13 orphan)
같은 인스턴스가 다음 라운드 작업을 포기·재꺼냄할 때 enter_recovered가 그 queued를 '남의 진행 중 재개'로 보고 진입하지 않는다."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from typer.testing import CliRunner

from registry import cli, service
from registry.api.runner import ABANDONED
from registry.jobs import Job
from registry.lifecycle import RESUME_FROM
from registry.stores.job_store import SUPERSEDED_BY_CLI, SqlJobAudit
from tests.job_util import job_settings, jobs_of
from tests.unit.test_runner_durable import World, die_at, make_ctx, ops_of, world_of


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    ctx = make_ctx(tmp_path / "ops.sqlite")
    yield world_of(ctx)
    ops_of(ctx).close()


@pytest.fixture
def cli_pipeline(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    @contextmanager
    def pipeline() -> Iterator[tuple[service.Graph, object]]:
        yield world.graph, world.ctx

    monkeypatch.setattr(cli, "_pipeline", pipeline)
    monkeypatch.setattr(cli, "_uses_durable_queue", lambda _c: True)


@pytest.mark.usefixtures("cli_pipeline")
def test_cli_takeover_fails_the_web_action_of_the_superseded_job(world: World) -> None:
    server = world.queue()
    runner = world.runner(server)
    rid = world.submit_start(runner)
    assert runner.run_pending() == 1 and world.task(rid)["status"] == "in_review"
    action_id = world.submit_approve(runner, rid)  # 작업 스레드가 아직 꺼내지 않았다(queued)

    result = CliRunner().invoke(cli.app, ["retry", rid, "--from-processing"])
    assert result.exit_code == 0, result.output
    ops = ops_of(world.ctx)
    assert [(r["kind"], r["status"], r["error"]) for r in jobs_of(ops, rid)] == [
        ("start", "done", None), ("approve", "failed", SUPERSEDED_BY_CLI)]
    action = ops.get_action(action_id)
    assert action is not None and (action["status"], action["error"]) == ("failed", SUPERSEDED_BY_CLI)
    assert runner.run_pending() == 0
    assert SqlJobAudit(ops, job_settings()).findings().orphans.action_ids == ()


@pytest.mark.usefixtures("cli_pipeline")
def test_a_taken_over_action_does_not_block_a_later_recovered_job(world: World) -> None:
    """같은 인스턴스에서 다음 라운드 웹 승인 작업이 임대를 잃고 다시 꺼내지면(G25 ①) 이어서 돌아 processing에 남지 않는다."""
    server = world.queue()
    runner = world.runner(server)
    rid = world.submit_start(runner)
    runner.run_pending()
    world.submit_approve(runner, rid)
    assert CliRunner().invoke(cli.app, ["retry", rid, "--from-processing"]).exit_code == 0
    assert CliRunner().invoke(cli.app, ["resume", rid, "--action", "recheck", "--reviewer", "lee"]).exit_code == 0
    ops = ops_of(world.ctx)
    rnd = ops.current_payload(rid)["review_round"]
    a2 = f"{rid}-r{rnd}"
    decision = {"action": "approve", "reviewer": "kim", "review_round": rnd}
    with runner.slot() as submit:  # 웹 승인(A-06)과 같은 진입
        ops.create_action(action_id=a2, review_id=rid, review_round=rnd, kind="approve", request=decision,
                          claim=RESUME_FROM)
        submit(Job(rid, "approve", a2, decision))
    job = server.take(block=False)
    assert job is not None
    assert world.runner(server, on_stage=die_at("review")).execute(world.graph, job) == ABANDONED
    server.done(job, abandoned=True)

    assert runner.run_pending() == 1
    assert world.task(rid)["status"] != "processing"
    action = ops.get_action(a2)
    assert action is not None and action["status"] == "done"
