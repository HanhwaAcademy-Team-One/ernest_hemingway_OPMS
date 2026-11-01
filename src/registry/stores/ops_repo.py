"""운영 DB(PRD 10.7절). OpsRepo Protocol 전체와 SQLAlchemy 구현.

Step 1은 id_sequence·source_doc·review_task·review_payload, Step 8은 evidence·evidence_event·review_action과 등록 기록,
Step 10은 api_action(웹 재개 요청의 멱등 키와 진행 상태)·draft_edit(웹의 '저장')과 웹 조회다.
CR-003은 ontology_proposal(온톨로지 제안) 행 모델을 더한다. 그 표의 읽기·쓰기는 ProposalStore(stores/proposal_store.py)가 한다.
이력(evidence_event, review_action)은 결정적 키로 추가만 한다. 같은 키가 있으면 아무것도 하지 않는다(재실행 멱등).
DATABASE_URL만 바꿔 SQLite에서 PostgreSQL로 옮긴다. 뼈대는 단일 프로세스 실행을 전제한다.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import Any, Literal, Protocol, TypedDict

from sqlalchemy import (
    JSON, Engine, ForeignKey, Integer, String, UniqueConstraint, create_engine, delete, func, inspect, select, text,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import StaticPool

DisplaySequence = Literal["rv", "doc"]
TaskStatus = Literal["uploaded", "processing", "in_review", "needs_review", "registered", "rejected", "failed"]
ActionStatus = Literal["queued", "running", "done", "failed"]


class NoDraftEdits(LookupError):
    """반영(A-12)할 저장분이 없다."""


class SourceDocRecord(TypedDict):
    doc_id: str
    doc_no: str
    filename: str
    path: str
    sha256: str
    size_bytes: int
    supplier: str | None
    supplier_part_no: str | None
    uploaded_at: str


class ActionRecord(TypedDict):
    action_id: str
    review_id: str
    review_round: int
    kind: str
    request: dict[str, Any]
    status: ActionStatus
    result: dict[str, Any] | None
    error: str | None
    created_at: str
    updated_at: str


class DraftEditRecord(TypedDict):
    value: Any
    review_round: int
    saved_by: str
    saved_at: str


class ReviewTaskRecord(TypedDict):
    review_id: str
    review_no: str
    kind: str
    doc_id: str
    doc_no: str
    status: TaskStatus
    current_stage: str | None
    class_code: str | None
    ontology_version: str | None
    reserved_part_no: str | None
    part_no: str | None
    review_round: int
    failed_reason: str | None
    updated_at: str


class OpsRepo(Protocol):
    # ---- Step 1: 표시 번호, 문서, 검토 건, payload
    def next_display_no(self, name: DisplaySequence) -> str:
        """표시 번호(rv-0001, doc-0001)를 발급한다. 키·경로·멱등 검사에 쓰지 않는다."""
        ...

    def add_source_doc(self, *, doc_id: str, doc_no: str, filename: str, path: str, sha256: str, size_bytes: int,
                       supplier: str | None, supplier_part_no: str | None = None) -> None:
        """supplier_part_no는 업로드 때 받은 입력값이다. 웹은 업로드(A-01)와 처리 시작(A-02) 사이에 이것을 보관한다."""
        ...

    def get_source_doc(self, doc_id: str) -> SourceDocRecord | None: ...

    def find_earlier_doc(self, sha256: str, doc_id: str) -> SourceDocRecord | None:
        """같은 해시의 이전 문서 중 가장 먼저 올린 것(A-01 duplicate_of). 자기 자신은 빼고 본다."""
        ...

    def task_of_doc(self, doc_id: str) -> ReviewTaskRecord | None: ...

    def create_review_task(self, *, review_id: str, review_no: str, doc_id: str, status: TaskStatus,
                           kind: str = "register") -> None: ...

    def get_review_task(self, review_id: str) -> ReviewTaskRecord | None: ...

    def resolve_review_id(self, review_id_or_no: str) -> str | None:
        """review_id(ULID)나 review_no(rv-0001)를 받아 review_id를 돌려준다(CLI resume·retry)."""
        ...

    def update_review_task(self, review_id: str, **fields: Any) -> None: ...

    def record_payload(self, review_id: str, review_round: int, payload: Mapping[str, Any]) -> None:
        """그래프가 interrupt에서 멈출 때마다 그래프를 돌린 쪽이 기록한다. 같은 라운드는 덮어쓴다(재실행)."""
        ...

    def current_payload(self, review_id: str) -> dict[str, Any] | None: ...

    # ---- Step 8: stage_review·review·reserve·register의 기록
    def upsert_evidence(self, review_id: str, rows: list[Mapping[str, Any]]) -> None: ...

    def add_evidence_events(self, events: list[Mapping[str, Any]]) -> None:
        """event_key로 INSERT … ON CONFLICT DO NOTHING."""
        ...

    def record_review_action(self, *, action_id: str, review_id: str, review_round: int, reviewer: str, action: str,
                             payload: Mapping[str, Any]) -> None:
        """action_id가 이미 있으면 아무것도 하지 않는다."""
        ...

    def set_reserved_part_no(self, review_id: str, part_no: str) -> None: ...

    def record_registration(self, review_id: str, part_no: str, final_values: Mapping[str, Any],
                            events: list[Mapping[str, Any]]) -> None:
        """등록 순서 7: review_task(registered, part_no), evidence.final_value·differs, evidence_event(register). 멱등."""
        ...

    # ---- Step 10: 웹 재개 요청과 저장분, 웹 조회
    def create_action(self, *, action_id: str, review_id: str, review_round: int, kind: str,
                      request: Mapping[str, Any]) -> tuple[ActionRecord, bool]:
        """멱등. 같은 action_id가 이미 있으면 새로 만들지 않고 (그 작업, False)를 돌려준다. 새로 만들면 (작업, True)."""
        ...

    def get_action(self, action_id: str) -> ActionRecord | None: ...

    def latest_action(self, review_id: str) -> ActionRecord | None: ...

    def update_action(self, action_id: str, **fields: Any) -> None: ...

    def save_draft_edits(self, review_id: str, review_round: int, edits: Mapping[str, Any], reviewer: str) -> None:
        """속성 키 단위로 덮어쓴다. 값 ""는 그 키의 저장 취소다."""
        ...

    def list_draft_edits(self, review_id: str) -> dict[str, DraftEditRecord]: ...

    def take_draft_edits_into_action(self, review_id: str, *, action_id: str, review_round: int,
                                     request: Mapping[str, Any]) -> tuple[ActionRecord, bool]:
        """A-12. 한 트랜잭션에서 저장분을 읽어 edit 작업(request.edits)에 담고 지운다. 같은 action_id가 있으면 (그 작업, False).
        저장분이 없으면 NoDraftEdits."""
        ...

    def discard_draft_edits(self, review_id: str, into_action_id: str) -> dict[str, Any]:
        """A-07·A-13. 저장분을 review_action(into_action_id).payload의 discarded_edits에 남기고 지운다. 남긴 값을 돌려준다."""
        ...

    def list_documents(self, *, status: str | None, page: int, size: int) -> tuple[list[ReviewTaskRecord], int]:
        """최근 올린 문서부터."""
        ...

    def documents_by_ids(self, doc_ids: list[str]) -> list[dict[str, Any]]:
        """부품 상세(A-09)의 연결 문서: [{doc_id, doc_no, filename, review_id, review_no, linked_at}]. 이 운영 DB에 없는 문서는 빠진다."""
        ...

    def list_review_actions(self, review_id: str) -> list[dict[str, Any]]:
        """review_action 이력 [{action_id, review_round, reviewer, action, payload}](라운드순). CR-003 class_assignment(E33)."""
        ...

    def close(self) -> None:
        """연결을 닫는다(Windows는 열린 SQLite 파일을 지우지 못한다)."""
        ...


# ---------------------------------------------------------------- SQLAlchemy 모델(Step 1분)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class IdSequenceRow(Base):
    __tablename__ = "id_sequence"
    name: Mapped[str] = mapped_column(String(16), primary_key=True)
    next_value: Mapped[int] = mapped_column(Integer)


class SourceDocRow(Base):
    __tablename__ = "source_doc"
    doc_id: Mapped[str] = mapped_column(String(26), primary_key=True)
    doc_no: Mapped[str] = mapped_column(String(32))
    filename: Mapped[str]
    path: Mapped[str]
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int]
    supplier: Mapped[str | None]
    supplier_part_no: Mapped[str | None]  # Step 10. 이전 파일에는 _ADD_COLUMNS가 더한다
    uploaded_at: Mapped[str] = mapped_column(default=_now)


class ReviewTaskRow(Base):
    __tablename__ = "review_task"
    review_id: Mapped[str] = mapped_column(String(26), primary_key=True)
    review_no: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(default="register")
    doc_id: Mapped[str] = mapped_column(ForeignKey("source_doc.doc_id"))
    status: Mapped[str]
    current_stage: Mapped[str | None]
    class_code: Mapped[str | None]
    ontology_version: Mapped[str | None]
    model: Mapped[str | None]
    prompt_versions: Mapped[dict[str, Any] | None]
    reserved_part_no: Mapped[str | None]  # 이 검토 건이 마지막으로 예약한 번호(이력). 정본은 Neo4j :PartReservation(CR-001 Q18)
    part_no: Mapped[str | None]
    review_round: Mapped[int] = mapped_column(default=0)
    failed_reason: Mapped[str | None]
    langsmith_thread: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=_now)
    updated_at: Mapped[str] = mapped_column(default=_now, onupdate=_now)


class ReviewPayloadRow(Base):
    __tablename__ = "review_payload"
    review_id: Mapped[str] = mapped_column(ForeignKey("review_task.review_id"), primary_key=True)
    review_round: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[dict[str, Any]]
    created_at: Mapped[str] = mapped_column(default=_now)


class EvidenceRow(Base):
    __tablename__ = "evidence"
    review_id: Mapped[str] = mapped_column(String(26), primary_key=True)
    prop_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)
    unit: Mapped[str | None]
    raw_value: Mapped[str | None]
    candidates: Mapped[Any] = mapped_column(JSON, nullable=True)
    raw_text: Mapped[str | None]
    block_id: Mapped[str | None]
    methods: Mapped[Any] = mapped_column(JSON, nullable=True)
    confidence: Mapped[float | None]
    trace_id: Mapped[str | None]
    source: Mapped[str | None]  # extracted·override
    final_value: Mapped[Any] = mapped_column(JSON, nullable=True)
    differs: Mapped[bool | None]
    updated_at: Mapped[str] = mapped_column(default=_now, onupdate=_now)


class EvidenceEventRow(Base):
    __tablename__ = "evidence_event"
    event_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    review_id: Mapped[str] = mapped_column(String(26), index=True)
    prop_key: Mapped[str] = mapped_column(String(64))
    stage: Mapped[str] = mapped_column(String(16))
    review_round: Mapped[int]
    retry_count: Mapped[int]
    actor: Mapped[str]
    value: Mapped[Any] = mapped_column(JSON, nullable=True)
    unit: Mapped[str | None]
    raw_value: Mapped[str | None]
    methods: Mapped[Any] = mapped_column(JSON, nullable=True)
    confidence: Mapped[float | None]
    trace_id: Mapped[str | None]
    ontology_version: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=_now)


class ReviewActionRow(Base):
    __tablename__ = "review_action"
    action_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    review_id: Mapped[str] = mapped_column(String(26), index=True)
    review_round: Mapped[int]
    reviewer: Mapped[str]
    action: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict[str, Any]]
    created_at: Mapped[str] = mapped_column(default=_now)


class ApiActionRow(Base):
    __tablename__ = "api_action"
    action_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    review_id: Mapped[str] = mapped_column(String(26), index=True)
    review_round: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))  # apply·approve·reject·class
    request: Mapped[dict[str, Any]]
    status: Mapped[str] = mapped_column(String(16), default="queued")
    result: Mapped[dict[str, Any] | None]
    error: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=_now)
    updated_at: Mapped[str] = mapped_column(default=_now, onupdate=_now)


class DraftEditRow(Base):
    """웹의 '저장'(A-05). 반영(A-12)하면 지운다. 이력이 아니라 임시 보관이다."""

    __tablename__ = "draft_edit"
    review_id: Mapped[str] = mapped_column(String(26), primary_key=True)
    prop_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    review_round: Mapped[int]
    value: Mapped[Any] = mapped_column(JSON, nullable=True)
    saved_by: Mapped[str]
    saved_at: Mapped[str] = mapped_column(default=_now, onupdate=_now)


class OntologyProposalRow(Base):
    """온톨로지 제안(CR-003 E6). 상태 값·전이는 proposals/records.py, 읽기·쓰기는 SqlProposalStore가 한다.
    SQLite 전용 문법을 쓰지 않는다(PostgreSQL 전환 대비). 멱등 키 proposal_key는 고유 제약이다(E22)."""

    __tablename__ = "ontology_proposal"
    __table_args__ = (UniqueConstraint("proposal_key", name="uq_ontology_proposal_key"),)

    proposal_id: Mapped[str] = mapped_column(String(26), primary_key=True)
    proposal_key: Mapped[str] = mapped_column(String(200))
    review_id: Mapped[str] = mapped_column(String(26), ForeignKey("review_task.review_id"), index=True)
    doc_id: Mapped[str] = mapped_column(String(26))
    review_round: Mapped[int]
    base_version: Mapped[str] = mapped_column(String(32))
    prompt_version: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), index=True)
    requested_by: Mapped[str] = mapped_column(String(200))
    requested_at: Mapped[str] = mapped_column(default=_now)
    request_count: Mapped[int] = mapped_column(default=1)
    last_requested_by: Mapped[str] = mapped_column(String(200))
    last_requested_at: Mapped[str] = mapped_column(default=_now)
    llm_output: Mapped[Any] = mapped_column(JSON, nullable=True)
    draft: Mapped[Any] = mapped_column(JSON, nullable=True)
    edited: Mapped[Any] = mapped_column(JSON, nullable=True)
    check_result: Mapped[Any] = mapped_column(JSON, nullable=True)
    new_codes: Mapped[Any] = mapped_column(JSON, default=list)
    target_class: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(32))
    error: Mapped[str | None]
    decided_by: Mapped[str | None] = mapped_column(String(200))
    decided_at: Mapped[str | None]
    decision_reason: Mapped[str | None]
    target_version: Mapped[str | None] = mapped_column(String(32))
    applied_version: Mapped[str | None] = mapped_column(String(32))
    superseded_by: Mapped[str | None] = mapped_column(String(26))
    trace_id: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[str] = mapped_column(default=_now, onupdate=_now)


# 이미 있는 운영 DB 파일에 Step 10에서 더한 컬럼(create_all은 있는 테이블을 고치지 않는다). (테이블, 컬럼, 고정 DDL)
_ADD_COLUMNS = (
    ("source_doc", "supplier_part_no", "ALTER TABLE source_doc ADD COLUMN supplier_part_no VARCHAR"),
)

ACTION_FIELDS = frozenset(c.name for c in ApiActionRow.__table__.columns) - {"action_id", "created_at", "updated_at"}

EVIDENCE_FIELDS = frozenset(c.name for c in EvidenceRow.__table__.columns) - {"review_id", "prop_key", "updated_at"}
EVENT_FIELDS = frozenset(c.name for c in EvidenceEventRow.__table__.columns) - {"created_at"}

_TASK_FIELDS = frozenset(c.name for c in ReviewTaskRow.__table__.columns) - {"review_id", "created_at", "updated_at"}


def _doc(row: SourceDocRow) -> SourceDocRecord:
    return {"doc_id": row.doc_id, "doc_no": row.doc_no, "filename": row.filename, "path": row.path, "sha256": row.sha256,
            "size_bytes": row.size_bytes, "supplier": row.supplier, "supplier_part_no": row.supplier_part_no,
            "uploaded_at": row.uploaded_at}


def _task_record(task: ReviewTaskRow, doc_no: str) -> ReviewTaskRecord:
    return {"review_id": task.review_id, "review_no": task.review_no, "kind": task.kind, "doc_id": task.doc_id,
            "doc_no": doc_no, "status": task.status, "current_stage": task.current_stage,  # type: ignore[typeddict-item]  # DB 문자열
            "class_code": task.class_code, "ontology_version": task.ontology_version,
            "reserved_part_no": task.reserved_part_no, "part_no": task.part_no, "review_round": task.review_round,
            "failed_reason": task.failed_reason, "updated_at": task.updated_at}


def _action(row: ApiActionRow) -> ActionRecord:
    return {"action_id": row.action_id, "review_id": row.review_id, "review_round": row.review_round, "kind": row.kind,
            "request": dict(row.request), "status": row.status, "result": row.result,  # type: ignore[typeddict-item]  # DB 문자열
            "error": row.error, "created_at": row.created_at, "updated_at": row.updated_at}


class SqlOpsRepo:
    """엔진은 처음 쓸 때 만든다(build_context가 파일을 만들지 않게). 시작 시 create_all."""

    def __init__(self, url: str) -> None:
        self.url = url

    @cached_property
    def engine(self) -> Engine:
        url = make_url(self.url)
        if url.get_backend_name() == "sqlite" and url.database in (None, "", ":memory:"):
            engine = create_engine(self.url, poolclass=StaticPool, connect_args={"check_same_thread": False})
        else:
            if url.get_backend_name() == "sqlite":
                Path(url.database).parent.mkdir(parents=True, exist_ok=True)
            engine = create_engine(self.url)
        Base.metadata.create_all(engine)
        _add_missing_columns(engine)
        return engine

    def close(self) -> None:
        if "engine" in self.__dict__:  # 만든 적이 없으면 만들지 않는다
            self.engine.dispose()
            del self.__dict__["engine"]

    def _session(self) -> Session:
        return Session(self.engine, expire_on_commit=False)

    # ---- Step 1

    def next_display_no(self, name: DisplaySequence) -> str:
        with self._session() as s, s.begin():
            row = s.get(IdSequenceRow, name, with_for_update=True)
            if row is None:
                row = IdSequenceRow(name=name, next_value=1)
                s.add(row)
            value = row.next_value
            row.next_value = value + 1
        return f"{name}-{value:04d}"

    def add_source_doc(self, *, doc_id: str, doc_no: str, filename: str, path: str, sha256: str, size_bytes: int,
                       supplier: str | None, supplier_part_no: str | None = None) -> None:
        with self._session() as s, s.begin():
            s.add(SourceDocRow(doc_id=doc_id, doc_no=doc_no, filename=filename, path=path, sha256=sha256,
                               size_bytes=size_bytes, supplier=supplier, supplier_part_no=supplier_part_no))

    def get_source_doc(self, doc_id: str) -> SourceDocRecord | None:
        with self._session() as s:
            row = s.get(SourceDocRow, doc_id)
            return _doc(row) if row else None

    def find_earlier_doc(self, sha256: str, doc_id: str) -> SourceDocRecord | None:
        with self._session() as s:
            row = s.scalars(select(SourceDocRow).where(SourceDocRow.sha256 == sha256, SourceDocRow.doc_id != doc_id)
                            .order_by(SourceDocRow.uploaded_at, SourceDocRow.doc_id).limit(1)).first()
            return _doc(row) if row else None

    def task_of_doc(self, doc_id: str) -> ReviewTaskRecord | None:
        with self._session() as s:
            row = s.execute(select(ReviewTaskRow, SourceDocRow.doc_no).join(SourceDocRow)
                            .where(ReviewTaskRow.doc_id == doc_id)).first()
            return _task_record(*row) if row else None

    def create_review_task(self, *, review_id: str, review_no: str, doc_id: str, status: TaskStatus,
                           kind: str = "register") -> None:
        with self._session() as s, s.begin():
            s.add(ReviewTaskRow(review_id=review_id, review_no=review_no, doc_id=doc_id, status=status, kind=kind))

    def get_review_task(self, review_id: str) -> ReviewTaskRecord | None:
        with self._session() as s:
            row = s.execute(
                select(ReviewTaskRow, SourceDocRow.doc_no).join(SourceDocRow).where(ReviewTaskRow.review_id == review_id)
            ).first()
        return _task_record(*row) if row else None

    def resolve_review_id(self, review_id_or_no: str) -> str | None:
        with self._session() as s:
            if s.get(ReviewTaskRow, review_id_or_no) is not None:
                return review_id_or_no
            return s.scalar(select(ReviewTaskRow.review_id).where(ReviewTaskRow.review_no == review_id_or_no))

    def update_review_task(self, review_id: str, **fields: Any) -> None:
        unknown = set(fields) - _TASK_FIELDS
        if unknown:
            raise KeyError(f"review_task에 없는 컬럼: {sorted(unknown)}")
        with self._session() as s, s.begin():
            row = s.get(ReviewTaskRow, review_id)
            if row is None:
                raise KeyError(f"없는 검토 건: {review_id}")
            for key, value in fields.items():
                setattr(row, key, value)

    def record_payload(self, review_id: str, review_round: int, payload: Mapping[str, Any]) -> None:
        with self._session() as s, s.begin():
            s.merge(ReviewPayloadRow(review_id=review_id, review_round=review_round, payload=dict(payload)))

    def current_payload(self, review_id: str) -> dict[str, Any] | None:
        with self._session() as s:
            return s.scalar(select(ReviewPayloadRow.payload).where(ReviewPayloadRow.review_id == review_id)
                            .order_by(ReviewPayloadRow.review_round.desc()).limit(1))

    # ---- Step 8

    def upsert_evidence(self, review_id: str, rows: list[Mapping[str, Any]]) -> None:
        latest = EVIDENCE_FIELDS - {"final_value", "differs"}
        with self._session() as s, s.begin():
            for row in rows:
                fields = {k: v for k, v in row.items() if k in latest}
                current = s.get(EvidenceRow, (review_id, row["prop_key"]))
                if current is None:
                    s.add(EvidenceRow(review_id=review_id, prop_key=row["prop_key"], **fields))
                else:
                    for key, value in fields.items():
                        setattr(current, key, value)

    def add_evidence_events(self, events: list[Mapping[str, Any]]) -> None:
        with self._session() as s, s.begin():
            self._add_events(s, events)

    @staticmethod
    def _add_events(s: Session, events: list[Mapping[str, Any]]) -> None:
        for event in events:
            unknown = set(event) - EVENT_FIELDS
            if unknown:
                raise KeyError(f"evidence_event에 없는 컬럼: {sorted(unknown)}")
            if s.get(EvidenceEventRow, event["event_key"]) is None:
                s.add(EvidenceEventRow(**event))
                s.flush()  # 같은 묶음 안의 같은 키도 한 번만

    def record_review_action(self, *, action_id: str, review_id: str, review_round: int, reviewer: str, action: str,
                             payload: Mapping[str, Any]) -> None:
        with self._session() as s, s.begin():
            if s.get(ReviewActionRow, action_id) is None:
                s.add(ReviewActionRow(action_id=action_id, review_id=review_id, review_round=review_round,
                                      reviewer=reviewer, action=action, payload=dict(payload)))

    def set_reserved_part_no(self, review_id: str, part_no: str) -> None:
        with self._session() as s, s.begin():
            row = s.get(ReviewTaskRow, review_id)
            if row is not None:  # 운영 DB에 없는 실행(Studio 직접 입력)은 사본을 남길 곳이 없다
                row.reserved_part_no = part_no

    def record_registration(self, review_id: str, part_no: str, final_values: Mapping[str, Any],
                            events: list[Mapping[str, Any]]) -> None:
        with self._session() as s, s.begin():
            task = s.get(ReviewTaskRow, review_id)
            if task is not None:
                task.status, task.part_no, task.failed_reason = "registered", part_no, None
            for prop_key, final in final_values.items():
                row = s.get(EvidenceRow, (review_id, prop_key))
                if row is None:
                    row = EvidenceRow(review_id=review_id, prop_key=prop_key)
                    s.add(row)
                row.final_value, row.differs = final, row.value != final
            self._add_events(s, events)

    # ---- 확인·reconcile용 조회(Protocol 밖, SQL 구현의 도구)

    def list_evidence_events(self, review_id: str) -> list[dict[str, Any]]:
        with self._session() as s:
            rows = s.scalars(select(EvidenceEventRow).where(EvidenceEventRow.review_id == review_id)
                             .order_by(EvidenceEventRow.event_key))
            return [{c: getattr(r, c) for c in EVENT_FIELDS} for r in rows]

    def list_review_actions(self, review_id: str) -> list[dict[str, Any]]:
        """이 메서드만 OpsRepo Protocol에도 선언돼 있다(CR-003 E33, 웹 화면의 class_assignment)."""
        with self._session() as s:
            rows = s.scalars(select(ReviewActionRow).where(ReviewActionRow.review_id == review_id)
                             .order_by(ReviewActionRow.review_round))
            return [{"action_id": r.action_id, "review_round": r.review_round, "reviewer": r.reviewer,
                     "action": r.action, "payload": r.payload} for r in rows]

    def list_payload_rounds(self, review_id: str) -> list[int]:
        with self._session() as s:
            return list(s.scalars(select(ReviewPayloadRow.review_round).where(ReviewPayloadRow.review_id == review_id)
                                  .order_by(ReviewPayloadRow.review_round)))

    def get_evidence(self, review_id: str) -> dict[str, dict[str, Any]]:
        with self._session() as s:
            rows = s.scalars(select(EvidenceRow).where(EvidenceRow.review_id == review_id))
            return {r.prop_key: {c: getattr(r, c) for c in EVIDENCE_FIELDS} for r in rows}

    def row_counts(self) -> dict[str, int]:
        """테이블별 행 수(재실행 멱등 확인용)."""
        with self._session() as s:
            return {t.name: s.scalar(select(func.count()).select_from(t)) or 0 for t in Base.metadata.sorted_tables}

    # ---- 운영 도구: registry migrate review-payloads(Protocol 밖, SQL 구현의 도구. 스키마는 바꾸지 않는다)

    def list_payloads(self) -> list[dict[str, Any]]:
        """review_payload 전체 [{review_id, review_round, payload}](검토 건·라운드순)."""
        with self._session() as s:
            rows = s.scalars(select(ReviewPayloadRow)
                             .order_by(ReviewPayloadRow.review_id, ReviewPayloadRow.review_round))
            return [{"review_id": r.review_id, "review_round": r.review_round, "payload": dict(r.payload)}
                    for r in rows]

    def replace_payloads(self, rows: list[Mapping[str, Any]]) -> list[tuple[str, int]]:
        """[{review_id, review_round, before, after}]를 한 트랜잭션에서 바꾼다. 저장된 값이 before와 같을 때만 쓴다
        (읽은 뒤 바뀐 행은 쓰지 않는다). 실제로 바꾼 (review_id, review_round)를 돌려준다."""
        done: list[tuple[str, int]] = []
        with self._session() as s, s.begin():
            for row in rows:
                current = s.get(ReviewPayloadRow, (row["review_id"], row["review_round"]))
                if current is not None and current.payload == row["before"]:
                    current.payload = dict(row["after"])
                    done.append((row["review_id"], row["review_round"]))
        return done

    # ---- Step 10

    def create_action(self, *, action_id: str, review_id: str, review_round: int, kind: str,
                      request: Mapping[str, Any]) -> tuple[ActionRecord, bool]:
        try:
            with self._session() as s, s.begin():
                existing = s.get(ApiActionRow, action_id)
                if existing is not None:
                    return _action(existing), False
                return self._add_action(s, action_id, review_id, review_round, kind, request), True
        except IntegrityError:  # 같은 키가 동시에 들어와 기본키가 막았다(트랜잭션은 롤백됐다)
            return self._existing_action(action_id), False

    def _existing_action(self, action_id: str) -> ActionRecord:
        found = self.get_action(action_id)
        assert found is not None
        return found

    @staticmethod
    def _add_action(s: Session, action_id: str, review_id: str, review_round: int, kind: str,
                    request: Mapping[str, Any]) -> ActionRecord:
        row = ApiActionRow(action_id=action_id, review_id=review_id, review_round=review_round, kind=kind,
                           request=dict(request), status="queued")
        s.add(row)
        s.flush()
        return _action(row)

    def get_action(self, action_id: str) -> ActionRecord | None:
        with self._session() as s:
            row = s.get(ApiActionRow, action_id)
            return _action(row) if row else None

    def latest_action(self, review_id: str) -> ActionRecord | None:
        with self._session() as s:
            row = s.scalars(select(ApiActionRow).where(ApiActionRow.review_id == review_id)
                            .order_by(ApiActionRow.review_round.desc()).limit(1)).first()
            return _action(row) if row else None

    def update_action(self, action_id: str, **fields: Any) -> None:
        unknown = set(fields) - ACTION_FIELDS
        if unknown:
            raise KeyError(f"api_action에 없는 컬럼: {sorted(unknown)}")
        with self._session() as s, s.begin():
            row = s.get(ApiActionRow, action_id)
            if row is None:
                raise KeyError(f"없는 작업: {action_id}")
            for key, value in fields.items():
                setattr(row, key, value)

    def save_draft_edits(self, review_id: str, review_round: int, edits: Mapping[str, Any], reviewer: str) -> None:
        with self._session() as s, s.begin():
            for prop_key, value in edits.items():
                row = s.get(DraftEditRow, (review_id, prop_key))
                if value == "":
                    if row is not None:
                        s.delete(row)
                elif row is None:
                    s.add(DraftEditRow(review_id=review_id, prop_key=prop_key, review_round=review_round, value=value,
                                       saved_by=reviewer))
                else:
                    row.review_round, row.value, row.saved_by = review_round, value, reviewer

    def list_draft_edits(self, review_id: str) -> dict[str, DraftEditRecord]:
        with self._session() as s:
            return self._drafts(s, review_id)

    @staticmethod
    def _drafts(s: Session, review_id: str) -> dict[str, DraftEditRecord]:
        rows = s.scalars(select(DraftEditRow).where(DraftEditRow.review_id == review_id).order_by(DraftEditRow.prop_key))
        return {r.prop_key: {"value": r.value, "review_round": r.review_round, "saved_by": r.saved_by,
                             "saved_at": r.saved_at} for r in rows}

    def take_draft_edits_into_action(self, review_id: str, *, action_id: str, review_round: int,
                                     request: Mapping[str, Any]) -> tuple[ActionRecord, bool]:
        try:
            with self._session() as s, s.begin():
                existing = s.get(ApiActionRow, action_id)
                if existing is not None:
                    return _action(existing), False
                drafts = self._drafts(s, review_id)
                if not drafts:
                    raise NoDraftEdits(review_id)
                edits = {k: d["value"] for k, d in drafts.items()}
                row = self._add_action(s, action_id, review_id, review_round, "apply", {**request, "edits": edits})
                s.execute(delete(DraftEditRow).where(DraftEditRow.review_id == review_id))
                return row, True
        except IntegrityError:  # 동시에 같은 키: 롤백돼 저장분은 그대로 남는다
            return self._existing_action(action_id), False

    def discard_draft_edits(self, review_id: str, into_action_id: str) -> dict[str, Any]:
        with self._session() as s, s.begin():
            drafts = {k: d["value"] for k, d in self._drafts(s, review_id).items()}
            if not drafts:
                return {}
            action = s.get(ReviewActionRow, into_action_id)
            if action is None:
                raise KeyError(f"저장분을 남길 review_action이 없다: {into_action_id}")
            action.payload = {**action.payload, "discarded_edits": drafts}
            s.execute(delete(DraftEditRow).where(DraftEditRow.review_id == review_id))
            return drafts

    def list_documents(self, *, status: str | None, page: int, size: int) -> tuple[list[ReviewTaskRecord], int]:
        query = select(ReviewTaskRow, SourceDocRow.doc_no).join(SourceDocRow)
        counted = select(func.count()).select_from(ReviewTaskRow)
        if status is not None:
            query, counted = query.where(ReviewTaskRow.status == status), counted.where(ReviewTaskRow.status == status)
        with self._session() as s:
            total = s.scalar(counted) or 0
            rows = s.execute(query.order_by(SourceDocRow.uploaded_at.desc(), ReviewTaskRow.review_id.desc())
                             .offset((page - 1) * size).limit(size)).all()
        return [_task_record(task, doc_no) for task, doc_no in rows], total

    def documents_by_ids(self, doc_ids: list[str]) -> list[dict[str, Any]]:
        if not doc_ids:
            return []
        with self._session() as s:
            rows = s.execute(select(SourceDocRow, ReviewTaskRow).join(ReviewTaskRow)
                             .where(SourceDocRow.doc_id.in_(doc_ids)).order_by(SourceDocRow.uploaded_at)).all()
        return [{"doc_id": d.doc_id, "doc_no": d.doc_no, "filename": d.filename, "review_id": task.review_id,
                 "review_no": task.review_no, "linked_at": task.updated_at} for d, task in rows]


def _add_missing_columns(engine: Engine) -> None:
    """이미 있는 파일에 없는 컬럼만 더한다(고정 DDL, 값은 null)."""
    existing = inspect(engine)
    with engine.begin() as conn:
        for table, column, ddl in _ADD_COLUMNS:
            if column not in {c["name"] for c in existing.get_columns(table)}:
                conn.execute(text(ddl))
