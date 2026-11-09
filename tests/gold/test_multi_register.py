"""spec_09 등록 시나리오(CR-012 7.2절, M15)를 메모리 저장소로 돈다(Docker 없음). Neo4j판은 tests/integration/test_multi_candidate_neo4j.py.

시나리오는 저장소를 바꾸므로 공유하는 gold_multi_run 캐시를 쓰지 않고 자기 실행을 새로 만든다."""

from __future__ import annotations

from pathlib import Path

from registry.context import require
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.registry_audit import InMemoryRegistryAudit
from tests.gold.conftest import run_gold_multi
from tests.multi_register_util import run_register_scenario


def test_spec09_new_c1_then_stale_c3_links_without_leaking_a_reservation(tmp_path: Path) -> None:
    run = run_gold_multi("spec_09_mixed_table", tmp_path)
    products = require(run.ctx.products, "products")
    assert isinstance(products, InMemoryProductRepo)
    run_register_scenario(run, InMemoryRegistryAudit(products))
