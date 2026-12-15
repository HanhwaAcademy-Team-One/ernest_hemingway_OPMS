"""outbox 이벤트 테스트(KAN-supplier-price 7절)가 인메모리·Neo4j 양쪽에서 같이 쓰는 도우미. 요청을 만들고 이벤트를 비교하기 쉬운 모양으로 줄인다."""

from __future__ import annotations

from typing import Any

from registry.outbox import check_event_id
from registry.state import Issue
from registry.stores.product_repo import RegisterRequest, SupplyWrite
from tests.ontology_util import BASE

SEED_NO = "P-00000000001"  # 시드 품목(SupplierB의 HB-0830이 연결돼 있다)


def error_issue() -> list[Issue]:
    return [Issue(stage="register", level="error", prop_key="length", code="x", message="x", data=None)]


def request(review_id: str, part_no: str, *, supplies: SupplyWrite | None, link: bool = True, doc_id: str | None = None,
            dry_run: bool = False, revalidate_errors: bool = False) -> RegisterRequest:
    return RegisterRequest(
        review_id=review_id, doc_id=doc_id or f"doc-{review_id}", part_no=part_no, class_code="HexBolt", link=link,
        values={"threadSize": "M12", "length": 50.0}, concepts=[], concept_props=[], blocking_key="Bolt|threadSize=M12",
        lock_key="Bolt|threadSize=M12", class_codes=["HexBolt"], supplier_part=None, pinned_version=BASE.version,
        dry_run=dry_run, rescore=lambda _candidates: [],
        revalidate=lambda _cls, _values: error_issue() if revalidate_errors else [], supplies=supplies)


def price(supplier: str = "SupplierA", value: str = "120", currency: str = "KRW", *, accept: bool = False) -> SupplyWrite:
    return SupplyWrite.of(supplier, value, currency, accept_change=accept)


def keys(events: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """(종류, event_key)만. event_id·시각은 실행마다 달라 비교하지 않는다. event_id 순서대로다."""
    return [(e["type"], e["event_key"]) for e in events]


def comparable(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """두 저장소 구현의 이벤트를 비교하는 모양: event_id·occurred_at을 모양 검사로 바꾸고 나머지는 그대로 둔다."""
    out = []
    for e in events:
        check_event_id(e["event_id"])  # ULID 모양
        assert e["occurred_at"].endswith("+00:00")
        out.append({k: v for k, v in e.items() if k not in ("event_id", "occurred_at")})
    return sorted(out, key=lambda e: e["event_key"])
