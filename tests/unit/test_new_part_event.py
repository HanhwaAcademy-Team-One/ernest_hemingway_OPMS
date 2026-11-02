"""신규 품번 사건(new_part_event, CR-004 D4·D22): register가 신규 등록 커밋일 때만 등록 순서 7과 함께 남기고, reconcile --apply도
같은 함수로 다시 쓴다. 범위는 :Part에 저장하는 RegisterRequest와 같다. InMemoryProductRepo + 메모리 운영 DB, Neo4j·LLM 없이."""

from __future__ import annotations

import dataclasses
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime
from sqlalchemy import delete, select

from registry import service
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.nodes.register import build_request, new_part_scope, register
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import NewPartEventRow, SqlOpsRepo
from registry.stores.registry_audit import InMemoryRegistryAudit
from tests import scenarios as sc
from tests.conftest import SAMPLE_SPEC
from tests.fakes import proposal_deps
from tests.ontology_util import BASE


def new_part_events(ops: Any) -> list[dict[str, Any]]:
    assert isinstance(ops, SqlOpsRepo)
    with ops.read_session() as s:
        return [{"review_id": r.review_id, "part_no": r.part_no, "class_code": r.class_code,
                 "family_root": r.family_root, "blocking_key": r.blocking_key,
                 "ontology_version": r.ontology_version} for r in s.scalars(select(NewPartEventRow))]


class Runs:
    def __init__(self, ctx: RegistryContext, **overrides: Any) -> None:
        self.ctx = ctx
        self.graph = build_graph(overrides).compile(checkpointer=InMemorySaver())

    def start(self) -> str:
        return service.start_run(self.graph, self.ctx, SAMPLE_SPEC).review_id

    def resume(self, review_id: str, action: str, **fields: Any) -> service.RunResult:
        return service.resume_run(self.graph, self.ctx, review_id, {"action": action, "reviewer": "kim", **fields})

    def state(self, review_id: str) -> dict[str, Any]:
        return dict(self.graph.get_state({"configurable": {"thread_id": review_id}}).values)


def test_committed_new_part_writes_one_event_with_the_register_request_scope(clean_ctx: RegistryContext) -> None:
    runs = Runs(clean_ctx)
    review_id = runs.start()
    result = runs.resume(review_id, "approve")
    assert result.status == "registered"
    state = runs.state(review_id)
    request = build_request(state, clean_ctx, BASE)  # type: ignore[arg-type]
    assert new_part_events(clean_ctx.ops) == [{
        "review_id": review_id, "part_no": result.state["part_no"], "class_code": state["class_code"],
        "family_root": BASE.family_root(state["class_code"]), "blocking_key": request.blocking_key,
        "ontology_version": state["ontology_version"]}]
    assert request.blocking_key == "Bolt|threadSize=M8"


def test_link_writes_no_event(clean_ctx: RegistryContext) -> None:
    runs = Runs(clean_ctx)
    b, a = runs.start(), runs.start()
    part_no = runs.resume(a, "approve").state["part_no"]
    result = runs.resume(b, "approve", link_to=part_no)
    assert result.status == "registered" and result.state["part_no"] == part_no
    assert [e["review_id"] for e in new_part_events(clean_ctx.ops)] == [a]  # 연결(b)은 사건이 없다
    assert new_part_scope(runs.state(b), BASE) is None  # type: ignore[arg-type]


def test_dry_run_rolled_back_and_stale_write_no_event(clean_ctx: RegistryContext) -> None:
    dry = Runs(dataclasses.replace(clean_ctx, register_mode="dry_run"))
    assert dry.resume(dry.start(), "approve").state["register_outcome"] == "dry_run"
    rolled = Runs(clean_ctx, register=sc.register_revalidates("widthAcrossFlats"))
    assert rolled.resume(rolled.start(), "approve").state["register_outcome"] == "rolled_back"
    assert new_part_events(clean_ctx.ops) == []
    stale = Runs(clean_ctx)
    b, a = stale.start(), stale.start()
    stale.resume(a, "approve")
    assert stale.resume(b, "approve").state["register_outcome"] == "stale"  # A가 먼저 같은 부품을 등록했다
    assert [e["review_id"] for e in new_part_events(clean_ctx.ops)] == [a]


def test_register_node_rerun_keeps_one_event(clean_ctx: RegistryContext) -> None:
    runs = Runs(clean_ctx)
    review_id = runs.start()
    runs.resume(review_id, "approve")
    state = runs.state(review_id)
    out = register(state, Runtime(context=clean_ctx))  # type: ignore[arg-type]  # 커밋 뒤 같은 노드 재실행
    assert out["register_outcome"] == "committed"
    assert len(new_part_events(clean_ctx.ops)) == 1


def test_reconcile_apply_writes_the_event_once(clean_ctx: RegistryContext) -> None:
    runs = Runs(clean_ctx)
    review_id = runs.start()
    runs.resume(review_id, "approve")
    ops = clean_ctx.ops
    assert isinstance(ops, SqlOpsRepo) and isinstance(clean_ctx.products, InMemoryProductRepo)
    with ops.write_session() as s:  # 등록 순서 7이 빠진 상태(Neo4j 커밋 뒤 운영 DB 기록 실패) 흉내
        s.execute(delete(NewPartEventRow))
    ops.update_review_task(review_id, status="in_review", part_no=None)

    def reconcile() -> service.ReconcileReport:
        return service.reconcile(runs.graph, clean_ctx, audit=InMemoryRegistryAudit(clean_ctx.products),
                                 proposals=proposal_deps(ops).store, apply=True)

    assert reconcile().applied == [review_id]
    assert [e["review_id"] for e in new_part_events(ops)] == [review_id]
    ops.update_review_task(review_id, status="in_review", part_no=None)  # 사건은 이미 있다
    assert reconcile().applied == [review_id]  # 고유 제약 위반으로 등록 기록이 롤백되지 않는다
    assert [e["review_id"] for e in new_part_events(ops)] == [review_id]
    task = ops.get_review_task(review_id)
    assert task is not None and task["status"] == "registered"
