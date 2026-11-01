"""온톨로지 제안 저장(CR-003 E6·E20·E22·E36). ProposalStore의 SQLAlchemy 구현.

SqlOpsRepo와 같은 엔진(같은 DATABASE_URL)을 쓴다. 엔진은 처음 쓸 때 SqlOpsRepo가 만들고(create_all이 표를 만든다), 닫는 것도
SqlOpsRepo다. SQLite 전용 문법(INSERT OR IGNORE, ON CONFLICT, PRAGMA)을 쓰지 않는다.
- insert-or-get: 트랜잭션 안의 INSERT. 같은 키가 동시에 들어와 IntegrityError가 나면 롤백한 뒤 다시 읽는다
- 상태 전이: UPDATE … WHERE proposal_id = :id AND status IN (:from…), rowcount로 성공을 판단한다
- new_codes로 겹치는 제안을 찾는 것은 Python에서 한다(JSON 연산자는 DB마다 다르다)
- 처리한 사람(decided_by, U5 db 보강 2): 도착 상태가 approved·rejected일 때만 쓸 수 있고(공백 아닌 문자열), 지우는 것은
  approved → draft(revert)뿐이다. mark-synced·reconcile·reset은 decided_by를 건드리지 않는다
- approved → draft(revert)는 저장소가 decided_by·decided_at·target_version을 직접 비운다. 그 셋에 None이 아닌 값을 넘기거나
  approved와 다른 출발 상태를 섞어 draft로 보내면 거부한다(U7 R1). 철회 이력은 로그에 남긴다
"""

from __future__ import annotations

import builtins
from collections.abc import Iterable
from typing import Any, get_args

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from registry.proposals.records import (
    ERROR_CODES, ERROR_MESSAGES, IN_FLIGHT_STATUSES, ProposalErrorCode, ProposalRecord, ProposalStatus, can_transition,
)
from registry.stores.ops_repo import OntologyProposalRow, SqlOpsRepo, _now

# transition(**fields)로 바꿀 수 있는 컬럼. 키·요청 정보·상태·시각은 바꾸지 않는다(상태는 to, 시각은 저장소가 쓴다)
MUTABLE_FIELDS = frozenset({
    "draft", "edited", "check_result", "llm_output", "new_codes", "target_class", "error_code", "error",
    "decided_by", "decided_at", "decision_reason", "target_version", "applied_version", "superseded_by", "trace_id",
})
# 실패 행을 다시 요청할 때 비우는 결과·오류(E22). 실패 행에는 보존할 결과가 없다
_CLEARED_ON_REQUEUE: dict[str, Any] = {
    "error_code": None, "error": None, "draft": None, "check_result": None, "llm_output": None,
    "new_codes": [], "target_class": None, "trace_id": None,
}
_STATUSES = frozenset(get_args(ProposalStatus))
DECIDED_STATUSES: frozenset[ProposalStatus] = frozenset({"approved", "rejected"})  # decided_by를 쓸 수 있는 도착 상태
REVERT: tuple[ProposalStatus, ProposalStatus] = ("approved", "draft")  # decided_by를 지울 수 있는 유일한 전이
CLEARED_ON_REVERT: dict[str, Any] = {"decided_by": None, "decided_at": None, "target_version": None}  # U7 R1


def _record(row: OntologyProposalRow) -> ProposalRecord:
    return ProposalRecord(
        proposal_id=row.proposal_id, proposal_key=row.proposal_key, review_id=row.review_id, doc_id=row.doc_id,
        review_round=row.review_round, base_version=row.base_version, prompt_version=row.prompt_version,
        status=row.status,  # type: ignore[arg-type]  # DB 문자열(전이 표가 지킨다)
        requested_by=row.requested_by, requested_at=row.requested_at, request_count=row.request_count,
        last_requested_by=row.last_requested_by, last_requested_at=row.last_requested_at,
        draft=row.draft, edited=row.edited, check_result=row.check_result, llm_output=row.llm_output,
        new_codes=tuple(row.new_codes or ()), target_class=row.target_class,
        error_code=row.error_code,  # type: ignore[arg-type]  # DB 문자열(transition이 검사한다)
        error=row.error, decided_by=row.decided_by, decided_at=row.decided_at, decision_reason=row.decision_reason,
        target_version=row.target_version, applied_version=row.applied_version, superseded_by=row.superseded_by,
        trace_id=row.trace_id, updated_at=row.updated_at,
    )


def _latest_first(rows: Iterable[OntologyProposalRow]) -> builtins.list[ProposalRecord]:
    """최신 먼저: 처음 요청 시각, 같은 초면 proposal_id(ULID)의 역순."""
    ordered = sorted(rows, key=lambda r: (r.requested_at, r.proposal_id), reverse=True)
    return [_record(r) for r in ordered]


def _check_decided_by(from_: set[ProposalStatus], to: ProposalStatus, fields: dict[str, Any]) -> None:
    """decided_by 규칙. 어기면 ValueError(전이 표 밖 전이와 같은 취급)."""
    if "decided_by" not in fields:
        return
    value = fields["decided_by"]
    if value is None:
        if (set(from_), to) != ({REVERT[0]}, REVERT[1]):
            raise ValueError(f"decided_by는 {REVERT[0]} → {REVERT[1]}(apply --revert)에서만 지울 수 있다: "
                             f"{sorted(from_)} → {to!r}")
        return
    if to not in DECIDED_STATUSES:
        raise ValueError(f"decided_by는 {sorted(DECIDED_STATUSES)}로 갈 때만 쓸 수 있다: {sorted(from_)} → {to!r}")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("decided_by는 공백이 아닌 문자열이어야 한다")


def _revert_fields(from_: set[ProposalStatus], to: ProposalStatus, fields: dict[str, Any]) -> dict[str, Any]:
    """approved → draft면 승인 기록(CLEARED_ON_REVERT)을 저장소가 비운다. 그 셋에 None이 아닌 값을 넘기면 거부한다."""
    if REVERT[0] not in from_ or to != REVERT[1]:
        return fields
    if from_ != {REVERT[0]}:
        raise ValueError(f"{REVERT[0]} → {REVERT[1]}(revert)에 다른 출발 상태를 섞지 않는다: {sorted(from_)}")
    kept = sorted(k for k in CLEARED_ON_REVERT if fields.get(k) is not None)
    if kept:
        raise ValueError(f"{REVERT[0]} → {REVERT[1]}(revert)는 {kept}을(를) 비운다(값을 넘기지 않는다)")
    return {**fields, **CLEARED_ON_REVERT}


def _check_fields(fields: dict[str, Any]) -> dict[str, Any]:
    unknown = set(fields) - MUTABLE_FIELDS
    if unknown:
        raise KeyError(f"transition으로 바꿀 수 없는 컬럼: {sorted(unknown)}")
    code = fields.get("error_code")
    if code is not None and code not in ERROR_CODES:
        raise ValueError(f"닫힌 오류 코드가 아니다: {code!r}")
    if "new_codes" in fields:
        fields = {**fields, "new_codes": sorted(fields["new_codes"] or ())}
    return fields


class SqlProposalStore:
    """ProposalStore 구현. ops의 엔진을 처음 쓸 때 빌린다(build_backend가 파일을 만들지 않게)."""

    def __init__(self, ops: SqlOpsRepo) -> None:
        self.ops = ops

    def _session(self) -> Session:
        return Session(self.ops.engine, expire_on_commit=False)

    # ---- 요청(A-17)

    def request(self, *, proposal_id: str, proposal_key: str, review_id: str, doc_id: str, review_round: int,
                base_version: str, prompt_version: str, requested_by: str) -> tuple[ProposalRecord, bool]:
        """같은 키의 행이 있으면 proposal_id 인자는 쓰지 않고 그 행을 돌려준다."""
        created = self._insert(OntologyProposalRow(
            proposal_id=proposal_id, proposal_key=proposal_key, review_id=review_id, doc_id=doc_id,
            review_round=review_round, base_version=base_version, prompt_version=prompt_version, status="queued",
            requested_by=requested_by, last_requested_by=requested_by, request_count=1, new_codes=[]))
        if created is not None:
            return created, True
        existing = self._by_key(proposal_key)
        if existing is None:  # 키 충돌이 아닌 무결성 오류(없는 검토 건 등)
            raise LookupError(f"제안 행을 만들지 못했다: {proposal_key}")
        if existing.status != "failed":
            return existing, False
        return self._requeue(existing.proposal_id, requested_by)

    def _insert(self, row: OntologyProposalRow) -> ProposalRecord | None:
        """새로 만들면 그 행, 같은 키가 이미 있으면 None."""
        try:
            with self._session() as s, s.begin():
                if s.scalar(select(OntologyProposalRow.proposal_id)
                            .where(OntologyProposalRow.proposal_key == row.proposal_key)) is not None:
                    return None
                s.add(row)
                s.flush()
                return _record(row)
        except IntegrityError:  # 같은 키가 동시에 들어와 고유 제약이 막았다(트랜잭션은 롤백됐다)
            return None

    def _requeue(self, proposal_id: str, requested_by: str) -> tuple[ProposalRecord, bool]:
        """failed → queued 조건부 UPDATE. rowcount == 1일 때만 새 작업이다(동시 재요청은 하나만 이긴다)."""
        now = _now()
        stmt = (update(OntologyProposalRow)
                .where(OntologyProposalRow.proposal_id == proposal_id, OntologyProposalRow.status == "failed")
                .values(status="queued", request_count=OntologyProposalRow.request_count + 1,
                        last_requested_by=requested_by, last_requested_at=now, updated_at=now, **_CLEARED_ON_REQUEUE))
        with self._session() as s, s.begin():
            won = s.execute(stmt).rowcount == 1  # type: ignore[attr-defined]  # CursorResult
        found = self.get(proposal_id)
        assert found is not None
        return found, won

    def _by_key(self, proposal_key: str) -> ProposalRecord | None:
        with self._session() as s:
            row = s.scalars(select(OntologyProposalRow).where(OntologyProposalRow.proposal_key == proposal_key)).first()
            return _record(row) if row else None

    # ---- 조회

    def get(self, proposal_id: str) -> ProposalRecord | None:
        with self._session() as s:
            row = s.get(OntologyProposalRow, proposal_id)
            return _record(row) if row else None

    def for_review(self, review_id: str) -> builtins.list[ProposalRecord]:
        with self._session() as s:
            return _latest_first(s.scalars(select(OntologyProposalRow)
                                           .where(OntologyProposalRow.review_id == review_id)))

    def for_reviews(self, review_ids: builtins.list[str]) -> dict[str, builtins.list[ProposalRecord]]:
        out: dict[str, builtins.list[ProposalRecord]] = {rid: [] for rid in review_ids}
        if not review_ids:
            return out
        with self._session() as s:
            rows = _latest_first(s.scalars(select(OntologyProposalRow)
                                           .where(OntologyProposalRow.review_id.in_(review_ids))))
        for record in rows:
            out[record.review_id].append(record)
        return out

    def with_codes(self, codes: builtins.list[str]) -> builtins.list[ProposalRecord]:
        wanted = set(codes)
        if not wanted:
            return []
        return [r for r in self.list() if wanted.intersection(r.new_codes)]

    # ---- 전이

    def transition(self, proposal_id: str, *, from_: set[ProposalStatus], to: ProposalStatus,
                   **fields: Any) -> bool:
        if to not in _STATUSES or not from_ or not set(from_) <= _STATUSES:
            raise ValueError(f"알 수 없는 상태: {sorted(from_)} → {to!r}")
        refused = sorted(f for f in from_ if not can_transition(f, to))
        if refused:
            raise ValueError(f"전이 표 밖의 전이: {refused} → {to!r}")
        _check_decided_by(set(from_), to, fields)
        values = _check_fields(_revert_fields(set(from_), to, fields))
        stmt = (update(OntologyProposalRow)
                .where(OntologyProposalRow.proposal_id == proposal_id, OntologyProposalRow.status.in_(sorted(from_)))
                .values(status=to, updated_at=_now(), **values))
        with self._session() as s, s.begin():
            return s.execute(stmt).rowcount == 1  # type: ignore[attr-defined, no-any-return]  # CursorResult

    def fail_stale(self, *, error_code: ProposalErrorCode) -> int:
        if error_code not in ERROR_CODES:
            raise ValueError(f"닫힌 오류 코드가 아니다: {error_code!r}")
        stmt = (update(OntologyProposalRow)
                .where(OntologyProposalRow.status.in_(sorted(IN_FLIGHT_STATUSES)))
                .values(status="failed", error_code=error_code, error=ERROR_MESSAGES[error_code], updated_at=_now()))
        with self._session() as s, s.begin():
            return int(s.execute(stmt).rowcount)  # type: ignore[attr-defined]  # CursorResult

    def list(self, statuses: set[ProposalStatus] | None = None) -> builtins.list[ProposalRecord]:
        query = select(OntologyProposalRow)
        if statuses is not None:
            if not statuses:
                return []
            query = query.where(OntologyProposalRow.status.in_(sorted(statuses)))
        with self._session() as s:
            return _latest_first(s.scalars(query))
