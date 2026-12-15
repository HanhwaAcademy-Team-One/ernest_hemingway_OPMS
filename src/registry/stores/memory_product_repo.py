"""시드를 읽는 메모리 제품 저장소(PRD 10.6절). gold test, 단위 테스트, 데모 백엔드가 쓴다.

Neo4jProductRepo와 같은 의미다. find_candidates는 고정 버전의 클래스 목록과 blocking_key로 거르고, 예약·순번·등록도 같다.
register_part는 복사본에 쓰고 성공할 때만 바꿔 넣어 트랜잭션을 흉내 낸다. 규칙 버전 확인은 ontology를 줄 때만 한다.
예약 상태 전환(T3·T4)도 커밋할 때만 반영한다. sequence_prefix·sequence_digits는 :Sequence에 기록된 형식이다(처음 만들 때 fmt).
동시성(CR-008 D9): RLock 하나가 예약·폐기·등록을 직렬화한다(Neo4j의 :Sequence·:OntologyVersion 잠금과 같은 의미).
register_part는 깊은 복사부터 예약 전환까지 메서드 전체를 감싼다(교체만 감싸면 두 등록이 같은 옛 master를 복사해 하나가 사라진다).
다른 스레드의 예약과 함께 예약·품목을 훑는 읽기(InMemoryRegistryAudit)는 reservations_snapshot()으로 잠금 안에서 뜬 사본을 읽는다.
"""

from __future__ import annotations

import copy
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from registry import outbox
from registry.ontology.compiled import CompiledOntology
from registry.ontology.source import OntologySource
from registry.origin import ORIGIN_REVIEW, ORIGIN_SEED, check_origin
from registry.part_no import VOID_LINKED, PartNoFormat, check_void_reason
from registry.stores.product_repo import (
    RESERVATION_NOT_ACTIVE, CandidateScope, RegisterRequest, RegisterResult, Rollback, SupplierNameConflict,
    decide_supply, format_to_record, new_event_stamp, no_free_number, reserve_candidates, revalidation_errors, rolled_back,
    seed_reservation_seqs, supplier_missing, supply_event,
)
from registry.stores.seed import SEED_SOURCE, plan_seed, supplier_part_key
from registry.supply import check_supplier_code, check_supplier_name


def _now() -> str:
    return datetime.now(UTC).isoformat()


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def epoch_millis(text: str | None) -> int | None:
    """ISO 시각 문자열 → epoch 밀리초(Neo4j datetime.epochMillis와 같이 밀리초 아래는 버린다). 읽을 수 없으면 None.
    시간대가 없는 값은 UTC로 본다."""
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return (moment - _EPOCH) // timedelta(milliseconds=1)


@dataclass
class _Part:
    part_no: str
    class_code: str
    values: dict[str, Any]
    blocking_key: str | None
    created_by_review: str | None  # record_origin=review면 ULID, seed·import면 None(CR-002 D3). 기본값을 두지 않는다
    created_at: str = field(default_factory=_now)
    # 출처(origin.ORIGINS, CR-002 D1). 기본값 없는 키워드 필드: 위치 인자로 넘긴 created_by_review가 출처 자리에 들어가지 않게 한다
    record_origin: str = field(kw_only=True)


@dataclass
class _Reservation:
    """Neo4j의 (:PartReservation)과 같은 모양(D20). 번호마다 하나."""

    part_no: str
    status: str  # active·used·void
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    voided_at: datetime | None = None
    void_reason: str | None = None
    origin: str = ORIGIN_REVIEW  # review·seed(origin.ORIGINS)
    used_at: datetime | None = None


@dataclass(frozen=True)
class RepoSnapshot:
    """reservations_snapshot()의 결과. 잠금 안에서 뜬 사본이라 훑는 동안 다른 스레드가 예약·폐기·등록해도 바뀌지 않는다."""

    reservations: dict[str, list[_Reservation]]  # review_id -> 이력(예약 객체도 사본)
    seed_reservations: dict[str, _Reservation]  # part_no -> 시드 예약(사본)
    parts: dict[str, _Part]  # part_no -> 품목(등록은 master를 통째로 바꾸므로 dict 사본이면 된다)
    supplies: dict[tuple[str, str], dict[str, str | None]]  # (협력사, part_no) -> 단가 행(사본)


@dataclass
class _Master:
    """트랜잭션 단위로 복사하는 쓰기 대상."""

    parts: dict[str, _Part] = field(default_factory=dict)
    supplier_parts: dict[str, str] = field(default_factory=dict)  # 비교 키 -> part_no
    supplier_part_refs: dict[str, dict[str, str]] = field(default_factory=dict)  # 비교 키 -> {supplier, supplier_part_no, source}
    source_docs: dict[str, set[str]] = field(default_factory=dict)  # doc_id -> 연결된 part_no
    # (협력사 코드, part_no) -> {unit_price, currency, source, review_id}. suppliers와 달리 master 안이라 트랜잭션과 함께 롤백된다
    supplies: dict[tuple[str, str], dict[str, str | None]] = field(default_factory=dict)
    # outbox 이벤트(KAN-supplier-price 7절): event_key -> {event_id, type, occurred_at, payload(JSON 문자열), record_origin}.
    # Neo4j의 :OutboxEvent와 같은 모양이고, master 안이라 트랜잭션(복사본)과 함께 롤백된다. event_key가 이미 있으면 쓰지 않는다(MERGE ON CREATE)
    outbox: dict[str, dict[str, str]] = field(default_factory=dict)


@dataclass
class InMemoryProductRepo:
    master: _Master = field(default_factory=_Master)
    next_sequence: int = 1
    reservations: dict[str, list[_Reservation]] = field(default_factory=dict)  # review_id -> 이력(폐기 번호도 남긴다)
    ontology: OntologySource | None = None  # 주면 등록 순간 규칙 버전을 확인한다
    suppliers: dict[str, str] = field(default_factory=dict)  # 협력사 코드 -> 이름(시드)
    fmt: PartNoFormat = field(kw_only=True)  # 기본값이 없다(Neo4jProductRepo와 같이 생성자로 받는다)
    seed_reservations: dict[str, _Reservation] = field(default_factory=dict)  # part_no -> origin=seed인 used 예약(T0)
    sequence_prefix: str | None = None  # :Sequence에 기록된 형식. 비우면 처음 만들 때처럼 fmt를 기록한다
    sequence_digits: int | None = None
    # 예약·폐기·등록의 잠금(D9). 재진입: 등록의 예약 전환(T4)이 void_active_reservation을 부른다
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.sequence_prefix is None and self.sequence_digits is None:
            self.sequence_prefix, self.sequence_digits = self.fmt.prefix, self.fmt.digits

    @classmethod
    def from_seed(cls, snapshot: CompiledOntology, seed_dir: Path, ontology: OntologySource | None = None, *,
                  fmt: PartNoFormat) -> InMemoryProductRepo:
        """seed load와 같은 검사(plan_seed, 형식 검사)를 거친 시드로 채운다. 현재 형식의 시드 품번은 used 예약을 갖고(T0)
        순번은 그 최대 순번 다음이 된다. 다른 접두어의 시드는 예약 없이 들어온다(D-a2)."""
        plan = plan_seed(snapshot, seed_dir)
        repo = cls(ontology=ontology, suppliers=dict(plan.suppliers), fmt=fmt)
        seqs = seed_reservation_seqs(repo.fmt, [row.part_no for row in plan.parts])
        check_origin(ORIGIN_SEED)
        # 시드 전체가 한 순간에 적재된 것으로 본다. 실제 seed load는 한 트랜잭션이라 시각이 모두 같고, 부품마다 now()를 부르면
        # 검색 정렬(점수 → created_ms 내림차순 → 품번)의 둘째 키가 실행 속도에 따라 갈려 같은 점수의 순서가 바뀐다
        loaded_at = datetime.now(UTC)
        for part_no in seqs:
            repo.seed_reservations[part_no] = _Reservation(part_no, "used", origin=ORIGIN_SEED, used_at=loaded_at)
        repo.next_sequence = max([repo.next_sequence, *(seq + 1 for seq in seqs.values())])
        for row in plan.parts:
            repo.master.parts[row.part_no] = _Part(row.part_no, row.class_code, dict(row.values), row.blocking_key,
                                                   None, created_at=loaded_at.isoformat(), record_origin=ORIGIN_SEED)
            for sp in row.supplier_parts:
                repo.master.supplier_parts[sp["key"]] = row.part_no
                repo.master.supplier_part_refs[sp["key"]] = {"supplier": sp["supplier"],
                                                             "supplier_part_no": sp["supplier_part_no"],
                                                             "source": SEED_SOURCE}
        return repo

    @property
    def parts(self) -> dict[str, _Part]:
        return self.master.parts

    def find_by_supplier_part(self, supplier: str, supplier_part_no: str) -> str | None:
        key = supplier_part_key(supplier, supplier_part_no)
        return None if key is None else self.master.supplier_parts.get(key)

    def find_candidates(self, class_codes: list[str], blocking_key: str | None) -> list[dict[str, Any]]:
        return self._candidates(self.master, class_codes, blocking_key)

    @classmethod
    def _candidates(cls, master: _Master, class_codes: list[str], blocking_key: str | None) -> list[dict[str, Any]]:
        wanted = set(class_codes)
        return [cls._view(p) for p in sorted(master.parts.values(), key=lambda p: p.part_no)
                if p.class_code in wanted and (blocking_key is None or p.blocking_key == blocking_key)]

    def get_part(self, part_no: str) -> dict[str, Any] | None:
        part = self.master.parts.get(part_no)
        return self._view(part) if part else None

    def reservations_snapshot(self) -> RepoSnapshot:
        """예약·시드 예약·품목의 사본(CR-008 U1b). 잠금 안에서 복사한다(훑는 동안 dict 크기가 바뀌지 않게)."""
        with self._lock:
            return RepoSnapshot(
                reservations={rid: [copy.copy(r) for r in history] for rid, history in self.reservations.items()},
                seed_reservations={p: copy.copy(r) for p, r in self.seed_reservations.items()},
                parts=dict(self.master.parts),
                supplies={key: dict(row) for key, row in self.master.supplies.items()})

    def reserve_part_no(self, review_id: str) -> str:
        with self._lock:
            if format_to_record(self.fmt, self.sequence_prefix, self.sequence_digits, self.next_sequence,
                                lambda: any(self.reservations.values())):
                self.sequence_prefix, self.sequence_digits = self.fmt.prefix, self.fmt.digits
            history = self.reservations.setdefault(review_id, [])
            # Neo4j와 같이 used(T7, D-c)를 먼저, 다음 active(T2)
            existing = next((r for status in ("used", "active") for r in history if r.status == status), None)
            if existing is not None:
                return existing.part_no
            taken = {r.part_no for rs in self.reservations.values() for r in rs} | set(self.seed_reservations) \
                | set(self.master.parts)
            # Neo4j와 같이 순번부터 후보 창에서 예약도 :Part도 없는 첫 번호(R2). 창이 모두 차 있으면 예약하지 않는다
            candidates = reserve_candidates(self.fmt, self.next_sequence)
            free = next(((i, p) for i, p in enumerate(candidates) if p not in taken), None)
            if free is None:
                raise no_free_number(self.fmt, self.next_sequence)
            offset, part_no = free
            check_origin(ORIGIN_REVIEW)
            self.next_sequence += offset + 1
            history.append(_Reservation(part_no, "active"))
            return part_no

    def void_active_reservation(self, review_id: str, reason: str) -> str | None:
        with self._lock:
            check_void_reason(reason)
            voided = [self._void(r, reason) for r in self.reservations.get(review_id, []) if r.status == "active"]
            return voided[0] if voided else None

    @staticmethod
    def _void(reservation: _Reservation, reason: str) -> str:
        reservation.status, reservation.voided_at, reservation.void_reason = "void", datetime.now(UTC), reason
        return reservation.part_no

    def _active(self, review_id: str, part_no: str) -> _Reservation | None:
        """T3가 매치하는 예약: 그 검토 건(origin=review)의 그 번호이고 active."""
        return next((r for r in self.reservations.get(review_id, [])
                     if (r.part_no, r.status, r.origin) == (part_no, "active", ORIGIN_REVIEW)), None)

    def parts_created_by_review(self) -> list[dict[str, str | None]]:
        # Neo4j와 같이 출처로 고른다(CR-002 D6). created_by_review(시드는 None)로 거르지 않는다
        return [{"part_no": p.part_no, "review_id": p.created_by_review}
                for p in sorted(self.master.parts.values(), key=lambda p: p.part_no)
                if p.record_origin == ORIGIN_REVIEW]

    def register_part(self, request: RegisterRequest) -> RegisterResult:
        with self._lock:  # 깊은 복사 → 다시 판정 → master 교체 → 예약 전환이 한 잠금 안(D9)
            work = copy.deepcopy(self.master)
            transitions: list[Callable[[], object]] = []  # 커밋할 때만 반영하는 예약 상태 전환(T3·T4)
            try:
                result = self._register(work, request, transitions)
            except Rollback as rollback:
                return rollback.result
            if result.outcome == "committed":
                self.master = work
                for transition in transitions:
                    transition()
            return result

    def _register(self, m: _Master, r: RegisterRequest, transitions: list[Callable[[], object]]) -> RegisterResult:
        if r.part_no in m.source_docs.get(r.doc_id, set()):  # 2 커밋까지 끝난 재실행
            result = RegisterResult("committed", final_values=dict(m.parts[r.part_no].values))
            if r.supplies is not None:  # Neo4jProductRepo와 같이: 같은 문서의 다른 검토 건이 먼저 이 품번을 잇었어도 이 건의 단가를 쓴다
                self._write_supplies(m, r)
                if r.dry_run:
                    raise Rollback(RegisterResult("dry_run", final_values=result.final_values, data=result.data))
            if not r.link:
                return result
            # M15(CR-012): Neo4j와 같이 연결이면 이 검토 건의 남은 active 예약을 푼다(커밋할 때만 반영). dry_run이면 되돌린다
            transitions.append(lambda: self.void_active_reservation(r.review_id, VOID_LINKED))
            if r.dry_run:
                raise Rollback(RegisterResult("dry_run", final_values=result.final_values, data=result.data))
            return result
        current = self.ontology.current_version() if self.ontology is not None else r.pinned_version
        if current != r.pinned_version:
            raise rolled_back("ontology_changed", **{"from": r.pinned_version, "to": current})
        if r.link:
            if r.part_no not in m.parts:
                raise rolled_back("revalidation_failed", props=[], reason="link_target_missing")
        else:
            self._create(m, r)
        self._link_supplier_part(m, r)
        self._write_supplies(m, r)
        m.source_docs.setdefault(r.doc_id, set()).add(r.part_no)
        part = m.parts[r.part_no]
        errors = revalidation_errors(r.revalidate(part.class_code, dict(part.values)))
        if errors and not r.link:
            raise rolled_back("revalidation_failed", props=errors)
        data = {"linked_part_errors": errors} if errors else {}
        # Neo4j와 같이 dry_run 롤백 지점 앞에서 전환을 정한다. 신규인데 예약이 active가 아니면 롤백(D-b)
        if r.link:
            transitions.append(lambda: self.void_active_reservation(r.review_id, VOID_LINKED))  # T4
        else:
            reservation = self._active(r.review_id, r.part_no)
            if reservation is None:
                raise rolled_back("part_no_collision", part_no=r.part_no, reason=RESERVATION_NOT_ACTIVE)
            transitions.append(lambda: self._use(reservation))  # T3
        if r.dry_run:
            raise Rollback(RegisterResult("dry_run", final_values=dict(part.values), data=data))
        return RegisterResult("committed", final_values=dict(part.values), data=data)

    def _create(self, m: _Master, r: RegisterRequest) -> None:
        appeared = [d for d in r.rescore(self._candidates(m, r.class_codes, r.blocking_key))
                    if d["verdict"] == "confirmed"]
        if appeared:
            raise Rollback(RegisterResult("stale", "duplicate_appeared", {"duplicates": appeared}))
        existing = m.parts.get(r.part_no)
        if existing is not None and existing.created_by_review != r.review_id:  # Python !=라 None 소유자도 막는다(D4·D5)
            raise rolled_back("part_no_collision", part_no=r.part_no, created_by_review=existing.created_by_review,
                              record_origin=existing.record_origin)
        # Neo4j의 ON CREATE와 같이 출처는 처음 만들 때만 정한다(같은 검토 건의 품목이면 그 출처를 그대로 둔다)
        check_origin(ORIGIN_REVIEW)
        origin = existing.record_origin if existing is not None else ORIGIN_REVIEW
        m.parts[r.part_no] = _Part(r.part_no, r.class_code, dict(r.values), r.blocking_key, r.review_id,
                                   record_origin=origin)

    @staticmethod
    def _use(reservation: _Reservation) -> None:
        reservation.status, reservation.used_at = "used", datetime.now(UTC)

    @staticmethod
    def _link_supplier_part(m: _Master, r: RegisterRequest) -> None:
        sp = r.supplier_part
        key = None if sp is None else supplier_part_key(sp["supplier"], sp["supplier_part_no"])
        if sp is None or key is None:  # 비교 키가 빈 협력사 품번은 '없음'이다
            return
        owner = m.supplier_parts.setdefault(key, r.part_no)
        if owner != r.part_no:
            raise rolled_back("supplier_part_taken", supplier_part_no=sp["supplier_part_no"], part_no=owner)
        # Neo4j와 같이 비교 키 노드는 처음 만든 표기를, 연결은 처음 출처를 남긴다(ON CREATE, CR-002 D9)
        m.supplier_part_refs.setdefault(key, {"supplier": sp["supplier"], "supplier_part_no": sp["supplier_part_no"],
                                              "source": sp.get("source", "input")})

    def _write_supplies(self, m: _Master, r: RegisterRequest) -> None:
        """Neo4jProductRepo._write_supplies와 같은 뜻. 협력사가 없으면 만들지 않고 롤백한다(:Supplier는 MATCH로만 찾는다).
        협력사는 suppliers(시드·supplier add)나 협력사 품번 연결(Neo4j의 MERGE (:Supplier)와 같다)로 있다. 잠금은 register_part의 RLock이 한다."""
        w = r.supplies
        if w is None:
            return
        if w.supplier not in self.suppliers and all(ref["supplier"] != w.supplier for ref in m.supplier_part_refs.values()):
            raise supplier_missing(w.supplier)
        existing = self._supply_row(m, w.supplier, r.part_no)
        action = decide_supply(existing, w, r.part_no)
        if action == "create":
            m.supplies[(w.supplier, r.part_no)] = {"unit_price": w.unit_price, "currency": w.currency, "source": w.source,
                                                   "review_id": r.review_id}
        elif action == "update":  # 값만 바꾼다. source·review_id는 처음 값을 둔다
            m.supplies[(w.supplier, r.part_no)].update(unit_price=w.unit_price, currency=w.currency)
        if action != "keep":  # keep은 이벤트가 없다
            self._emit(m, supply_event(action, existing, w, r))

    @staticmethod
    def _emit(m: _Master, draft: outbox.OutboxDraft) -> None:
        """Neo4j의 MERGE_OUTBOX_EVENT와 같이 event_key가 이미 있으면 아무것도 쓰지 않는다(event_id 불변)."""
        if draft.event_key not in m.outbox:
            event_id, occurred_at = new_event_stamp()
            m.outbox[draft.event_key] = {"event_id": event_id, "type": draft.type, "occurred_at": occurred_at,
                                         "payload": draft.payload, "record_origin": draft.record_origin}

    @staticmethod
    def _supply_row(m: _Master, supplier: str, part_no: str) -> dict[str, Any] | None:
        row = m.supplies.get((supplier, part_no))
        return None if row is None else {"supplier": supplier, "part_no": part_no, **row}

    @staticmethod
    def _view(part: _Part) -> dict[str, Any]:
        return {"part_no": part.part_no, "class_code": part.class_code, "values": dict(part.values)}

    # ---- 웹 조회(Step 10)

    def list_parts(self, class_codes: list[str] | None, q: str | None, page: int,
                   size: int) -> tuple[list[dict[str, Any]], int]:
        needle = q.lower() if q else None

        def hit(p: _Part) -> bool:
            texts = [p.part_no, *(str(v) for v in p.values.values() if v is not None)]
            return needle is None or any(needle in t.lower() for t in texts)

        wanted = None if class_codes is None else set(class_codes)
        rows = [p for p in self.master.parts.values() if (wanted is None or p.class_code in wanted) and hit(p)]
        rows.sort(key=lambda p: p.part_no)
        rows.sort(key=lambda p: p.created_at, reverse=True)  # 최근 등록부터, 같으면 품번순
        start = (page - 1) * size
        return [{**self._view(p), "created_at": p.created_at} for p in rows[start:start + size]], len(rows)

    def get_part_detail(self, part_no: str) -> dict[str, Any] | None:
        part = self.master.parts.get(part_no)
        if part is None:
            return None
        refs = [ref for key, ref in self.master.supplier_part_refs.items() if self.master.supplier_parts.get(key) == part_no]
        return {**self._view(part), "created_at": part.created_at, "created_by_review": part.created_by_review,
                "record_origin": part.record_origin,
                "supplier_parts": sorted(({**ref, "supplier_name": self.suppliers.get(ref["supplier"], ref["supplier"])}
                                          for ref in refs), key=lambda s: (s["supplier"], s["supplier_part_no"])),
                "doc_ids": [doc for doc, parts in self.master.source_docs.items() if part_no in parts]}

    def list_suppliers(self) -> list[dict[str, str]]:
        return [{"code": code, "name": name} for code, name in sorted(self.suppliers.items())]

    def create_supplier(self, code: str, name: str) -> bool:
        check_supplier_code(code)
        name = check_supplier_name(name)
        with self._lock:
            existing = self.suppliers.get(code)
            if existing is not None and existing != name:
                raise SupplierNameConflict(code, existing, name)
            self.suppliers[code] = name
            if existing is None:  # 새로 만든 협력사만 이벤트를 낸다. master는 register_part가 같은 잠금 안에서만 바꾼다
                self._emit(self.master, outbox.supplier_created(code, name))
            return existing is None

    def find_supply(self, supplier: str, part_no: str) -> dict[str, Any] | None:
        return self._supply_row(self.master, supplier, part_no)

    def list_supplies(self, supplier: str | None, part_no: str | None, page: int,
                      size: int) -> tuple[list[dict[str, Any]], int]:
        master = self.master  # 한 번 읽은 master를 끝까지 쓴다
        keys = sorted(k for k in master.supplies if (supplier is None or k[0] == supplier) and (part_no is None or k[1] == part_no))
        start = (page - 1) * size
        return [self._supply_row(master, *k) for k in keys[start:start + size]], len(keys)  # type: ignore[misc]

    def list_outbox_events(self, since: str | None, limit: int, event_type: str | None) -> list[dict[str, Any]]:
        outbox.check_outbox_read(since, limit, event_type)
        master = self.master  # 한 번 읽은 master를 끝까지 쓴다
        rows = sorted((outbox.event_row(key, e["event_id"], e["type"], e["occurred_at"], e["payload"], e["record_origin"])
                       for key, e in master.outbox.items()
                       if (since is None or e["event_id"] > since) and (event_type is None or e["type"] == event_type)),
                      key=lambda row: row["event_id"])
        return rows[:limit]

    def count_by_class(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for part in self.master.parts.values():
            counts[part.class_code] = counts.get(part.class_code, 0) + 1
        return counts

    def value_counts(self, class_codes: list[str], prop_key: str) -> list[tuple[Any, int]]:
        wanted = set(class_codes)
        counts: dict[Any, int] = {}
        for part in self.master.parts.values():
            if part.class_code in wanted:
                value = part.values.get(prop_key)
                counts[value] = counts.get(value, 0) + 1
        return list(counts.items())

    def get_part_details(self, part_nos: Sequence[str]) -> dict[str, dict[str, Any]]:
        details = ((no, self.get_part_detail(no)) for no in dict.fromkeys(part_nos))
        return {no: detail for no, detail in details if detail is not None}

    def part_nos_created_by(self, review_id: str) -> list[str]:
        return sorted(p.part_no for p in self.master.parts.values() if p.created_by_review == review_id)

    def supplier_part_counts(self) -> list[dict[str, Any]]:
        """Neo4j와 같이 협력사마다 연결된 협력사 품번 수와 그 품번이 가리키는 서로 다른 품번 수(값은 담지 않는다)."""
        keys: dict[str, list[str]] = {}
        for key, ref in self.master.supplier_part_refs.items():
            keys.setdefault(ref["supplier"], []).append(key)
        codes = sorted({*self.suppliers, *keys})
        return [{"supplier": code, "name": self.suppliers.get(code, code), "supplier_part_count": len(keys.get(code, [])),
                 "part_count": len({self.master.supplier_parts[k] for k in keys.get(code, []) if k in self.master.supplier_parts})}
                for code in codes]

    def search_candidates(self, scopes: Sequence[CandidateScope], limit: int) -> list[dict[str, Any]]:
        """Neo4j와 같은 뜻(CR-005 PS10): scope마다 클래스 집합 ∩ 키 집합, part_no 중복 제거, limit개에서 멈춘다.
        한 번 읽은 master를 끝까지 쓴다(한 읽기 트랜잭션). 같은 입력에 같은 결과가 나오게 scope 안은 품번순으로 읽는다."""
        master = self.master
        found: dict[str, dict[str, Any]] = {}
        for scope in scopes:
            wanted, keys = set(scope.class_codes), None if scope.blocking_keys is None else set(scope.blocking_keys)
            for part in sorted(master.parts.values(), key=lambda p: p.part_no):
                if len(found) >= limit:
                    return list(found.values())
                if part.class_code in wanted and (keys is None or part.blocking_key in keys):
                    found.setdefault(part.part_no, {**self._view(part), "created_at": part.created_at or None,
                                                    "created_ms": epoch_millis(part.created_at)})
        return list(found.values())
