"""운영 DB(PRD 10.7절). OpsRepo Protocol 전체와 SQLAlchemy 구현.

Step 1은 id_sequence·source_doc·review_task·review_payload, Step 8은 evidence·evidence_event·review_action과 등록 기록이다.
Step 10(api_action·draft_edit·웹 조회)은 그때까지 NotImplementedError를 낸다.
이력(evidence_event, review_action)은 결정적 키로 추가만 한다. 같은 키가 있으면 아무것도 하지 않는다(재실행 멱등).
DATABASE_URL만 바꿔 SQLite에서 PostgreSQL로 옮긴다. 뼈대는 단일 프로세스 실행을 전제한다.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import Any, Literal, Protocol, TypedDict

from sqlalchemy import JSON, Engine, ForeignKey, Integer, String, create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import StaticPool

DisplaySequence = Literal["rv", "doc"]
TaskStatus = Literal["uploaded", "processing", "in_review", "needs_review", "registered", "rejected", "failed"]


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


class OpsRepo(Protocol):
    # ---- Step 1: 표시 번호, 문서, 검토 건, payload
    def next_display_no(self, name: DisplaySequence) -> str:
        """표시 번호(rv-0001, doc-0001)를 발급한다. 키·경로·멱등 검사에 쓰지 않는다."""
        ...

    def add_source_doc(self, *, doc_id: str, doc_no: str, filename: str, path: str, sha256: str, size_bytes: int,
                       supplier: str | None) -> None: ...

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

    # ---- Step 10: 웹 재개 요청과 저장분
    def create_action(self, *, action_id: str, review_id: str, review_round: int, kind: str,
                      request: Mapping[str, Any]) -> dict[str, Any]: ...

    def get_action(self, action_id: str) -> dict[str, Any] | None: ...

    def update_action(self, action_id: str, **fields: Any) -> None: ...

    def save_draft_edits(self, review_id: str, review_round: int, edits: Mapping[str, Any], reviewer: str) -> None: ...

    def list_draft_edits(self, review_id: str) -> dict[str, dict[str, Any]]: ...

    def take_draft_edits_into_action(self, review_id: str, action_id: str) -> dict[str, Any]: ...

    def discard_draft_edits(self, review_id: str, into_action_id: str) -> None: ...

    def list_documents(self, *, status: str | None, page: int, size: int) -> tuple[list[ReviewTaskRecord], int]: ...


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
    reserved_part_no: Mapped[str | None]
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


EVIDENCE_FIELDS = frozenset(c.name for c in EvidenceRow.__table__.columns) - {"review_id", "prop_key", "updated_at"}
EVENT_FIELDS = frozenset(c.name for c in EvidenceEventRow.__table__.columns) - {"created_at"}

_TASK_FIELDS = frozenset(c.name for c in ReviewTaskRow.__table__.columns) - {"review_id", "created_at", "updated_at"}


def _later(step: str) -> NotImplementedError:
    return NotImplementedError(f"운영 DB의 이 기능은 {step}에서 구현한다")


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
        return engine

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
                       supplier: str | None) -> None:
        with self._session() as s, s.begin():
            s.add(SourceDocRow(doc_id=doc_id, doc_no=doc_no, filename=filename, path=path, sha256=sha256,
                               size_bytes=size_bytes, supplier=supplier))

    def create_review_task(self, *, review_id: str, review_no: str, doc_id: str, status: TaskStatus,
                           kind: str = "register") -> None:
        with self._session() as s, s.begin():
            s.add(ReviewTaskRow(review_id=review_id, review_no=review_no, doc_id=doc_id, status=status, kind=kind))

    def get_review_task(self, review_id: str) -> ReviewTaskRecord | None:
        with self._session() as s:
            row = s.execute(
                select(ReviewTaskRow, SourceDocRow.doc_no).join(SourceDocRow).where(ReviewTaskRow.review_id == review_id)
            ).first()
        if row is None:
            return None
        task, doc_no = row
        return {"review_id": task.review_id, "review_no": task.review_no, "kind": task.kind, "doc_id": task.doc_id,
                "doc_no": doc_no, "status": task.status, "current_stage": task.current_stage,  # type: ignore[typeddict-item]  # DB 문자열
                "class_code": task.class_code, "ontology_version": task.ontology_version,
                "reserved_part_no": task.reserved_part_no, "part_no": task.part_no, "review_round": task.review_round,
                "failed_reason": task.failed_reason}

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
        from sqlalchemy import func

        with self._session() as s:
            return {t.name: s.scalar(select(func.count()).select_from(t)) or 0 for t in Base.metadata.sorted_tables}

    # ---- Step 10

    def create_action(self, *, action_id: str, review_id: str, review_round: int, kind: str,
                      request: Mapping[str, Any]) -> dict[str, Any]:
        raise _later("Step 10")

    def get_action(self, action_id: str) -> dict[str, Any] | None:
        raise _later("Step 10")

    def update_action(self, action_id: str, **fields: Any) -> None:
        raise _later("Step 10")

    def save_draft_edits(self, review_id: str, review_round: int, edits: Mapping[str, Any], reviewer: str) -> None:
        raise _later("Step 10")

    def list_draft_edits(self, review_id: str) -> dict[str, dict[str, Any]]:
        raise _later("Step 10")

    def take_draft_edits_into_action(self, review_id: str, action_id: str) -> dict[str, Any]:
        raise _later("Step 10")

    def discard_draft_edits(self, review_id: str, into_action_id: str) -> None:
        raise _later("Step 10")

    def list_documents(self, *, status: str | None, page: int, size: int) -> tuple[list[ReviewTaskRecord], int]:
        raise _later("Step 10")
