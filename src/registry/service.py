"""run·resume·retry 본체와 review_payload 기록(PRD 10.7절). CLI와 웹 API의 실행기(api/runner.py)가 함께 쓴다.

그래프가 interrupt에서 멈추면 payload를 운영 DB에 남긴다. review 노드는 interrupt 앞에 쓰지 않으므로 이 일은 여기서 한다.
웹 업로드(A-01)와 CLI run은 원본을 보관소에 두고 문서를 기록한 뒤(register_upload, status=uploaded) 처리를 시작한다
(start_document, CR-006 H9). 경로를 받는 start_run은 gold·평가·테스트 전용이고 보관하지 않는다(storage_key null).
실행기는 on_node로 노드가 시작될 때마다 이름을 받아 처리 단계를 기록한다.

CR-012(한 문서 여러 부품): 시작(start_document·start_run·thread 없는 retry_run)은 그래프 앞에서 계획 단계(planning.plan_document)를
지난다. 여러 부품일 수 있는 문서는 분할 확인 대기(RunResult.plan_pending)로 끝나고 그래프를 돌리지 않는다. 확인(confirm_split)이
형제 검토 건을 만든다. 분할 확인이 필요한 문서도 split.auto_decision이 결정을 내면(애매함 없는 분할, 또는 애매하지만 규칙의 추천을 따른다)
계획 단계가 확인까지 자동으로 하고(plan_auto_confirmed) 그래프를 돌리지 않고 끝난다: 후보 1과 형제는 uploaded로 남아 자동 시작이 이어 처리한다. 평가 target이 쓰는 prepare_run은 계획을 지나지 않는다.

CR-004(재확인 표시): dedupe 노드가 시작되는 순간(tasks 모드 시작 이벤트, 노드 함수보다 먼저) 신규 품번 사건의 워터마크를 읽고,
interrupt에서 멈추면 payload와 한 트랜잭션에서 검토 대기 묶음·dedupe 범위·워터마크를 쓴다(D3, 6.2절).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from registry import lifecycle, review_queue, similarity
from registry.contracts import ReviewDecisionIn
from registry.context import RegistryContext, require
from registry.ids import new_ulid
from registry.jobs import LeaseLost
from registry.llm.client import prompt_hashes, prompt_versions
from registry.ontology.diff import bump_of
from registry.ontology.source import OntologySource, OntologyVersionNotFound
# 문서 계획 실행·분할 확인(CR-012)은 planning.py에 있다. 여기서 다시 내보낸다(API·CLI·gold가 service.* 로 부른다)
from registry.planning import Fence as Fence
from registry.planning import PlanPending as PlanPending
from registry.planning import SplitNotPending as SplitNotPending
from registry.planning import confirm_split as confirm_split
from registry.planning import plan_document as plan_document
from registry.planning import planned_input, source_path_of
from registry.proposals import synced
from registry.proposals.records import IN_FLIGHT_STATUSES, DecisionAudit, ProposalRecord, ProposalStore
from registry.sources.audit import SourceFindings, audit_sources, leftovers_of
from registry.sources.store import STREAM_CHUNK_BYTES, StoredSource, doc_key
from registry.stores.job_store import JobAudit, JobFindings
from registry.stores.plan_audit import PlanFindings, audit_doc_plans
from registry.stores.ops_repo import OpsRepo, ReviewTaskRecord, SourceDocRecord, TaskStatus
# ReviewBusy('처리 중' 진입에 짐, CR-008 P18)는 운영 DB 구현도 던지므로 stores/ops_repo.py에 있다. 여기서 다시 내보낸다
from registry.stores.ops_repo import ReviewBusy as ReviewBusy
from registry.stores.product_repo import ProductRepo
from registry.stores.registry_audit import (
    ProvenanceFindings, RegistryAudit, ReservationFindings, SupplyFindings, audit_provenance, audit_reservations,
    audit_supplies,
)
from registry.tracing import thread_location

log = logging.getLogger(__name__)

Graph = CompiledStateGraph[Any, Any, Any, Any]
OnNode = Callable[[str], None]  # 노드가 시작될 때 그 이름으로 불린다(실행기의 처리 단계 기록)
# 계획 단계(CR-012): _drive가 실패 기록 범위 안에서 부른다. 그래프 입력을 돌려주거나, 분할 확인 대기면 PlanPending을 돌려준다
Prepare = Callable[[RegistryContext, ReviewTaskRecord, Fence | None], dict[str, Any] | PlanPending]
DEDUPE_NODE = "dedupe"  # 이 노드가 시작될 때 워터마크를 읽는다(CR-004 D3). graph.py의 노드 이름


class RunAlreadyStarted(RuntimeError):
    """시작 가드: 체크포인터에 같은 thread가 이미 있다."""


class ReviewNotFound(LookupError):
    pass


class UnknownSupplier(ValueError):
    """협력사 코드가 협력사 목록(ProductRepo.list_suppliers)에 없다."""

    def __init__(self, supplier: str) -> None:
        super().__init__(f"협력사 코드 {supplier}가 목록에 없습니다")
        self.supplier = supplier


@dataclass(frozen=True)
class RunResult:
    review_id: str
    review_no: str
    status: str
    payload: dict[str, Any] | None  # interrupt에서 멈췄으면 그 payload
    state: dict[str, Any]
    plan_pending: bool = False  # 분할 확인 대기로 그래프를 돌리지 않고 끝났다(CR-012, 내부 값. 계약 아님). status는 uploaded
    # 계획 단계에서 분할안을 자동 확정하고(애매함 없는 분할, 또는 애매하지만 규칙의 추천대로 넘김) 그래프를 돌리지 않고 끝났다(11/09). plan_pending도 참이다(문서의 계획이 확정이다)
    plan_auto_confirmed: bool = False


def _thread(review_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": review_id}}


def run_config(ctx: RegistryContext, task: ReviewTaskRecord, supplier: str | None,
               ontology_version: str | None) -> RunnableConfig:
    """PRD 12절. resume은 별도 trace가 되므로 metadata.thread_id로 LangSmith Threads에서 한 검토 건을 모아 본다.

    run_id는 실행(최초 실행·재개·이어 실행) 한 번마다 새로 만든다. 노드가 LLM 호출 상한을 이 단위로 센다."""
    settings = require(ctx.settings, "settings")
    return {
        **_thread(task["review_id"]),
        "run_id": uuid.uuid4(),
        "run_name": f"registry:{task['doc_no']}",
        "tags": [settings.APP_ENV],
        "metadata": {
            "thread_id": task["review_id"], "review_no": task["review_no"], "doc_id": task["doc_id"],
            "supplier": supplier, "model": settings.LLM_MODEL, "prompt_versions": prompt_versions(),
            "prompt_hashes": prompt_hashes(),
            "ontology_version": ontology_version,
        },
    }


def langsmith_thread(ctx: RegistryContext, review_id: str) -> str:
    """LangSmith에서 이 검토 건을 찾는 위치(tracing.thread_location). 계획의 형제 검토 건도 같은 함수로 기록한다."""
    return thread_location(require(ctx.settings, "settings").LANGSMITH_PROJECT, review_id)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(STREAM_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _task(ops: OpsRepo, review_id: str) -> ReviewTaskRecord:
    task = ops.get_review_task(review_id)
    if task is None:
        raise ReviewNotFound(review_id)
    return task


def _stream(graph: Graph, ctx: RegistryContext, graph_input: Any, config: RunnableConfig,
            on_node: OnNode | None) -> dict[str, Any] | None:
    """그래프를 끝까지 돌리고 interrupt payload를 돌려준다(멈추지 않았으면 None).
    tasks 모드의 시작 이벤트(input이 있는 것)로 노드 시작을, updates 모드의 __interrupt__로 멈춤을 안다."""
    payload: dict[str, Any] | None = None
    for mode, chunk in graph.stream(graph_input, config, context=ctx, stream_mode=["updates", "tasks"]):
        if mode == "tasks" and on_node is not None and "input" in chunk:
            on_node(str(chunk["name"]))
        elif mode == "updates" and chunk.get("__interrupt__"):
            payload = dict(chunk["__interrupt__"][0].value)
    return payload


class _OwnStatuses:
    """운영 DB를 감싸 이 실행이 update_review_task로 마지막에 쓴 status 하나를 기억한다(CR-008 P19 '자기가 쥔 상태').
    stage_review(in_review)·review(rejected·needs_review)는 그래프 안에서 상태를 쓰고, 그 뒤에 노드가 죽을 수 있다.
    그때 지금 상태가 이 마지막 값이면 이 실행이 쥔 것이다(그 뒤에 다른 쪽이 바꿨으면 값이 달라 덮지 않는다).
    상태를 한 번 쓴 뒤의 processing은 이 실행의 것이 아니다(다른 요청·CLI가 그 상태에서 '처리 중' 진입을 이겼다).
    노드가 상태를 쓰는 OpsRepo 메서드는 update_review_task(status=…)와 record_registration(registered) 둘뿐이다
    (transition_review_task·claim_review는 부르지 않는다. tests/unit/test_claim_review.py의 정적 검사). 나머지 메서드는 그대로 넘긴다. Protocol 메서드를 하나씩 옮겨 적지 않는 것은
    다른 CR이 OpsRepo에 메서드를 더해도 노드가 AttributeError로 죽지 않게 하려는 것이고, 모든 Protocol 메서드가 안쪽 구현으로
    넘어가는지는 같은 테스트가 확인한다."""

    def __init__(self, inner: OpsRepo) -> None:
        self._inner = inner
        self.last: TaskStatus | None = None

    def update_review_task(self, review_id: str, **fields: Any) -> None:
        self._inner.update_review_task(review_id, **fields)
        if "status" in fields:  # 쓰기가 성공한 값만 기억한다
            self.last = fields["status"]

    def record_registration(self, review_id: str, *args: Any, **kwargs: Any) -> None:
        """등록 순서 7은 review_task를 registered로 쓴다. 나머지 인자는 그대로 넘긴다(다른 CR이 인자를 더해도 그대로 돈다)."""
        self._inner.record_registration(review_id, *args, **kwargs)
        self.last = "registered"

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    @property
    def held(self) -> set[TaskStatus]:
        """이 실행이 쥔 상태: 아직 상태를 쓰지 않았으면 processing(진입한 값), 썼으면 마지막으로 쓴 값 하나."""
        return {self.last} if self.last is not None else {"processing"}


def _record_failed(ops: OpsRepo, review_id: str, own: _OwnStatuses, exc: BaseException) -> None:
    """자기가 쥔 상태일 때만 failed(CR-008 P19). 다른 쪽(다른 작업·CLI)이 끝낸 상태(registered 등)는 덮지 않는다.
    기록 자체가 실패해도 원래 예외를 가리지 않는다(로그만 남긴다). 남은 processing은 registry retry --from-processing으로 잇는다."""
    try:
        ops.transition_review_task(review_id, from_=own.held, to="failed",
                                   failed_reason=f"{type(exc).__name__}: {exc}")
    except Exception:
        log.exception("실행 실패를 운영 DB에 쓰지 못함(원래 예외를 그대로 올린다): %s", review_id)


def dedupe_mark(ctx: RegistryContext, values: Mapping[str, Any], watermark: int | None) -> dict[str, Any]:
    """record_payload의 dedupe 인자(CR-004 D3, v2 25 D1). 범위는 기록할 때마다 지금 State로 다시 계산한다(dedupe 노드와
    같은 similarity.dedupe_scope). 추출 전(저신뢰 매핑 등 dedupe가 돌지 않는 상태)이면 범위가 없다(None으로 옛 범위를 지운다).
    watermark는 이번 실행에서 dedupe가 돌았으면 그 시작 때 읽은 값, 아니면 None(record_payload가 저장된 값을 둔다)."""
    scope = None
    version = values.get("ontology_version")
    if version and lifecycle.is_extracted(values):
        snapshot = require(ctx.ontology, "ontology").load(version)
        scope = similarity.dedupe_scope(snapshot, values.get("class_code"), values.get("normalized") or {})
    return {"family_root": scope.family_root if scope else None,
            "blocking_key": scope.blocking_key if scope else None, "watermark": watermark}


def _drive(graph: Graph, ctx: RegistryContext, review_id: str, graph_input: Any,
           on_node: OnNode | None = None, fence: Fence | None = None, *, prepare: Prepare | None = None) -> RunResult:
    """그래프를 돌리고 결과를 기록한다. 실행 준비부터 결과 기록까지의 모든 예외(KeyboardInterrupt 등 BaseException 포함)에서
    자기가 쥔 상태를 failed로 바꾼 뒤 그대로 올린다(processing이 남지 않게).
    prepare(CR-012 계획 단계)를 주면 그 안에서(실패 기록 범위, 감싸지 않은 ctx로) 먼저 부르고 그 결과를 그래프 입력으로 쓴다.
    PlanPending이면(분할 확인 대기) 그래프를 돌리지 않는다: 상태 전이는 record_proposal이 이미 했으므로 _record_result를 거치지
    않고, 이 실행이 쥔 상태를 uploaded로 맞춘다(own.last).
    fence(CR-009 G42)를 주면 노드 시작마다, payload·결과 기록 바로 앞에서, 실패 기록 바로 앞에서 부른다. LeaseLost는 실패가 아니라
    포기다: 아무것도 쓰지 않고 그대로 올린다. 다른 예외로 끝났더라도 실패 기록 앞의 fence가 LeaseLost를 내면 원래 예외는 로그에만
    남기고 LeaseLost를 올린다(임대를 잃은 작업자가 새 소유자의 processing을 failed로 덮지 않게)."""
    ops = require(ctx.ops, "ops")
    task = _task(ops, review_id)
    own = _OwnStatuses(ops)
    try:
        if prepare is not None:
            prepared = prepare(ctx, task, fence)  # record_plan·record_proposal은 감싸지 않은 ops로 쓴다(own은 이 실행의 전이만 안다)
            if isinstance(prepared, PlanPending):
                return _plan_pending(ops, own, task, prepared)
            graph_input = prepared
        return _drive_steps(graph, replace(ctx, ops=cast(OpsRepo, own)), own, task, graph_input, on_node, fence)
    except LeaseLost:
        raise
    except BaseException as exc:
        if fence is not None:
            try:
                fence()
            except LeaseLost:
                log.warning("임대를 잃은 뒤의 실행 예외라 실패를 쓰지 않고 포기한다(원래 예외 %s: %s): %s",
                            type(exc).__name__, exc, review_id)
                raise
        _record_failed(ops, review_id, own, exc)
        raise


def _plan_pending(ops: OpsRepo, own: _OwnStatuses, task: ReviewTaskRecord, pending: PlanPending) -> RunResult:
    """분할 확인 대기로 끝난 실행. 이 실행이 분할안을 기록했으면 record_proposal이 후보 1을 uploaded로 돌려놓았다. 이미 있던
    분할안을 읽은 것이면(pending.recorded가 false) 이 검토 건은 아직 processing이라 여기서 돌려놓는다(자기가 쥔 상태일 때만).
    기록한 쪽은 다시 쓰지 않는다: 그 사이 확인과 자동 시작이 후보 1을 다시 processing으로 가져갔을 수 있다."""
    if not pending.recorded:
        ops.transition_review_task(task["review_id"], from_={"processing"}, to="uploaded", current_stage=None)
    own.last = "uploaded"
    return RunResult(review_id=task["review_id"], review_no=task["review_no"], status="uploaded", payload=None, state={},
                     plan_pending=True, plan_auto_confirmed=pending.auto_confirmed)


def _drive_steps(graph: Graph, ctx: RegistryContext, own: _OwnStatuses, task: ReviewTaskRecord, graph_input: Any,
                 on_node: OnNode | None, fence: Fence | None = None) -> RunResult:
    """_drive의 본체. ctx.ops는 own(_OwnStatuses)이다. 결과 상태는 이 실행이 쥔 상태일 때만 쓴다(_record_result)."""
    ops, review_id = require(ctx.ops, "ops"), task["review_id"]
    check = fence or _no_fence
    known = {**(graph_input if isinstance(graph_input, dict) else {}), **graph.get_state(_thread(review_id)).values}
    version = known.get("ontology_version") or require(ctx.ontology, "ontology").current_version()
    config = run_config(ctx, task, known.get("supplier"), version)
    watermark: int | None = None

    def started(name: str) -> None:
        nonlocal watermark
        check()  # 노드를 시작하기 전에(G42 펜스 지점)
        if name == DEDUPE_NODE:  # dedupe가 후보를 조회하기 전에 읽는다(6.2 (a)). 한 실행에서 여러 번 돌면 마지막 값
            watermark = ops.new_part_watermark()
        if on_node is not None:
            on_node(name)

    payload = _stream(graph, ctx, graph_input, config, started)
    values = dict(graph.get_state(_thread(review_id)).values)
    if payload is not None:
        check()
        ops.record_payload(review_id, payload["review_round"], payload, queue_group=review_queue.group_of(payload),
                           dedupe=dedupe_mark(ctx, values, watermark))
    status = values.get("status", task["status"])
    check()
    _record_result(own, review_id, status, values)
    return RunResult(review_id=review_id, review_no=task["review_no"], status=status, payload=payload, state=values)


def _no_fence() -> None:
    """펜스가 없는 실행(CLI·평가·테스트, 메모리 큐)."""


def _record_result(own: _OwnStatuses, review_id: str, status: TaskStatus, values: Mapping[str, Any]) -> None:
    """결과 상태를 이 실행이 쥔 상태(own.held)일 때만 쓴다(CR-008 P19). 예: 그래프가 interrupt에서 멈춰 payload를 기록한 뒤
    결과를 쓰기 전에 CLI resume·웹 재개가 in_review → processing 진입을 이겼으면, 무조건 쓰기는 그 processing을 in_review로
    되돌린다. 졌으면 결과 값은 쓰지 않고(다른 쪽이 이미 이어 간다) 로그만 남긴다. 그래프 결과(체크포인트·payload)는 그대로다.
    stage_review가 in_review를 쓴 뒤 payload를 기록하기 전(그래프가 아직 멈추지 않음)에는 어느 쪽도 진입하지 못한다:
    CLI resume은 claim_resume이 '이번 라운드 payload가 기록되고 그 라운드 결정이 없음'(paused_round)을 보고(B2-FIX R1), 웹 재개도
    같은 paused_round를 진입 앞과 진입 뒤에 본다(requests.resume·_confirm_paused. 직전 라운드를 CLI가 결정했으면 api_action이
    없어 payload 라운드·action_id 검사만으로는 막지 못한다). 그래서 진입이 이기는 틈은 payload 기록과 이 결과 쓰기 사이뿐이다."""
    if own.transition_review_task(review_id, from_=own.held, to=status, **result_fields(status, values)):
        own.last = status
        return
    task = own.get_review_task(review_id)
    log.warning("실행 결과 상태를 쓰지 않음(다른 쪽이 이미 이어 감, 지금 %s, 결과 %s): %s",
                task["status"] if task else None, status, review_id)


def result_fields(status: TaskStatus, values: Mapping[str, Any]) -> dict[str, Any]:
    """결과 상태와 함께 쓰는 review_task 필드(_record_result·settle_paused가 같이 쓴다)."""
    return {"review_round": values.get("review_round", 0), "class_code": values.get("class_code"),
            "ontology_version": values.get("ontology_version"),
            "part_no": values.get("part_no") if status == "registered" else None, "failed_reason": None}


def settle_paused(graph: Graph, ctx: RegistryContext, review_id: str, *, fence: Fence | None = None) -> bool:
    """회수된 start·retry 작업인데 그래프가 이미 review interrupt에서 멈춰 있다(job_recovery.plan의 settle, B3-FIX-B).
    그래프를 다시 돌리지 않는다. 실행기가 JobQueue.enter_recovered로 이 검토 건을 processing으로 진입한 **뒤에만** 부른다
    (그 진입이 펜스·'나중에 넣은 살아 있는 작업 없음'·'다른 진행 중 api_action 없음'을 한 쓰기 세션에서 봤으므로 이 processing은
    이 작업의 것이다. CLI는 작업 행을 넘겨받아야 들어오고 웹 재개는 in_review에서만 들어온다, b3-fc).
    _drive_steps의 두 기록을 같은 순서로 채운다: ① 그 라운드 payload가 운영 DB에 없으면 체크포인트의 interrupt 값으로
    record_payload(같은 queue_group·dedupe 인자, 워터마크는 None: 저장된 값을 둔다) ② 결과 필드와 함께 processing → in_review
    조건부 전이(25 B3-FIX-B 확인 D1: 다시 처리(retry)는 넣을 때 failed → processing을 잡으므로 in_review만 맞추면 자기
    processing이 남았다). 각 쓰기 앞에 fence. 멈춘 State가 in_review가 아니면 RuntimeError(실행기가 실패로 기록한다).
    작업 스레드에서만 부른다(체크포인터를 읽는다). payload를 채웠으면 True."""
    ops = require(ctx.ops, "ops")
    check = fence or _no_fence
    snapshot = graph.get_state(_thread(review_id))
    if not snapshot.interrupts:
        raise RuntimeError(f"settle_paused는 interrupt에서 멈춘 thread에만 부른다: {review_id}")
    payload = dict(snapshot.interrupts[0].value)
    values = dict(snapshot.values)
    status: TaskStatus = values.get("status", "in_review")
    if status != "in_review":  # review interrupt에서 멈춘 State는 늘 in_review다(stage_review)
        raise RuntimeError(f"멈춘 thread의 상태가 in_review가 아니다({status}): {review_id}")
    recorded = ops.current_payload(review_id)
    wrote = False
    if recorded is None or recorded["review_round"] < payload["review_round"]:
        check()
        ops.record_payload(review_id, payload["review_round"], payload, queue_group=review_queue.group_of(payload),
                           dedupe=dedupe_mark(ctx, values, None))
        wrote = True
    check()
    if not ops.transition_review_task(review_id, from_={"processing"}, to=status, **result_fields(status, values)):
        log.warning("회수한 작업의 processing을 검토 대기로 되돌리지 못함(이미 다른 상태): %s", review_id)
    return wrote


def start_run(graph: Graph, ctx: RegistryContext, source_path: str | Path, *, supplier: str | None = None,
              supplier_part_no: str | None = None, review_id: str | None = None) -> RunResult:
    """review_id·doc_id(ULID)와 표시 번호를 발급하고 source_doc·review_task(processing)를 기록한 뒤 그래프를 시작한다.
    start_document와 같이 계획 단계(CR-012)를 지난다. 확인 대기 문서면 RunResult.plan_pending으로 끝난다(gold·테스트)."""
    review_id, graph_input = prepare_run(graph, ctx, source_path, supplier=supplier, supplier_part_no=supplier_part_no,
                                         review_id=review_id)
    return _drive(graph, ctx, review_id, graph_input, prepare=_planned(graph_input))


def _has_thread(graph: Graph, review_id: str) -> bool:
    """체크포인터에 이 검토 건의 thread가 있는가. 작업 스레드·CLI에서만 부른다(API 요청 스레드는 체크포인터를 읽지 않는다)."""
    if graph.checkpointer is None:
        raise RuntimeError("체크포인터 없이 compile한 그래프로는 실행하지 않는다")
    return graph.checkpointer.get_tuple(_thread(review_id)) is not None


def _start_guard(graph: Graph, review_id: str) -> None:
    if _has_thread(graph, review_id):
        raise RunAlreadyStarted(f"체크포인터에 thread {review_id}가 이미 있다")


def check_supplier(ctx: RegistryContext, supplier: str | None) -> str | None:
    """업로드 입력의 협력사 코드. 빈 값은 None, 목록에 없으면 UnknownSupplier. 웹 업로드(A-01, 422)와 CLI run이 같이 쓴다."""
    if not supplier:
        return None
    if supplier not in {s["code"] for s in require(ctx.products, "products").list_suppliers()}:
        raise UnknownSupplier(supplier)
    return supplier


def register_document(ctx: RegistryContext, source_path: str | Path, *, filename: str | None = None,
                      supplier: str | None = None, supplier_part_no: str | None = None,
                      status: TaskStatus = "processing", review_id: str | None = None,
                      doc_id: str | None = None, stored: StoredSource | None = None,
                      batch_id: str | None = None, relative_path: str | None = None) -> tuple[str, str]:
    """review_id·doc_id(ULID)와 표시 번호를 발급하고 source_doc·review_task를 기록한다. (review_id, doc_id).
    start_run(gold·평가·테스트)은 processing, 업로드(register_upload)는 uploaded로 기록한다. filename은 표시용 원래 이름
    (없으면 파일 이름). stored를 주면(CR-006) 파일을 다시 읽지 않고 그 해시·크기와 storage_key를 기록한다."""
    ops = require(ctx.ops, "ops")
    path = Path(source_path)
    review_id = review_id or new_ulid()
    doc_id = doc_id or new_ulid()  # 업로드는 원본을 {doc_id}.{확장자} 키로 먼저 보관하므로 doc_id를 넘긴다
    doc_no = ops.next_display_no("doc")
    review_no = ops.next_display_no("rv")
    sha256, size = (stored.sha256, stored.size_bytes) if stored else (sha256_of(path), path.stat().st_size)
    ops.add_source_doc(doc_id=doc_id, doc_no=doc_no, filename=filename or path.name, path=str(path),
                       sha256=sha256, size_bytes=size, supplier=supplier, supplier_part_no=supplier_part_no,
                       storage_key=stored.key if stored else None, batch_id=batch_id, relative_path=relative_path)
    ops.create_review_task(review_id=review_id, review_no=review_no, doc_id=doc_id, status=status)
    ops.update_review_task(review_id, langsmith_thread=langsmith_thread(ctx, review_id))
    return review_id, doc_id


def register_upload(ctx: RegistryContext, data: bytes, *, ext: str, filename: str, supplier: str | None,
                    supplier_part_no: str | None, status: TaskStatus, batch_id: str | None = None,
                    relative_path: str | None = None) -> tuple[str, str]:
    """업로드 원본 보관 + 문서 기록(CR-006 H9). doc_id 발급 → 보관소 put(doc_key(doc_id, ext)) → register_document(local_path,
    stored=...). A-01·묶음 업로드·CLI run이 함께 쓴다. 검사(uploads.policy)는 부르는 쪽이 먼저 한다. (review_id, doc_id).
    파일을 먼저 쓰고 행을 나중에 쓴다: 중간에 멈추면 '행 없는 파일'(reconcile 10c)은 생겨도 '파일 없는 행'은 생기지 않는다."""
    sources = require(ctx.sources, "sources")
    doc_id = new_ulid()
    stored = sources.put(doc_key(doc_id, ext), data)
    return register_document(ctx, sources.local_path(stored.key), filename=filename, supplier=supplier,
                             supplier_part_no=supplier_part_no, status=status, doc_id=doc_id, stored=stored,
                             batch_id=batch_id, relative_path=relative_path)


def _planned(base: dict[str, Any]) -> Prepare:
    """계획 단계(CR-012 M2): 문서를 계획하고(plan_document) 확정된 계획으로 그래프 입력을 만든다(planned_input). 확인 대기면
    PlanPending. start_document·retry_run(thread 없음)·start_run이 _drive에 넘긴다. prepare_run(평가 target)은 거치지 않는다."""

    def prepare(ctx: RegistryContext, task: ReviewTaskRecord, fence: Fence | None) -> dict[str, Any] | PlanPending:
        planned = plan_document(ctx, task, fence)
        return planned if isinstance(planned, PlanPending) else planned_input(ctx, base)

    return prepare


def _graph_input(review_id: str, doc_id: str, source_path: str, supplier: str | None,
                 supplier_part_no: str | None) -> dict[str, Any]:
    return {"review_id": review_id, "doc_id": doc_id, "source_path": source_path, "supplier": supplier,
            "supplier_part_no": supplier_part_no, "status": "processing", "review_round": 0, "retry_count": 0}


def prepare_run(graph: Graph, ctx: RegistryContext, source_path: str | Path, *, supplier: str | None = None,
                supplier_part_no: str | None = None, review_id: str | None = None) -> tuple[str, dict[str, Any]]:
    """start_run의 앞부분(시작 가드, id 발급, source_doc·review_task 기록). 그래프 입력을 돌려준다(평가 target도 쓴다).
    계획 단계(CR-012)는 지나지 않는다: 평가 데이터셋에는 다중 후보 문서가 없다(4.9절)."""
    review_id = review_id or new_ulid()
    _start_guard(graph, review_id)
    review_id, doc_id = register_document(ctx, source_path, supplier=supplier, supplier_part_no=supplier_part_no,
                                          review_id=review_id)
    return review_id, _graph_input(review_id, doc_id, str(Path(source_path)), supplier, supplier_part_no)


def start_document(graph: Graph, ctx: RegistryContext, review_id: str, *, on_node: OnNode | None = None,
                   fence: Fence | None = None) -> RunResult:
    """처리 시작(웹 A-02, CLI run): 업로드로 기록해 둔 문서(source_doc)로 그래프를 시작한다. 진입은 _enter(uploaded → processing).
    그래프 입력 source_path는 보관 원본(storage_key)의 로컬 경로이고, 보관하지 않은 행만 path를 쓴다(source_path_of).
    계획 단계(CR-012)는 _drive 안에서 한다: 여러 부품일 수 있는 문서는 분할 확인 대기(RunResult.plan_pending)로 끝나고 그래프를
    돌리지 않는다."""
    _start_guard(graph, review_id)
    graph_input = _document_input(ctx, review_id)  # 상태를 바꾸기 전에(보관소가 없으면 여기서 실패한다)
    _enter(ctx, review_id, {"uploaded"})
    return _drive(graph, ctx, review_id, graph_input, on_node, fence, prepare=_planned(graph_input))


def _document_input(ctx: RegistryContext, review_id: str) -> dict[str, Any]:
    """처음부터 시작하는 기본 그래프 입력(계획 전). 운영 DB에 기록해 둔 문서(source_doc)에서만 만든다(start_document·retry_run).
    확정된 계획의 후보 열은 계획 단계(_planned)가 더한다."""
    ops = require(ctx.ops, "ops")
    task = _task(ops, review_id)
    doc = ops.get_source_doc(task["doc_id"])
    if doc is None:
        raise ReviewNotFound(f"검토 건 {review_id}의 문서 {task['doc_id']}가 운영 DB에 없다")
    return _graph_input(review_id, doc["doc_id"], source_path_of(ctx, doc), doc["supplier"], doc["supplier_part_no"])


def resolve(ctx: RegistryContext, review_id_or_no: str) -> str:
    review_id = require(ctx.ops, "ops").resolve_review_id(review_id_or_no)
    if review_id is None:
        raise ReviewNotFound(review_id_or_no)
    return review_id


def claim_review(ctx: RegistryContext, review_id: str, *, from_: Collection[TaskStatus]) -> None:
    """'처리 중' 진입(CR-008 P18). 지금 상태가 from_ 중 하나일 때만 processing으로 바꾼다(운영 DB 조건부 전이라 요청·프로세스
    사이에서 하나만 이긴다). 지면 다시 읽은 상태로 ReviewBusy. A-02(requests.process)와 CLI resume·retry가 부른다.
    웹 재개(A-06·A-07·A-12·A-13)는 작업 행과 한 트랜잭션이어야 해서 OpsRepo.create_action(claim=…)으로 같은 전이를 한다."""
    ops = require(ctx.ops, "ops")
    if not ops.transition_review_task(review_id, from_=from_, to="processing", failed_reason=None):
        task = ops.get_review_task(review_id)
        raise ReviewBusy(review_id, task["status"] if task else None)


def _enter(ctx: RegistryContext, review_id: str, from_: Collection[TaskStatus]) -> None:
    """실행 함수의 진입. claim_review로 진입한 쪽(웹 실행기, CLI)은 이미 processing이라 이 전이는 지고 그대로 돈다.
    진입하지 않고 바로 부르는 쪽(평가·테스트)은 여기서 processing에 들어간다(실패를 _drive의 조건부 전이로 남기려면).
    어느 경우에도 상태를 무조건 덮지 않는다(8.4절 규칙 6). 거부(진입 배제)는 claim_review가 한다."""
    require(ctx.ops, "ops").transition_review_task(review_id, from_=from_, to="processing", failed_reason=None)


# 재개 실행이 processing으로 들어가는 상태. lifecycle 한 곳의 값을 쓴다(B2-FIX S1, cli·requests도 같은 상수).
# 다른 상태면 들어가지 않고 그래프가 판정한다
RESUME_FROM = lifecycle.RESUME_FROM


class ReviewNotPaused(ReviewBusy):
    """CLI resume의 진입(claim_resume)에 졌다: 검토 대기(in_review)지만 그래프가 아직 이번 라운드의 interrupt에서 멈추지
    않았다(stage_review가 상태를 쓴 뒤 payload를 기록하기 전). ReviewBusy라서 진입에 진 다른 경우와 같이 처리할 수 있다."""


def paused_round(ops: OpsRepo, review_id: str) -> int | None:
    """그래프가 멈춰 결정을 기다리는 라운드. 최신 payload의 라운드 R에 결정(review_action)이 아직 없으면 R, 아니면 None.
    payload는 그래프가 interrupt에서 멈춘 뒤에만 기록되고(_drive_steps), 라운드 R의 결정은 재개된 review 노드가 다음 라운드의
    stage_review(in_review)보다 먼저 쓴다. 그래서 다음 라운드를 처리하는 동안에는 '최신 payload R + 결정 R 있음'이라 None이다."""
    payload = ops.current_payload(review_id)
    if payload is None:
        return None
    rnd = int(payload["review_round"])
    if any(a["review_round"] == rnd for a in ops.list_review_actions(review_id)):
        return None
    return rnd


Claim = Callable[[Collection[TaskStatus]], None]  # '처리 중' 진입 하나(from_ → processing, 지면 ReviewBusy)


def claim_resume(ctx: RegistryContext, review_id: str, *, claim: Claim | None = None) -> None:
    """CLI resume의 '처리 중' 진입(B2-FIX R1). claim_review(RESUME_FROM)에 '이번 라운드 payload가 기록됨(paused_round)'을 더한다.
    stage_review는 interrupt 체크포인트 전에 in_review를 쓰므로 상태만 보면 그래프가 아직 도는 중에 재개 값이 들어갈 수 있다.

    순서: 검토 대기인데 멈추지 않았으면 쓰지 않고 ReviewNotPaused → claim(기본 claim_review, 진 쪽은 ReviewBusy) → 다시 확인. 확인과
    진입 사이에 다른 쪽이 이 라운드를 재개하고 다음 라운드의 in_review까지 썼으면, 진입을 processing → in_review로 되돌리고
    ReviewNotPaused(작업 없는 processing을 남기지 않는다). 노드는 바꾸지 않는다. 웹 재개도 같은 순서다(requests.resume).
    claim은 조립 지점(CLI)이 고른다: 영속 작업 큐면 job_store.supersede_for_cli(같은 검토 건의 작업 행 확인·넘겨받기와 같은 쓰기
    세션의 진입, B3-FIX-B)다."""
    ops = require(ctx.ops, "ops")
    task = _task(ops, review_id)
    if task["status"] in RESUME_FROM and paused_round(ops, review_id) is None:
        raise ReviewNotPaused(review_id, task["status"])
    if claim is None:
        claim_review(ctx, review_id, from_=RESUME_FROM)
    else:
        claim(RESUME_FROM)
    if paused_round(ops, review_id) is None:
        ops.transition_review_task(review_id, from_={"processing"}, to="in_review")
        raise ReviewNotPaused(review_id, "in_review")


def resume_run(graph: Graph, ctx: RegistryContext, review_id_or_no: str, decision: Mapping[str, Any], *,
               on_node: OnNode | None = None, fence: Fence | None = None) -> RunResult:
    """재개 값은 계약(ReviewDecisionIn) 형식으로 먼저 거른다. 라운드·허용 조치 검사는 그래프(apply_decision)가 한다."""
    ReviewDecisionIn.model_validate(decision)
    review_id = resolve(ctx, review_id_or_no)
    _enter(ctx, review_id, RESUME_FROM)
    return _drive(graph, ctx, review_id, Command(resume=dict(decision)), on_node, fence)


def retry_run(graph: Graph, ctx: RegistryContext, review_id_or_no: str, *, on_node: OnNode | None = None,
              fence: Fence | None = None) -> RunResult:
    """같은 thread를 입력 없이 다시 실행해 실패한 노드부터 잇는다. 진입은 _enter(failed → processing).
    체크포인터에 thread가 없으면(그래프의 첫 체크포인트 전에 실패했거나 처리 시작이 그래프를 시작하기 전에 사라졌다) 이을 노드가
    없으므로 처리 시작과 같은 입력(_document_input)으로 처음부터 돈다. 입력 없는 실행은 빈 thread에서 EmptyInputError로 끝나
    다시 처리로는 영영 복구되지 않는다. 회수된 retry 작업(job_recovery.plan: thread가 없어도 retry)도 이 길로 시작한다."""
    review_id = resolve(ctx, review_id_or_no)
    graph_input = None if _has_thread(graph, review_id) else _document_input(ctx, review_id)
    _enter(ctx, review_id, {"failed"})
    # thread가 없으면 처음부터 도는 것이라 계획 단계를 지난다(계획 전에 실패했으면 다시 계획한다. 확정된 계획이 있으면 그것을 읽는다)
    prepare = _planned(graph_input) if graph_input is not None else None
    return _drive(graph, ctx, review_id, graph_input, on_node, fence, prepare=prepare)


@dataclass(frozen=True)
class ProposalFindings:
    """검사 9(CR-003): 제안 상태와 현재 온톨로지 버전의 어긋남. 행은 {proposal_id, review_id, status, target_version, new_codes}."""

    synced_not_marked: list[dict[str, Any]] = field(default_factory=list)  # approved인데 새 코드가 이미 현재에 다 있다(--apply)
    in_flight: list[dict[str, Any]] = field(default_factory=list)  # queued·running(보고만)
    stale_approved: list[dict[str, Any]] = field(default_factory=list)  # approved, 현재가 목표 버전보다 높은데 코드가 없다(보고만)
    conflicts: list[dict[str, Any]] = field(default_factory=list)  # new_codes가 서로 겹치는 approved(보고만, 자동 표시 안 함)

    @property
    def count(self) -> int:
        return len(self.synced_not_marked) + len(self.in_flight) + len(self.stale_approved) + len(self.conflicts)


def _proposal_row(record: ProposalRecord) -> dict[str, Any]:
    return {"proposal_id": record.proposal_id, "review_id": record.review_id, "status": record.status,
            "target_version": record.target_version, "new_codes": list(record.new_codes)}


def audit_proposals(store: ProposalStore, ctx: RegistryContext) -> ProposalFindings:
    """검사 9. 현재 버전이 없으면(sync 전) 판정할 수 없어 빈 결과다."""
    ontology = require(ctx.ontology, "ontology")
    try:
        current = ontology.load(ontology.current_version())
    except OntologyVersionNotFound:
        return ProposalFindings()
    codes = synced.current_codes(current)  # type: ignore[arg-type]  # 운영 구현은 CompiledOntology
    approved = store.list({"approved"})
    marked = {r.proposal_id for r in synced.applied_candidates(approved, codes)}  # 충돌은 빠져 있다
    conflicts = synced.approved_conflicts(approved)
    stale = [r for r in approved if r.proposal_id not in marked and r.target_version
             and bump_of(r.target_version, current.version) in ("patch", "minor", "major")]
    return ProposalFindings(
        synced_not_marked=[_proposal_row(r) for r in approved if r.proposal_id in marked],
        in_flight=[_proposal_row(r) for r in store.list(set(IN_FLIGHT_STATUSES))],
        stale_approved=[_proposal_row(r) for r in stale],
        conflicts=[_proposal_row(r) for r in conflicts])


# 검사 12(B2-FIX): processing 검토 건을 훑는 쪽 크기, 진행 중으로 보는 웹 재개 작업(api_action) 상태
PROCESSING_SCAN_PAGE = 200
IN_FLIGHT_ACTIONS: frozenset[str] = frozenset({"queued", "running"})


def audit_processing(ops: OpsRepo, jobs: JobAudit | None = None) -> list[dict[str, Any]]:
    """검사 12(B2-FIX, 보고만). 행은 {review_id, review_no, current_stage, updated_at}.
    - 메모리 큐(jobs=None): processing인데 진행 중인 웹 재개 작업(api_action queued·running)이 없는 검토 건. 대기열은 서버
      메모리라 이 프로세스에서 보이지 않으므로, 서버·CLI가 지금 돌리는 처리 시작·다시 처리(작업 행이 없는 작업)도 여기 나온다
    - 영속 큐(jobs, CR-009 G27 ①): processing인데 살아 있는 작업 행(job_store.is_live: queued 또는 running)이 없는 검토 건 하나로
      판정한다(api_action이 queued여도 살아 있다는 증거가 아니다: 넣기 두 커밋 사이의 틈, G22). CLI가 쥔 processing도 나온다(F7)
    서버를 다시 시작해도 processing을 일괄 정리하지 않는다(CLI가 쥔 processing과 구별할 수 없다)."""
    found: list[dict[str, Any]] = []
    page = 1
    while True:
        tasks, total = ops.list_documents(status="processing", page=page, size=PROCESSING_SCAN_PAGE)
        live = jobs.live_reviews([t["review_id"] for t in tasks]) if jobs is not None else set()
        for task in tasks:
            if jobs is not None:
                if task["review_id"] in live:
                    continue
            elif (action := ops.latest_action(task["review_id"])) is not None and action["status"] in IN_FLIGHT_ACTIONS:
                continue
            found.append({"review_id": task["review_id"], "review_no": task["review_no"],
                          "current_stage": task["current_stage"], "updated_at": task["updated_at"]})
        if not tasks or page * PROCESSING_SCAN_PAGE >= total:
            return found
        page += 1


EMPTY_DECISION_AUDIT = DecisionAudit(problems=(), waiting_total=0, waiting=(), other_digest_version=0)


@dataclass(frozen=True)
class ReconcileReport:
    mismatched: list[dict[str, Any]]  # Neo4j에는 등록됐는데 운영 DB 검토 건이 registered가 아님(등록 순서 7 누락)
    unknown: list[dict[str, Any]]  # 이 운영 DB에 검토 건이 없음(운영 DB를 새로 만들었거나 다른 DB의 건)
    applied: list[str]  # --apply로 7을 다시 기록한 review_id
    reservations: ReservationFindings = field(default_factory=ReservationFindings)  # 예약 검사 1~5(CR-001 7절)
    voided: list[dict[str, Any]] = field(default_factory=list)  # --apply로 폐기한 예약(T8) [{review_id, part_no, reason}]
    provenance: ProvenanceFindings = field(default_factory=ProvenanceFindings)  # 출처 검사 6·7·8(CR-002 D15)
    proposals: ProposalFindings = field(default_factory=ProposalFindings)  # 검사 9(CR-003)
    marked_applied: list[str] = field(default_factory=list)  # --apply로 approved → applied로 바꾼 proposal_id
    # 검사 11(BUG-004, CR-008 P20): 같은 표시 번호를 가진 행. OpsRepo.duplicate_display_numbers() 그대로(보고만)
    display_numbers: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    sources: SourceFindings = field(default_factory=SourceFindings)  # 검사 10(CR-006): 원본 보관(보고만)
    # 검사 12(B2-FIX): processing인데 진행 중인 웹 재개 작업이 없는 검토 건(audit_processing, 보고만)
    idle_processing: list[dict[str, Any]] = field(default_factory=list)
    # 검사 14(CR-010 X9): 웹 판단 기록. problems(①②③·orphan)는 어긋남 수에, accepted 대기(④)는 정보다(보고만)
    proposal_decisions: DecisionAudit = field(default_factory=lambda: EMPTY_DECISION_AUDIT)
    # 검사 13(CR-009 G27 ②): 작업 큐(영속 큐일 때만, 메모리 큐면 None). count는 어긋남 수에, queued 수·상한 실패 총수는 정보다
    jobs: JobFindings | None = None
    # 검사 15(CR-012 4.6절): 문서 계획. count(어긋남)는 problems에 들어가고, 확인을 잊은 문서 목록(15e)은 알림이라 세지 않는다
    doc_plans: PlanFindings = field(default_factory=PlanFindings)
    # 검사 16(KAN-supplier-price): 협력사 단가 SUPPLIES의 출처(review_id)가 없거나 이 운영 DB에 없음(보고만)
    supplies: SupplyFindings = field(default_factory=SupplyFindings)

    @property
    def duplicate_numbers(self) -> int:
        """검사 11: 두 행 이상이 같이 가진 표시 번호의 수(review_no·doc_no 합)."""
        return sum(len({row["no"] for row in rows}) for rows in self.display_numbers.values())

    @property
    def problems(self) -> int:
        """보고할 어긋남 수(등록 기록 누락 + 예약 검사 1~5 + 출처 검사 6·7·8 + 제안 검사 9 + 원본 보관 검사 10
        + 표시 번호 검사 11 + 작업 없는 processing 검사 12 + 작업 큐 검사 13 + 웹 판단 기록 검사 14 + 문서 계획 검사 15의 어긋남
        + 협력사 단가 검사 16).
        다른 운영 DB의 건(unknown), 검사 13의 queued 수·상한 실패 총수, 검사 14의 accepted 대기, 검사 15e의 오래된 확인 대기
        (정보)는 세지 않는다."""
        return (len(self.mismatched) + self.reservations.count + self.provenance.count + self.proposals.count
                + self.sources.count + self.duplicate_numbers + len(self.idle_processing)
                + (self.jobs.count if self.jobs is not None else 0) + len(self.proposal_decisions.problems)
                + self.doc_plans.count + self.supplies.count)


def reconcile(graph: Graph, ctx: RegistryContext, *, audit: RegistryAudit, proposals: ProposalStore,
              apply: bool = False, now: datetime | None = None, verify_sources: bool = False,
              jobs: JobAudit | None = None) -> ReconcileReport:
    """저장소를 넘나들며 어긋난 상태를 찾는다(PRD 11절, CR-001 7절, CR-002 D15).
    이전 데이터가 있으면 먼저 ops_commands.MIGRATE_ORDER의 이전 명령들(reservations → parts → review-payloads →
    review-queue)을 돌린다.

    - 등록 기록: 검토 건이 만든 :Part(record_origin=review)와 운영 DB 검토 건. --apply면 등록 순서 7을 다시 기록한다(멱등)
    - 예약 검사 1~5(stores.registry_audit). --apply는 1만 고친다(T8: 종료된 검토 건의 active 예약을 폐기). 나머지는 보고만 한다
    - 출처 검사 6·7·8(stores.registry_audit.audit_provenance). 보고만 한다
    - 제안 검사 9(CR-003): --apply는 approved이면서 현재 스냅샷에 새 코드가 모두 있는 제안을 applied로 바꾼다(sync 뒤 표시가
      실패했을 때. mark-synced와 같은 판정 synced.applied_candidates). queued·running, 목표 버전보다 현재가 높은데 코드가 없는
      approved, new_codes가 서로 겹치는 approved(충돌. mark-synced와 --apply 모두 자동으로 표시하지 않는다)는 보고만 한다
    - 표시 번호 검사 11(BUG-004, CR-008 P20): 같은 rv-·doc- 번호를 가진 검토 건·문서. 보고만 한다(키는 ULID라 데이터는
      그대로이고 번호 정리는 사람이 한다. 중복이 남아 있으면 운영 DB가 고유 인덱스를 만들지 않는다)
    - 원본 보관 검사 10(CR-006 H38, sources.audit): 10a 파일 없음, 10b 크기 다름(verify_sources면 10b' 해시까지), 10c 보관소에만
      있는 파일·남은 임시 파일, 10d 보관하지 않은 문서, 10e 등록 중으로 남은 묶음. 모두 보고만 한다(--apply도 고치지 않는다).
      보관소(ctx.sources)가 없으면 require가 실패한다(None 분기 없음)
    - 검사 12(B2-FIX): processing인데 진행 중인 작업이 없는 검토 건(audit_processing. 영속 큐면 '살아 있는 작업 행 없음' 하나).
      보고만 한다. 복구는 사람이 서버·CLI가 그 건을 돌리지 않음을 확인한 뒤 registry retry --from-processing으로 한다
    - 검사 13(CR-009 G27 ②, 영속 큐 jobs가 있을 때만): 임대가 끝난 running, 상한 실패 작업의 정리 누락, 작업 행 없는 진행 중
      제안·api_action, queued 수. 보고만 한다(--apply도 고치지 않는다. 서버가 켜지면 회수·시작 정리가 한다)
    - 검사 15(CR-012 4.6절, stores.plan_audit): 문서 계획. 확정 문서의 검토 건 수·후보 번호·후보 블록 열, 확인 대기 문서의 모양과
      split.confirm_stale_days를 넘은 확인 대기(15e, 알림). 보고만 한다(--apply도 고치지 않는다. 사람이 판단한다)
    - 검사 16(KAN-supplier-price 6절, stores.registry_audit.audit_supplies): 협력사 단가 SUPPLIES의 review_id가 없거나(16a) 이 운영 DB에
      검토 건이 없음(16b). 보고만 한다(--apply도 고치지 않는다. 단가는 사람이 확인한 값이라 추정해 지우거나 채우지 않는다)
    - 검사 14(CR-010 X9): 웹 판단 기록(ProposalStore.decision_audit, 집합 질의). ① judged인데 판단 행이 없거나 마지막 판단의
      도착 상태가 다름 ② 판단 행의 닫힌 값·짝이 틀림, 부모 제안이 없는 판단 행(orphan) ③ 판단 뒤 내용이 바뀐 accepted
      ④ accepted 대기(정보, 개수 + 앞 proposal_review.max_waiting_reported건). 보고만 한다(--apply도 고치지 않는다)
    audit는 ctx.products와 같은 곳을 읽는 예약·출처 검사로, 저장소를 조립한 쪽이 짝을 맞춰 만든다(context.Backend.audit).
    proposals는 ctx.ops와 같은 운영 DB의 제안 저장(Backend.proposals.store). 기본값을 두지 않는다. now는 검사 2의 기준 시각(기본 지금)."""
    ops, products = require(ctx.ops, "ops"), require(ctx.products, "products")
    settings = require(ctx.settings, "settings")
    mismatched, unknown, applied = _reconcile_registrations(graph, ops, products, require(ctx.ontology, "ontology"),
                                                            apply=apply)
    fmt = settings.part_no.to_format()
    findings = audit_reservations(audit, ops.get_review_task, fmt, settings.reconcile.stale_reservation_days,
                                  now or datetime.now(UTC))
    provenance = audit_provenance(audit.part_provenance(), fmt)
    supplies = audit_supplies(audit.supply_provenance(), lambda review_id: ops.get_review_task(review_id) is not None)
    voided: list[dict[str, Any]] = []
    if apply:
        for row in findings.ended_active:  # T8. active가 이미 없으면(다른 실행이 먼저 폐기) None이라 기록하지 않는다
            part_no = products.void_active_reservation(row["review_id"], row["reason"])
            if part_no is not None:
                voided.append({"review_id": row["review_id"], "part_no": part_no, "reason": row["reason"]})
    found = audit_proposals(proposals, ctx)
    marked: list[str] = []
    if apply:
        version = require(ctx.ontology, "ontology").current_version() if found.synced_not_marked else None
        for row in found.synced_not_marked:  # 조건부 전이라 다른 실행이 먼저 바꿨으면 세지 않는다
            if proposals.transition(row["proposal_id"], from_={"approved"}, to="applied", applied_version=version):
                marked.append(row["proposal_id"])
    store = require(ctx.sources, "sources")
    docs = ops.list_source_docs()
    sources = audit_sources(docs, ops.list_upload_batches(), store, verify=verify_sources, leftovers=leftovers_of(store))
    # 계획이 있는 문서(single 확정 포함, 새 문서는 모두)마다 tasks_of_doc 한 번(N+1). Protocol은 그대로 둔다(문서 수가 커지면 집합 질의로)
    doc_plans = audit_doc_plans(docs, ops.tasks_of_doc, stale_days=settings.split.confirm_stale_days,
                                now=now or datetime.now(UTC))
    return ReconcileReport(mismatched=mismatched, unknown=unknown, applied=applied, reservations=findings,
                           voided=voided, provenance=provenance, proposals=found, marked_applied=marked,
                           display_numbers=ops.duplicate_display_numbers(), sources=sources,
                           idle_processing=audit_processing(ops, jobs),
                           proposal_decisions=proposals.decision_audit(settings.proposal_review.max_waiting_reported),
                           jobs=jobs.findings() if jobs is not None else None, doc_plans=doc_plans, supplies=supplies)


def _reconcile_registrations(graph: Graph, ops: OpsRepo, products: ProductRepo, ontology: OntologySource, *,
                             apply: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """검토 건이 만든 :Part(record_origin=review)와 운영 DB를 맞춰 본다. --apply면 등록 순서 7을 다시 기록한다(멱등).
    신규 품번 사건(CR-004 D4)도 그 검토 건 State의 고정 버전 스냅샷으로 같은 함수(new_part_scope)를 불러 함께 쓴다(고유 제약이라 한 건).
    created_by_review가 없는 행(P2 위반)은 운영 DB와 조인할 키가 없으므로 건너뛰고 출처 검사 7a에 맡긴다(이중 보고 방지)."""
    from registry.nodes.register import new_part_scope, record_committed

    mismatched: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    applied: list[str] = []
    for row in products.parts_created_by_review():
        if row["review_id"] is None:
            continue
        task = ops.get_review_task(row["review_id"])
        if task is None:
            unknown.append(dict(row))
            continue
        if task["status"] == "registered" and task["part_no"] == row["part_no"]:
            continue
        mismatched.append({**row, "status": task["status"], "review_no": task["review_no"]})
        state = graph.get_state(_thread(row["review_id"])).values if apply else None
        part = products.get_part(row["part_no"]) if apply else None
        if state and part:
            new_part = new_part_scope(state, ontology.load(state["ontology_version"])) \
                if state.get("ontology_version") else None
            record_committed(ops, state, row["part_no"], dict(part["values"]), new_part)
            applied.append(row["review_id"])
    return mismatched, unknown, applied
