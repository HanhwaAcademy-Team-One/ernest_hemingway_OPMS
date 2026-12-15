"""협력사·단가 Step 3(파이프라인)과 Step 6(ERP outbox)의 통합(KAN-supplier-price). 견적서를 서비스의 길 그대로 등록하면
저장 쓰기와 같은 순서로 이벤트가 남고, 롤백·무변경은 이벤트를 남기지 않는다. 메모리 저장소로 돌며 Docker가 필요 없다."""

from __future__ import annotations

from pathlib import Path

import pytest

from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.registry_audit import InMemoryRegistryAudit
from tests.quote_util import QuoteWorld, run_price_scenario


@pytest.fixture
def world(tmp_path: Path) -> QuoteWorld:
    return QuoteWorld(tmp_path)


def _products(world: QuoteWorld) -> InMemoryProductRepo:
    products = world.ctx.products
    assert isinstance(products, InMemoryProductRepo)
    return products


def test_price_scenario_leaves_created_then_price_changed_events(world: QuoteWorld) -> None:
    """신규 단가 → 충돌(롤백, 이벤트 없음) → 변경 허용 순서로 이벤트는 supply.created, supply.price_changed 둘뿐이다."""
    products = _products(world)
    part_no = run_price_scenario(world, InMemoryRegistryAudit(products))

    events = products.list_outbox_events(None, 100, None)
    assert [e["type"] for e in events] == ["supply.created", "supply.price_changed"]
    created, changed = events
    assert created["payload"] == {"supplier_code": "SupplierA", "part_no": part_no, "unit_price": "120", "currency": "KRW"}
    assert changed["payload"] == {"supplier_code": "SupplierA", "part_no": part_no, "unit_price": "150", "currency": "KRW",
                                  "previous_unit_price": "120", "previous_currency": "KRW"}
    assert {e["record_origin"] for e in events} == {"review"}
    assert [e["event_id"] for e in events] == sorted(e["event_id"] for e in events)  # event_id가 읽기 커서로 쓰인다


def test_price_conflict_rollback_leaves_no_event(world: QuoteWorld) -> None:
    """같은 부품·협력사에 다른 단가를 허용 없이 연결 승인하면 롤백이라 이벤트도 늘지 않는다."""
    products = _products(world)
    first = world.start("quote_06_input_supplier")
    assert world.resume(first, "approve").status == "registered"
    part_no = world.state(first)["part_no"]
    before = products.list_outbox_events(None, 100, None)
    assert [e["type"] for e in before] == ["supply.created"]

    second = world.start("quote_07_price_change")
    conflict = world.resume(second, "approve", link_to=part_no)
    assert conflict.status == "in_review"
    assert products.list_outbox_events(None, 100, None) == before


def test_unconfirmed_document_supplier_writes_no_supply_event(world: QuoteWorld) -> None:
    """문서에서 읽은 협력사를 확인하지 않으면 단가를 저장하지 않으므로 supply 이벤트도 없다(원칙 16)."""
    products = _products(world)
    first = world.start("quote_01_wing_bolt_krw")
    assert world.resume(first, "approve").status == "registered"
    assert products.list_outbox_events(None, 100, None) == []
