"""실행기 + 영속 작업 큐(CR-009 C9-U3, G21~G26·G42). 동기 실행기와 SqlJobQueue(임시 SQLite 파일, 주입 시계)로 회수·포기·펜스를
테스트가 정한 순서로 본다. 서버 '재시작'은 같은 운영 DB·같은 체크포인터(InMemorySaver)를 쓰는 새 큐 인스턴스(새 claimed_by)다.
'프로세스가 죽음'은 그 지점에서 LeaseLost를 내 아무것도 쓰지 않고 멈춘 뒤 done을 부르지 않는 것으로 흉내 낸다."""

from __future__ import annotations

import dataclasses
import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.api import app as app_module
from registry.api.runner import ABANDONED, RECOVERY_SKIPPED, SETTLED, SKIPPED, Runner
from registry.config import PROJECT_ROOT, load_settings
from registry.context import RegistryContext, build_backend, clean_up_at_start
from registry.graph import NODES, build_graph
from registry.ids import new_ulid
from registry.jobs import Job, LeaseLost
from registry.lifecycle import RESUME_FROM
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.proposals.records import GenerateFailed, GenerateResult, ProposalDeps, ProposalRecord
from registry.service import Graph
from registry.stores.job_store import SqlJobAudit, SqlJobQueue
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from tests.conftest import TEST_ENV, part_no_format
from tests.fakes import proposal_deps as fake_proposals
from tests.job_util import Clock, job_settings, jobs_of, make_queue, put

SPEC_03 = PROJECT_ROOT / "data" / "specs" / "spec_03_bom_sts.txt"
GOLD_03 = PROJECT_ROOT / "data" / "gold" / "spec_03_bom_sts.llm.json"
LATER = 400  # 다시 켠 서버의 벽시계: 옛 인스턴스의 임대(300초)가 끝났다
FAIL_AFTER = 10.0  # Event 기다림의 실패 판정(정상 경로는 곧바로 끝난다)


def make_ctx(path: Path) -> RegistryContext:
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    ontology = FileOntologySource(PROJECT_ROOT / "ontology")
    return RegistryContext(settings=settings, ontology=ontology,
                           ops=SqlOpsRepo(f"sqlite:///{path.as_posix()}"), parsers=build_parsers(settings.upload, settings.split),
                           products=InMemoryProductRepo.from_seed(ontology.compiled, PROJECT_ROOT / "data" / "seed",
                                                                  fmt=part_no_format()),
                           llm=GoldLLM.from_file(GOLD_03), llm_budget=CallBudget(settings.llm.max_calls_per_invocation))


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[RegistryContext]:
    made = make_ctx(tmp_path / "ops.sqlite")
    yield made
    assert made.ops is not None
    made.ops.close()


def ops_of(ctx: RegistryContext) -> SqlOpsRepo:
    assert isinstance(ctx.ops, SqlOpsRepo)
    return ctx.ops


class Hooked:
    """대기열을 감싸 assert_held(펜스)의 n번째 호출 앞에서 hook을 부른다(그 지점에서 다른 인스턴스가 끼어든다)."""

    def __init__(self, inner: SqlJobQueue, hooks: dict[int, Callable[[], None]] | None = None) -> None:
        self.inner = inner
        self.hooks = hooks or {}
        self.calls = 0

    def assert_held(self, job: Job) -> None:
        self.calls += 1
        if (hook := self.hooks.get(self.calls)) is not None:
            hook()
        self.inner.assert_held(job)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


@dataclasses.dataclass
class World:
    """같은 운영 DB·같은 그래프(체크포인터)를 쓰는 서버 인스턴스들."""

    ctx: RegistryContext
    graph: Graph
    clock: Clock

    def runner(self, queue: Any, *, on_stage: Callable[[str, str], None] | None = None) -> Runner:
        return Runner(self.ctx, lambda: nullcontext(self.graph), max_queue=10, sync=True, on_stage=on_stage,
                      proposals=fake_proposals(self.ctx.ops), queue=queue)

    def queue(self, *, later: float = 0) -> SqlJobQueue:
        return make_queue(ops_of(self.ctx), self.clock.later(later) if later else self.clock)

    def upload(self) -> str:
        review_id, _ = service.register_document(self.ctx, SPEC_03, status="uploaded")
        return review_id

    def submit_start(self, runner: Runner) -> str:
        review_id = self.upload()
        with runner.slot() as submit:
            service.claim_review(self.ctx, review_id, from_={"uploaded"})
            submit(Job(review_id, "start"))
        return review_id

    def submit_approve(self, runner: Runner, review_id: str) -> str:
        action_id = f"{review_id}-r1"
        decision = {"action": "approve", "reviewer": "kim", "review_round": 1}
        with runner.slot() as submit:
            ops_of(self.ctx).create_action(action_id=action_id, review_id=review_id, review_round=1, kind="approve",
                                           request=decision, claim=RESUME_FROM)
            submit(Job(review_id, "approve", action_id, decision))
        return action_id

    def task(self, review_id: str) -> dict[str, Any]:
        found = ops_of(self.ctx).get_review_task(review_id)
        assert found is not None
        return dict(found)


def world_of(ctx: RegistryContext, overrides: dict[str, Any] | None = None) -> World:
    return World(ctx, build_graph(overrides).compile(checkpointer=InMemorySaver()), Clock())


def die_at(stage: str, nth: int = 1) -> Callable[[str, str], None]:
    """on_stage: stage가 nth번째로 시작될 때(그 노드를 돌리기 전에) 아무것도 쓰지 않고 멈춘다(프로세스가 죽음)."""
    seen: dict[str, int] = {}

    def on_stage(_review_id: str, name: str) -> None:
        seen[name] = seen.get(name, 0) + 1
        if name == stage and seen[name] == nth:
            raise LeaseLost(f"프로세스가 죽음({stage})")

    return on_stage


def run_and_die(world: World, queue: SqlJobQueue, on_stage: Callable[[str, str], None] | None = None) -> Job:
    """옛 인스턴스가 작업 하나를 꺼내(on_stage가 있으면 거기까지 돌리고) 죽는다. done을 부르지 않는다."""
    job = queue.take(block=False)
    assert job is not None
    if on_stage is not None:
        assert world.runner(queue, on_stage=on_stage).execute(world.graph, job) == ABANDONED
    return job


@pytest.fixture
def world(ctx: RegistryContext) -> World:
    return world_of(ctx)


def control_status(tmp_path: Path, kind: str) -> tuple[str, int]:
    """회수 없이 끝까지 돌린 결과(검토 건 status, review_round)."""
    world = world_of(make_ctx(tmp_path / "control.sqlite"))
    runner = world.runner(world.queue())
    review_id = world.submit_start(runner)
    runner.run_pending()
    if kind == "approve":
        world.submit_approve(runner, review_id)
        runner.run_pending()
    task = world.task(review_id)
    ops_of(world.ctx).close()
    return task["status"], task["review_round"]


# ---------------------------------------------------------------- ①②③ 회수된 작업의 실행(G25 ④)


def test_resume_recovered_before_consumption_resumes_with_the_saved_decision(world: World, tmp_path: Path) -> None:
    old = world.queue()
    runner = world.runner(old)
    review_id = world.submit_start(runner)
    assert runner.run_pending() == 1 and world.task(review_id)["status"] == "in_review"
    action_id = world.submit_approve(runner, review_id)
    run_and_die(world, old)  # 꺼낸 뒤 바로 죽음: 재개 값을 소비하지 않았다
    new_runner = world.runner(world.queue(later=LATER))
    assert new_runner.run_pending() == 1
    task, action = world.task(review_id), ops_of(world.ctx).get_action(action_id)
    assert (task["status"], task["review_round"]) == control_status(tmp_path, "approve")
    assert action is not None and action["status"] == "done" and action["result"]["review_status"] == task["status"]
    assert [(r["status"], r["attempts"]) for r in jobs_of(ops_of(world.ctx), review_id)][-1] == ("done", 2)


def test_resume_recovered_after_consumption_retries(world: World, tmp_path: Path) -> None:
    old = world.queue()
    runner = world.runner(old)
    review_id = world.submit_start(runner)
    runner.run_pending()
    action_id = world.submit_approve(runner, review_id)
    run_and_die(world, old, die_at("review", nth=2))  # review 노드가 재개 값을 소비하고 stage_review로 가다 죽음
    assert world.graph.get_state({"configurable": {"thread_id": review_id}}).interrupts == ()
    assert world.runner(world.queue(later=LATER)).run_pending() == 1
    task, action = world.task(review_id), ops_of(world.ctx).get_action(action_id)
    assert (task["status"], task["review_round"]) == control_status(tmp_path, "approve")
    assert action is not None and action["status"] == "done"


def test_start_recovered_after_the_graph_started_retries(world: World, tmp_path: Path) -> None:
    old = world.queue()
    review_id = world.submit_start(world.runner(old))
    run_and_die(world, old, die_at("extract"))
    assert world.task(review_id)["status"] == "processing"
    assert world.runner(world.queue(later=LATER)).run_pending() == 1
    task = world.task(review_id)
    assert (task["status"], task["review_round"]) == control_status(tmp_path, "start")
    assert ops_of(world.ctx).current_payload(review_id) is not None


def test_start_recovered_before_the_graph_started_starts(world: World) -> None:
    old = world.queue()
    review_id = world.submit_start(world.runner(old))
    run_and_die(world, old)  # 그래프를 시작하기 전에 죽음: thread가 없다
    assert world.runner(world.queue(later=LATER)).run_pending() == 1
    assert world.task(review_id)["status"] == "in_review"


# ---------------------------------------------------------------- ⑦ 회수된 start의 진입(25 v2 S1)과 그 틈의 웹 재개(25 S3)


def test_recovered_start_after_stage_review_wrote_in_review_enters_and_updates_fields(world: World,
                                                                                    tmp_path: Path) -> None:
    old = world.queue()
    review_id = world.submit_start(world.runner(old))
    run_and_die(world, old, die_at("review", nth=2))  # stage_review가 in_review를 쓴 뒤, review(interrupt) 전에 죽음
    before = world.task(review_id)
    assert before["status"] == "in_review" and ops_of(world.ctx).current_payload(review_id) is None
    with pytest.raises(service.ReviewNotPaused):  # 그 틈에 웹·CLI 재개는 끼어들지 못한다(payload 라운드가 없다)
        service.claim_resume(world.ctx, review_id)
    statuses: list[str] = []
    runner = world.runner(world.queue(later=LATER),
                          on_stage=lambda rid, _s: statuses.append(world.task(rid)["status"]))
    assert runner.run_pending() == 1
    after = world.task(review_id)
    assert statuses[0] == "processing"  # {in_review, processing} → processing 진입 뒤 돌았다
    # 결과 필드가 회수 없이 끝까지 돌린 것과 같다(_record_result가 지지 않았다)
    assert (after["status"], after["review_round"]) == control_status(tmp_path, "start")
    assert after["ontology_version"] is not None and after["failed_reason"] is None
    assert ops_of(world.ctx).current_payload(review_id) is not None


def test_recovered_start_does_not_start_when_entry_loses(world: World) -> None:
    old = world.queue()
    review_id = world.submit_start(world.runner(old))
    run_and_die(world, old, die_at("extract"))
    assert ops_of(world.ctx).transition_review_task(review_id, from_={"processing"}, to="failed",
                                                    failed_reason="다른 쪽이 끝냄")
    stages: list[str] = []
    assert world.runner(world.queue(later=LATER), on_stage=lambda _r, s: stages.append(s)).run_pending() == 1
    assert stages == [] and world.task(review_id)["status"] == "failed"
    assert jobs_of(ops_of(world.ctx), review_id)[-1]["status"] == "done"


# ---------------------------------------------------------------- B3-FIX-B: 회수된 작업이 다른 쪽의 processing을 가져가지 않는다


def thread_of(review_id: str) -> Any:
    return {"configurable": {"thread_id": review_id}}


def finished_without_done(world: World, queue: SqlJobQueue) -> Job:
    """옛 인스턴스가 작업 하나를 끝까지 돌려 결과·payload를 기록했지만 done을 쓰기 전에 죽었다('done() 쓰기 실패'와 같은 모양)."""
    job = queue.take(block=False)
    assert job is not None
    assert world.runner(queue).execute(world.graph, job) == "in_review"
    return job


def test_recovered_start_already_paused_does_not_take_a_web_approves_processing(world: World, tmp_path: Path) -> None:
    """db D1 재현(동기 모드): 첫 시도가 검토 대기까지 기록하고 done 전에 죽는다 → 재시작 뒤 회수보다 먼저 사용자가 승인한다
    (in_review → processing, 승인 작업 queued) → 먼저 넣은 회수된 start가 먼저 꺼내져도 진입하지 않고(settled) 그 processing을
    두며, 승인 작업이 이어 회수 없이 돌린 것과 같은 결과로 끝난다(I6: processing으로 바꾸는 쪽은 하나)."""
    old = world.queue()
    review_id = world.submit_start(world.runner(old))
    finished_without_done(world, old)
    new = world.queue(later=LATER)
    runner = world.runner(new)
    action_id = world.submit_approve(runner, review_id)
    assert world.task(review_id)["status"] == "processing"
    first = new.take(block=False)
    assert first is not None and (first.kind, first.attempt) == ("start", 2)
    stages: list[str] = []
    assert world.runner(new, on_stage=lambda _r, s: stages.append(s)).execute(world.graph, first) == SETTLED
    assert stages == [] and world.task(review_id)["status"] == "processing"  # 승인이 잡은 processing 그대로
    new.done(first)
    assert runner.run_pending() == 1
    task, action = world.task(review_id), ops_of(world.ctx).get_action(action_id)
    assert (task["status"], task["review_round"]) == control_status(tmp_path, "approve")
    assert action is not None and action["status"] == "done" and action["result"]["review_status"] == task["status"]
    assert [(r["kind"], r["status"]) for r in jobs_of(ops_of(world.ctx), review_id)] == [("start", "done"),
                                                                                         ("approve", "done")]


def test_recovered_start_that_settles_calls_the_review_listener(world: World) -> None:
    """KAN-88: 첫 시도가 검토 대기까지 기록하고 done 전에 죽은 start를 재시작 뒤 맞추면(settled, 그래프는 다시 돌지 않는다)
    정상 완료처럼 검토 대기 알림(subscribe_review)을 부른다. 제안 자동 요청이 재시작 때문에 빠지지 않게 한다."""
    old = world.queue()
    review_id = world.submit_start(world.runner(old))
    finished_without_done(world, old)
    stages: list[str] = []
    runner = world.runner(world.queue(later=LATER), on_stage=lambda _r, s: stages.append(s))
    seen: list[str] = []
    runner.subscribe_review(seen.append)
    assert runner.run_pending() == 1
    assert stages == []  # 회수된 start는 settle이었다(그래프를 다시 돌리지 않았다)
    assert seen == [review_id] and world.task(review_id)["status"] == "in_review"


def test_recovered_start_paused_before_its_payload_was_recorded_fills_it_without_rerunning(
        world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """25 보완: 첫 시도가 interrupt에서 멈춘 뒤 record_payload 전에 죽었다(그 라운드 payload·결과 필드가 없다). 회수된 start는
    그래프를 다시 돌리지 않고 체크포인트의 interrupt 값으로 payload를 기록하고 결과 필드를 맞춘다(방법 A). 그 뒤 CLI 재개가 된다."""
    ops = ops_of(world.ctx)
    old = world.queue()
    review_id = world.submit_start(world.runner(old))

    def die(*_a: Any, **_k: Any) -> None:
        raise LeaseLost("프로세스가 죽음(record_payload 앞)")

    monkeypatch.setattr(ops, "record_payload", die)
    job = old.take(block=False)
    assert job is not None and world.runner(old).execute(world.graph, job) == ABANDONED
    monkeypatch.undo()
    assert world.graph.get_state(thread_of(review_id)).interrupts
    assert world.task(review_id)["status"] == "in_review" and ops.current_payload(review_id) is None
    with pytest.raises(service.ReviewNotPaused):
        service.claim_resume(world.ctx, review_id)
    stages: list[str] = []
    assert world.runner(world.queue(later=LATER), on_stage=lambda _r, s: stages.append(s)).run_pending() == 1
    assert stages == []  # 그래프를 다시 돌리지 않았다
    task = world.task(review_id)
    assert (task["status"], task["review_round"]) == control_status(tmp_path, "start")
    payload = ops.current_payload(review_id)
    assert payload is not None and payload["review_round"] == 1 and task["queue_group"] is not None
    service.claim_resume(world.ctx, review_id)  # 이제 그 라운드를 재개할 수 있다


def test_recovered_start_does_not_enter_when_a_later_live_job_owns_the_review(world: World) -> None:
    """회수된 작업은 같은 검토 건에 자기보다 나중에 넣은 살아 있는 작업이 있으면 진입하지 않는다(그 작업이 다음 단계를 쥔다).
    표본: 첫 시도가 실패를 기록한 뒤 done 전에 죽음 → 사용자가 웹에서 다시 처리(failed → processing, retry queued) → 재시작."""
    ops = ops_of(world.ctx)
    old = world.queue()
    review_id = world.submit_start(world.runner(old))
    run_and_die(world, old, die_at("extract"))
    assert ops.transition_review_task(review_id, from_={"processing"}, to="failed", failed_reason="첫 시도 실패")
    new = world.queue(later=LATER)
    runner = world.runner(new)
    with runner.slot() as submit:
        service.claim_review(world.ctx, review_id, from_={"failed"})
        submit(Job(review_id, "retry"))
    first = new.take(block=False)
    assert first is not None and (first.kind, first.attempt) == ("start", 2)
    stages: list[str] = []
    assert world.runner(new, on_stage=lambda _r, s: stages.append(s)).execute(world.graph, first) == SKIPPED
    assert stages == [] and world.task(review_id)["status"] == "processing"
    new.done(first)
    assert runner.run_pending() == 1 and world.task(review_id)["status"] == "in_review"
    assert [(r["kind"], r["status"]) for r in jobs_of(ops, review_id)] == [("start", "done"), ("retry", "done")]


def test_recovered_retry_on_a_paused_thread_settles_its_own_processing_to_in_review(world: World,
                                                                                    tmp_path: Path) -> None:
    """25 B3-FIX-B 확인 D1 재현: 그래프가 검토 대기로 멈춘 뒤 기록이 실패해 failed가 된 건을 다시 처리한다(failed → processing,
    retry queued). 첫 꺼냄을 포기해 다시 꺼낸 retry는 settle이고, 넣을 때 잡은 자기 processing을 in_review(결과 필드)로 되돌린다.
    살아 있는 작업 없이 processing이 남지 않는다(검사 12 깨끗)."""
    ops = ops_of(world.ctx)
    first = world.runner(world.queue())
    review_id = world.submit_start(first)
    assert first.run_pending() == 1 and world.task(review_id)["status"] == "in_review"
    assert ops.transition_review_task(review_id, from_={"in_review"}, to="failed", failed_reason="멈춘 뒤 기록 실패")
    queue = world.queue()
    runner = world.runner(queue)
    with runner.slot() as submit:
        service.claim_review(world.ctx, review_id, from_={"failed"})
        submit(Job(review_id, "retry"))
    job = queue.take(block=False)
    assert job is not None and job.attempt == 1
    queue.done(job, abandoned=True)  # 첫 펜스의 시간 조건에서 LeaseLost(포기)에 해당
    again = queue.take(block=False)
    assert again is not None and (again.kind, again.attempt) == ("retry", 2)
    stages: list[str] = []
    assert world.runner(queue, on_stage=lambda _r, s: stages.append(s)).execute(world.graph, again) == SETTLED
    queue.done(again)
    assert stages == []  # 그래프를 다시 돌리지 않았다
    task = world.task(review_id)
    assert (task["status"], task["review_round"]) == control_status(tmp_path, "start")
    assert task["failed_reason"] is None and task["ontology_version"] is not None
    assert [(r["kind"], r["status"]) for r in jobs_of(ops, review_id)] == [("start", "done"), ("retry", "done")]
    audit = SqlJobAudit(ops, job_settings(), wall=world.clock.wall)
    assert service.audit_processing(ops, audit) == []
    service.claim_resume(world.ctx, review_id)  # 그 라운드를 재개할 수 있다


def test_recovered_paused_start_leaves_a_web_resume_claim_in_the_insert_gap(world: World) -> None:
    """settle의 진입은 진행 중인 다른 api_action이 있으면 하지 않는다: 웹 재개는 api_action과 processing 진입을 한 트랜잭션에
    쓰고 작업 행은 다음 트랜잭션에 쓴다(G22 넣기 틈). 그 틈에 회수된 start가 그 processing을 in_review로 되돌리면 안 된다."""
    ops = ops_of(world.ctx)
    old = world.queue()
    review_id = world.submit_start(world.runner(old))
    finished_without_done(world, old)
    ops.create_action(action_id=f"{review_id}-r1", review_id=review_id, review_round=1, kind="approve",
                      request={"action": "approve", "reviewer": "kim"}, claim=RESUME_FROM)  # 작업 행은 아직 없다
    new = world.queue(later=LATER)
    first = new.take(block=False)
    assert first is not None and (first.kind, first.attempt) == ("start", 2)
    assert world.runner(new).execute(world.graph, first) == SETTLED
    assert world.task(review_id)["status"] == "processing"  # 웹 재개가 잡은 processing 그대로
    action = ops.get_action(f"{review_id}-r1")
    assert action is not None and action["status"] == "queued"


def test_skipped_recovered_resume_job_fails_its_action_at_once(world: World) -> None:
    """25 사소 S1: 회수된 재개 작업이 진입하지 않으면(나중에 넣은 살아 있는 작업이 쥠) 그 api_action을 바로 failed로 쓴다
    (A-16 대기가 시한까지 기다리지 않고, 시작 정리·검사 13까지 진행 중으로 남지 않는다)."""
    ops = ops_of(world.ctx)
    old = world.queue()
    runner = world.runner(old)
    review_id = world.submit_start(runner)
    runner.run_pending()
    action_id = world.submit_approve(runner, review_id)
    run_and_die(world, old)  # 승인 작업을 꺼낸 뒤 바로 죽음
    assert ops.transition_review_task(review_id, from_={"processing"}, to="failed", failed_reason="다른 쪽이 끝냄")
    new = world.queue(later=LATER)
    later_runner = world.runner(new)
    with later_runner.slot() as submit:
        service.claim_review(world.ctx, review_id, from_={"failed"})
        submit(Job(review_id, "retry"))
    first = new.take(block=False)
    assert first is not None and (first.kind, first.attempt) == ("approve", 2)
    assert world.runner(new).execute(world.graph, first) == SKIPPED
    new.done(first)
    action = ops.get_action(action_id)
    assert action is not None and (action["status"], action["error"]) == ("failed", RECOVERY_SKIPPED)
    assert world.task(review_id)["status"] == "processing"  # retry가 쥔 processing 그대로
    assert later_runner.run_pending() == 1 and world.task(review_id)["status"] == "in_review"


def test_fence_db_error_before_the_failure_record_still_records_failed(ctx: RegistryContext,
                                                                        spies: list[str]) -> None:
    """db R1: 노드 예외 뒤 실패 기록 앞 펜스에서 DB 소유 확인 자체가 실패해도(연결 끊김) LeaseLost가 아니라 시간 조건으로 판정해
    _record_failed까지 간다(검토 건이 processing으로 남고 작업 행만 done이 되지 않게)."""
    from sqlalchemy.exc import OperationalError

    holder: dict[str, SqlJobQueue] = {}

    def normalize(_state: Any, runtime: Any) -> dict[str, Any]:
        def broken(_job: Job) -> bool:
            raise OperationalError("SELECT job_id FROM job", {}, ConnectionError("연결 끊김"))

        holder["queue"]._owns = broken  # type: ignore[method-assign]
        raise ConnectionError("운영 DB 연결 끊김")

    world = world_of(ctx, {"normalize": normalize})
    holder["queue"] = queue = world.queue()
    runner = world.runner(queue)
    review_id = world.submit_start(runner)
    assert runner.run_pending() == 1
    task = world.task(review_id)
    assert task["status"] == "failed" and "ConnectionError" in (task["failed_reason"] or "")
    assert "_record_failed" in spies
    assert [r["status"] for r in jobs_of(ops_of(world.ctx), review_id)] == ["done"]


def test_old_proposal_worker_does_not_overwrite_a_new_requests_run(world: World) -> None:
    """25 R1: 옛 작업자가 생성하는 사이 다른 인스턴스가 회수해 failed(server_restarted)로 만들고 사용자가 다시 요청해 새 실행이
    running이 됐다. 깨어난 옛 작업자는 결과 전이 앞의 펜스에 져 아무것도 쓰지 않는다(새 실행의 running이 그대로)."""
    ops = ops_of(world.ctx)
    store = SqlProposalStore(ops)
    review_id = world.upload()
    record, _ = store.request(proposal_id=new_ulid(), proposal_key=f"{review_id}|r1|0.3.0|1", review_id=review_id,
                              doc_id=world.task(review_id)["doc_id"], review_round=1, base_version="0.3.0",
                              prompt_version="1", requested_by="kim")
    pid = record.proposal_id

    def generate(_record: ProposalRecord) -> GenerateResult:
        recovered = Runner(world.ctx, lambda: nullcontext(world.graph), max_queue=10, sync=True,
                           queue=world.queue(later=LATER), proposals=fake_proposals(ops))
        assert recovered.run_pending() == 1  # 회수 → failed(server_restarted)
        assert store.transition(pid, from_={"failed"}, to="queued")  # 사용자가 다시 요청(A-17)
        assert store.transition(pid, from_={"queued"}, to="running")  # 새 실행이 시작됨
        return GenerateResult(status="draft", draft={"classes": []}, check_result={}, llm_output=None, new_codes=(),
                              target_class=None, trace_id="old-run")

    old = world.queue()
    put(old, Job(review_id, "propose", proposal_id=pid))
    runner = Runner(world.ctx, lambda: nullcontext(world.graph), max_queue=10, sync=True, queue=old,
                    proposals=fake_proposals(ops, generate=generate))
    job = old.take(block=False)
    assert job is not None and runner.execute(None, job) == ABANDONED
    old.done(job, abandoned=True)
    after = store.get(pid)
    assert after is not None and after.status == "running" and after.trace_id is None


# ---------------------------------------------------------------- ④ LeaseLost는 포기(25 D3)


@pytest.fixture
def spies(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """실패 기록 셋(_record_failed·_record_failure·update_action(failed))이 불렸는지 남긴다(동작은 그대로)."""
    calls: list[str] = []
    real_failed, real_failure = service._record_failed, Runner._record_failure

    def record_failed(*args: Any, **kwargs: Any) -> None:
        calls.append("_record_failed")
        real_failed(*args, **kwargs)

    def record_failure(ops: Any, job: Job, reason: str) -> None:
        calls.append("_record_failure")
        real_failure(ops, job, reason)

    monkeypatch.setattr(service, "_record_failed", record_failed)
    monkeypatch.setattr(Runner, "_record_failure", staticmethod(record_failure))
    real_update = SqlOpsRepo.update_action

    def update_action(self: SqlOpsRepo, action_id: str, **fields: Any) -> None:
        if fields.get("status") == "failed":
            calls.append("update_action(failed)")
        real_update(self, action_id, **fields)

    monkeypatch.setattr(SqlOpsRepo, "update_action", update_action)
    return calls


def fence_count(tmp_path: Path) -> int:
    """start 작업 하나가 부르는 펜스 수(첫 쓰기 앞 1 + 노드마다 + payload 앞 + 결과 앞 + 결과 뒤 쓰기 앞)."""
    world = world_of(make_ctx(tmp_path / "count.sqlite"))
    queue = Hooked(world.queue())
    runner = world.runner(queue)
    world.submit_start(runner)
    runner.run_pending()
    ops_of(world.ctx).close()
    return queue.calls


@pytest.mark.parametrize("where", ["first_write", "first_node", "middle_node", "before_payload", "before_result",
                                   "after_result"])
def test_old_worker_abandons_and_writes_nothing_after_takeover(world: World, tmp_path: Path, spies: list[str],
                                                               where: str) -> None:
    """옛 작업자가 펜스 지점에서 멈춘 사이 새 인스턴스가 회수해 끝까지 돌린다 → 옛 작업자는 다음 노드를 돌지 않고, 검토 건
    status·payload·작업 행이 새 작업자의 값 그대로이며 실패 기록이 불리지 않는다."""
    total = fence_count(tmp_path)
    k = {"first_write": 1, "first_node": 2, "middle_node": 5, "before_payload": total - 2, "before_result": total - 1,
         "after_result": total}[where]
    new_runner_holder: list[Runner] = []
    old_stages: list[str] = []

    def takeover() -> None:
        new_runner_holder.append(world.runner(world.queue(later=LATER)))
        assert new_runner_holder[0].run_pending() == 1

    old = Hooked(world.queue(), {k: takeover})
    runner = world.runner(old, on_stage=lambda _r, s: old_stages.append(s))
    review_id = world.submit_start(runner)
    assert runner.run_pending() == 1  # 포기 → done(abandoned=True)는 펜스에 져서 아무것도 하지 않는다
    task = world.task(review_id)
    assert (task["status"], task["review_round"]) == control_status(tmp_path, "start")
    assert ops_of(world.ctx).current_payload(review_id) is not None
    rows = jobs_of(ops_of(world.ctx), review_id)
    new_queue = new_runner_holder[0].queue
    assert [(r["status"], r["attempts"], r["claimed_by"]) for r in rows] == [("done", 2, new_queue.claimed_by)]
    assert spies == []
    assert old.calls == k  # 옛 작업자는 그 펜스 뒤로 나아가지 않았다


def test_old_worker_of_a_resume_job_leaves_the_new_owners_action(world: World, spies: list[str]) -> None:
    first = world.runner(world.queue())
    review_id = world.submit_start(first)
    first.run_pending()
    action_id = world.submit_approve(first, review_id)

    def takeover() -> None:
        assert world.runner(world.queue(later=LATER)).run_pending() == 1

    old = Hooked(world.queue(), {1: takeover})  # 첫 쓰기(api_action running) 앞
    assert world.runner(old).run_pending() == 1
    action = ops_of(world.ctx).get_action(action_id)
    assert action is not None and action["status"] == "done" and action["error"] is None
    assert world.task(review_id)["status"] == action["result"]["review_status"]
    assert spies == []


def test_worker_with_a_lost_lease_and_a_generic_error_abandons(ctx: RegistryContext, spies: list[str],
                                                              caplog: pytest.LogCaptureFixture) -> None:
    """25 v2 D2: 회수된 뒤 옛 작업자의 노드가 ConnectionError로 끝나도 새 소유자의 값을 덮지 않는다. 원래 예외는 로그에만."""
    state: dict[str, Any] = {"first": True, "world": None}

    def normalize(node_state: Any, runtime: Any) -> dict[str, Any]:
        if state["first"]:
            state["first"] = False
            world_: World = state["world"]
            assert world_.runner(world_.queue(later=LATER)).run_pending() == 1  # 이 노드를 도는 사이 회수됐다
            raise ConnectionError("운영 DB 연결 끊김")
        return NODES["normalize"](node_state, runtime)

    world = world_of(ctx, {"normalize": normalize})
    state["world"] = world
    runner = world.runner(world.queue())
    review_id = world.submit_start(runner)
    with caplog.at_level(logging.WARNING):
        assert runner.run_pending() == 1
    task = world.task(review_id)
    assert task["status"] == "in_review" and task["failed_reason"] is None
    assert [r["status"] for r in jobs_of(ops_of(world.ctx), review_id)] == ["done"]
    assert spies == []
    assert "ConnectionError" in caplog.text and "포기" in caplog.text


def test_abandon_requeues_and_the_same_instance_takes_it_again(world: World) -> None:
    """절전 뒤 깨어난 같은 인스턴스(G25 ①): 시간 조건으로 LeaseLost → done(abandoned=True)로 queued → 다시 꺼내 retry로 잇는다."""
    queue = world.queue()
    stages: list[str] = []

    def sleep_once(_rid: str, name: str) -> None:
        stages.append(name)
        if name == "extract" and stages.count("extract") == 1:
            world.clock.advance(queue.fence_seconds)  # 절전: 다음 펜스가 시간 조건으로 진다

    runner = world.runner(queue, on_stage=sleep_once)
    review_id = world.submit_start(runner)
    assert runner.run_pending() == 2  # 포기 한 번 + 다시 꺼내 끝까지
    assert world.task(review_id)["status"] == "in_review"
    assert [(r["status"], r["attempts"]) for r in jobs_of(ops_of(world.ctx), review_id)] == [("done", 2)]


def test_job_that_could_not_record_its_failure_is_taken_again(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """운영 DB 장애로 첫 쓰기(api_action running)도 그 실패 기록(processing → failed)도 실패했다. 아무 결과도 쓰지 못한 작업의
    작업 행을 done으로 끝내면 검토 건은 processing, api_action은 queued로 남고 누구도 다시 꺼내지 않는다. 다시 꺼내 이어야 한다."""
    from sqlalchemy.exc import OperationalError

    ops = ops_of(world.ctx)
    runner = world.runner(world.queue())
    review_id = world.submit_start(runner)
    runner.run_pending()
    action_id = world.submit_approve(runner, review_id)
    real_update, real_transition = ops.update_action, ops.transition_review_task
    down = {"running": 1, "failed": 1}

    def update_action(aid: str, **fields: Any) -> None:
        if fields.get("status") == "running" and down["running"]:
            down["running"] -= 1
            raise OperationalError("UPDATE api_action", {}, ConnectionError("운영 DB 장애"))
        real_update(aid, **fields)

    def transition(rid: str, **fields: Any) -> bool:
        if fields.get("to") == "failed" and down["failed"]:
            down["failed"] -= 1
            raise OperationalError("UPDATE review_task", {}, ConnectionError("운영 DB 장애"))
        return real_transition(rid, **fields)

    monkeypatch.setattr(ops, "update_action", update_action)
    monkeypatch.setattr(ops, "transition_review_task", transition)
    runner.run_pending()
    action = ops.get_action(action_id)
    assert action is not None and action["status"] == "done"
    assert world.task(review_id)["status"] == action["result"]["review_status"]


# ---------------------------------------------------------------- 회수된 제안 작업(G25 ④)


def test_recovered_propose_job_is_failed_not_rerun(world: World) -> None:
    ops = ops_of(world.ctx)
    store = SqlProposalStore(ops)
    review_id = world.upload()
    task = world.task(review_id)
    record, _ = store.request(proposal_id=new_ulid(), proposal_key=f"{review_id}|r1|0.3.0|1", review_id=review_id,
                              doc_id=task["doc_id"], review_round=1, base_version="0.3.0", prompt_version="1",
                              requested_by="kim")
    old = world.queue()
    put(old, Job(review_id, "propose", proposal_id=record.proposal_id))
    assert old.take(block=False) is not None
    assert store.transition(record.proposal_id, from_={"queued"}, to="running")  # 옛 작업자가 running으로 바꾼 뒤 죽음
    generated: list[str] = []
    new = Runner(world.ctx, lambda: nullcontext(world.graph), max_queue=10, sync=True, queue=world.queue(later=LATER),
                 proposals=fake_proposals(ops, generate=lambda r: generated.append(r.proposal_id)))  # type: ignore[arg-type]
    assert new.run_pending() == 1
    after = store.get(record.proposal_id)
    assert after is not None and (after.status, after.error_code) == ("failed", "server_restarted")
    assert generated == []


# ---------------------------------------------------------------- ⑧ 넣기 틈(G22)과 ⑤ 시작 정리(G26)


def test_insert_gap_is_reported_by_check12_and_cleaned_at_start(world: World) -> None:
    """두 커밋 사이에서 프로세스가 죽음: 진입(트랜잭션 1)은 됐고 작업 행(트랜잭션 2)은 없다."""
    ops = ops_of(world.ctx)
    started = world.upload()
    service.claim_review(world.ctx, started, from_={"uploaded"})  # 처리 시작 진입만
    runner = world.runner(world.queue())
    resumed = world.submit_start(runner)
    runner.run_pending()
    ops.create_action(action_id=f"{resumed}-r1", review_id=resumed, review_round=1, kind="approve",
                      request={"action": "approve", "reviewer": "kim"}, claim=RESUME_FROM)  # 재개 진입 + queued 작업
    store = SqlProposalStore(ops)
    record, _ = store.request(proposal_id=new_ulid(), proposal_key="k", review_id=resumed,
                              doc_id=world.task(resumed)["doc_id"], review_round=1, base_version="0.3.0",
                              prompt_version="1", requested_by="kim")  # 제안 요청만
    audit = SqlJobAudit(ops, job_settings(), wall=world.clock.wall)
    idle = {r["review_id"] for r in service.audit_processing(ops, audit)}
    assert idle == {started, resumed}  # api_action이 queued여도 작업 행이 없으면 보고한다
    backend = SimpleNamespace(ctx=world.ctx, proposals=fake_proposals(ops))
    clean_up_at_start(backend, world.queue())  # type: ignore[arg-type]
    proposal = store.get(record.proposal_id)
    assert proposal is not None and (proposal.status, proposal.error_code) == ("failed", "server_restarted")
    action = ops.get_action(f"{resumed}-r1")
    assert action is not None and action["status"] == "failed"
    assert world.task(started)["status"] == "processing"  # processing은 보고만(검사 12, retry --from-processing)


def test_memory_queue_start_cleanup_still_fails_all_in_flight(world: World) -> None:
    from registry.jobs import MemoryJobQueue

    ops = ops_of(world.ctx)
    store = SqlProposalStore(ops)
    review_id = world.upload()
    record, _ = store.request(proposal_id=new_ulid(), proposal_key="k", review_id=review_id,
                              doc_id=world.task(review_id)["doc_id"], review_round=1, base_version="0.3.0",
                              prompt_version="1", requested_by="kim")
    clean_up_at_start(SimpleNamespace(ctx=world.ctx, proposals=fake_proposals(ops)), MemoryJobQueue(1))  # type: ignore[arg-type]
    after = store.get(record.proposal_id)
    assert after is not None and after.status == "failed"


def test_lifespan_with_durable_queue_keeps_live_jobs_and_fails_orphans(monkeypatch: pytest.MonkeyPatch) -> None:
    """25 D2: 영속 큐면 fail_stale 대신 작업 행이 없는 제안·api_action만 failed. 작업 행이 있는 queued 제안은 그대로 다음
    꺼내기에서 돈다(작업 스레드 모드)."""
    settings = load_settings(environ={**TEST_ENV, "REGISTRY_BACKEND": "gold"}, dotenv_path=None)
    base = build_backend(settings)
    ops = base.ctx.ops
    assert isinstance(ops, SqlOpsRepo)
    ran = threading.Event()

    def generate(record: ProposalRecord) -> Any:
        ran.set()
        raise GenerateFailed("llm_error", "가짜")

    proposals = ProposalDeps(store=base.proposals.store, history=base.proposals.history, generate=generate)
    clock = Clock()
    backend = dataclasses.replace(  # 닫기는 테스트가 단언한 뒤에 한다(데모 조립의 close는 임시 폴더를 지운다)
        base, proposals=proposals, close=lambda: None,
        make_queue=lambda n: make_queue(ops, clock, max_queue=n), jobs=SqlJobAudit(ops, job_settings()))
    store = base.proposals.store
    rows: dict[str, str] = {}
    for name in ("live", "orphan"):
        review_id, _ = service.register_document(base.ctx, SPEC_03, status="in_review")
        task = ops.get_review_task(review_id)
        assert task is not None
        record, _ = store.request(proposal_id=new_ulid(), proposal_key=f"{review_id}|r1", review_id=review_id,
                                  doc_id=task["doc_id"], review_round=1, base_version="0.3.0", prompt_version="1",
                                  requested_by="kim")
        rows[name] = record.proposal_id
        if name == "live":
            put(make_queue(ops, clock), Job(review_id, "propose", proposal_id=record.proposal_id))
    orphan_action = f"{rows['orphan']}-a"
    ops.create_action(action_id=orphan_action, review_id=store.get(rows["orphan"]).review_id,  # type: ignore[union-attr]
                      review_round=1, kind="approve", request={"action": "approve", "reviewer": "kim"})
    monkeypatch.setattr(app_module, "get_settings", lambda: settings)
    monkeypatch.setattr(app_module, "build_backend", lambda _settings, **_kw: backend)
    app = app_module.create_app()
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert app.state.services.runner.queue.durable is True
        assert ran.wait(FAIL_AFTER)  # 작업 행이 있는 제안이 돌았다
    live, orphan = store.get(rows["live"]), store.get(rows["orphan"])
    assert live is not None and (live.status, live.error_code) == ("failed", "llm_error")  # 실행기가 돌린 결과
    assert orphan is not None and (orphan.status, orphan.error_code) == ("failed", "server_restarted")
    action = ops.get_action(orphan_action)
    assert action is not None and action["status"] == "failed"
    base.close()


def test_runner_uses_memory_queue_by_default(ctx: RegistryContext) -> None:
    runner = Runner(ctx, lambda: nullcontext(None), max_queue=3, proposals=fake_proposals(ctx.ops), sync=True)  # type: ignore[arg-type, return-value]
    assert runner.queue.durable is False
