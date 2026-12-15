"""챗봇 협력사 단가 읽기(ChatReadSource.supplies, KAN-supplier-price Step 5)의 Neo4j 판. testcontainers Neo4j.

- Neo4j 제품 저장소와 메모리 제품 저장소 위의 ApiChatReadSource가 같은 단가 행·건수·쪽 자르기를 낸다(문자열 단가 그대로, float 없음)
- 같은 단가로 supplier_prices 스킬을 돌린 결과(사실·표·상세 양식)가 두 구현에서 같다(통화별 분리 포함)
- 새 Cypher는 없다: 저장소의 list_supplies(파라미터 바인딩)를 그대로 읽는다
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from registry.api.chat_source import ApiChatReadSource
from registry.chat.skills import build_default_registry
from registry.chat.source import SupplyRow
from registry.config import PROJECT_ROOT
from registry.ontology import ddl, loader
from registry.stores import product_queries as q
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo
from tests.chat_fakes import FakeChatReadSource, check_result, run_skill, skill_ctx
from tests.conftest import part_no_format
from tests.ontology_util import BASE

pytestmark = pytest.mark.neo4j

SEED_DIR = PROJECT_ROOT / "data" / "seed"
CLEAN = loader.GitState(commit="0" * 40, dirty=False)
REVIEW = "01JBX3K7Q2M4V8N6R1T5Y9W0ZA"
PART_1, PART_2, PART_3 = "P-00000000001", "P-00000000002", "P-00000000003"
# (협력사, 품번, 단가, 통화): 시드 협력사 둘, 시드 부품 셋. 통화가 섞이고 소수·큰 수가 있다
SUPPLIES = [("SupplierA", PART_1, "1200", "KRW"), ("SupplierB", PART_1, "0.9", "USD"), ("SupplierA", PART_2, "30.5", "KRW"),
            ("SupplierB", PART_2, "0.000001", "USD"), ("SupplierA", PART_3, "123456789012345678", "KRW")]


@pytest.fixture
def sources(clean_neo4j: Neo4jClient) -> tuple[ApiChatReadSource, ApiChatReadSource]:
    clean_neo4j.schema(ddl.ALL)
    loader.sync(clean_neo4j, BASE, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, BASE, SEED_DIR, fmt=part_no_format())
    neo = Neo4jProductRepo(clean_neo4j, fmt=part_no_format())
    mem = InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format())

    def write(tx: Any) -> None:
        for supplier, part_no, price, currency in SUPPLIES:
            tx.run(q.CREATE_SUPPLY, supplier=supplier, part_no=part_no, unit_price=price, currency=currency, source="document",
                   review_id=REVIEW).consume()

    clean_neo4j.write(write)
    for supplier, part_no, price, currency in SUPPLIES:
        mem.master.supplies[(supplier, part_no)] = {"unit_price": price, "currency": currency, "source": "document", "review_id": REVIEW}
    return tuple(ApiChatReadSource(SimpleNamespace(ctx=SimpleNamespace(products=repo))) for repo in (neo, mem))  # type: ignore[arg-type,return-value]


def test_supplies_equal_the_memory_source_for_every_filter_and_page(sources: tuple[ApiChatReadSource, ApiChatReadSource]) -> None:
    neo, mem = sources
    for supplier in (None, "SupplierA", "SupplierB", "NoSuchSupplier"):
        for part_no in (None, PART_1, PART_2, "P-00000000099"):
            for page, size in ((1, 10), (1, 2), (2, 2), (3, 2), (9, 2)):
                assert neo.supplies(supplier=supplier, part_no=part_no, page=page, size=size) == mem.supplies(
                    supplier=supplier, part_no=part_no, page=page, size=size), (supplier, part_no, page, size)


def test_supplies_return_code_ordered_string_prices(sources: tuple[ApiChatReadSource, ApiChatReadSource]) -> None:
    neo, _ = sources
    page = neo.supplies(supplier=None, part_no=None, page=1, size=10)
    assert page.total == 5 and [(r.supplier, r.part_no) for r in page.items] == sorted((s, p) for s, p, _, _ in SUPPLIES)
    assert SupplyRow("SupplierA", PART_3, "123456789012345678", "KRW") in page.items  # 큰 수도 문자열 그대로(float이면 값이 어긋난다)
    assert SupplyRow("SupplierB", PART_2, "0.000001", "USD") in page.items
    assert all(isinstance(r.unit_price, str) and isinstance(r.currency, str) for r in page.items)
    assert neo.supplies(supplier=None, part_no="P-00000000099", page=1, size=10).total == 0


def test_supplier_prices_skill_answers_the_same_on_both_stores(sources: tuple[ApiChatReadSource, ApiChatReadSource]) -> None:
    """부품·협력사 이름은 같은 대역에서 읽고 단가만 실제 구현에서 읽어, 두 구현의 단가가 스킬 결과를 갈라놓지 않는지 본다."""
    from tests.chat_fakes import demo_source

    registry = build_default_registry()
    questions = [{"part_no": PART_1}, {"supplier": "SupplierA"}, {"supplier": "SupplierB", "part_no": PART_1}, {"part_no": PART_1, "compare": True},
                 {"part_no": PART_2, "compare": True}, {"supplier": "SupplierA", "part_no": PART_3}]
    results: list[list[Any]] = []
    for real in sources:
        base = demo_source(part_views={p: demo_source().part_view_map[PART_1].model_copy(update={"part_no": p}) for p in (PART_1, PART_2, PART_3)})

        class Backed(FakeChatReadSource):
            def supplies(self, **kwargs: Any) -> Any:
                return real.supplies(**kwargs)

        src = Backed(part_views=base.part_view_map, supplier_counts=base.supplier_count_rows)
        out = []
        for args in questions:
            result = run_skill(registry, "supplier_prices", args, skill_ctx(src))
            check_result(result)
            out.append((result.outcome, result.headline, [(f.label, f.value.value) for f in result.facts], result.detail,
                        [(t.title, [[c.value for c in row.values()] for row in t.rows]) for t in result.tables]))
        results.append(out)
    assert results[0] == results[1]
    assert results[0][0][0] == "found" and any("KRW 단가" in block for block in results[0][0][3])
