"""reconcile의 품번 예약 검사(CR-001 7절 'reconcile 검사' 1~5). 판단은 순수 함수(audit_reservations)이고 읽기만 저장소별로 둔다.

- 읽는 것: 검토 건이 예약한 번호(origin=review, 또는 origin이 없는 이전 데이터)와 used 예약이 없는 :Part 번호.
  시드 예약(origin=seed, review_id null)은 운영 DB와 조인하지 않으므로 읽지 않는다(R1, 원칙 13)
- ProductRepo Protocol은 바꾸지 않는다. 이 검사는 운영 도구 전용이라 쿼리를 이 모듈에 두고(원칙 12: 상수 + 파라미터 바인딩),
  구현마다 읽는 쪽(Neo4jReservationAudit, InMemoryReservationAudit)을 둔다
- 쓰기(T8)는 service.reconcile이 ProductRepo.void_active_reservation으로 한다. 이 모듈은 쓰지 않는다
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol

from registry.part_no import PartNoFormat
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.ops_repo import ReviewTaskRecord
from registry.stores.product_repo import LINKED, REVIEW_ORIGIN, Neo4jProductRepo, ProductRepo

REJECTED = "rejected"  # 반려된 검토 건의 폐기 사유(part_no.VOID_REASONS, T8)
REGISTERED_STATUS = "registered"  # 운영 DB 검토 건 상태(ops_repo.TaskStatus)
REJECTED_STATUS = "rejected"
ENDED_STATUSES = (REGISTERED_STATUS, REJECTED_STATUS)  # 종료된 검토 건. 나머지는 진행 중(failed 포함, retry로 이어 간다)

# 검토 건이 예약한 번호 전부(상태 무관). origin이 없는 예약은 이전 데이터라 review로 본다. 시드 예약(review_id null)은 뺀다
REVIEW_RESERVATIONS = """
MATCH (r:PartReservation)
WHERE r.review_id IS NOT NULL AND coalesce(r.origin, $review_origin) = $review_origin
RETURN r.review_id AS review_id, r.part_no AS part_no, r.status AS status, r.created_at AS created_at,
       r.void_reason AS void_reason
ORDER BY review_id, part_no
"""

# 같은 번호의 used 예약이 없는 :Part(불변식 4 후보). 현재 형식인지는 호출하는 쪽이 PartNoFormat으로 거른다
PARTS_WITHOUT_USED_RESERVATION = """
MATCH (p:Part)
WHERE NOT EXISTS { MATCH (:PartReservation {part_no: p.part_no, status: 'used'}) }
RETURN p.part_no AS part_no
ORDER BY part_no
"""


@dataclass(frozen=True)
class ReservationRow:
    review_id: str
    part_no: str
    status: str  # active·used·void
    created_at: datetime | None  # 이전 데이터(migrate가 만든 void 노드)에는 없을 수 있다
    void_reason: str | None


class ReservationAudit(Protocol):
    """reconcile이 읽는 예약 상태. 읽기만 한다."""

    def review_reservations(self) -> list[ReservationRow]:
        """검토 건(origin=review, 또는 origin 없음)이 예약한 번호 전부. review_id·part_no 순."""

    def parts_without_used_reservation(self) -> list[str]:
        """같은 번호의 used 예약이 없는 :Part 품번(형식 무관). 품번순."""


def _native(value: Any) -> datetime | None:
    """Neo4j DateTime이면 파이썬 datetime으로. 없으면 None."""
    if value is None:
        return None
    to_native = getattr(value, "to_native", None)
    return to_native() if callable(to_native) else value


class Neo4jReservationAudit:
    def __init__(self, client: Neo4jClient) -> None:
        self.client = client

    def review_reservations(self) -> list[ReservationRow]:
        def read(tx: Any) -> list[ReservationRow]:
            return [ReservationRow(review_id=r["review_id"], part_no=r["part_no"], status=r["status"],
                                   created_at=_native(r["created_at"]), void_reason=r["void_reason"])
                    for r in tx.run(REVIEW_RESERVATIONS, review_origin=REVIEW_ORIGIN)]
        return self.client.read(read)

    def parts_without_used_reservation(self) -> list[str]:
        return self.client.read(lambda tx: [str(r["part_no"]) for r in tx.run(PARTS_WITHOUT_USED_RESERVATION)])


class InMemoryReservationAudit:
    """InMemoryProductRepo(단위 테스트·gold·데모 백엔드)의 예약을 같은 의미로 읽는다."""

    def __init__(self, repo: InMemoryProductRepo) -> None:
        self.repo = repo

    def review_reservations(self) -> list[ReservationRow]:
        rows = [ReservationRow(review_id=review_id, part_no=r.part_no, status=r.status, created_at=r.created_at,
                               void_reason=r.void_reason)
                for review_id, history in self.repo.reservations.items() for r in history
                if r.origin == REVIEW_ORIGIN]
        return sorted(rows, key=lambda r: (r.review_id, r.part_no))

    def parts_without_used_reservation(self) -> list[str]:
        used = {r.part_no for rs in self.repo.reservations.values() for r in rs if r.status == "used"}
        used |= {p for p, r in self.repo.seed_reservations.items() if r.status == "used"}
        return sorted(p for p in self.repo.parts if p not in used)


def reservation_audit(products: ProductRepo) -> ReservationAudit:
    """제품 저장소 구현과 같은 곳을 읽는 예약 검사. 모르는 구현이면 TypeError(호출하는 쪽이 audit를 직접 넘긴다)."""
    if isinstance(products, Neo4jProductRepo):
        return Neo4jReservationAudit(products.client)
    if isinstance(products, InMemoryProductRepo):
        return InMemoryReservationAudit(products)
    raise TypeError(f"예약 검사를 만들 수 없는 제품 저장소다: {type(products).__name__}. audit를 넘긴다")


@dataclass(frozen=True)
class ReservationFindings:
    """검사 1~5의 결과. 1만 --apply로 고친다(T8), 나머지는 보고만 한다."""

    ended_active: list[dict[str, Any]] = field(default_factory=list)  # 1 종료된 검토 건의 active 예약
    stale_active: list[dict[str, Any]] = field(default_factory=list)  # 2 오래된 active 예약(검토 진행 중)
    parts_without_used: list[str] = field(default_factory=list)  # 3 현재 형식의 :Part인데 used 예약이 없음(불변식 4)
    reserved_copy_mismatch: list[dict[str, Any]] = field(default_factory=list)  # 4 운영 DB 사본과 마지막 예약이 다름
    rejected_not_recorded: list[dict[str, Any]] = field(default_factory=list)  # 5 void(rejected)인데 운영 DB가 rejected 아님

    @property
    def count(self) -> int:
        return (len(self.ended_active) + len(self.stale_active) + len(self.parts_without_used)
                + len(self.reserved_copy_mismatch) + len(self.rejected_not_recorded))


def ended_void_reason(task: ReviewTaskRecord, part_no: str) -> str | None:
    """검사 1: 종료된 검토 건의 active 예약이면 T8의 폐기 사유. 반려면 rejected, 다른 품번으로 등록됐으면(연결) linked."""
    if task["status"] == REJECTED_STATUS:
        return REJECTED
    if task["status"] == REGISTERED_STATUS and task["part_no"] != part_no:
        return LINKED
    return None


def _last(rows: list[ReservationRow]) -> ReservationRow:
    """그 검토 건의 마지막 예약: created_at이 가장 늦은 것(없는 이전 데이터는 가장 앞), 같으면 품번이 큰 것(번호는 올라가기만 한다)."""
    return max(rows, key=lambda r: (r.created_at is not None, r.created_at or datetime.min, r.part_no))


def audit_reservations(audit: ReservationAudit, task_of: Callable[[str], ReviewTaskRecord | None], fmt: PartNoFormat,
                       stale_days: int, now: datetime) -> ReservationFindings:
    """검사 1~5(CR-001 7절). 운영 DB에 검토 건이 없는 예약(다른 운영 DB의 건)은 1·2·4·5에서 판단하지 않는다."""
    rows = audit.review_reservations()
    by_review: dict[str, list[ReservationRow]] = {}
    for row in rows:
        by_review.setdefault(row.review_id, []).append(row)
    stale_before = now - timedelta(days=stale_days)
    found = ReservationFindings(parts_without_used=[p for p in audit.parts_without_used_reservation() if fmt.matches(p)])
    for review_id, history in by_review.items():
        task = task_of(review_id)
        if task is None:
            continue
        base = {"review_id": review_id, "review_no": task["review_no"], "status": task["status"]}
        for row in history:
            if row.status == "active":
                reason = ended_void_reason(task, row.part_no)
                if reason is not None:
                    found.ended_active.append({**base, "part_no": row.part_no, "reason": reason})
                elif (task["status"] not in ENDED_STATUSES and row.created_at is not None
                      and row.created_at < stale_before):
                    found.stale_active.append({**base, "part_no": row.part_no, "created_at": row.created_at.isoformat()})
            elif row.status == "void" and row.void_reason == REJECTED and task["status"] != REJECTED_STATUS:
                found.rejected_not_recorded.append({**base, "part_no": row.part_no})
        last = _last(history)
        if task["reserved_part_no"] != last.part_no:
            found.reserved_copy_mismatch.append({**base, "ops_reserved_part_no": task["reserved_part_no"],
                                                 "last_reserved_part_no": last.part_no})
    return found
