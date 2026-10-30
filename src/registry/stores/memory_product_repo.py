"""시드를 읽는 메모리 제품 저장소(PRD 10.6절). gold test, 단위 테스트, 데모 백엔드가 쓴다.

Neo4jProductRepo와 같은 의미다. find_candidates는 고정 버전의 클래스 목록과 blocking_key로 거르고, 예약·순번·등록도 같다.
register_part는 복사본에 쓰고 성공할 때만 바꿔 넣어 트랜잭션을 흉내 낸다. 규칙 버전 확인은 ontology를 줄 때만 한다.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from registry.ontology.compiled import CompiledOntology
from registry.ontology.source import OntologySource
from registry.stores.product_repo import (
    RegisterRequest, RegisterResult, ReservationWindowFull, Rollback, check_void_reason, reserve_candidates,
    revalidation_errors, rolled_back,
)
from registry.stores.seed import SEED_SOURCE, plan_seed, supplier_part_key

SEED_REVIEW = "seed"


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class _Part:
    part_no: str
    class_code: str
    values: dict[str, Any]
    blocking_key: str | None
    created_by_review: str = SEED_REVIEW
    created_at: str = field(default_factory=_now)


@dataclass
class _Reservation:
    """Neo4j의 (:PartReservation)과 같은 모양(D20). 번호마다 하나."""

    part_no: str
    status: str  # active·void
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    voided_at: datetime | None = None
    void_reason: str | None = None


@dataclass
class _Master:
    """트랜잭션 단위로 복사하는 쓰기 대상."""

    parts: dict[str, _Part] = field(default_factory=dict)
    supplier_parts: dict[str, str] = field(default_factory=dict)  # 비교 키 -> part_no
    supplier_part_refs: dict[str, dict[str, str]] = field(default_factory=dict)  # 비교 키 -> {supplier, supplier_part_no, source}
    source_docs: dict[str, set[str]] = field(default_factory=dict)  # doc_id -> 연결된 part_no


@dataclass
class InMemoryProductRepo:
    master: _Master = field(default_factory=_Master)
    next_sequence: int = 1
    reservations: dict[str, list[_Reservation]] = field(default_factory=dict)  # review_id -> 이력(폐기 번호도 남긴다)
    ontology: OntologySource | None = None  # 주면 등록 순간 규칙 버전을 확인한다
    suppliers: dict[str, str] = field(default_factory=dict)  # 협력사 코드 -> 이름(시드)

    @classmethod
    def from_seed(cls, snapshot: CompiledOntology, seed_dir: Path,
                  ontology: OntologySource | None = None) -> InMemoryProductRepo:
        """seed load와 같은 검사(plan_seed)를 거친 시드로 채운다."""
        plan = plan_seed(snapshot, seed_dir)
        repo = cls(ontology=ontology, suppliers=dict(plan.suppliers))
        for row in plan.parts:
            repo.master.parts[row.part_no] = _Part(row.part_no, row.class_code, dict(row.values), row.blocking_key)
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
        return self.master.supplier_parts.get(supplier_part_key(supplier, supplier_part_no))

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

    def reserve_part_no(self, review_id: str) -> str:
        history = self.reservations.setdefault(review_id, [])
        active = next((r for r in history if r.status == "active"), None)
        if active is not None:
            return active.part_no
        taken = {r.part_no for rs in self.reservations.values() for r in rs}
        # Neo4j와 같이 순번부터 후보 창에서 예약되지 않은(active·void 없는) 첫 번호. 창이 모두 차 있으면 예약하지 않는다
        free = next(((i, p) for i, p in enumerate(reserve_candidates(self.next_sequence)) if p not in taken), None)
        if free is None:
            raise ReservationWindowFull(self.next_sequence)
        offset, part_no = free
        self.next_sequence += offset + 1
        history.append(_Reservation(part_no, "active"))
        return part_no

    def void_reservation(self, review_id: str, part_no: str, reason: str) -> None:
        check_void_reason(reason)
        for reservation in self.reservations.get(review_id, []):
            if reservation.part_no == part_no and reservation.status == "active":
                reservation.status, reservation.voided_at, reservation.void_reason = "void", datetime.now(UTC), reason

    def parts_created_by_review(self) -> list[dict[str, str]]:
        return [{"part_no": p.part_no, "review_id": p.created_by_review}
                for p in sorted(self.master.parts.values(), key=lambda p: p.part_no)
                if p.created_by_review != SEED_REVIEW]

    def register_part(self, request: RegisterRequest) -> RegisterResult:
        work = copy.deepcopy(self.master)
        try:
            result = self._register(work, request)
        except Rollback as rollback:
            return rollback.result
        if result.outcome == "committed":
            self.master = work
        return result

    def _register(self, m: _Master, r: RegisterRequest) -> RegisterResult:
        if r.part_no in m.source_docs.get(r.doc_id, set()):  # 2 커밋까지 끝난 재실행
            return RegisterResult("committed", final_values=dict(m.parts[r.part_no].values))
        current = self.ontology.current_version() if self.ontology is not None else r.pinned_version
        if current != r.pinned_version:
            raise rolled_back("ontology_changed", **{"from": r.pinned_version, "to": current})
        if r.link:
            if r.part_no not in m.parts:
                raise rolled_back("revalidation_failed", props=[], reason="link_target_missing")
        else:
            self._create(m, r)
        self._link_supplier_part(m, r)
        m.source_docs.setdefault(r.doc_id, set()).add(r.part_no)
        part = m.parts[r.part_no]
        errors = revalidation_errors(r.revalidate(part.class_code, dict(part.values)))
        if errors and not r.link:
            raise rolled_back("revalidation_failed", props=errors)
        data = {"linked_part_errors": errors} if errors else {}
        if r.dry_run:
            raise Rollback(RegisterResult("dry_run", final_values=dict(part.values), data=data))
        return RegisterResult("committed", final_values=dict(part.values), data=data)

    def _create(self, m: _Master, r: RegisterRequest) -> None:
        appeared = [d for d in r.rescore(self._candidates(m, r.class_codes, r.blocking_key))
                    if d["verdict"] == "confirmed"]
        if appeared:
            raise Rollback(RegisterResult("stale", "duplicate_appeared", {"duplicates": appeared}))
        existing = m.parts.get(r.part_no)
        if existing is not None and existing.created_by_review != r.review_id:
            raise rolled_back("part_no_collision", part_no=r.part_no, created_by_review=existing.created_by_review)
        m.parts[r.part_no] = _Part(r.part_no, r.class_code, dict(r.values), r.blocking_key, r.review_id)

    @staticmethod
    def _link_supplier_part(m: _Master, r: RegisterRequest) -> None:
        sp = r.supplier_part
        if sp is None:
            return
        key = supplier_part_key(sp["supplier"], sp["supplier_part_no"])
        owner = m.supplier_parts.setdefault(key, r.part_no)
        if owner != r.part_no:
            raise rolled_back("supplier_part_taken", supplier_part_no=sp["supplier_part_no"], part_no=owner)
        # Neo4j와 같이 비교 키 노드는 처음 만든 표기를 남긴다(ON CREATE)
        m.supplier_part_refs.setdefault(key, {"supplier": sp["supplier"], "supplier_part_no": sp["supplier_part_no"],
                                              "source": sp.get("source", "input")})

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
                "supplier_parts": sorted(({**ref, "supplier_name": self.suppliers.get(ref["supplier"], ref["supplier"])}
                                          for ref in refs), key=lambda s: (s["supplier"], s["supplier_part_no"])),
                "doc_ids": [doc for doc, parts in self.master.source_docs.items() if part_no in parts]}

    def list_suppliers(self) -> list[dict[str, str]]:
        return [{"code": code, "name": name} for code, name in sorted(self.suppliers.items())]

    def count_by_class(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for part in self.master.parts.values():
            counts[part.class_code] = counts.get(part.class_code, 0) + 1
        return counts
