"""운영 DB(PRD 10.7절). OpsRepo Protocol 전체와 SQLAlchemy 구현.

Step 1은 id_sequence·source_doc·review_task·review_payload만 구현한다. 나머지는 Step 8(evidence·이벤트·검토 조치·등록 기록),
Step 10(api_action·draft_edit·웹 조회)에서 구현하고 그때까지 NotImplementedError를 낸다.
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
                             payload: Mapping[str, Any]) -> None: ...

    def set_reserved_part_no(self, review_id: str, part_no: str) -> None: ...

    def record_registration(self, review_id: str, part_no: str, final_values: Mapping[str, Any],
                            events: list[Mapping[str, Any]]) -> None: ...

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
        raise _later("Step 8")

    def add_evidence_events(self, events: list[Mapping[str, Any]]) -> None:
        raise _later("Step 8")

    def record_review_action(self, *, action_id: str, review_id: str, review_round: int, reviewer: str, action: str,
                             payload: Mapping[str, Any]) -> None:
        raise _later("Step 8")

    def set_reserved_part_no(self, review_id: str, part_no: str) -> None:
        raise _later("Step 8")

    def record_registration(self, review_id: str, part_no: str, final_values: Mapping[str, Any],
                            events: list[Mapping[str, Any]]) -> None:
        raise _later("Step 8")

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
