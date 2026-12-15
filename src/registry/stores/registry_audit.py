"""reconcile이 읽는 운영 도구 전용 검사(CR-001 7절 예약 검사 1~5, CR-002 D15 출처 검사 6·7·8, 협력사 단가 검사 16).
판단은 순수 함수(audit_reservations, audit_provenance, audit_supplies)이고 읽기만 저장소별로 둔다.

- 읽는 것: 검토 건이 예약한 번호(origin=review, 또는 origin이 없는 이전 데이터), used 예약이 없는 :Part 번호,
  :Part마다 출처(record_origin·created_by_review)와 같은 번호의 used 예약 출처(part_provenance).
  시드 예약(origin=seed, review_id null)은 운영 DB와 조인하지 않으므로 review_reservations에서 읽지 않는다(R1, 원칙 13)
- ProductRepo Protocol은 바꾸지 않는다. 이 검사는 운영 도구 전용이라 쿼리를 이 모듈에 두고(원칙 12: 상수 + 파라미터 바인딩),
  구현마다 읽는 쪽(Neo4jRegistryAudit, InMemoryRegistryAudit)을 둔다. 예약만 보는 객체가 아니게 되어 CR-002에서
  ReservationAudit(reservation_audit.py)을 RegistryAudit(registry_audit.py)로 이름을 넓혔다. 동작은 그대로다
- 어느 구현을 쓸지는 여기서 고르지 않는다. 제품 저장소를 조립하는 곳(context.build_backend·_demo_backend)이 짝이 맞는 구현을
  함께 만들어 Backend.audit로 넘기고, reconcile을 부르는 쪽이 service.reconcile(..., audit=)로 넘긴다(원칙 9). 노드는 쓰지 않으므로
  RegistryContext에는 넣지 않는다
- 출처·소유 속성은 Cypher에서 비교하지 않고 값을 읽어 Python으로 비교한다(CR-002 D4). origin이 없는 이전 예약을
  review로 보는 해석도 Python 행 변환에서 한다
- 쓰기(T8)는 service.reconcile이 ProductRepo.void_active_reservation으로 한다. 이 모듈은 쓰지 않는다
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol

from registry.origin import ORIGIN_REVIEW
from registry.part_no import VOID_LINKED, VOID_REJECTED, PartNoFormat
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.ops_repo import ReviewTaskRecord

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

# 검사 6·7·8(CR-002 D15): :Part마다 출처와 같은 번호의 used 예약. part_no 고유 제약 때문에 예약은 번호마다 최대 하나다.
# 출처·소유 속성은 값만 돌려주고 비교·해석(origin 없음 → review)은 Python이 한다(D4)
PART_PROVENANCE = """
MATCH (p:Part)
OPTIONAL MATCH (r:PartReservation {part_no: p.part_no, status: 'used'})
RETURN p.part_no AS part_no, p.record_origin AS record_origin, p.created_by_review AS created_by_review,
       r IS NOT NULL AS has_used, r.origin AS used_origin, r.review_id AS used_review_id
ORDER BY part_no
"""

# 검사 16(KAN-supplier-price 6절): (협력사, 부품) 단가 SUPPLIES와 그것을 쓴 검토 건. review_id는 값만 돌려주고 비교는 Python이 한다
SUPPLY_PROVENANCE = """
MATCH (s:Supplier)-[r:SUPPLIES]->(p:Part)
RETURN s.code AS supplier, p.part_no AS part_no, r.review_id AS review_id, r.source AS source
ORDER BY supplier, part_no
"""


@dataclass(frozen=True)
class ReservationRow:
    review_id: str
    part_no: str
    status: str  # active·used·void
    created_at: datetime | None  # 이전 데이터(migrate가 만든 void 노드)에는 없을 수 있다
    void_reason: str | None


@dataclass(frozen=True)
class PartProvenanceRow:
    """:Part 하나의 출처와 같은 번호의 used 예약(검사 6·7·8). 예약이 없으면 has_used=False이고 뒤의 둘은 None이다."""

    part_no: str
    record_origin: str | None  # None은 이전 전 데이터(검사 6). 추정해 채우지 않는다(D6)
    created_by_review: str | None
    has_used: bool  # 같은 번호에 used 예약이 있는가
    used_origin: str | None  # 그 예약의 출처. origin이 없는 이전 예약은 review로 읽는다(CR-001)
    used_review_id: str | None  # 그 예약의 review_id(시드 예약은 None)


@dataclass(frozen=True)
class SupplyRow:
    """SUPPLIES 관계 하나의 출처(검사 16). 단가 값은 담지 않는다."""

    supplier: str
    part_no: str
    review_id: str | None  # 처음 쓴 검토 건. None이면 출처가 없는 관계
    source: str | None


class RegistryAudit(Protocol):
    """reconcile이 읽는 예약 상태와 품목 출처. 읽기만 한다."""

    def review_reservations(self) -> list[ReservationRow]:
        """검토 건(origin=review, 또는 origin 없음)이 예약한 번호 전부. review_id·part_no 순."""

    def parts_without_used_reservation(self) -> list[str]:
        """같은 번호의 used 예약이 없는 :Part 품번(형식 무관). 품번순."""

    def part_provenance(self) -> list[PartProvenanceRow]:
        """모든 :Part의 출처와 같은 번호의 used 예약(형식 무관). 품번순."""

    def supply_provenance(self) -> list[SupplyRow]:
        """모든 SUPPLIES 관계의 출처(검사 16). 협력사 코드·품번순."""


def provenance_row(part_no: str, record_origin: str | None, created_by_review: str | None, has_used: bool,
                   used_origin: str | None, used_review_id: str | None) -> PartProvenanceRow:
    """두 구현이 같은 규칙으로 행을 만든다. used 예약의 origin이 없으면(이전 데이터) review로 본다(D15 ②, D4: Python에서 해석)."""
    origin = (used_origin if used_origin is not None else ORIGIN_REVIEW) if has_used else None
    return PartProvenanceRow(part_no=part_no, record_origin=record_origin, created_by_review=created_by_review,
                             has_used=has_used, used_origin=origin, used_review_id=used_review_id if has_used else None)


def _native(value: Any) -> datetime | None:
    """Neo4j DateTime이면 파이썬 datetime으로. 없으면 None."""
    if value is None:
        return None
    to_native = getattr(value, "to_native", None)
    return to_native() if callable(to_native) else value


class Neo4jRegistryAudit:
    def __init__(self, client: Neo4jClient) -> None:
        self.client = client

    def review_reservations(self) -> list[ReservationRow]:
        def read(tx: Any) -> list[ReservationRow]:
            return [ReservationRow(review_id=r["review_id"], part_no=r["part_no"], status=r["status"],
                                   created_at=_native(r["created_at"]), void_reason=r["void_reason"])
                    for r in tx.run(REVIEW_RESERVATIONS, review_origin=ORIGIN_REVIEW)]
        return self.client.read(read)

    def parts_without_used_reservation(self) -> list[str]:
        return self.client.read(lambda tx: [str(r["part_no"]) for r in tx.run(PARTS_WITHOUT_USED_RESERVATION)])

    def part_provenance(self) -> list[PartProvenanceRow]:
        def read(tx: Any) -> list[PartProvenanceRow]:
            return [provenance_row(str(r["part_no"]), r["record_origin"], r["created_by_review"], bool(r["has_used"]),
                                   r["used_origin"], r["used_review_id"])
                    for r in tx.run(PART_PROVENANCE)]
        return self.client.read(read)

    def supply_provenance(self) -> list[SupplyRow]:
        return self.client.read(lambda tx: [SupplyRow(str(r["supplier"]), str(r["part_no"]), r["review_id"], r["source"])
                                            for r in tx.run(SUPPLY_PROVENANCE)])


class InMemoryRegistryAudit:
    """InMemoryProductRepo(단위 테스트·gold·데모 백엔드)의 예약과 품목 출처를 같은 의미로 읽는다.
    저장소의 dict를 직접 훑지 않고 reservations_snapshot()(잠금 안에서 뜬 사본)을 읽는다(CR-008 U1b: 다른 스레드의 예약과 겹쳐도
    'dictionary changed size during iteration'이 나지 않는다)."""

    def __init__(self, repo: InMemoryProductRepo) -> None:
        self.repo = repo

    def review_reservations(self) -> list[ReservationRow]:
        snap = self.repo.reservations_snapshot()
        rows = [ReservationRow(review_id=review_id, part_no=r.part_no, status=r.status, created_at=r.created_at,
                               void_reason=r.void_reason)
                for review_id, history in snap.reservations.items() for r in history
                if r.origin == ORIGIN_REVIEW]
        return sorted(rows, key=lambda r: (r.review_id, r.part_no))

    def parts_without_used_reservation(self) -> list[str]:
        snap = self.repo.reservations_snapshot()
        used = {r.part_no for rs in snap.reservations.values() for r in rs if r.status == "used"}
        used |= {p for p, r in snap.seed_reservations.items() if r.status == "used"}
        return sorted(p for p in snap.parts if p not in used)

    def part_provenance(self) -> list[PartProvenanceRow]:
        """검토 건 예약(reservations)과 시드 예약(seed_reservations, review_id 없음)을 함께 읽는다(D15)."""
        snap = self.repo.reservations_snapshot()
        used: dict[str, tuple[str, str | None]] = {}  # part_no -> (origin, review_id)
        for review_id, history in snap.reservations.items():
            used.update({r.part_no: (r.origin, review_id) for r in history if r.status == "used"})
        used.update({p: (r.origin, None) for p, r in snap.seed_reservations.items() if r.status == "used"})
        rows = []
        for part_no, part in sorted(snap.parts.items()):
            origin, review_id = used.get(part_no, (None, None))
            rows.append(provenance_row(part_no, part.record_origin, part.created_by_review, part_no in used,
                                       origin, review_id))
        return rows

    def supply_provenance(self) -> list[SupplyRow]:
        snap = self.repo.reservations_snapshot()
        return [SupplyRow(supplier, part_no, row["review_id"], row["source"])
                for (supplier, part_no), row in sorted(snap.supplies.items())]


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
        return VOID_REJECTED
    if task["status"] == REGISTERED_STATUS and task["part_no"] != part_no:
        return VOID_LINKED
    return None


def _last(rows: list[ReservationRow]) -> ReservationRow:
    """그 검토 건의 마지막 예약: created_at이 가장 늦은 것(없는 이전 데이터는 가장 앞), 같으면 품번이 큰 것(번호는 올라가기만 한다)."""
    return max(rows, key=lambda r: (r.created_at is not None, r.created_at or datetime.min, r.part_no))


def audit_reservations(audit: RegistryAudit, task_of: Callable[[str], ReviewTaskRecord | None], fmt: PartNoFormat,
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
            elif row.status == "void" and row.void_reason == VOID_REJECTED and task["status"] != REJECTED_STATUS:
                found.rejected_not_recorded.append({**base, "part_no": row.part_no})
        last = _last(history)
        if task["reserved_part_no"] != last.part_no:
            found.reserved_copy_mismatch.append({**base, "ops_reserved_part_no": task["reserved_part_no"],
                                                 "last_reserved_part_no": last.part_no})
    return found


@dataclass(frozen=True)
class ProvenanceFindings:
    """출처 검사 6·7·8(CR-002 D15)의 결과. 모두 보고만 한다(--apply로 고치지 않는다).

    검사 7(P2)은 두 갈래다. 7a는 review인데 created_by_review가 없고, 7b는 seed·import인데 created_by_review가 있다
    (CR-002 U5. U2~U4 코드로 seed load한 DB의 'seed' 표지값도 여기 걸리고 migrate parts --apply가 지운다).
    ULID 형식은 보지 않는다(이전 값은 migrate의 unknown → 6)."""

    missing_origin: list[dict[str, Any]] = field(default_factory=list)  # 6 출처 없음(이전 전) [{part_no, created_by_review}]
    review_without_creator: list[str] = field(default_factory=list)  # 7a record_origin=review인데 created_by_review 없음(P2)
    # 7b record_origin이 seed·import인데 created_by_review가 있음(P2) [{part_no, record_origin, created_by_review}]
    creator_without_review: list[dict[str, Any]] = field(default_factory=list)
    reservation_mismatch: list[dict[str, Any]] = field(default_factory=list)  # 8 현재 형식인데 used 예약 출처가 다름(P5)

    @property
    def count(self) -> int:
        return (len(self.missing_origin) + len(self.review_without_creator) + len(self.creator_without_review)
                + len(self.reservation_mismatch))


def reservation_disagrees(row: PartProvenanceRow) -> bool:
    """검사 8(P5): used 예약의 출처가 record_origin과 다르거나, review인데 예약 review_id가 created_by_review와 다르다.
    비교는 Python으로 한다(D4: None != ULID가 참이라 소유자 없는 쪽도 잡는다). 시드면 review_id를 비교하지 않는다."""
    if row.used_origin != row.record_origin:
        return True
    return row.record_origin == ORIGIN_REVIEW and row.used_review_id != row.created_by_review


def audit_provenance(rows: list[PartProvenanceRow], fmt: PartNoFormat) -> ProvenanceFindings:
    """검사 6·7a·7b·8. 한 품목을 여러 검사에서 겹쳐 세지 않는다.

    - 6: 출처가 없으면 여기서만 보고하고 7·8은 보지 않는다(`registry migrate parts --apply`가 채운다)
    - 7a: review인데 created_by_review가 없으면 여기서만 보고한다(같은 원인이 8의 review_id 비교에도 걸리므로)
    - 7b: review가 아닌데(seed·import) created_by_review가 있으면 여기서만 보고한다
    - 8: 현재 형식(fmt.matches)이고 used 예약이 있는 행만 본다. 예약이 없으면 검사 3, 다른 접두어는 대상이 아니다
    """
    found = ProvenanceFindings()
    for row in rows:
        if row.record_origin is None:
            found.missing_origin.append({"part_no": row.part_no, "created_by_review": row.created_by_review})
        elif row.record_origin == ORIGIN_REVIEW and row.created_by_review is None:
            found.review_without_creator.append(row.part_no)
        elif row.record_origin != ORIGIN_REVIEW and row.created_by_review is not None:
            found.creator_without_review.append({"part_no": row.part_no, "record_origin": row.record_origin,
                                                 "created_by_review": row.created_by_review})
        elif row.has_used and fmt.matches(row.part_no) and reservation_disagrees(row):
            found.reservation_mismatch.append({
                "part_no": row.part_no, "record_origin": row.record_origin, "created_by_review": row.created_by_review,
                "used_origin": row.used_origin, "used_review_id": row.used_review_id})
    return found


@dataclass(frozen=True)
class SupplyFindings:
    """협력사 단가 검사 16(KAN-supplier-price 6절)의 결과. 보고만 한다(--apply로 고치지 않는다).

    16a: SUPPLIES에 review_id가 없다(운영 DB와 이을 키가 없다). 16b: review_id가 이 운영 DB에 없다(운영 DB를 새로 만들었거나
    다른 DB의 건이거나, 검토 건 행이 지워짐). 한 관계를 두 검사에 겹쳐 세지 않는다."""

    missing_review: list[dict[str, Any]] = field(default_factory=list)  # 16a [{supplier, part_no, source}]
    unknown_review: list[dict[str, Any]] = field(default_factory=list)  # 16b [{supplier, part_no, review_id}]

    @property
    def count(self) -> int:
        return len(self.missing_review) + len(self.unknown_review)


def audit_supplies(rows: list[SupplyRow], review_known: Callable[[str], bool]) -> SupplyFindings:
    """검사 16. review_known은 운영 DB에 그 검토 건이 있는지(ops.get_review_task is not None). 같은 review_id는 한 번만 묻는다."""
    found = SupplyFindings()
    known: dict[str, bool] = {}
    for row in rows:
        if row.review_id is None:
            found.missing_review.append({"supplier": row.supplier, "part_no": row.part_no, "source": row.source})
            continue
        if row.review_id not in known:
            known[row.review_id] = review_known(row.review_id)
        if not known[row.review_id]:
            found.unknown_review.append({"supplier": row.supplier, "part_no": row.part_no, "review_id": row.review_id})
    return found
