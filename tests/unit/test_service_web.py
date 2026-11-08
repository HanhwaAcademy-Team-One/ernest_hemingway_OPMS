"""service의 웹 경로(PRD Step 10 할 일 1): 업로드 기록(uploaded) → 처리 시작, 노드 시작 알림(on_node). GoldLLM·메모리 저장소."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.config import PROJECT_ROOT, load_settings
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV, part_no_format

SPECS = PROJECT_ROOT / "data" / "specs"
GOLD = PROJECT_ROOT / "data" / "gold"


@pytest.fixture
def make_ctx(tmp_path: Path) -> Iterator[Any]:
    opened: list[SqlOpsRepo] = []

    def make(stem: str) -> RegistryContext:
        settings = load_settings(environ=TEST_ENV, dotenv_path=None)
        ontology = FileOntologySource(PROJECT_ROOT / "ontology")
        ops = SqlOpsRepo(f"sqlite:///{(tmp_path / f'{stem}.sqlite').as_posix()}")
        opened.append(ops)
        return RegistryContext(settings=settings, ontology=ontology, ops=ops, parsers=build_parsers(settings.upload, settings.split),
                               products=InMemoryProductRepo.from_seed(ontology.compiled, PROJECT_ROOT / "data" / "seed",
                                                                      fmt=part_no_format()),
                               llm=GoldLLM.from_file(GOLD / f"{stem}.llm.json"),
                               llm_budget=CallBudget(settings.llm.max_calls_per_invocation))
    yield make
    for ops in opened:
        ops.close()


def test_uploaded_document_starts_with_stored_supplier_part_no(make_ctx: Any) -> None:
    ctx = make_ctx("spec_05_supplier_known")
    graph = build_graph().compile(checkpointer=InMemorySaver())
    review_id, doc_id = service.register_document(ctx, SPECS / "spec_05_supplier_known.xlsx", filename="upload.xlsx",
                                                  supplier="SupplierB", supplier_part_no="HB-0830", status="uploaded")
    assert ctx.ops.get_review_task(review_id)["status"] == "uploaded"
    assert ctx.ops.get_source_doc(doc_id)["filename"] == "upload.xlsx"
    assert graph.checkpointer.get_tuple({"configurable": {"thread_id": review_id}}) is None  # 업로드는 그래프를 시작하지 않는다

    started: list[str] = []
    result = service.start_document(graph, ctx, review_id, on_node=started.append)
    assert result.status == "in_review" and result.payload is not None
    assert result.state["supplier"] == "SupplierB" and result.state["supplier_part_no"] == "HB-0830"
    assert started[:3] == ["parse", "map_class", "extract"] and started[-1] == "review"
    with pytest.raises(service.RunAlreadyStarted):
        service.start_document(graph, ctx, review_id)


def test_resume_reports_nodes_and_failed_retry_resets_status(make_ctx: Any) -> None:
    ctx = make_ctx("spec_03_bom_sts")
    calls = {"n": 0}

    def flaky_dedupe(state: dict[str, Any]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("일부러 실패")
        return {"duplicates": [], "issues_by_stage": {"dedupe": []}}

    graph = build_graph({"dedupe": flaky_dedupe}).compile(checkpointer=InMemorySaver())
    review_id, _ = service.register_document(ctx, SPECS / "spec_03_bom_sts.txt", status="uploaded")
    started: list[str] = []
    with pytest.raises(ValueError):
        service.start_document(graph, ctx, review_id, on_node=started.append)
    task = ctx.ops.get_review_task(review_id)
    assert task["status"] == "failed" and "일부러 실패" in task["failed_reason"] and started[-1] == "dedupe"

    started.clear()
    result = service.retry_run(graph, ctx, review_id, on_node=started.append)
    assert result.status == "in_review" and started[0] == "dedupe"  # 실패한 노드부터
    assert ctx.ops.get_review_task(review_id)["failed_reason"] is None

    started.clear()
    service.resume_run(graph, ctx, review_id, {"action": "reject", "reviewer": "kim", "reject_reason": "OTHER"},
                       on_node=started.append)
    assert started == ["review"] and ctx.ops.get_review_task(review_id)["status"] == "rejected"
