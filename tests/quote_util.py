"""협력사·단가 등록 시나리오(KAN-supplier-price 5·6절). 메모리 저장소(tests/unit/test_quote_flow.py)와 Neo4j(tests/integration/
test_quote_flow_neo4j.py)가 같은 시나리오를 돈다.

QuoteWorld는 서비스의 길 그대로 돈다: start_run(gold 견적서 + 그 문서의 GoldLLM) → 첫 검토 → resume_run(승인·수정).
저장소와 운영 DB는 한 world가 공유하므로 시나리오가 여러 문서를 차례로 등록할 수 있다. 순서는 테스트가 정한다(스레드·sleep 없음).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from registry import service
from registry.context import RegistryContext, require
from registry.llm.gold_llm import GoldLLM
from registry.service import Graph, RunResult
from registry.stores.registry_audit import RegistryAudit, audit_supplies
from tests.gold.conftest import GOLD_DIR, SPEC_DIR, gold_context, gold_graph, load_gold


class QuoteWorld:
    """gold 견적서(data/gold/quote_NN_*)를 차례로 올리는 환경. ctx_changes로 저장소·온톨로지를 바꿔 끼운다(Neo4j 시나리오)."""

    def __init__(self, work_dir: Path, **ctx_changes: Any) -> None:
        self.ctx: RegistryContext = dataclasses.replace(gold_context(work_dir, GoldLLM({})), **ctx_changes)
        self.graph: Graph = gold_graph()
        self._by_review: dict[str, RegistryContext] = {}  # 검토 건 -> 그 문서의 LLM을 가진 context(재추출이 나도 같은 응답을 받는다)

    def start(self, stem: str, *, supplier: str | None = ...) -> RunResult:  # type: ignore[assignment]
        """gold 견적서를 업로드 입력(gold inputs, supplier를 주면 그것)으로 시작해 첫 검토까지 돌린다."""
        gold = load_gold(stem)
        ctx = dataclasses.replace(self.ctx, llm=GoldLLM.from_file(GOLD_DIR / f"{stem}.llm.json"))
        inputs = gold["inputs"]
        result = service.start_run(self.graph, ctx, SPEC_DIR / gold["source"],
                                   supplier=inputs["supplier"] if supplier is ... else supplier,
                                   supplier_part_no=inputs["supplier_part_no"])
        self._by_review[result.review_id] = ctx
        return result

    def resume(self, result: RunResult, action: str, **fields: Any) -> RunResult:
        return service.resume_run(self.graph, self._by_review[result.review_id], result.review_id,
                                  {"action": action, "reviewer": "kim", **fields})

    def state(self, result: RunResult) -> dict[str, Any]:
        return dict(self.graph.get_state({"configurable": {"thread_id": result.review_id}}).values)

    def supply(self, supplier: str, part_no: str) -> dict[str, Any] | None:
        return require(self.ctx.products, "products").find_supply(supplier, part_no)


def issue_codes(payload: dict[str, Any] | None) -> list[str]:
    assert payload is not None
    return sorted(i["code"] for i in payload["issues"])


def run_price_scenario(world: QuoteWorld, audit: RegistryAudit) -> str:
    """① 업로드 협력사의 견적을 신규로 승인하면 SUPPLIES가 생긴다 ② 같은 부품·협력사에 다른 단가를 연결 승인하면 덮어쓰지 않고
    price_conflict로 검토에 돌아온다 ③ 단가 변경을 허용해 다시 승인하면 바뀐다. 끝나면 reconcile 검사 16이 어긋남 0건이다.
    ①의 품번을 돌려준다."""
    first = world.start("quote_06_input_supplier")
    assert first.status == "in_review" and issue_codes(first.payload) == []
    registered = world.resume(first, "approve")
    assert registered.status == "registered"
    part_no = world.state(first)["part_no"]
    row = world.supply("SupplierA", part_no)
    assert row is not None
    assert (row["unit_price"], row["currency"], row["source"], row["review_id"]) == ("120", "KRW", "document", first.review_id)

    second = world.start("quote_07_price_change")  # 같은 부품: 확정 중복이라 연결해야 한다
    assert second.payload is not None
    top = second.payload["duplicates"][0]
    assert (top["part_no"], top["verdict"]) == (part_no, "confirmed")
    conflict = world.resume(second, "approve", link_to=part_no)
    assert conflict.status == "in_review" and conflict.payload is not None
    assert "price_conflict" in issue_codes(conflict.payload)
    assert "price_conflict:-" not in conflict.payload["approve_blockers"]  # feedback이라 승인을 막지 않는다
    kept = world.supply("SupplierA", part_no)
    assert kept is not None and (kept["unit_price"], kept["review_id"]) == ("120", first.review_id)  # 덮어쓰지 않았다

    changed = world.resume(second, "approve", link_to=part_no, accept_price_change=True)
    assert changed.status == "registered"
    row = world.supply("SupplierA", part_no)
    assert row is not None and (row["unit_price"], row["currency"], row["review_id"]) == ("150", "KRW", first.review_id)
    assert row["source"] == "document"  # 처음 출처 유지

    known = lambda rid: require(world.ctx.ops, "ops").get_review_task(rid) is not None  # noqa: E731
    found = audit_supplies(audit.supply_provenance(), known)
    assert found.missing_review == [] and found.unknown_review == []
    return part_no
