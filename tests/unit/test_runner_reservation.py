"""CR-001 동시성 2(R6): 실행기 동기 모드에서 서로 다른 검토 건 둘의 승인을 테스트가 정한 순서로 돌린다(InMemory).

순서는 run_pending()이 정하므로 결정적이다. 두 품번은 서로 다르고 승인 순서대로 연속이며 둘 다 used다.
Neo4j판은 tests/integration/test_register_neo4j.py에 있다.
"""

from __future__ import annotations

import dataclasses
from contextlib import nullcontext
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from registry.api.runner import Runner
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.stores.memory_product_repo import InMemoryProductRepo
from tests import scenarios as sc
from tests.conftest import SAMPLE_SPEC
from tests.fakes import proposal_deps


def test_two_reviews_approved_in_test_order_get_consecutive_used_numbers(ctx: RegistryContext,
                                                                         tmp_path: Path) -> None:
    run_ctx = dataclasses.replace(ctx, llm=sc.two_new_parts_llm())
    products = run_ctx.products
    assert isinstance(products, InMemoryProductRepo) and run_ctx.ops is not None
    graph = build_graph().compile(checkpointer=InMemorySaver())
    runner = Runner(run_ctx, lambda: nullcontext(graph), max_queue=5, sync=True, proposals=proposal_deps(run_ctx.ops))
    second_doc = tmp_path / "spec_m8_40.txt"
    second_doc.write_text(sc.SECOND_SPEC_TEXT, encoding="utf-8")
    start = products.next_sequence

    order = sc.approve_two_in_order(runner, run_ctx, SAMPLE_SPEC, second_doc)
    runner.close()

    tasks = [run_ctx.ops.get_review_task(review_id) for review_id in order]
    assert all(t is not None and t["status"] == "registered" for t in tasks)
    part_nos = [t["part_no"] for t in tasks if t is not None]
    fmt = products.fmt
    assert part_nos == [fmt.format(start), fmt.format(start + 1)]  # 서로 다르고, 테스트가 정한 승인 순서대로 연속
    for review_id, part_no in zip(order, part_nos, strict=True):
        assert [(r.part_no, r.status, r.origin) for r in products.reservations[review_id]] == [
            (part_no, "used", "review")]
        assert products.parts[part_no].created_by_review == review_id
        action = run_ctx.ops.get_action(f"{review_id}-r1")
        assert action is not None and action["status"] == "done" and action["result"]["part_no"] == part_no
    assert products.next_sequence == start + 2
