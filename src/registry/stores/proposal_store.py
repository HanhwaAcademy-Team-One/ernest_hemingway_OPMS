"""온톨로지 제안 저장(CR-003 E6·E20·E22·E36). ProposalStore의 SQLAlchemy 구현.

SqlOpsRepo와 같은 엔진(같은 DATABASE_URL)을 쓴다. 엔진은 처음 쓸 때 SqlOpsRepo가 만들고(create_all이 표를 만든다), 닫는 것도
SqlOpsRepo다. 세션은 SqlOpsRepo의 write_session()·read_session()으로만 연다(CR-008 P7, 8.4절 규칙 1).
SQLite 전용 문법(INSERT OR IGNORE, ON CONFLICT, PRAGMA)을 쓰지 않는다.
- insert-or-get: 트랜잭션 안의 INSERT. 같은 키가 동시에 들어와 IntegrityError가 나면 롤백한 뒤 다시 읽는다
- 상태 전이: UPDATE … WHERE proposal_id = :id AND status IN (:from…), rowcount로 성공을 판단한다
- new_codes로 겹치는 제안을 찾는 것은 Python에서 한다(JSON 연산자는 DB마다 다르다)
- 처리한 사람(decided_by, U5 db 보강 2): 도착 상태가 approved·rejected일 때만 쓸 수 있고(공백 아닌 문자열), 지우는 것은
  approved → draft(revert)뿐이다. mark-synced·reconcile·reset은 decided_by를 건드리지 않는다
- approved → draft(revert)는 저장소가 decided_by·decided_at·target_version을 직접 비운다. 그 셋에 None이 아닌 값을 넘기거나
  approved와 다른 출발 상태를 섞어 draft로 보내면 거부한다(U7 R1). 철회 이력은 로그에 남긴다
- CR-010 웹 판단: accepted·declined로 가는 전이는 decide 하나만 한다(transition은 거부, J3). decide는 한 쓰기 트랜잭션에서
  조건부 UPDATE → 행을 다시 읽어 지문 대조(다르면 DigestMismatch로 롤백) → seq = max + 1 → 판단 행 INSERT다. UPDATE가 제안
  행을 잠근 뒤(SQLite는 BEGIN IMMEDIATE, PostgreSQL은 행 잠금) 순번을 정하므로 같은 제안의 판단은 직렬이다(J4).
  decided_by·decided_at·decision_reason(CLI 전용)은 건드리지 않는다
- 판단 읽기(state·decisions·last_decisions·page·decision_audit)는 메서드 하나 = 읽기 세션 하나다. 마지막 판단은 max(seq) 부분
  질의 JOIN이다(SQLite·PostgreSQL 공통, 윈도 함수 없음). 목록·상태 읽기는 llm_output을 읽지 않는다(db R2)
"""

from __future__ import annotations

import builtins
from collections.abc import Iterable
from typing import Any, get_args

from sqlalchemy import ColumnElement, Subquery, and_, case, func, not_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer, load_only

from registry.ids import new_ulid
from registry.proposals.digest import content_digest, digest_of, same_version
from registry.proposals.records import (
    AUTO_REQUESTER, DECISION_CHANNELS, ERROR_CODES, ERROR_MESSAGES, IN_FLIGHT_STATUSES, JUDGED_STATUSES, REQUEUE_STATUSES,
    WEB_CHANNEL, WEB_DECISIONS, DecisionAudit, DecisionProblem, DecisionRecord, DigestMismatch, ProposalDecision, ProposalErrorCode, ProposalRecord,
    ProposalStatus, ProposalSummaryRecord, can_transition, target_from,
)
from registry.stores.ops_repo import OntologyProposalDecisionRow, OntologyProposalRow, SqlOpsRepo, _now

# transition(**fields)로 바꿀 수 있는 컬럼. 키·요청 정보·상태·시각은 바꾸지 않는다(상태는 to, 시각은 저장소가 쓴다)
MUTABLE_FIELDS = frozenset({
    "draft", "edited", "check_result", "llm_output", "new_codes", "target_class", "error_code", "error",
    "decided_by", "decided_at", "decision_reason", "target_version", "applied_version", "superseded_by", "trace_id",
})
# 실패·검사 탈락 행을 다시 요청할 때 비우는 결과·오류(E22, KAN-88). 실패 행에는 보존할 결과가 없고, 검사 탈락 행의
# 결과(반영할 수 없는 초안·검사 결과·LLM 출력)는 새 결과로 바뀐다. 탈락 때의 LLM 호출 기록은 추적(LangSmith)에 남는다
_CLEARED_ON_REQUEUE: dict[str, Any] = {
    "error_code": None, "error": None, "draft": None, "check_result": None, "llm_output": None,
    "new_codes": [], "target_class": None, "trace_id": None,
}
_STATUSES = frozenset(get_args(ProposalStatus))
DECIDED_STATUSES: frozenset[ProposalStatus] = frozenset({"approved", "rejected"})  # decided_by를 쓸 수 있는 도착 상태
REVERT: tuple[ProposalStatus, ProposalStatus] = ("approved", "draft")  # decided_by를 지울 수 있는 유일한 전이
ACCEPTED: ProposalStatus = "accepted"  # 웹 등록 승인, 관리자 반영 대기(reconcile 14 ③·④의 대상)
CLEARED_ON_REVERT: dict[str, Any] = {"decided_by": None, "decided_at": None, "target_version": None}  # U7 R1


def _record(row: OntologyProposalRow, *, with_llm_output: bool = True) -> ProposalRecord:
    """with_llm_output=False면 llm_output을 건드리지 않고 None으로 둔다(그 열을 읽지 않은 행, CR-010 db R2)."""
    return ProposalRecord(
        proposal_id=row.proposal_id, proposal_key=row.proposal_key, review_id=row.review_id, doc_id=row.doc_id,
        review_round=row.review_round, base_version=row.base_version, prompt_version=row.prompt_version,
        status=row.status,  # type: ignore[arg-type]  # DB 문자열(전이 표가 지킨다)
        requested_by=row.requested_by, requested_at=row.requested_at, request_count=row.request_count,
        last_requested_by=row.last_requested_by, last_requested_at=row.last_requested_at,
        draft=row.draft, edited=row.edited, check_result=row.check_result,
        llm_output=row.llm_output if with_llm_output else None,
        new_codes=tuple(row.new_codes or ()), target_class=row.target_class,
        error_code=row.error_code,  # type: ignore[arg-type]  # DB 문자열(transition이 검사한다)
        error=row.error, decided_by=row.decided_by, decided_at=row.decided_at, decision_reason=row.decision_reason,
        target_version=row.target_version, applied_version=row.applied_version, superseded_by=row.superseded_by,
        trace_id=row.trace_id, updated_at=row.updated_at,
    )


# ---- CR-010 판단 읽기 도구

P = OntologyProposalRow
D = OntologyProposalDecisionRow
# 상태·감사 읽기: llm_output만 읽지 않는다(건드리면 예외. 몰래 다시 읽지 않는다)
_NO_LLM_OUTPUT = defer(OntologyProposalRow.llm_output, raiseload=True)
# 목록(A-33) 요약 행이 읽는 열. 그 밖의 열(llm_output 포함)은 읽지 않는다(db R2)
_SUMMARY_COLUMNS = load_only(
    OntologyProposalRow.proposal_id, OntologyProposalRow.review_id, OntologyProposalRow.doc_id,
    OntologyProposalRow.status, OntologyProposalRow.base_version, OntologyProposalRow.target_class,
    OntologyProposalRow.requested_by, OntologyProposalRow.requested_at, OntologyProposalRow.updated_at,
    OntologyProposalRow.draft, OntologyProposalRow.edited, OntologyProposalRow.check_result,
    OntologyProposalRow.new_codes, raiseload=True)  # new_codes는 내용 지문(마지막 판단의 current, J15)용
# 내용 지문의 입력 열(target_class 밖). reconcile 14 ③이 accepted 행에서만 읽는다
_DIGEST_COLUMNS = (OntologyProposalRow.draft, OntologyProposalRow.edited, OntologyProposalRow.check_result,
                   OntologyProposalRow.new_codes)
# list()·_latest_first와 같은 순서: 처음 요청 시각, 같은 초면 proposal_id(ULID)의 역순(db 사소 2)
_LATEST_ORDER = (OntologyProposalRow.requested_at.desc(), OntologyProposalRow.proposal_id.desc())
# 자동 시도 실패(KAN-88): 웹 목록(A-33)과 대시보드 건수(A-39)에서 뺀다. 관리자 CLI의 list는 그대로 보인다
_AUTO_FAILURE = and_(P.status.in_(sorted(REQUEUE_STATUSES)), P.last_requested_by == AUTO_REQUESTER)


def _decision(row: OntologyProposalDecisionRow) -> DecisionRecord:
    return DecisionRecord(
        decision_id=row.decision_id, proposal_id=row.proposal_id, seq=row.seq,
        decision=row.decision,  # type: ignore[arg-type]  # DB 문자열(decide만 쓴다. 어긋남은 reconcile 14가 본다)
        from_status=row.from_status, to_status=row.to_status,  # type: ignore[arg-type]
        reviewer=row.reviewer, comment=row.comment, channel=row.channel, content_digest=row.content_digest,
        basis_version=row.basis_version, decided_at=row.decided_at,
    )


def _summary(row: OntologyProposalRow) -> ProposalSummaryRecord:
    return ProposalSummaryRecord(
        proposal_id=row.proposal_id, review_id=row.review_id, doc_id=row.doc_id,
        status=row.status,  # type: ignore[arg-type]  # DB 문자열(전이 표가 지킨다)
        base_version=row.base_version, target_class=target_from(row.edited, row.target_class),
        requested_by=row.requested_by,
        requested_at=row.requested_at, updated_at=row.updated_at, body=row.edited or row.draft,
        check_result=row.check_result,
        content_digest=digest_of(draft=row.draft, edited=row.edited, check_result=row.check_result,
                                 new_codes=tuple(row.new_codes or ()), target_class=target_from(row.edited,
                                                                                               row.target_class)),
    )


def _last_seq(proposal_ids: builtins.list[str] | None = None) -> Subquery:
    """제안별 max(seq) 부분 질의. proposal_ids를 주면 그 제안만."""
    query = select(D.proposal_id, func.max(D.seq).label("max_seq")).group_by(D.proposal_id)
    if proposal_ids is not None:
        query = query.where(D.proposal_id.in_(proposal_ids))
    return query.subquery()


def _last_decisions(s: Session, proposal_ids: builtins.list[str]) -> dict[str, DecisionRecord]:
    """마지막 판단(max(seq) JOIN) 쿼리 하나. 판단이 없는 제안은 키가 없다."""
    if not proposal_ids:
        return {}
    last = _last_seq(sorted(set(proposal_ids)))
    query = select(D).join(last, and_(D.proposal_id == last.c.proposal_id, D.seq == last.c.max_seq))
    return {row.proposal_id: _decision(row) for row in s.scalars(query)}


def _valid_decision_row() -> ColumnElement[bool]:
    """판단 행의 닫힌 값과 짝(reconcile 14 ②): decision이 WEB_DECISIONS 안이고, to_status가 그 판단의 도착 상태이고,
    from_status가 그 판단의 출발 상태 중 하나이고, channel이 DECISION_CHANNELS 안이다."""
    pairs = [and_(D.decision == decision, D.to_status == to, D.from_status.in_(sorted(sources)))
             for decision, (sources, to) in WEB_DECISIONS.items()]
    return and_(or_(*pairs), D.channel.in_(DECISION_CHANNELS))


def _web_decision(decision: ProposalDecision, expected: ProposalStatus) -> ProposalStatus:
    """판단의 도착 상태. 모르는 판단이거나 expected가 그 판단의 출발 상태가 아니면 ValueError."""
    if decision not in WEB_DECISIONS:
        raise ValueError(f"알 수 없는 판단: {decision!r}")
    sources, to = WEB_DECISIONS[decision]
    if expected not in sources:
        raise ValueError(f"{decision}의 출발 상태가 아니다: {expected!r}(허용 {sorted(sources)})")
    return to


def _judged_problem(row: Any, decided: OntologyProposalDecisionRow | None) -> tuple[DecisionProblem | None, int]:
    """reconcile 14 ①·③ 한 행(_judged_query의 결과 행). (어긋남 또는 None, 판이 달라 지문을 비교하지 않았으면 1)."""
    if decided is None:
        return DecisionProblem(kind="no_decision", proposal_id=row.proposal_id, status=row.status, decision_id=None,
                               detail="판단 기록 없음"), 0
    if decided.to_status != row.status:
        return DecisionProblem(kind="status_mismatch", proposal_id=row.proposal_id, status=row.status,
                               decision_id=decided.decision_id,
                               detail=f"마지막 판단(seq {decided.seq})의 도착 상태 {decided.to_status!r}"), 0
    if row.status != ACCEPTED:
        return None, 0
    if not same_version(decided.content_digest):
        return None, 1
    now = digest_of(draft=row.draft, edited=row.edited, check_result=row.check_result,
                    new_codes=tuple(row.new_codes or ()), target_class=target_from(row.edited, row.target_class))
    if decided.content_digest != now:
        return DecisionProblem(kind="digest_changed", proposal_id=row.proposal_id, status=row.status,
                               decision_id=decided.decision_id,
                               detail=f"마지막 판단(seq {decided.seq}) 뒤 내용이 바뀜"), 0
    return None, 0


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
        if existing.status not in REQUEUE_STATUSES:
            return existing, False
        return self._requeue(existing.proposal_id, requested_by)

    def _insert(self, row: OntologyProposalRow) -> ProposalRecord | None:
        """새로 만들면 그 행, 같은 키가 이미 있으면 None."""
        try:
            with self.ops.write_session() as s:
                if s.scalar(select(OntologyProposalRow.proposal_id)
                            .where(OntologyProposalRow.proposal_key == row.proposal_key)) is not None:
                    return None
                s.add(row)
                s.flush()
                return _record(row)
        except IntegrityError:  # 같은 키가 동시에 들어와 고유 제약이 막았다(트랜잭션은 롤백됐다)
            return None

    def _requeue(self, proposal_id: str, requested_by: str) -> tuple[ProposalRecord, bool]:
        """failed·invalid → queued 조건부 UPDATE. rowcount == 1일 때만 새 작업이다(동시 재요청은 하나만 이긴다)."""
        now = _now()
        stmt = (update(OntologyProposalRow)
                .where(OntologyProposalRow.proposal_id == proposal_id,
                       OntologyProposalRow.status.in_(sorted(REQUEUE_STATUSES)))
                .values(status="queued", request_count=OntologyProposalRow.request_count + 1,
                        last_requested_by=requested_by, last_requested_at=now, updated_at=now, **_CLEARED_ON_REQUEUE))
        with self.ops.write_session() as s:
            won = s.execute(stmt).rowcount == 1  # type: ignore[attr-defined]  # CursorResult
        found = self.get(proposal_id)
        assert found is not None
        return found, won

    def _by_key(self, proposal_key: str) -> ProposalRecord | None:
        with self.ops.read_session() as s:
            row = s.scalars(select(OntologyProposalRow).where(OntologyProposalRow.proposal_key == proposal_key)).first()
            return _record(row) if row else None

    # ---- 조회

    def get(self, proposal_id: str) -> ProposalRecord | None:
        with self.ops.read_session() as s:
            row = s.get(OntologyProposalRow, proposal_id)
            return _record(row) if row else None

    def for_review(self, review_id: str) -> builtins.list[ProposalRecord]:
        with self.ops.read_session() as s:
            return _latest_first(s.scalars(select(OntologyProposalRow)
                                           .where(OntologyProposalRow.review_id == review_id)))

    def for_reviews(self, review_ids: builtins.list[str]) -> dict[str, builtins.list[ProposalRecord]]:
        out: dict[str, builtins.list[ProposalRecord]] = {rid: [] for rid in review_ids}
        if not review_ids:
            return out
        with self.ops.read_session() as s:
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
        if to in JUDGED_STATUSES:
            raise ValueError(f"{to!r}로 가는 전이는 decide만 한다(웹 판단, CR-010 J3)")
        refused = sorted(f for f in from_ if not can_transition(f, to))
        if refused:
            raise ValueError(f"전이 표 밖의 전이: {refused} → {to!r}")
        _check_decided_by(set(from_), to, fields)
        values = _check_fields(_revert_fields(set(from_), to, fields))
        stmt = (update(OntologyProposalRow)
                .where(OntologyProposalRow.proposal_id == proposal_id, OntologyProposalRow.status.in_(sorted(from_)))
                .values(status=to, updated_at=_now(), **values))
        with self.ops.write_session() as s:
            return s.execute(stmt).rowcount == 1  # type: ignore[attr-defined, no-any-return]  # CursorResult

    def fail_stale(self, *, error_code: ProposalErrorCode) -> int:
        if error_code not in ERROR_CODES:
            raise ValueError(f"닫힌 오류 코드가 아니다: {error_code!r}")
        stmt = (update(OntologyProposalRow)
                .where(OntologyProposalRow.status.in_(sorted(IN_FLIGHT_STATUSES)))
                .values(status="failed", error_code=error_code, error=ERROR_MESSAGES[error_code], updated_at=_now()))
        with self.ops.write_session() as s:
            return int(s.execute(stmt).rowcount)  # type: ignore[attr-defined]  # CursorResult

    def list(self, statuses: set[ProposalStatus] | None = None) -> builtins.list[ProposalRecord]:
        query = select(OntologyProposalRow)
        if statuses is not None:
            if not statuses:
                return []
            query = query.where(OntologyProposalRow.status.in_(sorted(statuses)))
        with self.ops.read_session() as s:
            return _latest_first(s.scalars(query))

    # ---- CR-010 웹 판단(4.6절)

    def decide(self, proposal_id: str, *, decision: ProposalDecision, expected: ProposalStatus, reviewer: str,
               comment: str, expected_digest: str, basis_version: str | None) -> DecisionRecord | None:
        """길이(reviewer·comment·basis_version)는 계약(ProposalDecisionIn)과 부르는 쪽이 지킨다(C10-0 db 검토 사소 3).
        PostgreSQL에서 넘치면 DataError로 드러난다."""
        to = _web_decision(decision, expected)
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError("reviewer는 공백이 아닌 문자열이어야 한다")
        now = _now()
        claim = (update(P).where(P.proposal_id == proposal_id, P.status == expected)
                 .values(status=to, updated_at=now))
        with self.ops.write_session() as s:
            if s.execute(claim).rowcount != 1:  # type: ignore[attr-defined]  # CursorResult. 진 쪽은 쓰지 않는다
                return None
            # 이 트랜잭션이 제안 행을 잠갔다(SQLite BEGIN IMMEDIATE, PostgreSQL UPDATE 행 잠금). 다시 읽은 지문이 기대와
            # 다르면 기다리는 사이 본문이 바뀐 것이다. 예외로 롤백한다(상태 그대로, 판단 행 0, db v2 R1)
            row = s.scalars(select(P).options(_NO_LLM_OUTPUT).where(P.proposal_id == proposal_id)).one()
            current = content_digest(_record(row, with_llm_output=False))
            if current != expected_digest:
                raise DigestMismatch(proposal_id, expected_digest, current)
            seq = s.scalar(select(func.coalesce(func.max(D.seq), 0) + 1).where(D.proposal_id == proposal_id))
            added = OntologyProposalDecisionRow(
                decision_id=new_ulid(), proposal_id=proposal_id, seq=int(seq or 1), decision=decision,
                from_status=expected, to_status=to, reviewer=reviewer, comment=comment, channel=WEB_CHANNEL,
                content_digest=expected_digest, basis_version=basis_version, decided_at=now)
            s.add(added)
            s.flush()
            return _decision(added)

    def state(self, proposal_id: str) -> tuple[ProposalRecord, DecisionRecord | None] | None:
        with self.ops.read_session() as s:
            row = s.scalars(select(P).options(_NO_LLM_OUTPUT).where(P.proposal_id == proposal_id)).first()
            if row is None:
                return None
            return _record(row, with_llm_output=False), _last_decisions(s, [proposal_id]).get(proposal_id)

    def decisions(self, proposal_id: str, limit: int) -> builtins.list[DecisionRecord]:
        if limit < 1:
            raise ValueError(f"limit은 1 이상이어야 한다: {limit}")
        query = select(D).where(D.proposal_id == proposal_id).order_by(D.seq.desc()).limit(limit)
        with self.ops.read_session() as s:
            return [_decision(row) for row in s.scalars(query)]

    def last_decisions(self, proposal_ids: builtins.list[str]) -> dict[str, DecisionRecord]:
        if not proposal_ids:
            return {}
        with self.ops.read_session() as s:
            return _last_decisions(s, proposal_ids)

    def page(self, statuses: set[ProposalStatus], offset: int, limit: int
             ) -> tuple[builtins.list[ProposalSummaryRecord], int, dict[str, DecisionRecord]]:
        unknown = set(statuses) - _STATUSES
        if unknown:
            raise ValueError(f"알 수 없는 상태: {sorted(unknown)}")
        if offset < 0 or limit < 1:
            raise ValueError(f"쪽 범위가 잘못됐다: offset={offset}, limit={limit}")
        if not statuses:
            return [], 0, {}
        where = and_(P.status.in_(sorted(statuses)), not_(_AUTO_FAILURE))  # 자동 시도 실패는 웹 목록에 없다(KAN-88)
        rows = select(P).options(_SUMMARY_COLUMNS).where(where).order_by(*_LATEST_ORDER).offset(offset).limit(limit)
        with self.ops.read_session() as s:  # 총수·행·마지막 판단이 같은 시점이다(db R1)
            total = int(s.scalar(select(func.count()).select_from(P).where(where)) or 0)
            records = [_summary(row) for row in s.scalars(rows)]
            last = _last_decisions(s, [r.proposal_id for r in records])
        return records, total, last

    def count_by_status(self) -> dict[ProposalStatus, int]:
        query = select(P.status, func.count()).select_from(P).where(not_(_AUTO_FAILURE)).group_by(P.status)
        with self.ops.read_session() as s:
            return {status: int(n) for status, n in s.execute(query).all()}

    def decision_audit(self, waiting_limit: int) -> DecisionAudit:
        if waiting_limit < 0:
            raise ValueError(f"waiting_limit은 0 이상이어야 한다: {waiting_limit}")
        problems: builtins.list[DecisionProblem] = []
        waiting: builtins.list[str] = []
        other_version = 0
        with self.ops.read_session() as s:
            for row in s.execute(_judged_query()):
                if row.status == ACCEPTED:
                    waiting.append(row.proposal_id)
                problem, skipped = _judged_problem(row, row.OntologyProposalDecisionRow)
                other_version += skipped
                if problem is not None:
                    problems.append(problem)
            for decided, status in s.execute(_bad_rows_query()):
                problems.append(_bad_row(decided, status))
        return DecisionAudit(problems=tuple(problems), waiting_total=len(waiting),
                             waiting=tuple(waiting[:waiting_limit]), other_digest_version=other_version)


def _accepted_only(column: Any) -> Any:
    """accepted 행에서만 읽는 본문 열. declined는 지문을 비교하지 않으므로(③은 accepted만) NULL로 둔다(C10-0 db 검토 사소 1)."""
    return case((P.status == ACCEPTED, column), else_=None).label(column.key)


def _judged_query() -> Any:
    """judged 제안 LEFT JOIN 마지막 판단(max(seq)) 질의 하나(db R6). 처음 요청 시각순(오래된 것 먼저).
    본문(draft·edited·check_result·new_codes)은 accepted 행만 읽는다."""
    last = _last_seq()
    return (select(P.proposal_id, P.status, P.target_class, *(_accepted_only(c) for c in _DIGEST_COLUMNS), D)
            .outerjoin(last, last.c.proposal_id == P.proposal_id)
            .outerjoin(D, and_(D.proposal_id == last.c.proposal_id, D.seq == last.c.max_seq))
            .where(P.status.in_(sorted(JUDGED_STATUSES)))
            .order_by(P.requested_at, P.proposal_id))


def _bad_rows_query() -> Any:
    """값·짝이 틀린 판단 행과 부모 제안 행이 없는 판단 행(outerjoin, C10-0 db 검토 R1). 제안별·seq순."""
    return (select(D, P.status).outerjoin(P, P.proposal_id == D.proposal_id)
            .where(or_(P.proposal_id.is_(None), not_(_valid_decision_row()))).order_by(D.proposal_id, D.seq))


def _bad_row(decided: OntologyProposalDecisionRow, status: str | None) -> DecisionProblem:
    if status is None:
        return DecisionProblem(kind="orphan", proposal_id=decided.proposal_id, status=None,
                               decision_id=decided.decision_id, detail=f"제안 행이 없는 판단(seq {decided.seq})")
    return DecisionProblem(
        kind="bad_value", proposal_id=decided.proposal_id, status=status, decision_id=decided.decision_id,
        detail=(f"decision={decided.decision!r} channel={decided.channel!r} "
                f"{decided.from_status!r} -> {decided.to_status!r}"))
