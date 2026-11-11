"""운영 DB(PRD 10.7절). OpsRepo Protocol 전체와 SQLAlchemy 구현.

Step 1은 id_sequence·source_doc·review_task·review_payload, Step 8은 evidence·evidence_event·review_action과 등록 기록,
Step 10은 api_action(웹 재개 요청의 멱등 키와 진행 상태)·draft_edit(웹의 '저장')과 웹 조회다.
CR-003은 ontology_proposal(온톨로지 제안) 행 모델을 더한다. 그 표의 읽기·쓰기는 ProposalStore(stores/proposal_store.py)가 한다.
CR-004는 new_part_event(신규 품번 사건)와 review_task의 대기열 열(queue_group·dedupe_*)과 대기열 조회를 더한다.
CR-006은 upload_batch(묶음 업로드)와 source_doc의 storage_key·batch_id·relative_path, 인덱스 둘을 더한다.
CR-010은 ontology_proposal_decision(웹 등록 판단 기록, 덧붙이기만) 행 모델을 더한다. 새 표라 create_all이 만든다(기존 파일에도).
이력(evidence_event, review_action)은 결정적 키로 추가만 한다. 같은 키가 있으면 아무것도 하지 않는다(재실행 멱등).
DATABASE_URL만 바꿔 SQLite에서 PostgreSQL로 옮긴다(CR-009 M1. 같은 모델·같은 메서드, 방언을 보는 곳은 엔진 생성뿐(G17)).
뼈대는 단일 프로세스 실행을 전제한다.

동시성(CR-008 U1, 8.4절 '다른 CR이 따를 규칙'):
- 세션은 write_session()(쓰기, 커밋까지 한 번에)·read_session()(읽기 전용) 두 도우미로만 연다. Session(·.begin(·.connect(·
  exec_driver_sql은 정해진 함수(두 도우미, 엔진 생성 둘, _tune_sqlite_file, _add_missing_columns, _ensure_unique_indexes) 밖에서
  부르지 않는다(tests/unit/test_ops_concurrency.py의 정적 검사)
- SQLite 파일 DB는 WAL이고, 쓰기 트랜잭션은 BEGIN IMMEDIATE로 시작해 쓰기 잠금을 처음부터 잡는다(잠금 승격 없음, P6)
- PostgreSQL(CR-009 G7·G8): 쓰기 트랜잭션은 READ COMMITTED이고 첫 문장이 advisory 잠금(OPS_WRITE_LOCK_KEY)이라 BEGIN IMMEDIATE처럼
  하나씩 쓴다. 읽기 트랜잭션은 REPEATABLE READ READ ONLY(한 읽기 세션 = 한 스냅샷). 스키마는 Alembic(registry/migrations)만 바꾼다
- 같은 트랜잭션의 다른 쓰기를 지켜야 하는 멱등 INSERT는 insert_or_ignore(저장점 + IntegrityError)로 한다. 방언별 ON CONFLICT 금지
- 읽기 세션은 읽기 표시(READ_ONLY_OPTION)가 붙은 엔진으로 열고, 엔진 이벤트(before_cursor_execute)가 그 연결의 읽기 아닌 문장을 막는다
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, TypedDict, get_args

from sqlalchemy import (
    JSON, Boolean, ColumnElement, Connection, Engine, ForeignKey, Index, Integer, MetaData, Select, String, Text,
    UniqueConstraint, and_, case, create_engine, delete, event, false, func, inspect, or_, select, text, update,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError
from sqlalchemy.orm import DeclarativeBase, InstrumentedAttribute, Mapped, Session, aliased, mapped_column, undefer
from sqlalchemy.pool import StaticPool

from registry import dburl
from registry.review_queue import DRAFT_OVERRIDDEN_GROUPS, PENDING_EDITS, QUEUE_GROUPS
from registry.stores.doc_plan import (
    AWAITING_FIRST_STATUS, FIRST_CANDIDATE_NO, PLAN_CONFIRMED, PLAN_METHODS, PLAN_PROPOSED, DocPlanRecord, SiblingTask,
)

if TYPE_CHECKING:
    from registry.config import PostgresSettings

log = logging.getLogger(__name__)

DisplaySequence = Literal["rv", "doc"]
TaskStatus = Literal["uploaded", "processing", "in_review", "needs_review", "registered", "rejected", "failed"]
ActionStatus = Literal["queued", "running", "done", "failed"]


class NoDraftEdits(LookupError):
    """반영(A-12)할 저장분이 없다."""


class AmbiguousDisplayNo(LookupError):
    """표시 번호가 여러 검토 건·문서와 맞는다(BUG-004 전에 생겨 아직 정리하지 않은 중복). 표시 번호는 키가 아니라(원칙 13) 어느 건인지
    고르지 않는다. 중복은 registry reconcile 검사 11이 보고하고 사람이 정리한다. key_name은 대신 지정할 키 이름이다."""

    def __init__(self, display_no: str, review_ids: list[str], key_name: str = "review_id") -> None:
        super().__init__(f"표시 번호 {display_no}이(가) 여러 건이다({', '.join(review_ids)}). {key_name}로 지정한다"
                         "(중복은 registry reconcile 검사 11로 확인해 정리한다)")
        self.display_no = display_no
        self.review_ids = review_ids  # 문서 번호면 doc_id 목록


class PendingDraftEdits(RuntimeError):
    """반영하지 않은 저장분이 있어 작업을 만들지 않았다(create_action(refuse_drafts=True), 승인·재확인의 409 PENDING_EDITS).
    prop_keys는 그 트랜잭션에서 읽은 저장분의 속성 키(정렬)."""

    def __init__(self, review_id: str, prop_keys: list[str]) -> None:
        super().__init__(f"검토 건 {review_id}에 반영하지 않은 저장분이 있다: {', '.join(prop_keys)}")
        self.review_id = review_id
        self.prop_keys = prop_keys


class ReviewBusy(RuntimeError):
    """'처리 중' 진입(CR-008 P18)에 졌다. 다른 요청·프로세스가 먼저 processing으로 바꿨거나 상태가 맞지 않는다.
    status는 진 뒤에 다시 읽은 값(없는 검토 건이면 None). service.ReviewBusy로 다시 내보낸다."""

    def __init__(self, review_id: str, status: str | None) -> None:
        super().__init__(f"검토 건 {review_id}은(는) 지금 {status} 상태라 처리를 시작하지 않는다")
        self.review_id = review_id
        self.status = status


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
    storage_key: str | None  # CR-006. 보관소 키. null이면 보관하지 않은 문서(평가·테스트·이전 전)
    batch_id: str | None  # CR-006. 묶음 업로드(A-26)로 올린 문서의 묶음
    relative_path: str | None  # CR-006. 묶음 안의 정규화한 상대 경로
    # CR-012 문서 계획(stores/doc_plan.py DocPlanRecord의 열). plan_status가 null이면 계획 전(이 CR 전 문서 포함).
    # plan_proposal(분할안 전체 사본)은 싣지 않는다: 문서를 읽을 때마다 따라다니지 않게 doc_plan(doc_id)로만 읽는다
    plan_method: str | None
    plan_version: str | None
    candidate_count: int | None
    plan_signals: dict[str, Any] | None
    supplier_part_no_withheld: bool
    plan_status: str | None
    plan_decided_by: str | None
    plan_decided_at: str | None


class UploadBatchRecord(TypedDict):
    """묶음 업로드(CR-006 A-26) 한 건. 문서는 source_doc.batch_id로 잇는다."""

    batch_id: str
    kind: str  # archive·folder
    filename: str
    storage_key: str | None  # archive만
    sha256: str | None
    size_bytes: int | None
    supplier: str | None
    status: str  # registering·complete
    member_count: int
    skipped: list[dict[str, str]]  # [{path, reason}], 원래 순서
    uploaded_at: str
    updated_at: str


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


class ReviewHistoryRows(TypedDict):
    """결정 이력(A-20)에 읽는 행. 한 읽기 트랜잭션(스냅샷 하나)에서 읽는다(OpsRepo.review_history_rows, B2-FIX)."""
    task: ReviewTaskRecord
    actions: list[dict[str, Any]]  # list_review_actions와 같은 모양
    payload_issues: dict[int, list[dict[str, Any]]]  # list_review_payload_issues와 같은 모양


class ReviewActionRecord(TypedDict):
    """기간·검토자·행동으로 읽은 결정 한 건(KAN-130 S2, list_review_actions_between). review_no·status는 그 검토 건의 값이다."""
    action_id: str
    review_id: str
    review_no: str
    review_round: int
    reviewer: str
    action: str
    payload: dict[str, Any]
    created_at: str
    status: TaskStatus  # 검토 건의 지금 상태(결정 결과 유도에 쓴다)
    next_issues: list[dict[str, Any]] | None  # 다음 라운드(review_round + 1) payload의 issues. 그 payload가 없으면 None


class ReviewActionTallies(TypedDict):
    """조건에 맞는 결정의 집계(review_action_tallies)."""
    rows: list[tuple[str, str, int]]  # (검토자, 행동, 건수)
    reviews: int  # 서로 다른 검토 건 수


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
    # CR-004 검토 대기 목록(D3·D12). queue_group은 현재 payload의 묶음(pending_edits 제외), dedupe_*는 마지막 중복 판정의 범위
    queue_group: str | None
    dedupe_family: str | None
    dedupe_blocking_key: str | None
    dedupe_watermark: int | None
    # CR-012 후보 열(stores/doc_plan.py CandidateColumns와 같은 이름). candidate_no가 null이면 계획 전, 블록 id 둘은 single이면 null(M8)
    candidate_no: int | None
    candidate_block_ids: list[str] | None
    common_block_ids: list[str] | None
    candidate_label: str | None


class OpsRepo(Protocol):
    # ---- Step 1: 표시 번호, 문서, 검토 건, payload
    def next_display_no(self, name: DisplaySequence) -> str:
        """표시 번호(rv-0001, doc-0001)를 발급한다. 키·경로·멱등 검사에 쓰지 않는다."""
        ...

    def add_source_doc(self, *, doc_id: str, doc_no: str, filename: str, path: str, sha256: str, size_bytes: int,
                       supplier: str | None, supplier_part_no: str | None = None, storage_key: str | None = None,
                       batch_id: str | None = None, relative_path: str | None = None) -> None:
        """supplier_part_no는 업로드 때 받은 입력값이다. 웹은 업로드(A-01)와 처리 시작(A-02) 사이에 이것을 보관한다.
        storage_key·batch_id·relative_path는 CR-006(보관소 키, 묶음 업로드)."""
        ...

    def get_source_doc(self, doc_id: str) -> SourceDocRecord | None: ...

    def find_earlier_doc(self, sha256: str, doc_id: str) -> SourceDocRecord | None:
        """같은 해시의 이전 문서 중 가장 먼저 올린 것(A-01 duplicate_of). 자기 자신은 빼고 본다."""
        ...

    def task_of_doc(self, doc_id: str) -> ReviewTaskRecord | None:
        """tasks_of_doc의 첫 행: 후보 번호가 가장 작은 검토 건(CR-012. 계획 전 문서는 검토 건이 하나라 지금과 같은 결과)."""
        ...

    def create_review_task(self, *, review_id: str, review_no: str, doc_id: str, status: TaskStatus,
                           kind: str = "register") -> None: ...

    def get_review_task(self, review_id: str) -> ReviewTaskRecord | None: ...

    def resolve_review_id(self, review_id_or_no: str) -> str | None:
        """review_id(ULID)나 review_no(rv-0001)를 받아 review_id를 돌려준다(CLI resume·retry). 없으면 None,
        표시 번호가 여러 건과 맞으면(정리 전 중복) AmbiguousDisplayNo."""
        ...

    def update_review_task(self, review_id: str, **fields: Any) -> None: ...

    def transition_review_task(self, review_id: str, *, from_: Collection[TaskStatus], to: TaskStatus,
                               **fields: Any) -> bool:
        """조건부 상태 전이(CR-008 P10). 지금 상태가 from_ 중 하나일 때만 status=to와 fields를 쓰고 True.
        아니면(없는 검토 건 포함) 아무것도 쓰지 않고 False. UPDATE … WHERE review_id = ? AND status IN (…) 한 문장이라
        동시 요청 중 하나만 이긴다(SQLite·PostgreSQL 공통). fields는 review_task 컬럼만(아니면 KeyError)."""
        ...

    def duplicate_display_numbers(self) -> dict[str, list[dict[str, str]]]:
        """reconcile 검사 11(표시 번호 중복, BUG-004, CR-008 P20). 같은 표시 번호를 가진 행.
        {"review_no": [{"no": "rv-0007", "review_id": …}, …], "doc_no": [{"no": "doc-0007", "doc_id": …}, …]}. 없으면 빈 목록."""
        ...

    def record_payload(self, review_id: str, review_round: int, payload: Mapping[str, Any], *,
                       queue_group: str | None = None, dedupe: Mapping[str, Any] | None = None) -> None:
        """그래프가 interrupt에서 멈출 때마다 그래프를 돌린 쪽이 기록한다. 같은 라운드는 덮어쓴다(재실행).
        CR-004: 한 트랜잭션에서 payload 행 + review_task.queue_group(주면) + dedupe 범위 셋을 쓴다
        (dedupe = {family_root, blocking_key, watermark}. 주면 범위 둘을 그대로 쓰고, None이면 건드리지 않는다.
        watermark가 None이면 저장된 워터마크를 두며, 저장된 값도 없으면 0을 쓴다(D3)). review_task가 없는 실행(Studio)은 payload만."""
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
                            events: list[Mapping[str, Any]], *, new_part: Mapping[str, Any] | None = None) -> None:
        """등록 순서 7: review_task(registered, part_no), evidence.final_value·differs, evidence_event(register). 멱등.
        CR-004 D4: new_part({class_code, family_root, blocking_key, ontology_version})를 주면 같은 트랜잭션에서
        new_part_event를 멱등하게 쓴다(review_id 고유 제약, 저장점 insert_or_ignore. 이미 있으면 등록 기록은 그대로 커밋)."""
        ...

    # ---- Step 10: 웹 재개 요청과 저장분, 웹 조회
    def create_action(self, *, action_id: str, review_id: str, review_round: int, kind: str,
                      request: Mapping[str, Any], claim: Collection[TaskStatus] | None = None,
                      refuse_drafts: bool = False) -> tuple[ActionRecord, bool]:
        """멱등. 같은 action_id가 이미 있으면 새로 만들지 않고 (그 작업, False)를 돌려준다. 새로 만들면 (작업, True).
        claim이 있으면 같은 트랜잭션에서 검토 건을 claim 중 한 상태에서 processing으로 바꾼 뒤 만든다(CR-008 P18, 웹 재개).
        전이에 지면 ReviewBusy이고 아무것도 쓰지 않는다. 같은 action_id가 이미 있으면 전이하지 않는다.
        refuse_drafts면 같은 트랜잭션에서(전이 뒤) 저장분이 있는지 보고, 있으면 PendingDraftEdits이고 전이도 롤백된다
        (승인·재확인, B2-FIX: 확인과 작업 사이에 커밋된 저장분을 놓치지 않는다)."""
        ...

    def get_action(self, action_id: str) -> ActionRecord | None: ...

    def latest_action(self, review_id: str) -> ActionRecord | None: ...

    def update_action(self, action_id: str, **fields: Any) -> None: ...

    def save_draft_edits(self, review_id: str, review_round: int, edits: Mapping[str, Any], reviewer: str) -> None:
        """속성 키 단위로 덮어쓴다. 값 ""는 그 키의 저장 취소다."""
        ...

    def list_draft_edits(self, review_id: str) -> dict[str, DraftEditRecord]: ...

    def take_draft_edits_into_action(self, review_id: str, *, action_id: str, review_round: int,
                                     request: Mapping[str, Any],
                                     claim: Collection[TaskStatus] | None = None) -> tuple[ActionRecord, bool]:
        """A-12. 한 트랜잭션에서 저장분을 읽어 edit 작업(request.edits)에 담고 지운다. 같은 action_id가 있으면 (그 작업, False).
        저장분이 없으면 NoDraftEdits. claim은 create_action과 같다(전이에 지면 ReviewBusy). 저장분이 없으면 전이도 롤백된다."""
        ...

    def discard_draft_edits(self, review_id: str, into_action_id: str) -> dict[str, Any]:
        """A-07·A-13. 저장분을 review_action(into_action_id).payload의 discarded_edits에 남기고 지운다. 남긴 값을 돌려준다."""
        ...

    def list_documents(self, *, status: str | None, page: int, size: int,
                       plan_state: str | None = None) -> tuple[list[ReviewTaskRecord], int]:
        """최근 올린 문서부터, 같은 문서 안에서는 후보 번호 순(계획 전 행이 먼저), 같으면 review_id 내림차순.
        plan_state(CR-012 v1.4, A-11)를 주면 source_doc.plan_status가 그 값인 문서의 검토 건만."""
        ...

    def count_documents_by_status(self) -> dict[str, int]:
        """A-39(KAN-128). 상태 → 검토 건 수. list_documents(status=X)의 total과 같은 행을 한 문장(GROUP BY)으로 센다.
        0건인 상태는 키가 없다."""
        ...

    def oldest_uploaded(self, limit: int) -> list[ReviewTaskRecord]:
        """시작 대기(uploaded) 검토 건. 먼저 올린 문서부터 limit건(자동 시작, KAN-96). 같은 문서 안에서는 후보 번호 순
        (계획 전 행이 먼저, CR-012 M3). 분할 확인 대기(plan_status=proposed) 문서의 검토 건은 건너뛴다(v1.4)."""
        ...

    # ---- B2-FIX-B: 목록(A-11·A-21)의 쪽 단위 묶음 읽기. 단건 메서드(get_source_doc·current_payload·find_earlier_doc·
    # latest_action)와 같은 뜻이고 키가 없으면 없는 것이다. 문장 수가 쪽 크기에 따라 늘지 않는다
    def source_docs_by_ids(self, doc_ids: Sequence[str]) -> dict[str, SourceDocRecord]:
        """doc_id → 문서. 없는 id는 빠진다."""
        ...

    def current_payloads(self, review_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        """review_id → 가장 큰 라운드의 payload. payload가 없는 건은 빠진다."""
        ...

    def earlier_docs(self, shas: Mapping[str, str]) -> dict[str, SourceDocRecord]:
        """{doc_id: sha256} → doc_id마다 같은 sha256인 다른 문서 중 가장 먼저 올린 것(find_earlier_doc과 같은 순서). 없으면 빠진다."""
        ...

    def latest_actions(self, review_ids: Sequence[str]) -> dict[str, ActionRecord]:
        """review_id → 마지막 작업(latest_action과 같은 순서). 작업이 없는 건은 빠진다."""
        ...

    def documents_by_ids(self, doc_ids: list[str], *, part_no: str | None = None) -> list[dict[str, Any]]:
        """부품 상세(A-09)의 연결 문서: [{doc_id, doc_no, filename, review_id, review_no, linked_at, storage_key}].
        이 운영 DB에 없는 문서는 빠진다. storage_key는 views가 source_kind로 바꾸고 응답에서 뺀다(CR-006).
        part_no를 주면 review_task.part_no == part_no인 검토 건(그 품번으로 등록·연결된 건)만 낸다(CR-012 v1.3, A-09).
        주지 않으면 문서의 검토 건을 모두 낸다(A-33·ontology_views). 순서는 (올린 시각, 후보 번호, review_id)."""
        ...

    # ---- CR-012: 문서 계획(4.6절). 쓰기는 모두 조건부 갱신 + 한 트랜잭션이고, 지면 아무것도 쓰지 않고 False다
    def doc_plan(self, doc_id: str) -> DocPlanRecord | None:
        """문서의 계획 열. 문서가 없거나 계획 전(plan_status null)이면 None. proposed면 plan_method·plan_version 등은 None이다.
        분할안(plan_proposal)을 읽는 유일한 경로다(get_source_doc 등 문서 조회는 싣지 않는다)."""
        ...

    def record_plan(self, doc_id: str, first_review_id: str, plan: DocPlanRecord,
                    siblings: Sequence[SiblingTask]) -> bool:
        """확인이 필요 없는 계획(v1.4에서는 single만). plan_status가 비었을 때만 한 트랜잭션으로 쓴다(plan_status=confirmed):
        문서의 계획 열, 후보 1(first_review_id)의 후보 열(plan["first"], 없으면 candidate_no=1만), 형제 review_task(uploaded)와
        langsmith_thread. 썼으면 True, 이미 계획·분할안이 있으면 아무것도 쓰지 않고 False."""
        ...

    def record_proposal(self, doc_id: str, first_review_id: str, proposal: dict[str, Any]) -> bool:
        """v1.4. plan_status가 비었고 후보 1이 processing일 때만, 한 트랜잭션에서 plan_status=proposed·plan_proposal을 쓰고
        후보 1을 processing → uploaded(current_stage null)로 바꾼다. 졌으면 아무것도 쓰지 않고 False."""
        ...

    def confirm_plan(self, doc_id: str, first_review_id: str, plan: DocPlanRecord, siblings: Sequence[SiblingTask], *,
                     decided_by: str, decision: dict[str, Any]) -> bool:
        """v1.4. plan_status == proposed이고 후보 1이 uploaded일 때만, 한 트랜잭션에서 plan_status=confirmed·계획 열·
        plan_proposal.decision·plan_decided_by/at, 후보 1의 후보 열, 형제 review_task(uploaded)·langsmith_thread를 쓴다.
        졌으면 아무것도 쓰지 않고 False."""
        ...

    def resolve_doc_id(self, doc_id_or_no: str) -> str | None:
        """v1.4. CLI용. doc_id(ULID)나 doc_no(doc-0001)를 받아 doc_id를 돌려준다(resolve_review_id와 같은 방식). 없으면 None,
        표시 번호가 여러 문서와 맞으면 AmbiguousDisplayNo. 표시 번호는 찾기에만 쓴다(원칙 13)."""
        ...

    def tasks_of_doc(self, doc_id: str) -> list[ReviewTaskRecord]:
        """문서의 검토 건 전부. 후보 번호 순(NULL 먼저, nulls_first 명시), 같으면 review_id 순."""
        ...

    # ---- CR-006: 원본 보관·묶음 업로드
    def set_storage_key(self, doc_id: str, storage_key: str) -> bool:
        """storage_key가 null인 행만 바꾼다(조건부, migrate sources). 바꿨으면 True."""
        ...

    def list_source_docs(self) -> list[SourceDocRecord]:
        """전체(uploaded_at, doc_id 순). reconcile 검사 10과 migrate sources."""
        ...

    def add_upload_batch(self, *, batch_id: str, kind: str, filename: str, storage_key: str | None, sha256: str | None,
                         size_bytes: int | None, supplier: str | None) -> None:
        """status=registering으로 만든다."""
        ...

    def finish_upload_batch(self, batch_id: str, *, member_count: int, skipped: list[Mapping[str, str]]) -> None:
        """status=complete, 등록한 문서 수와 건너뛴 항목을 기록한다. 없는 묶음이면 KeyError."""
        ...

    def get_upload_batch(self, batch_id: str) -> UploadBatchRecord | None: ...

    def upload_batches_by_ids(self, batch_ids: list[str]) -> dict[str, UploadBatchRecord]:
        """A-11 문서 목록의 묶음을 한 번에. 없는 id는 빠진다."""
        ...

    def list_upload_batches(self, *, status: str | None = None) -> list[UploadBatchRecord]:
        """(uploaded_at, batch_id 순). reconcile 10e는 status=registering."""
        ...

    def tasks_of_batch(self, batch_id: str) -> list[ReviewTaskRecord]:
        """A-27. 묶음으로 등록한 문서의 검토 건. relative_path 순(casefold), 같은 문서 안에서는 후보 번호 순(NULL 먼저), review_id 순."""
        ...

    def list_review_actions(self, review_id: str) -> list[dict[str, Any]]:
        """review_action 이력 [{action_id, review_round, reviewer, action, payload, created_at}](라운드순).
        CR-003 class_assignment(E33), CR-004 결정 이력(A-20)."""
        ...

    def list_review_payload_issues(self, review_id: str, rounds: Sequence[int]) -> dict[int, list[dict[str, Any]]]:
        """주어진 라운드의 payload issues만(없는 라운드는 키가 없다). 결정 이력의 결과 유도(CR-004 D17)에만 쓴다.
        A-20은 결정이 있는 라운드 + 1만 넘긴다(모든 라운드의 블록을 읽지 않게)."""
        ...

    def review_history_rows(self, review_id: str,
                            payload_rounds: Callable[[list[dict[str, Any]]], Sequence[int]]) -> ReviewHistoryRows | None:
        """결정 이력(A-20)의 검토 건·결정·payload issues를 한 읽기 트랜잭션에서 읽는다(B2-FIX: 세 번 읽는 사이에 결정이
        더해지면 항목과 결과가 어긋난다). 검토 건이 없으면 None. payload_rounds(결정 행 → 읽을 라운드)는 부르는 쪽의 규칙이다
        (review_history.decision_rounds). 라운드가 비면 payload를 읽지 않는다."""
        ...

    def list_review_actions_between(self, *, since: str | None, until: str | None, reviewers: Collection[str] | None,
                                    actions: Collection[str], offset: int, limit: int) -> tuple[list[ReviewActionRecord], int]:
        """KAN-130 S2. 검토 건 전체의 결정(review_action)을 기간·검토자·행동으로 최신순(created_at, action_id 내림차순)으로 읽는다.
        since(포함)·until(미포함)은 created_at과 같은 형식(UTC ISO 초 단위)의 문자열이고 None이면 그 쪽 경계가 없다.
        reviewers·actions는 정확히 같은 값만(빈 컬렉션이면 0건, reviewers None은 거르지 않음). (쪽, 조건에 맞는 전체 수).
        읽기 전용. 검토 건(review_task)이 없는 결정은 빠진다. 다음 라운드 payload의 issues를 함께 읽어 결과 유도(review_history.outcome_of)에 쓴다."""
        ...

    def review_action_tallies(self, *, since: str | None, until: str | None, reviewers: Collection[str] | None,
                              actions: Collection[str]) -> ReviewActionTallies:
        """KAN-130 S2. list_review_actions_between과 같은 조건의 (검토자, 행동)별 건수와 서로 다른 검토 건 수. 한 읽기 트랜잭션."""
        ...

    def review_action_reviewers(self, *, actions: Collection[str], limit: int) -> list[str]:
        """KAN-130 S2. 결정을 한 번이라도 남긴 검토자 이름(중복 없이 이름순, 앞 limit개). 검토자 이름 질문의 이름 해석에 쓴다."""
        ...

    def document_status_counts(self, *, class_codes: Sequence[str] | None, unclassified: bool = False) -> dict[str, int]:
        """KAN-130 S2(K17). 검토 건(review_task)을 상태별로 센다(상태 → 건수, 없는 상태는 키가 없다). class_codes는 review_task.class_code가
        그 값 중 하나인 건(None이면 클래스로 거르지 않음, 빈 목록이면 0건). unclassified가 True면 class_code가 비어 있는 건만 센다(class_codes는 무시).
        class_code는 검토 단계(stage_review) 이후에 기록되므로 분류 전(업로드됨·처리 중·분류 전 실패)은 비어 있다."""
        ...

    # ---- CR-004 검토 대기열(U1). 재확인 조건·유효 묶음의 정의 문서는 review_queue.matches·effective_group이다
    def new_part_watermark(self) -> int:
        """max(new_part_event.id). 없으면 0(D3)."""
        ...

    def recheck_hints(self, review_ids: Sequence[str], cap: int) -> dict[str, tuple[list[str], int]]:
        """in_review 검토 건마다 (재확인할 새 품번 앞 cap개(사건 id순), 전체 수). 사건이 없는 건은 키가 없다(D1·D9).
        한 문장: review_task JOIN new_part_event ON 재확인 조건, 창 함수 ROW_NUMBER·COUNT(검토 건마다)를 서브쿼리 안에서 매기고
        바깥에서 rn <= cap으로 거른다."""
        ...

    def draft_edit_counts(self, review_ids: Sequence[str]) -> dict[str, int]:
        """검토 건마다 저장분(draft_edit) 수. 없는 건은 키가 없다."""
        ...

    def list_review_queue(self, *, groups: Collection[str] | None, include_unsummarized: bool,
                          class_codes: Sequence[str] | None, supplier: str | None, order: str, page: int,
                          size: int) -> tuple[list[ReviewTaskRecord], int]:
        """status=in_review. 묶음은 '유효 묶음'(queue_group이 link_required·approvable이고 저장분이 있으면 pending_edits)으로
        거른다. groups None = 묶음으로 거르지 않음. include_unsummarized면 queue_group null도 넣는다(아니면 뺀다).
        class_codes None = 거르지 않음, [] = 0건. order: oldest·newest(source_doc.uploaded_at, review_id). (쪽, 전체 수)."""
        ...

    def review_queue_counts(self, *, class_codes: Sequence[str] | None, supplier: str | None) -> dict[str, int]:
        """유효 묶음별 in_review 건수 + "unsummarized"(queue_group null) + "recheck"(재확인 조건의 EXISTS가 참인 건).
        키는 QueueGroup 전부(CR-013 뒤 여섯)와 unsummarized·recheck. 한 문장(묶음마다 SUM(CASE …))."""
        ...

    def close(self) -> None:
        """연결을 닫는다(Windows는 열린 SQLite 파일을 지우지 못한다)."""
        ...


# ---------------------------------------------------------------- SQLAlchemy 모델(Step 1분)


# 제약·인덱스 이름 규칙(CR-009 G39). 기준 개정(migrations/versions/0001_baseline.py)과 create_all이 같은 이름을 내어 나중 개정이
# 이름으로 제약을 고칠 수 있다. 고유 제약은 모든 열 이름을 잇고(column_0_N_name: 첫 열이 같은 두 제약이 겹치지 않게),
# 인덱스는 SQLAlchemy 기본값(column_0_label)이라 index=True의 기존 이름이 바뀌지 않는다. 이름을 손으로 준 제약은 그 이름 그대로다.
# 규칙이 만드는 이름은 63바이트 이하여야 한다(PostgreSQL 식별자 한계, G38 규칙 16. tests/unit/test_migrations.py)
NAMING: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map = {dict[str, Any]: JSON}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class IdSequenceRow(Base):
    __tablename__ = "id_sequence"
    name: Mapped[str] = mapped_column(String(16), primary_key=True)
    next_value: Mapped[int] = mapped_column(Integer)


class SourceDocRow(Base):
    __tablename__ = "source_doc"
    __table_args__ = (Index("uq_source_doc_storage_key", "storage_key", unique=True),)  # CR-006 H49. null은 여러 개 허용
    doc_id: Mapped[str] = mapped_column(String(26), primary_key=True)
    doc_no: Mapped[str] = mapped_column(String(32))
    filename: Mapped[str]
    path: Mapped[str]
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int]
    supplier: Mapped[str | None]
    supplier_part_no: Mapped[str | None]  # Step 10. 이전 파일에는 _ADD_COLUMNS가 더한다
    uploaded_at: Mapped[str] = mapped_column(default=_now)
    storage_key: Mapped[str | None] = mapped_column(String(64))  # CR-006. 보관소 키. null이면 보관하지 않은 문서(평가·테스트·이전 전)
    batch_id: Mapped[str | None] = mapped_column(String(26), index=True)  # CR-006. upload_batch.batch_id(외래 키 없음, H41)
    relative_path: Mapped[str | None]  # CR-006. 묶음 안의 정규화한 상대 경로
    # CR-012 문서 계획(4.6절). 이전 파일에는 _ADD_COLUMNS가 더한다. plan_status가 null이면 계획 전(이 CR 전 문서 포함)
    plan_method: Mapped[str | None] = mapped_column(String(16))  # table_rows·sections·single. 확정(confirmed)일 때만 채운다
    plan_version: Mapped[str | None] = mapped_column(String(32))  # M5. 계획에 쓴 온톨로지 버전
    candidate_count: Mapped[int | None]
    plan_signals: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))  # M14
    # M9. DB 기본값이 있어야 행이 있는 표에 열을 더할 때와 migrate ops-db(없는 NOT NULL 열)에서 막히지 않는다(G40의 유일한 예외)
    supplier_part_no_withheld: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    plan_status: Mapped[str | None] = mapped_column(String(16))  # proposed(확인 대기)·confirmed
    # 분할안과 확인 뒤의 decision. 크기가 커서 문서를 읽을 때 따라오지 않는다(deferred). 읽기는 doc_plan(undefer)뿐이다
    plan_proposal: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), deferred=True)
    plan_decided_by: Mapped[str | None] = mapped_column(String(200))  # 확인한 사람 이름(표시용, 키 아님). = contracts.REVIEWER_MAX_LEN
    plan_decided_at: Mapped[str | None]  # 확인 시각(ISO, 다른 시각 열과 같은 형식)


class ReviewTaskRow(Base):
    __tablename__ = "review_task"
    # CR-012. 후보 번호는 문서 안에서 하나씩. null(계획 전)은 여러 개 허용(SQLite·PostgreSQL 공통)
    __table_args__ = (Index("uq_review_task_doc_candidate", "doc_id", "candidate_no", unique=True),)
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
    # CR-004. 이전 파일에는 _ADD_COLUMNS가 더한다
    queue_group: Mapped[str | None] = mapped_column(String(16))  # D12. 현재 payload의 묶음(pending_edits 제외)
    dedupe_family: Mapped[str | None]  # D3. 마지막 dedupe의 조회 범위(family_root)
    dedupe_blocking_key: Mapped[str | None]  # 그 블로킹 키(None이면 계열 전체)
    dedupe_watermark: Mapped[int | None]  # 마지막 dedupe 노드가 시작될 때의 max(new_part_event.id)
    # CR-012 후보 열(4.6절). 이전 파일에는 _ADD_COLUMNS가 더한다. candidate_no가 null이면 계획 전, 블록 id 둘은 single이면 null(M8)
    candidate_no: Mapped[int | None]  # 1부터
    candidate_block_ids: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True))
    common_block_ids: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True))
    candidate_label: Mapped[str | None] = mapped_column(String(200))  # 화면 표시용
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


class OntologyProposalDecisionRow(Base):
    """CR-010 웹 등록 판단 기록(J4). 덧붙이기만 한다. 순서는 제안별 순번 seq(UPDATE가 제안 행을 잠근 뒤 max + 1)이고
    UNIQUE(proposal_id, seq) 하나가 외래 키 조회·마지막 판단·이력을 덮는다. 닫힌 값(decision·channel·from_status·to_status)에
    CHECK를 두지 않고 reconcile 검사 14가 본다(db R3). server_default를 두지 않는다(CR-009 G40, 모든 쓰기가 ORM).
    고유 제약 이름은 CR-009 이름 규칙(naming_convention)이 붙인다. 읽기·쓰기는 SqlProposalStore가 한다."""

    __tablename__ = "ontology_proposal_decision"
    __table_args__ = (UniqueConstraint("proposal_id", "seq"),)

    decision_id: Mapped[str] = mapped_column(String(26), primary_key=True)  # ULID(조건부 UPDATE가 이긴 뒤 만든다)
    proposal_id: Mapped[str] = mapped_column(String(26), ForeignKey("ontology_proposal.proposal_id"))
    seq: Mapped[int]  # 제안별 1부터
    decision: Mapped[str] = mapped_column(String(16))  # accept·decline
    from_status: Mapped[str] = mapped_column(String(16))
    to_status: Mapped[str] = mapped_column(String(16))
    reviewer: Mapped[str] = mapped_column(String(200))  # = contracts.REVIEWER_MAX_LEN. 본인 확인 안 됨
    comment: Mapped[str] = mapped_column(Text, default="")
    channel: Mapped[str] = mapped_column(String(8), default="web")
    content_digest: Mapped[str] = mapped_column(String(80))  # "v1:" + 64자. 판이 늘어도 여유
    basis_version: Mapped[str | None] = mapped_column(String(32))
    decided_at: Mapped[str] = mapped_column(default=_now)


class UploadBatchRow(Base):
    """묶음 업로드(CR-006 A-26). 문서는 source_doc.batch_id로 잇는다. 표시 번호는 두지 않는다(H22)."""

    __tablename__ = "upload_batch"
    __table_args__ = (Index("uq_upload_batch_storage_key", "storage_key", unique=True),)  # CR-006 H49
    batch_id: Mapped[str] = mapped_column(String(26), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # archive·folder
    filename: Mapped[str]  # 표시용
    storage_key: Mapped[str | None] = mapped_column(String(64))  # archive만
    sha256: Mapped[str | None] = mapped_column(String(64))  # archive만
    size_bytes: Mapped[int | None]  # archive만(압축 크기)
    supplier: Mapped[str | None]
    status: Mapped[str] = mapped_column(String(16), default="registering", index=True)  # registering·complete
    member_count: Mapped[int] = mapped_column(default=0)  # 등록한 문서 수
    skipped: Mapped[Any] = mapped_column(JSON, default=list)  # [{path, reason}], 원래 순서
    uploaded_at: Mapped[str] = mapped_column(default=_now)
    updated_at: Mapped[str] = mapped_column(default=_now, onupdate=_now)


class NewPartEventRow(Base):
    """CR-004. 검토 건이 신규 품번을 등록한 사건. 등록 순서 7(record_registration)과 한 트랜잭션에서 쓴다.
    id는 이 운영 DB 안의 순서(검토 대기 건의 dedupe_watermark와 비교)일 뿐 다른 저장소의 키로 쓰지 않는다(원칙 13).
    멱등 키는 등록한 검토 건의 review_id(ULID)다. 추가만 하고 지우지 않는다.
    PostgreSQL로 옮기면 id 시퀀스는 CACHE 1이어야 한다(6.2절 (c): id 순서가 발급 순서와 크게 어긋나지 않게)."""

    __tablename__ = "new_part_event"
    __table_args__ = (UniqueConstraint("review_id", name="uq_new_part_event_review"),
                      Index("ix_new_part_event_family", "family_root", "id"),
                      # SQLite가 지운 행의 rowid를 다시 쓰지 않게(AUTOINCREMENT). 워터마크는 id가 줄지 않는다는 전제다(6.2 (b))
                      {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(26))
    part_no: Mapped[str] = mapped_column(String(32))
    class_code: Mapped[str] = mapped_column(String(64))
    family_root: Mapped[str]  # 길이 제한 없음(PostgreSQL에서 길이 초과로 등록 기록이 실패하지 않게)
    blocking_key: Mapped[str | None]  # :Part.blocking_key와 같은 값(RegisterRequest.blocking_key)
    ontology_version: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[str] = mapped_column(default=_now)


NEW_PART_FIELDS = ("class_code", "family_root", "blocking_key", "ontology_version")  # record_registration(new_part=…)의 키

# job 표의 부분 고유 인덱스 조건(CR-009 G23). 모델과 개정(0002_job)이 같은 상수 문장을 쓴다(방언 공통 SQL)
JOB_RUNNING_WHERE = "status = 'running'"
JOB_ACTION_WHERE = "action_id IS NOT NULL"


class JobRow(Base):
    """영속 작업 큐의 작업 행(CR-009 G20~G28, 개정 0002_job). 읽기·쓰기는 stores/job_store.py(SqlJobQueue·SqlJobAudit)만 한다.
    status: queued·running·done·failed. attempts는 꺼낸 횟수이자 펜스 토큰이고, claimed_by는 인스턴스 표지
    '{호스트 앞 63자}:{pid}:{인스턴스 ULID}'다. 시각 열은 벽시계 UTC ISO 마이크로초(고정 폭이라 문자열 비교가 시각 비교다).
    행은 지우지 않는다(G28). review_id에 외래 키를 두지 않는다(propose의 로그용 review_id와 같은 규칙).
    기본값은 모두 Python 쪽(job_store가 값을 다 넣는다, G40)."""

    __tablename__ = "job"
    __table_args__ = (
        Index("ix_job_queued", "status", "created_at", "job_id"),
        Index("ix_job_review", "review_id", "status"),
        # 같은 검토 건의 running은 하나(불변식 I1의 방어선). SQLite·PostgreSQL 모두 부분 인덱스다
        Index("uq_job_running_review", "review_id", unique=True,
              sqlite_where=text(JOB_RUNNING_WHERE), postgresql_where=text(JOB_RUNNING_WHERE)),
        Index("uq_job_action", "action_id", unique=True,
              sqlite_where=text(JOB_ACTION_WHERE), postgresql_where=text(JOB_ACTION_WHERE)),
    )

    job_id: Mapped[str] = mapped_column(String(26), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    review_id: Mapped[str] = mapped_column(String(26))
    action_id: Mapped[str | None] = mapped_column(String(40))
    proposal_id: Mapped[str | None] = mapped_column(String(26))
    decision: Mapped[dict[str, Any]]
    status: Mapped[str] = mapped_column(String(16))
    attempts: Mapped[int]
    claimed_by: Mapped[str | None] = mapped_column(String(120))
    claimed_at: Mapped[str | None]
    heartbeat_at: Mapped[str | None]
    error: Mapped[str | None]
    created_at: Mapped[str]
    updated_at: Mapped[str]

# 이미 있는 운영 DB 파일에 Step 10·CR-004·CR-006에서 더한 컬럼(create_all은 있는 테이블을 고치지 않는다). (테이블, 컬럼, 고정 DDL)
_ADD_COLUMNS = (
    ("source_doc", "supplier_part_no", "ALTER TABLE source_doc ADD COLUMN supplier_part_no VARCHAR"),
    # CR-004(검토 대기 목록)
    ("review_task", "queue_group", "ALTER TABLE review_task ADD COLUMN queue_group VARCHAR(16)"),
    ("review_task", "dedupe_family", "ALTER TABLE review_task ADD COLUMN dedupe_family VARCHAR"),
    ("review_task", "dedupe_blocking_key", "ALTER TABLE review_task ADD COLUMN dedupe_blocking_key VARCHAR"),
    ("review_task", "dedupe_watermark", "ALTER TABLE review_task ADD COLUMN dedupe_watermark INTEGER"),
    ("source_doc", "storage_key", "ALTER TABLE source_doc ADD COLUMN storage_key VARCHAR(64)"),  # CR-006
    ("source_doc", "batch_id", "ALTER TABLE source_doc ADD COLUMN batch_id VARCHAR(26)"),  # CR-006
    ("source_doc", "relative_path", "ALTER TABLE source_doc ADD COLUMN relative_path VARCHAR"),  # CR-006
    # CR-012 문서 계획(4.6절). 열 하나가 NOT NULL이라 DEFAULT를 함께 준다(SQLite는 기본값 없는 NOT NULL 열을 더하지 못한다)
    ("source_doc", "plan_method", "ALTER TABLE source_doc ADD COLUMN plan_method VARCHAR(16)"),
    ("source_doc", "plan_version", "ALTER TABLE source_doc ADD COLUMN plan_version VARCHAR(32)"),
    ("source_doc", "candidate_count", "ALTER TABLE source_doc ADD COLUMN candidate_count INTEGER"),
    ("source_doc", "plan_signals", "ALTER TABLE source_doc ADD COLUMN plan_signals JSON"),
    ("source_doc", "supplier_part_no_withheld",
     "ALTER TABLE source_doc ADD COLUMN supplier_part_no_withheld BOOLEAN NOT NULL DEFAULT 0"),
    ("source_doc", "plan_status", "ALTER TABLE source_doc ADD COLUMN plan_status VARCHAR(16)"),
    ("source_doc", "plan_proposal", "ALTER TABLE source_doc ADD COLUMN plan_proposal JSON"),
    ("source_doc", "plan_decided_by", "ALTER TABLE source_doc ADD COLUMN plan_decided_by VARCHAR(200)"),
    ("source_doc", "plan_decided_at", "ALTER TABLE source_doc ADD COLUMN plan_decided_at VARCHAR"),
    ("review_task", "candidate_no", "ALTER TABLE review_task ADD COLUMN candidate_no INTEGER"),
    ("review_task", "candidate_block_ids", "ALTER TABLE review_task ADD COLUMN candidate_block_ids JSON"),
    ("review_task", "common_block_ids", "ALTER TABLE review_task ADD COLUMN common_block_ids JSON"),
    ("review_task", "candidate_label", "ALTER TABLE review_task ADD COLUMN candidate_label VARCHAR(200)"),
)
# 컬럼을 더한 뒤 실행한다(CR-006 H41·H49, CR-012). 이름은 모델의 인덱스 이름과 같아 create_all로 만든 새 DB에서는 건너뛴다
_ADD_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_source_doc_batch_id ON source_doc (batch_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_source_doc_storage_key ON source_doc (storage_key)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_review_task_doc_candidate ON review_task (doc_id, candidate_no)",
)

# 표시 번호 고유 인덱스(BUG-004 방어, CR-008 P20). (인덱스 이름, 검사할 컬럼, 고정 DDL). 출처는 이 표 하나다(모델 __table_args__에
# 넣지 않는다: create_all은 기존 표에 인덱스를 만들지 않는다). 중복이 있으면 만들지 않고 경고, reconcile 검사 11이 보고한다
_UNIQUE_INDEXES: tuple[tuple[str, InstrumentedAttribute[str], str], ...] = (
    ("uq_review_task_review_no", ReviewTaskRow.review_no,
     "CREATE UNIQUE INDEX IF NOT EXISTS uq_review_task_review_no ON review_task (review_no)"),
    ("uq_source_doc_doc_no", SourceDocRow.doc_no,
     "CREATE UNIQUE INDEX IF NOT EXISTS uq_source_doc_doc_no ON source_doc (doc_no)"),
)

WRITE_OPTION = "registry_write"  # 쓰기 세션 표시(엔진 실행 옵션). begin 이벤트가 이 값으로 BEGIN을 고른다
BEGIN_WRITE = "BEGIN IMMEDIATE"  # 쓰기 잠금을 트랜잭션 시작에서 잡는다(잠금 승격 없음, CR-008 P6)
BEGIN_READ = "BEGIN"
WAL = "wal"
# 읽기 세션 표시(엔진 실행 옵션, CR-008 U1b). 실행 옵션은 Connection(체크아웃 하나)에 붙어 같은 풀의 쓰기 연결로 새지 않는다
READ_ONLY_OPTION = "registry_read_only"

# PostgreSQL 쓰기 직렬화(CR-009 G7): 쓰기 트랜잭션의 첫 문장이 이 키의 트랜잭션 advisory 잠금을 잡는다(BEGIN IMMEDIATE의 대응).
# 커밋·롤백에서 풀린다. 키는 'registry'의 ASCII 바이트(0x72 65 67 69 73 74 72 79)이고 CLI·서버·migrate schema가 같은 값을 쓴다
OPS_WRITE_LOCK_KEY = 0x7265676973747279
WRITE_LOCK_SQL = text("SELECT pg_advisory_xact_lock(:key)")
# 쓰기는 READ COMMITTED여야 한다(G7, 25 R4: REPEATABLE READ면 잠금 대기 전에 잡힌 스냅샷으로 옛 값을 쓴다).
# 읽기는 REPEATABLE READ + READ ONLY(G8: 읽기 세션 하나 = 스냅샷 하나, 함수 부수 효과도 DB가 막는다)
PG_WRITE_ISOLATION = "READ COMMITTED"
PG_READ_ISOLATION = "REPEATABLE READ"
# 운영 DB 데이터베이스의 정렬 규칙(G14): builtin 공급자 C.UTF-8(바이트 순서). compose의 POSTGRES_INITDB_ARGS와 같다
PG_LOCALE = ("b", "C.UTF-8")  # (pg_database.datlocprovider, datlocale)
PoolRole = Literal["server", "cli"]  # 서버 조립(pool_size + max_overflow)·CLI 조립(cli_pool_size, overflow 0)(G10)


class SchemaOutdated(RuntimeError):
    """PostgreSQL 운영 DB가 이 코드의 스키마(migrations.HEAD)·로캘과 맞지 않는다(CR-009 G11 ①). 엔진 생성(시작)을 거부한다."""

ACTION_FIELDS = frozenset(c.name for c in ApiActionRow.__table__.columns) - {"action_id", "created_at", "updated_at"}

EVIDENCE_FIELDS = frozenset(c.name for c in EvidenceRow.__table__.columns) - {"review_id", "prop_key", "updated_at"}
EVENT_FIELDS = frozenset(c.name for c in EvidenceEventRow.__table__.columns) - {"created_at"}

_TASK_FIELDS = frozenset(c.name for c in ReviewTaskRow.__table__.columns) - {"review_id", "created_at", "updated_at"}


def _doc(row: SourceDocRow) -> SourceDocRecord:
    return {"doc_id": row.doc_id, "doc_no": row.doc_no, "filename": row.filename, "path": row.path, "sha256": row.sha256,
            "size_bytes": row.size_bytes, "supplier": row.supplier, "supplier_part_no": row.supplier_part_no,
            "uploaded_at": row.uploaded_at, "storage_key": row.storage_key, "batch_id": row.batch_id,
            "relative_path": row.relative_path, **_plan_fields(row)}


def _plan_fields(row: SourceDocRow) -> dict[str, Any]:
    """source_doc의 계획 열 여덟(plan_proposal 제외. SourceDocRecord·DocPlanRecord의 읽기 형태)."""
    return {"plan_method": row.plan_method, "plan_version": row.plan_version, "candidate_count": row.candidate_count,
            "plan_signals": row.plan_signals, "supplier_part_no_withheld": row.supplier_part_no_withheld,
            "plan_status": row.plan_status, "plan_decided_by": row.plan_decided_by, "plan_decided_at": row.plan_decided_at}


def _batch(row: UploadBatchRow) -> UploadBatchRecord:
    return {"batch_id": row.batch_id, "kind": row.kind, "filename": row.filename, "storage_key": row.storage_key,
            "sha256": row.sha256, "size_bytes": row.size_bytes, "supplier": row.supplier, "status": row.status,
            "member_count": row.member_count, "skipped": [dict(x) for x in row.skipped or []],
            "uploaded_at": row.uploaded_at, "updated_at": row.updated_at}


def _task_record(task: ReviewTaskRow, doc_no: str) -> ReviewTaskRecord:
    return {"review_id": task.review_id, "review_no": task.review_no, "kind": task.kind, "doc_id": task.doc_id,
            "doc_no": doc_no, "status": task.status, "current_stage": task.current_stage,  # type: ignore[typeddict-item]  # DB 문자열
            "class_code": task.class_code, "ontology_version": task.ontology_version,
            "reserved_part_no": task.reserved_part_no, "part_no": task.part_no, "review_round": task.review_round,
            "failed_reason": task.failed_reason, "updated_at": task.updated_at, "queue_group": task.queue_group,
            "dedupe_family": task.dedupe_family, "dedupe_blocking_key": task.dedupe_blocking_key,
            "dedupe_watermark": task.dedupe_watermark, "candidate_no": task.candidate_no,
            "candidate_block_ids": task.candidate_block_ids, "common_block_ids": task.common_block_ids,
            "candidate_label": task.candidate_label}


def _action(row: ApiActionRow) -> ActionRecord:
    return {"action_id": row.action_id, "review_id": row.review_id, "review_round": row.review_round, "kind": row.kind,
            "request": dict(row.request), "status": row.status, "result": row.result,  # type: ignore[typeddict-item]  # DB 문자열
            "error": row.error, "created_at": row.created_at, "updated_at": row.updated_at}


_TASK_STATUSES = frozenset(get_args(TaskStatus))
# 검토 건의 마지막 작업 순서(latest_action·latest_actions). 같은 라운드의 작업이 여럿이면 나중에 만든 것(B2-FIX-B에서 동점 규칙을 더함)
# 같은 문서의 검토 건 순서(CR-012 4.6절): 후보 번호 오름차순, 번호가 없는(계획 전) 행이 먼저. NULL의 기본 위치가 SQLite(앞)와
# PostgreSQL(뒤)에서 달라 nulls_first()로 명시한다. 같으면 호출하는 쪽이 review_id로 가른다
_CANDIDATE_ORDER = (ReviewTaskRow.candidate_no.asc().nulls_first(),)
_LATEST_ACTION_ORDER = (ApiActionRow.review_round.desc(), ApiActionRow.created_at.desc(), ApiActionRow.action_id.desc())
_TRANSITION_FIELDS = _TASK_FIELDS - {"status"}  # 상태는 to로만 쓴다


class _ReadOnlySession(Session):
    """읽기 세션(CR-008 P7). 쓰면 쓰기 잠금 없이 쓰게 되므로(잠금 승격·BUSY_SNAPSHOT) add·merge·flush·commit과 DML 실행을 막는다.
    이 검사는 이른 안내이고, 마지막 방어는 읽기 연결의 문장 검사(_refuse_writes_on_read: text()·exec_driver_sql도 막는다)다."""

    def add(self, instance: object, _warn: bool = True) -> None:
        raise RuntimeError("읽기 세션에서 쓰기를 시도했다(add). write_session()을 쓴다")

    def add_all(self, instances: Any) -> None:
        raise RuntimeError("읽기 세션에서 쓰기를 시도했다(add_all). write_session()을 쓴다")

    def merge(self, instance: Any, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("읽기 세션에서 쓰기를 시도했다(merge). write_session()을 쓴다")

    def delete(self, instance: object) -> None:
        raise RuntimeError("읽기 세션에서 쓰기를 시도했다(delete). write_session()을 쓴다")

    def flush(self, objects: Any = None) -> None:
        raise RuntimeError("읽기 세션에서 쓰기를 시도했다(flush). write_session()을 쓴다")

    def commit(self) -> None:
        raise RuntimeError("읽기 세션은 커밋하지 않는다. write_session()을 쓴다")

    def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if getattr(statement, "is_dml", False):
            raise RuntimeError("읽기 세션에서 INSERT·UPDATE·DELETE를 실행하려 했다. write_session()을 쓴다")
        return super().execute(statement, *args, **kwargs)


# 읽기 연결에서 내도 되는 문장(_is_read_statement). 앞의 공백·주석·여는 괄호를 건너뛴 첫 낱말로 고른다
_LEADING = re.compile(r"\A(?:\s+|--[^\n]*(?:\n|\Z)|/\*.*?\*/|\()*", re.DOTALL)
_TRANSACTION_WORDS = frozenset({"BEGIN", "COMMIT", "END", "ROLLBACK", "SAVEPOINT", "RELEASE"})  # 세션 장치의 트랜잭션 제어
_WRITE_LOCK_BEGIN = re.compile(r"\ABEGIN\s+(?:IMMEDIATE|EXCLUSIVE)\b", re.IGNORECASE)  # 쓰기 잠금을 잡는 BEGIN
_DML_WORDS = re.compile(r"\b(?:INSERT|UPDATE|DELETE|MERGE|REPLACE|UPSERT)\b", re.IGNORECASE)  # WITH 안의 쓰기(PostgreSQL)
# 인자를 받는 읽기 PRAGMA(스키마 살피기). 그 밖의 PRAGMA는 인자·'=' 없는 조회 형태만 읽기다(PRAGMA x(값)·x=값은 설정)
_READ_PRAGMAS_WITH_ARG = frozenset({"table_info", "table_xinfo", "index_list", "index_info", "index_xinfo",
                                    "foreign_key_list"})
_PRAGMA = re.compile(r"\APRAGMA\s+(?:\w+\.)?(\w+)\s*([(=])?", re.IGNORECASE)


def _is_read_statement(statement: str) -> bool:
    """읽기 연결에서 허용하는 문장인가. SELECT, SHOW(PostgreSQL 설정 조회), 쓰기 낱말이 없는 WITH … SELECT, 읽기 형태 PRAGMA, 트랜잭션 제어
    (BEGIN(IMMEDIATE·EXCLUSIVE 제외)·COMMIT·END·ROLLBACK·SAVEPOINT·RELEASE). 그 밖(INSERT·UPDATE·DELETE·DDL·EXPLAIN 등)은 거절.
    WITH는 문자열 리터럴 안의 쓰기 낱말도 거절한다(보수적). SELECT가 부르는 함수의 부수 효과(nextval 등)는 보지 않는다.
    문장 여럿(끝 아닌 곳의 ';', PostgreSQL 드라이버는 한 번에 낸다)도 거절한다(리터럴 안의 ';'까지, 보수적)."""
    leading = _LEADING.match(statement)
    body = statement[leading.end():] if leading else statement
    if ";" in body.rstrip().rstrip(";"):
        return False
    words = body.split(None, 1)
    word = words[0].upper() if words else ""
    if word in ("SELECT", "SHOW"):  # SHOW: PostgreSQL 세션 설정 조회(CR-009 G8)
        return True
    if word == "WITH":
        return _DML_WORDS.search(body) is None
    if word == "PRAGMA":
        found = _PRAGMA.match(body)
        if found is None:
            return False
        name, arg = found.group(1).lower(), found.group(2)
        return arg is None or (arg == "(" and name in _READ_PRAGMAS_WITH_ARG)
    return word in _TRANSACTION_WORDS and _WRITE_LOCK_BEGIN.match(body) is None


def _refuse_writes_on_read(conn: Connection, _cursor: Any, statement: str, *_: Any) -> None:
    """엔진 이벤트(before_cursor_execute). 읽기 표시(READ_ONLY_OPTION)가 붙은 연결의 읽기 아닌 문장을 내기 전에 막는다.
    ORM 밖의 쓰기(text("UPDATE …"), exec_driver_sql("DELETE …"))도 여기서 걸린다. 쓰기·스키마 연결에는 표시가 없어 그대로 지나간다."""
    if conn.get_execution_options().get(READ_ONLY_OPTION) and not _is_read_statement(statement):
        head = " ".join(statement.split()[:2])
        raise RuntimeError(f"읽기 세션에서 읽기가 아닌 문장({head} …)을 실행하려 했다. write_session()을 쓴다")


def _primary_key(row: object) -> tuple[Any, ...] | None:
    """row의 기본 키(SQLAlchemy 매퍼에서 얻는다). 하나라도 비었으면(자동 증가 등) None."""
    key = tuple(inspect(type(row)).primary_key_from_instance(row))
    return None if any(v is None for v in key) else key


def insert_or_ignore(s: Session, row: object) -> bool:
    """멱등 INSERT(CR-008 8.4절 규칙 2·4). write_session() 안에서 부른다. 이미 있으면 False, 새로 넣었으면 True.
    1) 먼저 s.get(type(row), 기본 키)로 본다. 세션이 그 키의 객체를 이미 들고 있으면(identity map) SQL 없이, 아니면 SELECT로
       찾는다(autoflush가 앞선 쓰기를 먼저 내보내므로 같은 세션에서 add만 한 객체도 찾는다). 있으면 이 행은 flush하지 않고 False.
       (세션이 든 객체와 같은 키의 새 객체를 flush하면 SAWarning(conflicts with persistent instance)과 함께 헛된 INSERT를 내고,
       SQLAlchemy 판에 따라 IntegrityError가 아닌 FlushError가 날 수 있다. 그 경우를 저장점 경로에 맡기지 않는다)
    2) 없으면 저장점(begin_nested) 안에서 add·flush한다. 그 사이 다른 연결이 같은 키를 커밋해(PostgreSQL read committed 경합)
       IntegrityError면 저장점만 되돌리고 False(같은 트랜잭션의 앞선 쓰기는 남는다). 기본 키 밖의 고유 제약도 이 길로 잡는다.
    방언별 ON CONFLICT·INSERT OR IGNORE를 쓰지 않는다(PostgreSQL 이식성).
    한계: 메모리 DB(단위 테스트, pysqlite 레거시 트랜잭션)에서는 이것이 트랜잭션의 첫 쓰기면 SAVEPOINT가 트랜잭션을 열고 RELEASE가
    커밋해 바깥 롤백이 이 행을 되돌리지 못한다. 파일 SQLite(BEGIN IMMEDIATE)·PostgreSQL은 바깥 트랜잭션에 묶인다.
    그래서 호출하는 쪽의 롤백 테스트는 파일 DB 픽스처로 한다(8.4절 규칙 2)."""
    key = _primary_key(row)
    if key is not None and s.get(type(row), key) is not None:
        return False
    try:
        with s.begin_nested():  # 들어갈 때 앞선 쓰기를 flush하고, 나갈 때 이 행을 flush한다
            s.add(row)
    except IntegrityError:
        return False
    return True


def _is_memory_uri(database: str, query: Mapping[str, Any]) -> bool:
    """pysqlite URI 형식(uri=true)의 메모리 DB: 경로가 file::memory:이거나 mode=memory(file:이름?mode=memory&uri=true)."""
    def first(value: Any) -> str:
        return str(value[-1] if isinstance(value, tuple) else value).lower()

    if first(query.get("uri", "")) != "true":
        return False
    return database in ("file::memory:", ":memory:") or first(query.get("mode", "")) == "memory"


def _enable_wal(dbapi_conn: Any) -> None:
    """연결마다 WAL을 시도한다(파일에 영구 기록, 이미 WAL이면 그대로). 전환에는 배타 잠금이 필요해 다른 연결이 쥐고 있으면
    실패한다. 그때는 경고만 남기고 이 연결을 그대로 쓴다(정확성은 BEGIN IMMEDIATE가 지킨다). 다음 새 연결이 다시 시도한다."""
    cursor = dbapi_conn.cursor()
    try:
        mode = cursor.execute("PRAGMA journal_mode=WAL").fetchone()
        if not mode or str(mode[0]).lower() != WAL:
            log.warning("운영 DB를 WAL로 바꾸지 못했다(%s). 이 연결은 그대로 쓰고 다음 연결에서 다시 시도한다", mode)
    except sqlite3.OperationalError as exc:
        log.warning("운영 DB WAL 전환 실패(%s). 이 연결은 그대로 쓰고 다음 연결에서 다시 시도한다", exc)
    finally:
        cursor.close()


def _tune_sqlite_file(engine: Engine) -> None:
    """SQLite 파일 DB의 동시성 설정(CR-008 P6). 메모리 DB(StaticPool, 연결 하나)에는 넣지 않는다.
    busy_timeout은 pysqlite 기본(timeout 5초)을 그대로 쓴다."""

    @event.listens_for(engine, "connect")
    def _connect(dbapi_conn: Any, _record: Any) -> None:
        dbapi_conn.isolation_level = None  # pysqlite의 암묵 BEGIN(첫 DML 직전)을 끈다. BEGIN은 아래 begin 이벤트가 낸다
        _enable_wal(dbapi_conn)

    @event.listens_for(engine, "begin")
    def _begin(conn: Connection) -> None:
        conn.exec_driver_sql(BEGIN_WRITE if conn.get_execution_options().get(WRITE_OPTION) else BEGIN_READ)


def _lock_postgres_writes(engine: Engine) -> None:
    """PostgreSQL 쓰기 세션(WRITE_OPTION)의 첫 문장으로 트랜잭션 advisory 잠금을 잡는다(CR-009 G7, I2).
    begin 이벤트는 바깥 트랜잭션마다 한 번이다(저장점 insert_or_ignore는 부르지 않는다). 기다림 한계는 연결의 lock_timeout(G9)."""

    @event.listens_for(engine, "begin")
    def _begin(conn: Connection) -> None:
        if conn.get_execution_options().get(WRITE_OPTION):
            conn.execute(WRITE_LOCK_SQL, {"key": OPS_WRITE_LOCK_KEY})


def postgres_schema_problems(conn: Connection) -> list[str]:
    """PostgreSQL 운영 DB가 이 코드와 맞지 않는 까닭(빈 목록이면 맞다, G11 ①). 엔진 생성과 registry ping이 쓴다.
    ① alembic_version이 migrations.HEAD 하나 ② 데이터베이스 로캘이 builtin C.UTF-8(G14. initdb 인자는 볼륨을 처음 만들 때만 먹는다)."""
    from registry.migrations import HEAD

    problems: list[str] = []
    has_version = inspect(conn).has_table("alembic_version")
    found = list(conn.execute(text("SELECT version_num FROM alembic_version")).scalars()) if has_version else []
    if found != [HEAD]:
        problems.append(f"운영 DB 스키마 개정이 {found or '(없음)'}이고 코드는 {HEAD}다. "
                        "`registry migrate schema --apply`를 먼저 한다")
    locale = conn.execute(text("SELECT datlocprovider, datlocale FROM pg_database WHERE datname = current_database()")
                          ).one()
    if tuple(locale) != PG_LOCALE:
        problems.append(f"운영 DB 로캘이 {tuple(locale)}이고 {PG_LOCALE}(builtin C.UTF-8, 바이트 순서 정렬)이어야 한다. "
                        "볼륨을 docker-compose.yml의 POSTGRES_INITDB_ARGS로 다시 만든다")
    return problems


class SqlOpsRepo:
    """엔진은 처음 쓸 때 만든다(build_context가 파일을 만들지 않게). 엔진 생성은 잠금으로 한 번만 한다(처음 접근이 겹쳐도 엔진은 하나,
    CR-008 P8·D4).
    SQLite: 시작 시 create_all·열 추가·고유 인덱스(지금 방식). PostgreSQL(CR-009 G11): 스키마를 바꾸지 않고 개정(HEAD)·로캘만 확인한다
    (다르면 SchemaOutdated). 스키마는 `registry migrate schema --apply`(schema.py, Alembic)만 바꾼다.
    pg는 PostgreSQL일 때 필수(settings.postgres: 풀·연결 시한, G9·G10), application_name은 pg_stat_activity의 이름,
    pool은 서버 조립(pool_size + max_overflow)·CLI 조립(cli_pool_size, overflow 0)이다. SQLite면 셋을 쓰지 않는다."""

    def __init__(self, url: str, *, pg: PostgresSettings | None = None,
                 application_name: dburl.ApplicationName = dburl.API_APP, pool: PoolRole = "server") -> None:
        self.url = url
        self._pg = pg
        self._application_name: dburl.ApplicationName = application_name
        self._pool: PoolRole = pool
        self._engine: Engine | None = None
        self._reader: Engine | None = None  # engine.execution_options(registry_read_only=True): 읽기 아닌 문장을 막는다
        self._writer: Engine | None = None  # engine.execution_options(registry_write=True): begin 이벤트가 BEGIN IMMEDIATE
        self._engine_lock = threading.Lock()

    @property
    def shares_one_connection(self) -> bool:
        """메모리 SQLite(StaticPool, 연결 하나를 모든 스레드가 같이 씀)면 True. 작업 스레드 2개 이상과 함께 쓰지 못한다(P9).
        URI 형식의 메모리 DB(uri=true와 file::memory: 또는 mode=memory)도 메모리다."""
        url = make_url(self.url)
        if url.get_backend_name() != "sqlite":
            return False
        return url.database in (None, "", ":memory:") or _is_memory_uri(url.database or "", url.query)

    @property
    def engine(self) -> Engine:
        """읽기 엔진(Protocol 밖). 세션은 read_session()·write_session()으로만 연다."""
        return self._engines()[0]

    def _engines(self) -> tuple[Engine, Engine, Engine]:
        """(바탕 엔진, 읽기 엔진, 쓰기 엔진). 읽기·쓰기는 바탕 엔진의 실행 옵션 사본이라 풀과 이벤트를 같이 쓴다."""
        engine, reader, writer = self._engine, self._reader, self._writer
        if engine is not None and reader is not None and writer is not None:
            return engine, reader, writer
        with self._engine_lock:
            if self._engine is None or self._reader is None or self._writer is None:  # 이중 확인: 먼저 만든 엔진을 쓴다
                self._engine, self._reader, self._writer = self._create_engines()
            return self._engine, self._reader, self._writer

    def _create_engines(self) -> tuple[Engine, Engine, Engine]:
        if dburl.is_postgres(self.url):
            if self._pg is None:
                raise ValueError("PostgreSQL 운영 DB는 settings.postgres(풀·연결 시한)가 필요하다. context.ops_repo(settings)로 만든다")
            return self._create_postgres_engines(self._pg)
        url = make_url(self.url)
        if self.shares_one_connection:
            engine = create_engine(self.url, poolclass=StaticPool, connect_args={"check_same_thread": False})
        else:
            if url.get_backend_name() == "sqlite":
                Path(url.database).parent.mkdir(parents=True, exist_ok=True)  # type: ignore[arg-type]  # 파일 DB
            engine = create_engine(self.url)
            if url.get_backend_name() == "sqlite":
                _tune_sqlite_file(engine)
        event.listen(engine, "before_cursor_execute", _refuse_writes_on_read)  # 읽기 표시가 있는 연결만 본다
        reader = engine.execution_options(**{READ_ONLY_OPTION: True})
        writer = engine.execution_options(**{WRITE_OPTION: True})
        Base.metadata.create_all(writer)  # DDL도 쓰기 잠금부터
        _add_missing_columns(engine, writer)
        _ensure_unique_indexes(writer)
        return engine, reader, writer

    def _create_postgres_engines(self, pg: PostgresSettings) -> tuple[Engine, Engine, Engine]:
        """PostgreSQL(CR-009 G7~G11). 풀·연결 옵션은 설정에서, 쓰기 = READ COMMITTED + advisory 잠금, 읽기 = REPEATABLE READ READ ONLY.
        격리 수준·읽기 전용은 실행 옵션(연결 특성)이라 풀에 돌려줄 때 되돌려지고 같은 풀의 다른 세션으로 새지 않는다.
        스키마는 만들지 않고 HEAD·로캘을 확인만 한다(다르면 엔진을 닫고 SchemaOutdated)."""
        size, overflow = (pg.pool_size, pg.max_overflow) if self._pool == "server" else (pg.cli_pool_size, 0)
        engine = create_engine(self.url, pool_size=size, max_overflow=overflow, pool_timeout=pg.pool_timeout_seconds,
                               pool_pre_ping=True,
                               connect_args=dburl.ops_connect_args(pg, application_name=self._application_name))
        _lock_postgres_writes(engine)
        event.listen(engine, "before_cursor_execute", _refuse_writes_on_read)  # 읽기 표시가 있는 연결만 본다
        reader = engine.execution_options(**{READ_ONLY_OPTION: True}, isolation_level=PG_READ_ISOLATION,
                                          postgresql_readonly=True)
        writer = engine.execution_options(**{WRITE_OPTION: True}, isolation_level=PG_WRITE_ISOLATION)
        try:
            with reader.connect() as conn:
                problems = postgres_schema_problems(conn)
        except BaseException:
            engine.dispose()
            raise
        if problems:
            engine.dispose()
            raise SchemaOutdated(f"{dburl.shown(self.url)}: " + " / ".join(problems))
        return engine, reader, writer

    def close(self) -> None:
        with self._engine_lock:
            if self._engine is not None:  # 만든 적이 없으면 만들지 않는다
                self._engine.dispose()
            self._engine = self._reader = self._writer = None

    @contextmanager
    def read_session(self) -> Iterator[Session]:
        """읽기 세션(Protocol 밖, SQL 구현의 도구). 쓰면 RuntimeError(_ReadOnlySession, 읽기 엔진의 문장 검사).
        읽기 트랜잭션은 스냅샷 하나다(SQLite BEGIN, PostgreSQL REPEATABLE READ READ ONLY)."""
        with _ReadOnlySession(self._engines()[1], autoflush=False, expire_on_commit=False) as s:
            yield s

    @contextmanager
    def write_session(self) -> Iterator[Session]:
        """쓰기 세션(Protocol 밖, SQL 구현의 도구). SQLite 파일은 BEGIN IMMEDIATE, PostgreSQL은 첫 문장 advisory 잠금으로
        시작해 커밋까지 한 번에 한다(잠금은 첫 문장을 낼 때 잡는다).
        예외면 롤백한다. 안에서 LLM·Neo4j·네트워크·파일 대기를 하지 않는다(8.4절 규칙 7)."""
        with Session(self._engines()[2], expire_on_commit=False) as s, s.begin():
            yield s

    # ---- Step 1

    def next_display_no(self, name: DisplaySequence) -> str:
        """읽기와 증가가 한 쓰기 잠금 안이다(BUG-004). 첫 행을 동시에 넣어 IntegrityError면(PostgreSQL) 한 번 다시 한다."""
        try:
            value = self._bump_sequence(name)
        except IntegrityError:
            value = self._bump_sequence(name)
        return f"{name}-{value:04d}"

    def _bump_sequence(self, name: DisplaySequence) -> int:
        with self.write_session() as s:
            row = s.get(IdSequenceRow, name, with_for_update=True)  # PostgreSQL 행 잠금. SQLite는 BEGIN IMMEDIATE가 직렬화
            if row is None:
                row = IdSequenceRow(name=name, next_value=1)
                s.add(row)
            value = row.next_value
            row.next_value = value + 1
        return value

    def add_source_doc(self, *, doc_id: str, doc_no: str, filename: str, path: str, sha256: str, size_bytes: int,
                       supplier: str | None, supplier_part_no: str | None = None, storage_key: str | None = None,
                       batch_id: str | None = None, relative_path: str | None = None) -> None:
        with self.write_session() as s:
            s.add(SourceDocRow(doc_id=doc_id, doc_no=doc_no, filename=filename, path=path, sha256=sha256,
                               size_bytes=size_bytes, supplier=supplier, supplier_part_no=supplier_part_no,
                               storage_key=storage_key, batch_id=batch_id, relative_path=relative_path))

    def get_source_doc(self, doc_id: str) -> SourceDocRecord | None:
        with self.read_session() as s:
            row = s.get(SourceDocRow, doc_id)
            return _doc(row) if row else None

    def find_earlier_doc(self, sha256: str, doc_id: str) -> SourceDocRecord | None:
        with self.read_session() as s:
            row = s.scalars(select(SourceDocRow).where(SourceDocRow.sha256 == sha256, SourceDocRow.doc_id != doc_id)
                            .order_by(SourceDocRow.uploaded_at, SourceDocRow.doc_id).limit(1)).first()
            return _doc(row) if row else None

    def task_of_doc(self, doc_id: str) -> ReviewTaskRecord | None:
        with self.read_session() as s:
            row = s.execute(self._doc_tasks(doc_id).limit(1)).first()
            return _task_record(*row) if row else None

    def tasks_of_doc(self, doc_id: str) -> list[ReviewTaskRecord]:
        with self.read_session() as s:
            return [_task_record(task, doc_no) for task, doc_no in s.execute(self._doc_tasks(doc_id))]

    @staticmethod
    def _doc_tasks(doc_id: str) -> Select[tuple[ReviewTaskRow, str]]:
        return (select(ReviewTaskRow, SourceDocRow.doc_no).join(SourceDocRow).where(ReviewTaskRow.doc_id == doc_id)
                .order_by(*_CANDIDATE_ORDER, ReviewTaskRow.review_id))

    def create_review_task(self, *, review_id: str, review_no: str, doc_id: str, status: TaskStatus,
                           kind: str = "register") -> None:
        with self.write_session() as s:
            s.add(ReviewTaskRow(review_id=review_id, review_no=review_no, doc_id=doc_id, status=status, kind=kind))

    def get_review_task(self, review_id: str) -> ReviewTaskRecord | None:
        with self.read_session() as s:
            row = s.execute(
                select(ReviewTaskRow, SourceDocRow.doc_no).join(SourceDocRow).where(ReviewTaskRow.review_id == review_id)
            ).first()
        return _task_record(*row) if row else None

    def resolve_review_id(self, review_id_or_no: str) -> str | None:
        with self.read_session() as s:
            if s.get(ReviewTaskRow, review_id_or_no) is not None:
                return review_id_or_no
            found = list(s.scalars(select(ReviewTaskRow.review_id).where(ReviewTaskRow.review_no == review_id_or_no)
                                   .order_by(ReviewTaskRow.review_id)))
        if len(found) > 1:
            raise AmbiguousDisplayNo(review_id_or_no, found)
        return found[0] if found else None

    def update_review_task(self, review_id: str, **fields: Any) -> None:
        unknown = set(fields) - _TASK_FIELDS
        if unknown:
            raise KeyError(f"review_task에 없는 컬럼: {sorted(unknown)}")
        with self.write_session() as s:
            row = s.get(ReviewTaskRow, review_id)
            if row is None:
                raise KeyError(f"없는 검토 건: {review_id}")
            for key, value in fields.items():
                setattr(row, key, value)

    def transition_review_task(self, review_id: str, *, from_: Collection[TaskStatus], to: TaskStatus,
                               **fields: Any) -> bool:
        with self.write_session() as s:
            return _transition(s, review_id, from_, to, fields)

    def record_payload(self, review_id: str, review_round: int, payload: Mapping[str, Any], *,
                       queue_group: str | None = None, dedupe: Mapping[str, Any] | None = None) -> None:
        with self.write_session() as s:
            s.merge(ReviewPayloadRow(review_id=review_id, review_round=review_round, payload=dict(payload)))
            task = s.get(ReviewTaskRow, review_id) if queue_group is not None or dedupe is not None else None
            if task is None:  # 기록할 것이 없거나 운영 DB에 검토 건이 없는 실행(Studio)
                return
            if queue_group is not None:
                task.queue_group = queue_group
            if dedupe is not None:
                _mark_dedupe(task, dedupe)

    def current_payload(self, review_id: str) -> dict[str, Any] | None:
        with self.read_session() as s:
            return s.scalar(select(ReviewPayloadRow.payload).where(ReviewPayloadRow.review_id == review_id)
                            .order_by(ReviewPayloadRow.review_round.desc()).limit(1))

    # ---- Step 8

    def upsert_evidence(self, review_id: str, rows: list[Mapping[str, Any]]) -> None:
        latest = EVIDENCE_FIELDS - {"final_value", "differs"}
        with self.write_session() as s:
            for row in rows:
                fields = {k: v for k, v in row.items() if k in latest}
                current = s.get(EvidenceRow, (review_id, row["prop_key"]))
                if current is None:
                    s.add(EvidenceRow(review_id=review_id, prop_key=row["prop_key"], **fields))
                else:
                    for key, value in fields.items():
                        setattr(current, key, value)

    def add_evidence_events(self, events: list[Mapping[str, Any]]) -> None:
        with self.write_session() as s:
            self._add_events(s, events)

    @staticmethod
    def _add_events(s: Session, events: list[Mapping[str, Any]]) -> None:
        for event_row in events:
            unknown = set(event_row) - EVENT_FIELDS
            if unknown:
                raise KeyError(f"evidence_event에 없는 컬럼: {sorted(unknown)}")
            if s.get(EvidenceEventRow, event_row["event_key"]) is None:
                s.add(EvidenceEventRow(**event_row))
                s.flush()  # 같은 묶음 안의 같은 키도 한 번만

    def record_review_action(self, *, action_id: str, review_id: str, review_round: int, reviewer: str, action: str,
                             payload: Mapping[str, Any]) -> None:
        with self.write_session() as s:
            if s.get(ReviewActionRow, action_id) is None:
                s.add(ReviewActionRow(action_id=action_id, review_id=review_id, review_round=review_round,
                                      reviewer=reviewer, action=action, payload=dict(payload)))

    def set_reserved_part_no(self, review_id: str, part_no: str) -> None:
        with self.write_session() as s:
            row = s.get(ReviewTaskRow, review_id)
            if row is not None:  # 운영 DB에 없는 실행(Studio 직접 입력)은 사본을 남길 곳이 없다
                row.reserved_part_no = part_no

    def record_registration(self, review_id: str, part_no: str, final_values: Mapping[str, Any],
                            events: list[Mapping[str, Any]], *, new_part: Mapping[str, Any] | None = None) -> None:
        with self.write_session() as s:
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
            if new_part is not None:  # CR-004 D4. 같은 review_id 사건이 있으면 저장점만 되돌리고 등록 기록은 그대로 커밋
                insert_or_ignore(s, NewPartEventRow(review_id=review_id, part_no=part_no,
                                                    **{k: new_part[k] for k in NEW_PART_FIELDS}))

    # ---- 확인·reconcile용 조회(Protocol 밖, SQL 구현의 도구)

    def list_evidence_events(self, review_id: str) -> list[dict[str, Any]]:
        with self.read_session() as s:
            rows = s.scalars(select(EvidenceEventRow).where(EvidenceEventRow.review_id == review_id)
                             .order_by(EvidenceEventRow.event_key))
            return [{c: getattr(r, c) for c in EVENT_FIELDS} for r in rows]

    def list_review_actions(self, review_id: str) -> list[dict[str, Any]]:
        """이 메서드만 OpsRepo Protocol에도 선언돼 있다(CR-003 E33, 웹 화면의 class_assignment)."""
        with self.read_session() as s:
            return self._review_actions(s, review_id)

    @staticmethod
    def _review_actions(s: Session, review_id: str) -> list[dict[str, Any]]:
        rows = s.scalars(select(ReviewActionRow).where(ReviewActionRow.review_id == review_id)
                         .order_by(ReviewActionRow.review_round, ReviewActionRow.created_at))
        return [{"action_id": r.action_id, "review_round": r.review_round, "reviewer": r.reviewer,
                 "action": r.action, "payload": r.payload, "created_at": r.created_at} for r in rows]

    def list_review_payload_issues(self, review_id: str, rounds: Sequence[int]) -> dict[int, list[dict[str, Any]]]:
        """CR-004 이력(U4). payload 열은 JSON 한 덩어리라 행을 읽고 issues만 돌려준다(방언 전용 JSON 함수를 쓰지 않는다)."""
        if not rounds:
            return {}
        with self.read_session() as s:
            return self._payload_issues(s, review_id, rounds)

    @staticmethod
    def _payload_issues(s: Session, review_id: str, rounds: Sequence[int]) -> dict[int, list[dict[str, Any]]]:
        wanted = sorted(set(rounds))
        if not wanted:
            return {}
        rows = s.execute(select(ReviewPayloadRow.review_round, ReviewPayloadRow.payload)
                         .where(ReviewPayloadRow.review_id == review_id,
                                ReviewPayloadRow.review_round.in_(wanted))).all()
        return {rnd: list((payload or {}).get("issues") or []) for rnd, payload in rows}

    def review_history_rows(self, review_id: str,
                            payload_rounds: Callable[[list[dict[str, Any]]], Sequence[int]]) -> ReviewHistoryRows | None:
        with self.read_session() as s:
            row = s.execute(select(ReviewTaskRow, SourceDocRow.doc_no).join(SourceDocRow)
                            .where(ReviewTaskRow.review_id == review_id)).first()
            if row is None:
                return None
            actions = self._review_actions(s, review_id)
            return {"task": _task_record(*row), "actions": actions,
                    "payload_issues": self._payload_issues(s, review_id, payload_rounds(actions))}

    def list_review_actions_between(self, *, since: str | None, until: str | None, reviewers: Collection[str] | None,
                                    actions: Collection[str], offset: int, limit: int) -> tuple[list[ReviewActionRecord], int]:
        filters = _action_filters(since, until, reviewers, actions)
        nxt = aliased(ReviewPayloadRow)  # 다음 라운드 payload(없을 수 있다)
        query = (select(ReviewActionRow, ReviewTaskRow.review_no, ReviewTaskRow.status, nxt.payload)
                 .join(ReviewTaskRow, ReviewTaskRow.review_id == ReviewActionRow.review_id)
                 .outerjoin(nxt, and_(nxt.review_id == ReviewActionRow.review_id,
                                      nxt.review_round == ReviewActionRow.review_round + 1))
                 .where(*filters)
                 .order_by(ReviewActionRow.created_at.desc(), ReviewActionRow.action_id.desc())
                 .offset(offset).limit(limit))
        counted = (select(func.count()).select_from(ReviewActionRow)
                   .join(ReviewTaskRow, ReviewTaskRow.review_id == ReviewActionRow.review_id).where(*filters))
        with self.read_session() as s:
            total = s.scalar(counted) or 0
            rows = s.execute(query).all()
        return [{"action_id": a.action_id, "review_id": a.review_id, "review_no": review_no, "review_round": a.review_round,
                 "reviewer": a.reviewer, "action": a.action, "payload": a.payload, "created_at": a.created_at,
                 "status": status, "next_issues": None if payload is None else list((payload or {}).get("issues") or [])}
                for a, review_no, status, payload in rows], total

    def review_action_tallies(self, *, since: str | None, until: str | None, reviewers: Collection[str] | None,
                              actions: Collection[str]) -> ReviewActionTallies:
        filters = _action_filters(since, until, reviewers, actions)
        base = select(ReviewActionRow.reviewer, ReviewActionRow.action, func.count()).join(
            ReviewTaskRow, ReviewTaskRow.review_id == ReviewActionRow.review_id).where(*filters)
        grouped = base.group_by(ReviewActionRow.reviewer, ReviewActionRow.action).order_by(
            ReviewActionRow.reviewer, ReviewActionRow.action)
        distinct = (select(func.count(ReviewActionRow.review_id.distinct())).select_from(ReviewActionRow)
                    .join(ReviewTaskRow, ReviewTaskRow.review_id == ReviewActionRow.review_id).where(*filters))
        with self.read_session() as s:
            rows = [(reviewer, action, int(count)) for reviewer, action, count in s.execute(grouped)]
            return {"rows": rows, "reviews": int(s.scalar(distinct) or 0)}

    def review_action_reviewers(self, *, actions: Collection[str], limit: int) -> list[str]:
        query = (select(ReviewActionRow.reviewer).where(ReviewActionRow.action.in_(sorted(actions)))
                 .distinct().order_by(ReviewActionRow.reviewer).limit(limit))
        with self.read_session() as s:
            return [str(name) for name in s.scalars(query)]

    def document_status_counts(self, *, class_codes: Sequence[str] | None, unclassified: bool = False) -> dict[str, int]:
        query = select(ReviewTaskRow.status, func.count()).group_by(ReviewTaskRow.status)
        if unclassified:
            query = query.where(ReviewTaskRow.class_code.is_(None))
        elif class_codes is not None:
            query = query.where(ReviewTaskRow.class_code.in_(list(class_codes)))  # 빈 목록이면 0건
        with self.read_session() as s:
            return {str(status): int(count) for status, count in s.execute(query)}

    def list_payload_rounds(self, review_id: str) -> list[int]:
        with self.read_session() as s:
            return list(s.scalars(select(ReviewPayloadRow.review_round).where(ReviewPayloadRow.review_id == review_id)
                                  .order_by(ReviewPayloadRow.review_round)))

    def get_evidence(self, review_id: str) -> dict[str, dict[str, Any]]:
        with self.read_session() as s:
            rows = s.scalars(select(EvidenceRow).where(EvidenceRow.review_id == review_id))
            return {r.prop_key: {c: getattr(r, c) for c in EVIDENCE_FIELDS} for r in rows}

    def row_counts(self) -> dict[str, int]:
        """테이블별 행 수(재실행 멱등 확인용)."""
        with self.read_session() as s:
            return {t.name: s.scalar(select(func.count()).select_from(t)) or 0 for t in Base.metadata.sorted_tables}

    def duplicate_display_numbers(self) -> dict[str, list[dict[str, str]]]:
        with self.read_session() as s:
            return {
                "review_no": [{"no": no, "review_id": rid} for no, rid in
                              _duplicates(s, ReviewTaskRow.review_no, ReviewTaskRow.review_id)],
                "doc_no": [{"no": no, "doc_id": did} for no, did in
                           _duplicates(s, SourceDocRow.doc_no, SourceDocRow.doc_id)],
            }

    # ---- 운영 도구: registry migrate review-payloads(Protocol 밖, SQL 구현의 도구. 스키마는 바꾸지 않는다)

    def list_payloads(self) -> list[dict[str, Any]]:
        """review_payload 전체 [{review_id, review_round, payload}](검토 건·라운드순)."""
        with self.read_session() as s:
            rows = s.scalars(select(ReviewPayloadRow)
                             .order_by(ReviewPayloadRow.review_id, ReviewPayloadRow.review_round))
            return [{"review_id": r.review_id, "review_round": r.review_round, "payload": dict(r.payload)}
                    for r in rows]

    def replace_payloads(self, rows: list[Mapping[str, Any]]) -> list[tuple[str, int]]:
        """[{review_id, review_round, before, after}]를 행마다 쓰기 트랜잭션 하나로 바꾼다(CR-008 P21: 쓰기 잠금을 오래 쥐지
        않는다). 저장된 값이 before와 같을 때만 쓴다(읽은 뒤 바뀐 행은 쓰지 않는다). 중간에 멈춰도 다시 돌리면 남은 행만 바뀐다.
        실제로 바꾼 (review_id, review_round)를 돌려준다."""
        done: list[tuple[str, int]] = []
        for row in rows:
            if self._replace_payload(row):
                done.append((row["review_id"], row["review_round"]))
        return done

    def _replace_payload(self, row: Mapping[str, Any]) -> bool:
        with self.write_session() as s:
            current = s.get(ReviewPayloadRow, (row["review_id"], row["review_round"]))
            if current is None or current.payload != row["before"]:
                return False
            current.payload = dict(row["after"])
        return True

    # ---- Step 10

    def create_action(self, *, action_id: str, review_id: str, review_round: int, kind: str,
                      request: Mapping[str, Any], claim: Collection[TaskStatus] | None = None,
                      refuse_drafts: bool = False) -> tuple[ActionRecord, bool]:
        try:
            with self.write_session() as s:
                if claim is not None or refuse_drafts:  # PostgreSQL: 검토 건 행부터 잠가 동시 요청·저장(A-05)을 직렬로
                    self._lock_task(s, review_id)
                existing = s.get(ApiActionRow, action_id)
                if existing is not None:
                    return _action(existing), False
                if claim is not None:
                    _claim(s, review_id, claim)
                if refuse_drafts and (drafts := self._drafts(s, review_id)):
                    raise PendingDraftEdits(review_id, sorted(drafts))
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
        with self.read_session() as s:
            row = s.get(ApiActionRow, action_id)
            return _action(row) if row else None

    def latest_action(self, review_id: str) -> ActionRecord | None:
        with self.read_session() as s:
            row = s.scalars(select(ApiActionRow).where(ApiActionRow.review_id == review_id)
                            .order_by(*_LATEST_ACTION_ORDER).limit(1)).first()
            return _action(row) if row else None

    def update_action(self, action_id: str, **fields: Any) -> None:
        unknown = set(fields) - ACTION_FIELDS
        if unknown:
            raise KeyError(f"api_action에 없는 컬럼: {sorted(unknown)}")
        with self.write_session() as s:
            row = s.get(ApiActionRow, action_id)
            if row is None:
                raise KeyError(f"없는 작업: {action_id}")
            for key, value in fields.items():
                setattr(row, key, value)

    @staticmethod
    def _lock_task(s: Session, review_id: str) -> None:
        """저장분을 읽고 쓰는 트랜잭션의 첫 문장(CR-008 D3·P7). PostgreSQL은 검토 건 행을 잠그고, SQLite는 이미 BEGIN IMMEDIATE로
        직렬이다. 검토 건 행이 없어도(저장분만 있는 경우) 그대로 진행한다."""
        s.get(ReviewTaskRow, review_id, with_for_update=True)

    def save_draft_edits(self, review_id: str, review_round: int, edits: Mapping[str, Any], reviewer: str) -> None:
        with self.write_session() as s:
            self._lock_task(s, review_id)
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
        with self.read_session() as s:
            return self._drafts(s, review_id)

    @staticmethod
    def _drafts(s: Session, review_id: str) -> dict[str, DraftEditRecord]:
        rows = s.scalars(select(DraftEditRow).where(DraftEditRow.review_id == review_id).order_by(DraftEditRow.prop_key))
        return {r.prop_key: {"value": r.value, "review_round": r.review_round, "saved_by": r.saved_by,
                             "saved_at": r.saved_at} for r in rows}

    def take_draft_edits_into_action(self, review_id: str, *, action_id: str, review_round: int,
                                     request: Mapping[str, Any],
                                     claim: Collection[TaskStatus] | None = None) -> tuple[ActionRecord, bool]:
        """저장분을 쓰기 잠금 안에서 읽어(D3: 그 사이에 커밋된 저장이 지워지지 않는다) 작업에 담고 지운다.
        claim의 전이·저장분 확인·작업 행이 한 트랜잭션이라 저장분이 없으면(NoDraftEdits) 전이도 롤백된다(CR-008 P18)."""
        try:
            with self.write_session() as s:
                self._lock_task(s, review_id)
                existing = s.get(ApiActionRow, action_id)
                if existing is not None:
                    return _action(existing), False
                if claim is not None:
                    _claim(s, review_id, claim)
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
        with self.write_session() as s:
            self._lock_task(s, review_id)
            drafts = {k: d["value"] for k, d in self._drafts(s, review_id).items()}
            if not drafts:
                return {}
            action = s.get(ReviewActionRow, into_action_id)
            if action is None:
                raise KeyError(f"저장분을 남길 review_action이 없다: {into_action_id}")
            action.payload = {**action.payload, "discarded_edits": drafts}
            s.execute(delete(DraftEditRow).where(DraftEditRow.review_id == review_id))
            return drafts

    def list_documents(self, *, status: str | None, page: int, size: int,
                       plan_state: str | None = None) -> tuple[list[ReviewTaskRecord], int]:
        filters: list[ColumnElement[bool]] = []
        if status is not None:
            filters.append(ReviewTaskRow.status == status)
        if plan_state is not None:
            filters.append(SourceDocRow.plan_status == plan_state)
        query = select(ReviewTaskRow, SourceDocRow.doc_no).join(SourceDocRow).where(*filters)
        counted = select(func.count()).select_from(ReviewTaskRow).join(SourceDocRow).where(*filters)
        with self.read_session() as s:
            total = s.scalar(counted) or 0
            rows = s.execute(query.order_by(SourceDocRow.uploaded_at.desc(), *_CANDIDATE_ORDER,
                                            ReviewTaskRow.review_id.desc())
                             .offset((page - 1) * size).limit(size)).all()
        return [_task_record(task, doc_no) for task, doc_no in rows], total

    def count_documents_by_status(self) -> dict[str, int]:
        # list_documents의 총수와 같은 행(검토 건 ⋈ 문서)이어야 상태별 목록 total과 맞는다
        query = (select(ReviewTaskRow.status, func.count()).select_from(ReviewTaskRow).join(SourceDocRow)
                 .group_by(ReviewTaskRow.status))
        with self.read_session() as s:
            return {status: int(n) for status, n in s.execute(query).all()}

    def oldest_uploaded(self, limit: int) -> list[ReviewTaskRecord]:
        query = (select(ReviewTaskRow, SourceDocRow.doc_no).join(SourceDocRow)
                 .where(ReviewTaskRow.status == "uploaded",  # NULL(계획 전)은 !=에 맞지 않으므로 is_(None)을 함께 쓴다
                        or_(SourceDocRow.plan_status.is_(None), SourceDocRow.plan_status != PLAN_PROPOSED))
                 .order_by(SourceDocRow.uploaded_at, *_CANDIDATE_ORDER, ReviewTaskRow.review_id).limit(limit))
        with self.read_session() as s:
            rows = s.execute(query).all()
        return [_task_record(task, doc_no) for task, doc_no in rows]

    # ---- B2-FIX-B: 목록의 쪽 단위 묶음 읽기(read_session, 각 한 문장)

    def source_docs_by_ids(self, doc_ids: Sequence[str]) -> dict[str, SourceDocRecord]:
        if not doc_ids:
            return {}
        with self.read_session() as s:
            rows = s.scalars(select(SourceDocRow).where(SourceDocRow.doc_id.in_(sorted(set(doc_ids)))))
            return {r.doc_id: _doc(r) for r in rows}

    def current_payloads(self, review_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        if not review_ids:
            return {}
        ids = sorted(set(review_ids))
        latest = (select(ReviewPayloadRow.review_id.label("review_id"),
                         func.max(ReviewPayloadRow.review_round).label("review_round"))
                  .where(ReviewPayloadRow.review_id.in_(ids)).group_by(ReviewPayloadRow.review_id).subquery())
        query = (select(ReviewPayloadRow.review_id, ReviewPayloadRow.payload)
                 .join(latest, and_(ReviewPayloadRow.review_id == latest.c.review_id,
                                    ReviewPayloadRow.review_round == latest.c.review_round)))
        with self.read_session() as s:
            return {review_id: payload for review_id, payload in s.execute(query)}

    def earlier_docs(self, shas: Mapping[str, str]) -> dict[str, SourceDocRecord]:
        if not shas:
            return {}
        # sha256마다 가장 먼저 올린 둘만 남긴다. 첫째가 자기 자신이면 둘째가 '먼저 올린 다른 문서'다(창 함수는 바깥에서 거른다)
        rn = func.row_number().over(partition_by=SourceDocRow.sha256,
                                    order_by=(SourceDocRow.uploaded_at, SourceDocRow.doc_id))
        ranked = (select(SourceDocRow.doc_id.label("doc_id"), rn.label("rn"))
                  .where(SourceDocRow.sha256.in_(sorted(set(shas.values())))).subquery())
        query = (select(SourceDocRow).join(ranked, ranked.c.doc_id == SourceDocRow.doc_id).where(ranked.c.rn <= 2)
                 .order_by(SourceDocRow.sha256, ranked.c.rn))
        firsts: dict[str, list[SourceDocRecord]] = {}
        with self.read_session() as s:
            for row in s.scalars(query):
                firsts.setdefault(row.sha256, []).append(_doc(row))
        out: dict[str, SourceDocRecord] = {}
        for doc_id, sha in shas.items():
            other = next((d for d in firsts.get(sha, []) if d["doc_id"] != doc_id), None)
            if other is not None:
                out[doc_id] = other
        return out

    def latest_actions(self, review_ids: Sequence[str]) -> dict[str, ActionRecord]:
        if not review_ids:
            return {}
        rn = func.row_number().over(partition_by=ApiActionRow.review_id, order_by=_LATEST_ACTION_ORDER)
        ranked = (select(ApiActionRow.action_id.label("action_id"), rn.label("rn"))
                  .where(ApiActionRow.review_id.in_(sorted(set(review_ids)))).subquery())
        query = select(ApiActionRow).join(ranked, ranked.c.action_id == ApiActionRow.action_id).where(ranked.c.rn == 1)
        with self.read_session() as s:
            return {row.review_id: _action(row) for row in s.scalars(query)}

    def documents_by_ids(self, doc_ids: list[str], *, part_no: str | None = None) -> list[dict[str, Any]]:
        if not doc_ids:
            return []
        query = (select(SourceDocRow, ReviewTaskRow).join(ReviewTaskRow).where(SourceDocRow.doc_id.in_(doc_ids))
                 .order_by(SourceDocRow.uploaded_at, *_CANDIDATE_ORDER, ReviewTaskRow.review_id))
        if part_no is not None:
            query = query.where(ReviewTaskRow.part_no == part_no)
        with self.read_session() as s:
            rows = s.execute(query).all()
        return [{"doc_id": d.doc_id, "doc_no": d.doc_no, "filename": d.filename, "review_id": task.review_id,
                 "review_no": task.review_no, "linked_at": task.updated_at, "storage_key": d.storage_key}
                for d, task in rows]

    # ---- CR-012: 문서 계획(4.6절). 쓰기는 조건부 UPDATE + 한 쓰기 트랜잭션이고, 지면 되돌려 아무것도 남기지 않는다

    def doc_plan(self, doc_id: str) -> DocPlanRecord | None:
        with self.read_session() as s:
            row = s.get(SourceDocRow, doc_id, options=[undefer(SourceDocRow.plan_proposal)])
            if row is None or row.plan_status is None:
                return None
            return {**_plan_fields(row), "plan_proposal": row.plan_proposal}  # type: ignore[return-value]

    def record_plan(self, doc_id: str, first_review_id: str, plan: DocPlanRecord,
                    siblings: Sequence[SiblingTask]) -> bool:
        return self._write_plan(doc_id, first_review_id, plan, siblings, awaiting=None, first_status=None)

    def confirm_plan(self, doc_id: str, first_review_id: str, plan: DocPlanRecord, siblings: Sequence[SiblingTask], *,
                     decided_by: str, decision: dict[str, Any]) -> bool:
        return self._write_plan(doc_id, first_review_id, plan, siblings, awaiting=(decided_by, decision),
                                first_status=AWAITING_FIRST_STATUS)

    def _write_plan(self, doc_id: str, first_review_id: str, plan: DocPlanRecord, siblings: Sequence[SiblingTask], *,
                    awaiting: tuple[str, dict[str, Any]] | None, first_status: TaskStatus | None) -> bool:
        """record_plan(awaiting None: plan_status가 비어 있어야 한다)과 confirm_plan(proposed여야 하고 결정을 남긴다)의 공통 몸.
        문서 갱신이 조건이고(rowcount), 후보 1·형제 쓰기는 그 뒤라 졌으면 아무것도 쓰기 전에 False다. 후보 1이 first_status가 아니면
        (confirm_plan: uploaded) 문서 갱신까지 되돌린다."""
        if any(s["review_id"] == first_review_id for s in siblings):
            raise ValueError("siblings에 후보 1(first_review_id)이 들어 있다. 후보 1의 후보 열은 plan['first']로 준다")
        try:
            with self.write_session() as s:
                if not _claim_plan(s, doc_id, plan, awaiting):
                    return False
                first = {"candidate_no": FIRST_CANDIDATE_NO, "candidate_block_ids": None, "common_block_ids": None,
                         "candidate_label": None, **(plan.get("first") or {})}
                where = [ReviewTaskRow.review_id == first_review_id, ReviewTaskRow.doc_id == doc_id]
                if first_status is not None:
                    where.append(ReviewTaskRow.status == first_status)
                if s.execute(update(ReviewTaskRow).where(*where).values(**first)).rowcount != 1:  # type: ignore[attr-defined]
                    if first_status is None:  # 후보 1이 이 문서의 검토 건이 아니다(호출하는 쪽의 실수). 졌다고 숨기지 않는다
                        raise LookupError(f"문서 {doc_id}에 검토 건 {first_review_id}이(가) 없다")
                    raise _PlanLost
                for sibling in siblings:
                    s.add(ReviewTaskRow(doc_id=doc_id, status="uploaded", kind="register", **sibling))
        except _PlanLost:
            return False
        return True

    def record_proposal(self, doc_id: str, first_review_id: str, proposal: dict[str, Any]) -> bool:
        stmt = (update(SourceDocRow).where(SourceDocRow.doc_id == doc_id, SourceDocRow.plan_status.is_(None))
                .values(plan_status=PLAN_PROPOSED, plan_proposal=proposal))
        try:
            with self.write_session() as s:
                if s.execute(stmt).rowcount != 1:  # type: ignore[attr-defined]
                    return False
                if not _transition(s, first_review_id, ["processing"], AWAITING_FIRST_STATUS, {"current_stage": None}):
                    raise _PlanLost
        except _PlanLost:
            return False
        return True

    def resolve_doc_id(self, doc_id_or_no: str) -> str | None:
        with self.read_session() as s:
            if s.get(SourceDocRow, doc_id_or_no) is not None:
                return doc_id_or_no
            found = list(s.scalars(select(SourceDocRow.doc_id).where(SourceDocRow.doc_no == doc_id_or_no)
                                   .order_by(SourceDocRow.doc_id)))
        if len(found) > 1:
            raise AmbiguousDisplayNo(doc_id_or_no, found, "doc_id")
        return found[0] if found else None

    # ---- CR-006: 원본 보관·묶음 업로드(쓰기는 write_session, 조회는 read_session)

    def set_storage_key(self, doc_id: str, storage_key: str) -> bool:
        stmt = (update(SourceDocRow).where(SourceDocRow.doc_id == doc_id, SourceDocRow.storage_key.is_(None))
                .values(storage_key=storage_key))
        with self.write_session() as s:
            return s.execute(stmt).rowcount == 1  # type: ignore[attr-defined, no-any-return]  # CursorResult

    def list_source_docs(self) -> list[SourceDocRecord]:
        with self.read_session() as s:
            rows = s.scalars(select(SourceDocRow).order_by(SourceDocRow.uploaded_at, SourceDocRow.doc_id))
            return [_doc(r) for r in rows]

    def add_upload_batch(self, *, batch_id: str, kind: str, filename: str, storage_key: str | None, sha256: str | None,
                         size_bytes: int | None, supplier: str | None) -> None:
        with self.write_session() as s:
            s.add(UploadBatchRow(batch_id=batch_id, kind=kind, filename=filename, storage_key=storage_key,
                                 sha256=sha256, size_bytes=size_bytes, supplier=supplier, status="registering",
                                 member_count=0, skipped=[]))

    def finish_upload_batch(self, batch_id: str, *, member_count: int, skipped: list[Mapping[str, str]]) -> None:
        with self.write_session() as s:
            row = s.get(UploadBatchRow, batch_id)
            if row is None:
                raise KeyError(f"없는 묶음: {batch_id}")
            row.status, row.member_count, row.skipped = "complete", member_count, [dict(x) for x in skipped]

    def get_upload_batch(self, batch_id: str) -> UploadBatchRecord | None:
        with self.read_session() as s:
            row = s.get(UploadBatchRow, batch_id)
            return _batch(row) if row else None

    def upload_batches_by_ids(self, batch_ids: list[str]) -> dict[str, UploadBatchRecord]:
        if not batch_ids:
            return {}
        with self.read_session() as s:
            rows = s.scalars(select(UploadBatchRow).where(UploadBatchRow.batch_id.in_(sorted(set(batch_ids)))))
            return {r.batch_id: _batch(r) for r in rows}

    def list_upload_batches(self, *, status: str | None = None) -> list[UploadBatchRecord]:
        query = select(UploadBatchRow).order_by(UploadBatchRow.uploaded_at, UploadBatchRow.batch_id)
        if status is not None:
            query = query.where(UploadBatchRow.status == status)
        with self.read_session() as s:
            return [_batch(r) for r in s.scalars(query)]

    def tasks_of_batch(self, batch_id: str) -> list[ReviewTaskRecord]:
        with self.read_session() as s:
            rows = s.execute(select(ReviewTaskRow, SourceDocRow.doc_no, SourceDocRow.relative_path).join(SourceDocRow)
                             .where(SourceDocRow.batch_id == batch_id)).all()
        # 같은 문서(같은 상대 경로) 안에서는 후보 번호 순이다. 후보 번호가 없는 행(계획 전)은 0으로 봐 먼저 둔다(nulls_first와 같다)
        ordered = sorted(rows, key=lambda r: ((r[2] or "").casefold(), r[2] or "", r[0].candidate_no or 0, r[0].review_id))
        return [_task_record(task, doc_no) for task, doc_no, _ in ordered]

    # ---- CR-004 검토 대기열(U1)

    def new_part_watermark(self) -> int:
        with self.read_session() as s:
            return int(s.scalar(select(func.coalesce(func.max(NewPartEventRow.id), 0))) or 0)

    def recheck_hints(self, review_ids: Sequence[str], cap: int) -> dict[str, tuple[list[str], int]]:
        if not review_ids:
            return {}
        rn = func.row_number().over(partition_by=ReviewTaskRow.review_id, order_by=NewPartEventRow.id)
        total = func.count().over(partition_by=ReviewTaskRow.review_id)
        ranked = (select(ReviewTaskRow.review_id.label("review_id"), NewPartEventRow.id.label("event_id"),
                         NewPartEventRow.part_no.label("part_no"), rn.label("rn"), total.label("total"))
                  .select_from(ReviewTaskRow).join(NewPartEventRow, _recheck_condition())
                  .where(ReviewTaskRow.review_id.in_(list(review_ids)), ReviewTaskRow.status == "in_review")
                  .subquery())  # 창 함수는 WHERE에 못 쓰므로 바깥에서 거른다
        query = (select(ranked.c.review_id, ranked.c.part_no, ranked.c.total).where(ranked.c.rn <= cap)
                 .order_by(ranked.c.review_id, ranked.c.event_id))
        out: dict[str, tuple[list[str], int]] = {}
        with self.read_session() as s:
            for review_id, part_no, count in s.execute(query):
                out.setdefault(review_id, ([], int(count)))[0].append(part_no)
        return out

    def draft_edit_counts(self, review_ids: Sequence[str]) -> dict[str, int]:
        if not review_ids:
            return {}
        query = (select(DraftEditRow.review_id, func.count()).where(DraftEditRow.review_id.in_(list(review_ids)))
                 .group_by(DraftEditRow.review_id))
        with self.read_session() as s:
            return {review_id: int(count) for review_id, count in s.execute(query)}

    def list_review_queue(self, *, groups: Collection[str] | None, include_unsummarized: bool,
                          class_codes: Sequence[str] | None, supplier: str | None, order: str, page: int,
                          size: int) -> tuple[list[ReviewTaskRecord], int]:
        if order not in _QUEUE_ORDERS:
            raise ValueError(f"알 수 없는 정렬: {order!r}")
        filters = [*_queue_filters(class_codes, supplier), _group_filter(groups, include_unsummarized)]
        direction = _QUEUE_ORDERS[order]
        query = (select(ReviewTaskRow, SourceDocRow.doc_no).join(SourceDocRow).where(*filters)
                 .order_by(direction(SourceDocRow.uploaded_at), direction(ReviewTaskRow.review_id))
                 .offset((page - 1) * size).limit(size))
        counted = select(func.count()).select_from(ReviewTaskRow).join(SourceDocRow).where(*filters)
        with self.read_session() as s:
            total = s.scalar(counted) or 0
            rows = s.execute(query).all()
        return [_task_record(task, doc_no) for task, doc_no in rows], total

    def review_queue_counts(self, *, class_codes: Sequence[str] | None, supplier: str | None) -> dict[str, int]:
        effective = _effective_group()
        columns = [func.sum(case((effective == group, 1), else_=0)).label(group) for group in QUEUE_GROUPS]
        columns.append(func.sum(case((ReviewTaskRow.queue_group.is_(None), 1), else_=0)).label(UNSUMMARIZED))
        recheck = select(NewPartEventRow.id).where(_recheck_condition()).correlate(ReviewTaskRow).exists()
        columns.append(func.sum(case((recheck, 1), else_=0)).label(RECHECK))
        query = (select(*columns).select_from(ReviewTaskRow).join(SourceDocRow)
                 .where(*_queue_filters(class_codes, supplier)))
        with self.read_session() as s:
            row = s.execute(query).one()
        return {key: int(value or 0) for key, value in row._mapping.items()}  # 행이 없으면 SUM이 NULL

    # ---- 운영 도구: registry migrate review-queue(Protocol 밖, SQL 구현의 도구)

    def list_in_review_payloads(self) -> list[dict[str, Any]]:
        """in_review 검토 건마다 현재 라운드 payload [{review_id, review_round, queue_group, payload}](review_id순).
        payload가 없는 건은 빠진다."""
        latest = (select(ReviewPayloadRow.review_id.label("review_id"),
                         func.max(ReviewPayloadRow.review_round).label("review_round"))
                  .group_by(ReviewPayloadRow.review_id).subquery())
        query = (select(ReviewTaskRow.review_id, ReviewTaskRow.queue_group, ReviewPayloadRow.review_round,
                        ReviewPayloadRow.payload)
                 .join(latest, latest.c.review_id == ReviewTaskRow.review_id)
                 .join(ReviewPayloadRow, and_(ReviewPayloadRow.review_id == latest.c.review_id,
                                              ReviewPayloadRow.review_round == latest.c.review_round))
                 .where(ReviewTaskRow.status == "in_review").order_by(ReviewTaskRow.review_id))
        with self.read_session() as s:
            return [{"review_id": review_id, "queue_group": group, "review_round": review_round,
                     "payload": dict(payload)} for review_id, group, review_round, payload in s.execute(query)]

    def replace_queue_group(self, review_id: str, review_round: int, before: str | None, after: str) -> bool:
        """검토 건 하나의 queue_group을 조건부로 바꾼다(쓰기 트랜잭션 하나, CR-008 P21 건별 커밋). 아직 in_review이고, 읽은
        라운드보다 새 payload가 없고, 저장된 값이 before와 같을 때만 쓴다(그 사이 새 라운드는 record_payload가 이미 맞게 썼다)."""
        newer = select(ReviewPayloadRow.review_round).where(ReviewPayloadRow.review_id == review_id,
                                                            ReviewPayloadRow.review_round > review_round).exists()
        same = ReviewTaskRow.queue_group.is_(None) if before is None else ReviewTaskRow.queue_group == before
        stmt = (update(ReviewTaskRow)
                .where(ReviewTaskRow.review_id == review_id, ReviewTaskRow.status == "in_review", same, ~newer)
                .values(queue_group=after))
        with self.write_session() as s:
            return s.execute(stmt).rowcount == 1  # type: ignore[attr-defined, no-any-return]  # CursorResult


# ---------------------------------------------------------------- CR-004 대기열 SQL 조각

UNSUMMARIZED = "unsummarized"  # review_queue_counts의 키: queue_group이 비어 있는 건(migrate review-queue 전)
RECHECK = "recheck"  # review_queue_counts의 키: 재확인 표시가 있는 건
_QUEUE_ORDERS: dict[str, Callable[[Any], Any]] = {"oldest": lambda c: c.asc(), "newest": lambda c: c.desc()}


def _recheck_condition() -> ColumnElement[bool]:
    """재확인 조건(CR-004 D1·D2, 4.4절). 정의 문서이자 동등 테스트 기준은 review_queue.matches다.
    dedupe_family·dedupe_watermark가 null이면 비교가 거짓이라 표시하지 않는다(의도). review_id는 둘 다 NOT NULL."""
    return and_(NewPartEventRow.family_root == ReviewTaskRow.dedupe_family,
                NewPartEventRow.id > ReviewTaskRow.dedupe_watermark,
                NewPartEventRow.review_id != ReviewTaskRow.review_id,
                or_(ReviewTaskRow.dedupe_blocking_key.is_(None),
                    NewPartEventRow.blocking_key == ReviewTaskRow.dedupe_blocking_key))


def _effective_group() -> ColumnElement[Any]:
    """유효 묶음(CR-004 D12). 저장 묶음이 승인 가능 쪽이고 저장분이 있으면 pending_edits. 정의 문서는 review_queue.effective_group."""
    drafts = (select(DraftEditRow.prop_key).where(DraftEditRow.review_id == ReviewTaskRow.review_id)
              .correlate(ReviewTaskRow).exists())
    return case((and_(ReviewTaskRow.queue_group.in_(sorted(DRAFT_OVERRIDDEN_GROUPS)), drafts), PENDING_EDITS),
                else_=ReviewTaskRow.queue_group)


def _queue_filters(class_codes: Sequence[str] | None, supplier: str | None) -> list[ColumnElement[bool]]:
    filters: list[ColumnElement[bool]] = [ReviewTaskRow.status == "in_review"]
    if class_codes is not None:
        filters.append(ReviewTaskRow.class_code.in_(list(class_codes)))  # 빈 목록이면 0건
    if supplier is not None:
        filters.append(SourceDocRow.supplier == supplier)
    return filters


def _group_filter(groups: Collection[str] | None, include_unsummarized: bool) -> ColumnElement[bool]:
    unsummarized = ReviewTaskRow.queue_group.is_(None)
    if groups is None:
        return or_(unsummarized, ReviewTaskRow.queue_group.is_not(None)) if include_unsummarized \
            else ReviewTaskRow.queue_group.is_not(None)
    picked = _effective_group().in_(sorted(groups))
    return or_(picked, unsummarized) if include_unsummarized else picked


def _action_filters(since: str | None, until: str | None, reviewers: Collection[str] | None,
                    actions: Collection[str]) -> list[ColumnElement[bool]]:
    """결정 조회(KAN-130 S2)의 공통 조건. created_at은 UTC ISO 초 단위 문자열이라 같은 형식의 경계와 문자열로 비교한다."""
    filters: list[ColumnElement[bool]] = [ReviewActionRow.action.in_(sorted(actions))]  # 빈 컬렉션이면 0건
    if since is not None:
        filters.append(ReviewActionRow.created_at >= since)
    if until is not None:
        filters.append(ReviewActionRow.created_at < until)
    if reviewers is not None:
        filters.append(ReviewActionRow.reviewer.in_(sorted(reviewers)))
    return filters


def _mark_dedupe(task: ReviewTaskRow, dedupe: Mapping[str, Any]) -> None:
    """dedupe 범위 셋(CR-004 D3). 범위는 지금 값으로 덮고, 워터마크는 이번 실행에 dedupe가 돌았을 때만 올린다.
    돌지 않았으면(None) 저장된 값을 두고, 저장된 값도 없으면 0(그 범위의 모든 사건을 보수적으로 표시한다)."""
    task.dedupe_family, task.dedupe_blocking_key = dedupe["family_root"], dedupe["blocking_key"]
    watermark = dedupe.get("watermark")
    if watermark is not None:
        task.dedupe_watermark = int(watermark)
    elif task.dedupe_watermark is None:
        task.dedupe_watermark = 0


def _transition(s: Session, review_id: str, from_: Collection[TaskStatus], to: TaskStatus,
                fields: Mapping[str, Any]) -> bool:
    """조건부 상태 전이 한 문장(UPDATE … WHERE status IN …). 이긴 쪽만 True. write_session() 안에서만 부른다."""
    unknown = set(fields) - _TRANSITION_FIELDS
    if unknown:
        raise KeyError(f"transition_review_task로 쓸 수 없는 컬럼: {sorted(unknown)}")
    statuses = set(from_)
    if not statuses or not statuses <= _TASK_STATUSES or to not in _TASK_STATUSES:
        raise ValueError(f"알 수 없는 상태: {sorted(statuses)} → {to!r}")
    stmt = (update(ReviewTaskRow)
            .where(ReviewTaskRow.review_id == review_id, ReviewTaskRow.status.in_(sorted(statuses)))
            .values(status=to, updated_at=_now(), **fields))
    return s.execute(stmt).rowcount == 1  # type: ignore[attr-defined, no-any-return]  # CursorResult


class _PlanLost(Exception):
    """계획 쓰기에 졌다(조건이 맞지 않음). 쓰기 트랜잭션을 롤백하려고 던지고 바깥에서 False로 바꾼다. 밖으로 새지 않는다."""


def _claim_plan(s: Session, doc_id: str, plan: DocPlanRecord, awaiting: tuple[str, dict[str, Any]] | None) -> bool:
    """문서의 계획 열을 조건부로 쓴다(CR-012 record_plan·confirm_plan). awaiting이 None이면 plan_status가 비었을 때만,
    (결정자, 결정)이면 proposed일 때만 쓰고(plan_proposal.decision·plan_decided_by/at 포함) 이겼으면 True. 졌으면 아무것도 쓰지 않는다."""
    if plan["plan_method"] not in PLAN_METHODS:
        raise ValueError(f"알 수 없는 plan_method: {plan['plan_method']!r}")
    values: dict[str, Any] = {"plan_method": plan["plan_method"], "plan_version": plan["plan_version"],
                              "candidate_count": plan["candidate_count"], "plan_signals": plan["plan_signals"],
                              "supplier_part_no_withheld": plan["supplier_part_no_withheld"],
                              "plan_status": PLAN_CONFIRMED}
    if awaiting is None:
        waiting = SourceDocRow.plan_status.is_(None)
    else:
        decided_by, decision = awaiting
        current = s.execute(select(SourceDocRow.plan_status, SourceDocRow.plan_proposal)
                            .where(SourceDocRow.doc_id == doc_id)).first()
        if current is None or current.plan_status != PLAN_PROPOSED:
            return False
        waiting = SourceDocRow.plan_status == PLAN_PROPOSED
        values |= {"plan_proposal": {**(current.plan_proposal or {}), "decision": decision},
                   "plan_decided_by": decided_by, "plan_decided_at": _now()}
    return s.execute(update(SourceDocRow).where(SourceDocRow.doc_id == doc_id, waiting)
                     .values(**values)).rowcount == 1  # type: ignore[attr-defined, no-any-return]  # CursorResult


def _claim(s: Session, review_id: str, from_: Collection[TaskStatus]) -> None:
    """'처리 중' 진입(CR-008 P18)을 바깥 쓰기 트랜잭션 안에서 한다. 지면 다시 읽은 상태로 ReviewBusy(바깥 트랜잭션은 롤백된다)."""
    if not _transition(s, review_id, from_, "processing", {"failed_reason": None}):
        row = s.get(ReviewTaskRow, review_id, populate_existing=True)
        raise ReviewBusy(review_id, row.status if row else None)


def _duplicates(s: Session, number: InstrumentedAttribute[str], key: InstrumentedAttribute[str]) -> list[tuple[str, str]]:
    """같은 표시 번호(number)를 가진 행의 (번호, 키). 번호·키 순."""
    repeated = select(number).group_by(number).having(func.count() > 1)
    rows = s.execute(select(number, key).where(number.in_(repeated)).order_by(number, key)).all()
    return [(str(no), str(k)) for no, k in rows]


def _has_column(engine: Engine, table: str, column: str) -> bool:
    return column in {c["name"] for c in inspect(engine).get_columns(table)}  # 매번 새 Inspector(캐시 없이 다시 본다)


def _add_missing_columns(engine: Engine, writer: Engine) -> None:
    """이미 있는 파일에 없는 컬럼만 더한다(고정 DDL, 값은 null). 열마다 쓰기 트랜잭션 하나(BEGIN IMMEDIATE).
    다른 프로세스가 먼저 더했거나(SQLite duplicate column = OperationalError, PostgreSQL DuplicateColumn = ProgrammingError)
    잠금을 기다리다 실패하면(database is locked) 다시 살펴보고, 그래도 열이 없을 때만 원래 오류를 다시 던진다."""
    for table, column, ddl in _ADD_COLUMNS:
        if _has_column(engine, table, column):
            continue
        try:
            with writer.begin() as conn:
                conn.execute(text(ddl))
        except (OperationalError, ProgrammingError):  # PostgreSQL의 duplicate column은 ProgrammingError(CR-004 db R4)
            if not _has_column(engine, table, column):
                raise
            log.info("다른 연결이 먼저 %s.%s 열을 더했다", table, column)
    for ddl in _ADD_INDEXES:  # CR-006. IF NOT EXISTS라 새 DB·다른 프로세스가 먼저 만든 경우 건너뛴다
        with writer.begin() as conn:
            conn.execute(text(ddl))


def _ensure_unique_indexes(writer: Engine) -> None:
    """표시 번호 고유 인덱스(P20). 인덱스마다 쓰기 트랜잭션 하나에서 중복을 먼저 세고, 없을 때만 만든다(IF NOT EXISTS).
    중복이 있으면 만들지 않고 경고만 남긴다(시작은 계속한다). 다음 시작에서 다시 검사한다.
    만들다 실패해도(세고 만드는 사이 다른 연결이 중복을 넣음 = IntegrityError, 잠금 실패 = OperationalError) 같은 길이다:
    그 인덱스의 트랜잭션만 되돌리고 경고, 다음 인덱스로 간다(다음 시작에서 다시)."""
    for name, column, ddl in _UNIQUE_INDEXES:
        try:
            with writer.begin() as conn:
                repeated = conn.execute(select(column).group_by(column).having(func.count() > 1)).scalars().all()
                if repeated:
                    log.warning("%s 중복 %d건이라 고유 인덱스 %s를 만들지 않았다. registry reconcile 검사 11 참고",
                                column, len(repeated), name)
                    continue
                conn.execute(text(ddl))
        except (IntegrityError, OperationalError) as exc:
            log.warning("고유 인덱스 %s를 만들지 못했다(%s). 다음 시작에서 다시 시도한다. registry reconcile 검사 11 참고",
                        name, type(exc).__name__)
