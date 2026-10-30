"""제품 마스터 저장소(PRD 10.6절). 노드는 ProductRepo Protocol에만 의존한다(원칙 9).

Step 7은 조회(find_by_supplier_part, find_candidates, get_part)다. 품번 예약·등록(reserve_part_no, void_reservation,
register_part)은 Step 8에서 더한다. 테스트·gold·데모 백엔드는 같은 의미의 InMemoryProductRepo를 쓴다.
"""

from __future__ import annotations

from typing import Any, Protocol

from registry.ontology.compile import RESERVED_KEYS
from registry.stores import product_queries as q
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.seed import supplier_part_key


class ProductRepo(Protocol):
    def find_by_supplier_part(self, supplier: str, supplier_part_no: str) -> str | None:
        """비교 키(normalize_part_no)로 찾은 품번."""

    def find_candidates(self, class_codes: list[str], blocking_key: str | None) -> list[dict[str, Any]]:
        """[{part_no, class_code, values}]. class_codes는 스냅샷의 descendants(family_root), blocking_key가 None이면 전체."""

    def get_part(self, part_no: str) -> dict[str, Any] | None:
        """{part_no, class_code, values} | None."""


def _view(record: Any) -> dict[str, Any]:
    """:Part 노드 속성에서 메타 필드(part_no, created_at, blocking_key …)를 빼고 속성값만 남긴다."""
    values = {k: v for k, v in record["values"].items() if k not in RESERVED_KEYS}
    return {"part_no": record["part_no"], "class_code": record["class_code"], "values": values}


class Neo4jProductRepo:
    def __init__(self, client: Neo4jClient) -> None:
        self.client = client

    def find_by_supplier_part(self, supplier: str, supplier_part_no: str) -> str | None:
        key = supplier_part_key(supplier, supplier_part_no)
        record = self.client.read(lambda tx: tx.run(q.FIND_BY_SUPPLIER_PART, key=key).single())
        return None if record is None else record["part_no"]

    def find_candidates(self, class_codes: list[str], blocking_key: str | None) -> list[dict[str, Any]]:
        if blocking_key is None:
            records = self.client.read(lambda tx: list(tx.run(q.FIND_CANDIDATES_FAMILY, class_codes=class_codes)))
        else:
            records = self.client.read(lambda tx: list(tx.run(q.FIND_CANDIDATES_BLOCKED, class_codes=class_codes,
                                                              blocking_key=blocking_key)))
        return [_view(r) for r in records]

    def get_part(self, part_no: str) -> dict[str, Any] | None:
        record = self.client.read(lambda tx: tx.run(q.GET_PART, part_no=part_no).single())
        return None if record is None else _view(record)
