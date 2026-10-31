"""예약 노드 이전(D20·CR-001, registry migrate reservations). 순서: migrate reservations --apply → reconcile --apply.

예전 모양: review_id마다 (:PartReservation) 하나, 폐기한 번호는 voided 목록.
새 모양: 번호마다 (:PartReservation {part_no, review_id, origin, status, created_at, voided_at, void_reason, used_at}) 하나.

기본은 dry run이고 아무것도 쓰지 않는다(스키마도 그대로). apply면 먼저 스키마(ddl.ALL: review_id 고유 제약을 지우고 part_no 고유 제약
+ review_id 인덱스)를 맞춘 뒤, 트랜잭션 하나에서 차례로:
1. 옛 모양: voided의 번호마다 status='void' 노드를 만들고(void_reason=null, migrated_at) 원래 노드의 voided를 지운다
2. T10: origin이 없는 예약에 origin='review'를 채운다(CR-001 전의 예약은 모두 검토 건에서 나왔다)
3. T9: active인데 같은 번호의 :Part가 있고 p.created_by_review가 그 검토 건이면 used로(used_at = p.created_at, migrated_at)
다시 돌리면 대상이 없어 바뀌는 것이 없다. 종료된 검토 건(반려·연결)의 active 예약은 운영 DB를 봐야 하므로 reconcile --apply(T8)가 맡는다.
형식(:Sequence의 prefix·digits)은 기록하지 않는다(CR-001 Q17).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from registry.ontology import ddl
from registry.stores import product_queries as q
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import REVIEW_ORIGIN

# T10 대상: origin이 없는 예약 번호
RESERVATIONS_WITHOUT_ORIGIN = """
MATCH (r:PartReservation) WHERE r.origin IS NULL
RETURN r.part_no AS part_no
ORDER BY part_no
"""

# T10: origin이 없는 예약에 origin을 채운다. 채운 번호를 돌려준다
FILL_RESERVATION_ORIGIN = """
MATCH (r:PartReservation) WHERE r.origin IS NULL
SET r.origin = $origin
RETURN r.part_no AS part_no
ORDER BY part_no
"""

# T9 대상: 검토 건의 active 예약인데 같은 번호의 :Part를 그 검토 건이 만들었다(등록 커밋이 끝났는데 used로 바뀌지 않은 이전 데이터)
_COMMITTED_ACTIVE = """
MATCH (r:PartReservation {status: 'active'})
WHERE r.review_id IS NOT NULL AND coalesce(r.origin, $origin) = $origin
MATCH (p:Part {part_no: r.part_no})
WHERE p.created_by_review = r.review_id
"""

COMMITTED_ACTIVE_RESERVATIONS = _COMMITTED_ACTIVE + """
RETURN r.review_id AS review_id, r.part_no AS part_no
ORDER BY part_no
"""

# T9: used로 바꾼다. 사용 시각은 그 :Part를 만든 시각이다
MARK_COMMITTED_RESERVATIONS_USED = _COMMITTED_ACTIVE + """
SET r.status = 'used', r.used_at = p.created_at, r.migrated_at = datetime()
RETURN r.review_id AS review_id, r.part_no AS part_no
ORDER BY part_no
"""


@dataclass(frozen=True)
class ReservationMigration:
    legacy: list[dict[str, Any]]  # [{review_id, part_no, status, voided}] voided가 있는 예전 모양 노드
    new_void_nodes: list[tuple[str, str]]  # (review_id, part_no) 새로 만들 void 노드
    applied: bool
    origin_filled: list[str] = field(default_factory=list)  # T10 origin='review'를 채울(채운) 예약 번호
    marked_used: list[tuple[str, str]] = field(default_factory=list)  # T9 used로 바꿀(바꾼) (review_id, part_no)

    @property
    def changes(self) -> int:
        """옛 모양 단계에서 바뀌는 노드 수: voided를 지울 노드 + 새로 만들 void 노드."""
        return len(self.legacy) + len(self.new_void_nodes)

    @property
    def total_changes(self) -> int:
        """모든 단계의 변경 수(옛 모양 + T10 + T9). 다시 돌리면 0이다."""
        return self.changes + len(self.origin_filled) + len(self.marked_used)

    def lines(self) -> list[str]:
        head = "적용" if self.applied else "dry run(쓰지 않음)"
        out = [f"{head}: voided를 지울 예약 노드 {len(self.legacy)}개, 새로 만들 void 노드 {len(self.new_void_nodes)}개, "
               f"origin을 채울 예약 {len(self.origin_filled)}개(T10), used로 바꿀 예약 {len(self.marked_used)}개(T9)"]
        out += [f"  {row['review_id']} {row['part_no']}({row['status']}) voided={list(row['voided'])}" for row in self.legacy]
        out += [f"  + void {part_no} (review_id {review_id})" for review_id, part_no in self.new_void_nodes]
        out += [f"  origin=review {part_no}" for part_no in self.origin_filled]
        out += [f"  active → used {part_no} (review_id {review_id})" for review_id, part_no in self.marked_used]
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


def plan_cr001(client: Neo4jClient, new_void_nodes: list[tuple[str, str]]) -> tuple[list[str], list[tuple[str, str]]]:
    """dry run의 T10·T9 대상. 옛 모양 단계가 만들 void 노드도 origin이 없으므로 T10 대상에 넣는다(void라 T9 대상은 아니다)."""
    def read(tx: Any) -> tuple[list[str], list[tuple[str, str]]]:
        no_origin = [str(r["part_no"]) for r in tx.run(RESERVATIONS_WITHOUT_ORIGIN)]
        committed = [(str(r["review_id"]), str(r["part_no"]))
                     for r in tx.run(COMMITTED_ACTIVE_RESERVATIONS, origin=REVIEW_ORIGIN)]
        return no_origin, committed

    no_origin, committed = client.read(read)
    return sorted({*no_origin, *(part_no for _, part_no in new_void_nodes)}), committed


def _apply(tx: Any, legacy: list[dict[str, Any]]) -> tuple[list[str], list[tuple[str, str]]]:
    """옛 모양 → T10 → T9를 한 트랜잭션에서. 실제로 바꾼 T10·T9 대상을 돌려준다."""
    for row in legacy:
        tx.run(q.MIGRATE_RESERVATION, review_id=row["review_id"]).consume()
    filled = [str(r["part_no"]) for r in tx.run(FILL_RESERVATION_ORIGIN, origin=REVIEW_ORIGIN)]
    used = [(str(r["review_id"]), str(r["part_no"]))
            for r in tx.run(MARK_COMMITTED_RESERVATIONS_USED, origin=REVIEW_ORIGIN)]
    return filled, used


def migrate_reservations(client: Neo4jClient, *, apply: bool) -> ReservationMigration:
    if apply:
        client.schema(ddl.ALL)
    legacy, new_nodes = plan(client)
    if apply:
        filled, used = client.write(lambda tx: _apply(tx, legacy))
    else:
        filled, used = plan_cr001(client, new_nodes)
    return ReservationMigration(legacy=legacy, new_void_nodes=new_nodes, applied=apply, origin_filled=filled,
                                marked_used=used)
