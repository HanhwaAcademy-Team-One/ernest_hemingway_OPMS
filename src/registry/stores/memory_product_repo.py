"""시드를 읽는 메모리 제품 저장소(PRD 10.6절). gold test, 단위 테스트, 데모 백엔드가 쓴다.

find_candidates는 FIND_CANDIDATES_BLOCKED·FIND_CANDIDATES_FAMILY와 같은 의미를 dict 필터로 구현한다
(고정 버전의 클래스 목록으로 거르고, blocking_key가 있으면 일치하는 것만). 예약·순번도 Neo4j와 같은 의미다.
ProductRepo Protocol과 Neo4jProductRepo는 Step 7, 등록(register_part)은 Step 8에서 더한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from registry.ontology.compiled import CompiledOntology
from registry.stores.seed import plan_seed, supplier_part_key

PART_NO_FORMAT = "P-{:06d}"  # 신규 품번 형식(가정 3절 '품번 형식·순번')


@dataclass
class _Part:
    part_no: str
    class_code: str
    values: dict[str, Any]
    blocking_key: str | None


@dataclass
class _Reservation:
    part_no: str
    status: str  # active·void


@dataclass
class InMemoryProductRepo:
    parts: dict[str, _Part] = field(default_factory=dict)
    supplier_parts: dict[str, str] = field(default_factory=dict)  # 비교 키 -> part_no
    next_sequence: int = 1
    reservations: dict[str, list[_Reservation]] = field(default_factory=dict)  # review_id -> 이력(폐기 번호도 남긴다)

    @classmethod
    def from_seed(cls, snapshot: CompiledOntology, seed_dir: Path) -> InMemoryProductRepo:
        """seed load와 같은 검사(plan_seed)를 거친 시드로 채운다."""
        plan = plan_seed(snapshot, seed_dir)
        repo = cls()
        for row in plan.parts:
            repo.parts[row.part_no] = _Part(row.part_no, row.class_code, dict(row.values), row.blocking_key)
            for sp in row.supplier_parts:
                repo.supplier_parts[sp["key"]] = row.part_no
        return repo

    def find_by_supplier_part(self, supplier: str, supplier_part_no: str) -> str | None:
        return self.supplier_parts.get(supplier_part_key(supplier, supplier_part_no))

    def find_candidates(self, class_codes: list[str], blocking_key: str | None) -> list[dict[str, Any]]:
        wanted = set(class_codes)
        return [self._view(p) for p in sorted(self.parts.values(), key=lambda p: p.part_no)
                if p.class_code in wanted and (blocking_key is None or p.blocking_key == blocking_key)]

    def get_part(self, part_no: str) -> dict[str, Any] | None:
        part = self.parts.get(part_no)
        return self._view(part) if part else None

    def reserve_part_no(self, review_id: str) -> str:
        """같은 review_id면 활성 예약 번호를 그대로, 없으면 순번을 올려 새로 예약한다."""
        history = self.reservations.setdefault(review_id, [])
        active = next((r for r in history if r.status == "active"), None)
        if active is not None:
            return active.part_no
        part_no = PART_NO_FORMAT.format(self.next_sequence)
        self.next_sequence += 1
        history.append(_Reservation(part_no, "active"))
        return part_no

    def void_reservation(self, review_id: str, part_no: str) -> None:
        """예약을 폐기한다(번호는 지우지 않는다). 다음 reserve_part_no는 새 번호를 받는다."""
        for reservation in self.reservations.get(review_id, []):
            if reservation.part_no == part_no:
                reservation.status = "void"

    @staticmethod
    def _view(part: _Part) -> dict[str, Any]:
        return {"part_no": part.part_no, "class_code": part.class_code, "values": dict(part.values)}
