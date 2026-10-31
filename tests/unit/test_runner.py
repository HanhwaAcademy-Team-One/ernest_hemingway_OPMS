"""웹 실행기(PRD 9.2절, Step 10 할 일 2). 동기 모드로 작업 순서를 테스트가 정한다. 작업 스레드 모드는 close()로 끝을 기다린다."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.api.runner import Job, QueueFull, Runner, action_result, returned_issues
from registry.config import PROJECT_ROOT, load_settings
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.service import Graph
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV, part_no_format

SPEC_03 = PROJECT_ROOT / "data" / "specs" / "spec_03_bom_sts.txt"


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[RegistryContext]:
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    ontology = FileOntologySource(PROJECT_ROOT / "ontology")
    ops = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield RegistryContext(settings=settings, ontology=ontology, ops=ops, parsers=build_parsers(settings.upload),
                          products=InMemoryProductRepo.from_seed(ontology.compiled, PROJECT_ROOT / "data" / "seed",
                                                                 fmt=part_no_format()),
                          llm=GoldLLM.from_file(PROJECT_ROOT / "data" / "gold" / "spec_03_bom_sts.llm.json"),
                          llm_budget=CallBudget(settings.llm.max_calls_per_invocation))
    ops.close()


def graph_factory(overrides: dict[str, Any] | None = None) -> Callable[[], AbstractContextManager[Graph]]:
    graph = build_graph(overrides).compile(checkpointer=InMemorySaver())
    return lambda: nullcontext(graph)


def upload(ctx: RegistryContext) -> str:
    review_id, _ = service.register_document(ctx, SPEC_03, status="uploaded")
    return review_id


def task(ctx: RegistryContext, review_id: str) -> dict[str, Any]:
    assert ctx.ops is not None
    found = ctx.ops.get_review_task(review_id)
    assert found is not None
    return dict(found)


def test_sync_runner_records_stages_and_stops_in_review(ctx: RegistryContext) -> None:
    seen: list[str] = []
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True, on_stage=lambda _rid, stage: seen.append(stage))
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    assert task(ctx, review_id)["status"] == "processing" and runner.pending == 1  # 넣는 순간 processing, 아직 돌지 않음
    assert runner.run_pending() == 1
    after = task(ctx, review_id)
    assert after["status"] == "in_review" and after["current_stage"] == "review" and runner.pending == 0
    assert seen[:3] == ["parse", "map_class", "extract"] and "validate" in seen and seen[-1] == "review"
    runner.close()


def test_queue_full_and_unused_slot_is_released(ctx: RegistryContext) -> None:
    runner = Runner(ctx, graph_factory(), max_queue=1, sync=True)
    first = upload(ctx)
    with runner.slot() as submit:
        submit(Job(first, "start"))
    with pytest.raises(QueueFull):
        with runner.slot():
            pass
    runner.run_pending()
    with pytest.raises(ValueError):  # 자리를 잡은 뒤 넣기 전에 실패하면 자리를 돌려준다
        with runner.slot():
            raise ValueError("운영 DB 쓰기 실패")
    assert runner.pending == 0
    with runner.slot() as submit:
        submit(Job(upload(ctx), "start"))
    assert runner.pending == 1
    runner.close()


def test_resume_action_done_and_reject_keeps_discarded_drafts(ctx: RegistryContext) -> None:
    assert ctx.ops is not None
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True)
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    runner.run_pending()
    ctx.ops.save_draft_edits(review_id, 1, {"material": "SUS304"}, "kim")
    action_id = f"{review_id}-r1"
    decision = {"action": "reject", "reviewer": "kim", "review_round": 1, "reject_reason": "OTHER"}
    ctx.ops.create_action(action_id=action_id, review_id=review_id, review_round=1, kind="reject", request=decision)
    with runner.slot() as submit:
        submit(Job(review_id, "reject", action_id, decision))
    assert ctx.ops.get_action(action_id)["status"] == "queued"
    runner.run_pending()
    action = ctx.ops.get_action(action_id)
    assert action is not None and action["status"] == "done" and action["error"] is None
    assert action["result"] == {"review_status": "rejected", "review_round": 1, "part_no": None, "returned_issues": []}
    assert ctx.ops.list_draft_edits(review_id) == {}
    assert ctx.ops.list_review_actions(review_id)[0]["payload"]["discarded_edits"] == {"material": "SUS304"}
    runner.close()


def test_failure_marks_failed_with_stage_then_retry_continues(ctx: RegistryContext) -> None:
    calls = {"n": 0}

    def flaky_dedupe(state: dict[str, Any]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("일부러 실패")
        return {"duplicates": [], "issues_by_stage": {"dedupe": []}}

    runner = Runner(ctx, graph_factory({"dedupe": flaky_dedupe}), max_queue=5, sync=True)
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    runner.run_pending()
    failed = task(ctx, review_id)
    assert failed["status"] == "failed" and failed["current_stage"] == "dedupe" and "일부러 실패" in failed["failed_reason"]
    with runner.slot() as submit:
        submit(Job(review_id, "retry"))
    runner.run_pending()
    assert task(ctx, review_id)["status"] == "in_review" and calls["n"] == 2  # 실패한 노드부터 다시


def test_failed_resume_marks_action_failed(ctx: RegistryContext) -> None:
    assert ctx.ops is not None
    runner = Runner(ctx, graph_factory(), max_queue=5, sync=True)
    review_id = upload(ctx)
    action_id = f"{review_id}-r1"
    decision = {"action": "approve", "reviewer": "kim"}
    ctx.ops.create_action(action_id=action_id, review_id=review_id, review_round=1, kind="approve", request=decision)
    with runner.slot() as submit:  # 그래프를 시작하지 않은 검토 건에 재개를 넣으면(잘못된 순서) 작업이 실패로 남는다
        submit(Job(review_id, "approve", action_id, decision))
    runner.run_pending()
    action = ctx.ops.get_action(action_id)
    assert action is not None and action["status"] == "failed" and action["error"]
    assert task(ctx, review_id)["status"] == "failed"


def test_thread_runner_drains_on_close(ctx: RegistryContext) -> None:
    runner = Runner(ctx, graph_factory(), max_queue=5)
    runner.start()
    review_id = upload(ctx)
    with runner.slot() as submit:
        submit(Job(review_id, "start"))
    runner.close()  # 남은 작업을 마저 돌리고 스레드를 닫는다
    assert task(ctx, review_id)["status"] == "in_review"
    with pytest.raises(RuntimeError):
        with runner.slot():
            pass


def test_returned_issues_are_feedback_only() -> None:
    payload = {"review_round": 3, "issues": [
        {"code": "duplicate_unresolved", "stage": "reserve"}, {"code": "missing_required", "stage": "validate"}]}
    assert [i["code"] for i in returned_issues(payload)] == ["duplicate_unresolved"]
    result = service.RunResult(review_id="R", review_no="rv-1", status="in_review", payload=payload, state={})
    assert action_result(result)["review_round"] == 3
