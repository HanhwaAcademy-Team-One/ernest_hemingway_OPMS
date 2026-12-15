"""협력사·단가 파이프라인 흐름(KAN-supplier-price 5절). gold 견적서 + 메모리 저장소로 서비스의 길 그대로 돈다(Docker 없음).
Neo4j판 시나리오는 tests/integration/test_quote_flow_neo4j.py(같은 tests/quote_util.run_price_scenario)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from registry.llm.gold_llm import GoldLLM
from registry.service import start_run
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.registry_audit import InMemoryRegistryAudit
from tests.gold.conftest import GOLD_DIR, SPEC_DIR, load_gold
from tests.quote_util import QuoteWorld, issue_codes, run_price_scenario


@pytest.fixture
def world(tmp_path: Path) -> QuoteWorld:
    return QuoteWorld(tmp_path)


def test_price_scenario_new_then_conflict_then_accepted_change(world: QuoteWorld) -> None:
    products = world.ctx.products
    assert isinstance(products, InMemoryProductRepo)
    part_no = run_price_scenario(world, InMemoryRegistryAudit(products))
    assert products.find_supply("SupplierA", part_no) is not None


def test_document_supplier_is_not_saved_before_the_reviewer_confirms(world: QuoteWorld) -> None:
    """문서에서 읽은 협력사는 사람 확인(confirm_doc_supplier) 없이 단가를 저장하지 않는다. 등록은 진행한다(원칙 16)."""
    first = world.start("quote_01_wing_bolt_krw")
    assert first.status == "in_review" and issue_codes(first.payload) == []
    assert world.state(first)["doc_supplier"]["value"] == "가상 협력사 A"
    done = world.resume(first, "approve")
    assert done.status == "registered"
    assert world.supply("SupplierA", world.state(first)["part_no"]) is None


def test_confirmed_document_supplier_saves_the_price(world: QuoteWorld) -> None:
    first = world.start("quote_01_wing_bolt_krw")
    done = world.resume(first, "approve", confirm_doc_supplier=True)
    assert done.status == "registered"
    row = world.supply("SupplierA", world.state(first)["part_no"])
    assert row is not None and (row["unit_price"], row["currency"], row["source"]) == ("120", "KRW", "document")


def test_input_supplier_saves_without_confirmation(world: QuoteWorld) -> None:
    first = world.start("quote_06_input_supplier")
    assert world.state(first)["doc_supplier"] is None
    done = world.resume(first, "approve")
    assert done.status == "registered"
    assert world.supply("SupplierA", world.state(first)["part_no"]) is not None


def test_unmatched_document_supplier_registers_without_a_price(world: QuoteWorld) -> None:
    """마스터에 없는 협력사는 확인해도 단가를 저장하지 않는다(supplier_unmatched 경고). 부품 등록은 진행한다."""
    first = world.start("quote_05_unknown_supplier")
    assert first.payload is not None and "supplier_unmatched" in issue_codes(first.payload)
    assert first.payload["approve_blockers"] == []  # 경고라 승인을 막지 않는다
    done = world.resume(first, "approve", confirm_doc_supplier=True)
    assert done.status == "registered"
    products = world.ctx.products
    assert isinstance(products, InMemoryProductRepo)
    assert products.list_supplies(None, None, 1, 50)[1] == 0
    assert [s["code"] for s in products.list_suppliers()] == ["SupplierA", "SupplierB"]  # 협력사를 새로 만들지 않았다


def test_missing_currency_blocks_approval_until_the_reviewer_edits_it(world: QuoteWorld) -> None:
    first = world.start("quote_02_no_currency")
    assert first.payload is not None and first.payload["approve_blockers"] == ["currency_unknown:currency"]
    blocked = world.resume(first, "approve", confirm_doc_supplier=True)
    assert blocked.status == "in_review"  # 오류 이슈가 있어 reserve로 가지 않는다
    assert world.state(first).get("part_no") is None

    edited = world.resume(first, "edit", quote_edits={"currency": "KRW"})
    assert edited.status == "in_review" and edited.payload is not None
    assert edited.payload["approve_blockers"] == []
    state = world.state(first)
    assert state["quote_overrides"]["currency"]["evidence"]["methods"] == ["human"]
    assert state["quote"]["currency"]["value"] == "KRW" and state["quote"]["currency"]["evidence"]["methods"] == ["human", "code"]
    assert state["doc_quote"].get("currency") is None  # 문서에서 읽은 값은 그대로(통화 없음)

    done = world.resume(first, "approve", confirm_doc_supplier=True)
    assert done.status == "registered"
    row = world.supply("SupplierA", world.state(first)["part_no"])
    assert row is not None and (row["unit_price"], row["currency"], row["source"]) == ("120", "KRW", "input")


def test_quote_edit_of_an_unknown_key_is_refused(world: QuoteWorld) -> None:
    first = world.start("quote_01_wing_bolt_krw")
    refused = world.resume(first, "edit", quote_edits={"discount": "5"})
    assert refused.payload is not None and "invalid_decision" in issue_codes(refused.payload)
    assert world.state(first).get("quote_overrides") in (None, {})


def test_non_positive_price_blocks_and_a_human_value_clears_it(world: QuoteWorld) -> None:
    first = world.start("quote_03_zero_price")
    assert first.payload is not None and first.payload["approve_blockers"] == ["price_not_positive:unit_price"]
    edited = world.resume(first, "edit", quote_edits={"unit_price": "120", "amount": "0"})
    assert edited.payload is not None and edited.payload["approve_blockers"] == []
    assert "amount_mismatch" in issue_codes(edited.payload)  # 수량 1,000 × 120 = 120,000인데 금액은 0(경고)


def test_amount_mismatch_is_only_a_warning(world: QuoteWorld) -> None:
    first = world.start("quote_04_amount_mismatch")
    assert first.payload is not None
    assert issue_codes(first.payload) == ["amount_mismatch"] and first.payload["approve_blockers"] == []
    assert world.resume(first, "approve", confirm_doc_supplier=True).status == "registered"


def test_a_spec_without_quote_has_no_quote_state_issues(world: QuoteWorld) -> None:
    """견적이 없는 문서(기존 gold)는 doc_quote·quote가 비고 새 이슈가 없다."""
    gold = load_gold("spec_12_wing_bolt_quote")  # 단가·금액은 문서에 있으나 gold 응답에 견적 키가 없다(옛 응답)
    ctx = dataclasses.replace(world.ctx, llm=GoldLLM.from_file(GOLD_DIR / "spec_12_wing_bolt_quote.llm.json"))
    result = start_run(world.graph, ctx, SPEC_DIR / gold["source"], supplier=gold["inputs"]["supplier"])
    assert result.state["doc_quote"] == {} and result.state["quote"] == {} and result.state["doc_supplier"] is None
    assert "currency_unknown" not in issue_codes(result.payload)
