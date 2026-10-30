"""예약 노드 이전(D20, registry migrate reservations).

예전 모양: review_id마다 (:PartReservation) 하나, 폐기한 번호는 voided 목록.
새 모양: 번호마다 (:PartReservation {part_no, review_id, status, created_at, voided_at, void_reason}) 하나.

기본은 dry run이고 아무것도 쓰지 않는다(스키마도 그대로). apply면 먼저 스키마(ddl.ALL: review_id 고유 제약을 지우고 part_no 고유 제약
+ review_id 인덱스)를 맞춘 뒤, voided의 번호마다 status='void' 노드를 만들고(void_reason=null, migrated_at) 원래 노드의 voided를 지운다.
다시 돌리면 voided가 있는 노드가 없어 바뀌는 것이 없다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from registry.ontology import ddl
from registry.stores import product_queries as q
from registry.stores.neo4j_client import Neo4jClient


@dataclass(frozen=True)
class ReservationMigration:
    legacy: list[dict[str, Any]]  # [{review_id, part_no, status, voided}] voided가 있는 예전 모양 노드
    new_void_nodes: list[tuple[str, str]]  # (review_id, part_no) 새로 만들 void 노드
    applied: bool

    @property
    def changes(self) -> int:
        """바뀌는 노드 수: voided를 지울 노드 + 새로 만들 void 노드."""
        return len(self.legacy) + len(self.new_void_nodes)

    def lines(self) -> list[str]:
        head = "적용" if self.applied else "dry run(쓰지 않음)"
        out = [f"{head}: voided를 지울 예약 노드 {len(self.legacy)}개, 새로 만들 void 노드 {len(self.new_void_nodes)}개"]
        out += [f"  {row['review_id']} {row['part_no']}({row['status']}) voided={list(row['voided'])}" for row in self.legacy]
        out += [f"  + void {part_no} (review_id {review_id})" for review_id, part_no in self.new_void_nodes]
        return out


def plan(client: Neo4jClient) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    def read(tx: Any) -> tuple[list[dict[str, Any]], set[str]]:
        legacy = [r.data() for r in tx.run(q.LEGACY_RESERVATIONS)]
        existing = {r["part_no"] for r in tx.run(q.RESERVATION_PART_NOS)}
        return legacy, existing

    legacy, existing = client.read(read)
    new_nodes: list[tuple[str, str]] = []
    for row in legacy:
        for part_no in row["voided"]:
            if part_no not in existing:
                existing.add(part_no)
                new_nodes.append((row["review_id"], part_no))
    return legacy, new_nodes


def migrate_reservations(client: Neo4jClient, *, apply: bool) -> ReservationMigration:
    if apply:
        client.schema(ddl.ALL)
    legacy, new_nodes = plan(client)
    if apply and legacy:
        def work(tx: Any) -> None:
            for row in legacy:
                tx.run(q.MIGRATE_RESERVATION, review_id=row["review_id"]).consume()
        client.write(work)
    return ReservationMigration(legacy=legacy, new_void_nodes=new_nodes, applied=apply)
