"""웹 요청을 실행기 작업으로 바꾸는 규칙(PRD 9.2절). 파이프라인 판단은 하지 않는다(그래프가 한다).

여기 있는 것은 웹 API 자체의 규칙뿐이다: 업로드 검사 결과의 HTTP 오류 변환(검사 자체는 uploads.policy, CR-006 H10),
처리 시작 가능 상태, 재개 요청의 멱등 키(action_id)와 라운드 검사, 저장분(draft_edit)의 반영·버림.
승인 가능 여부·허용 조치는 그래프가 계산해 payload에 둔 값을 그대로 쓴다.
온톨로지 제안 요청(A-17, CR-003 4.1절)은 제안 행 하나를 만들고 실행기 작업(propose)을 넣는다. 받을지는 followup.request_state가
정한다. review_task는 쓰지 않는다(E21).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any, BinaryIO

from registry import service
from registry.api.deps import ApiServices
from registry.api.errors import ApiException
from registry.api.runner import Job, JobKind, QueueFull
from registry.api.split_views import split_proposal_view  # CR-012
from registry.api.views import (
    action_view, candidate_summaries, check_payload_version, current_snapshot, decision_view, document_view, draft_view,
    page_reads, proposal_key_of, proposal_states, proposal_summary, proposal_view, queue_facts,
)
from registry.api.ontology_errors import ontology_errors  # CR-010 X3
from registry.contracts import (
    QUEUE_TAB_GROUPS, ActionView, DocumentView, DraftView, OntologyProposalPage, OntologyProposalView, ProposalDecisionIn,
    ProposalDecisionResult, ProposalDecisionState, ProposalGraphView, ReviewQueueCounts, ReviewQueuePage, ReviewQueueQuery,
    SplitDecisionIn, SplitProposalView,
)
from registry.context import GOLD_BACKEND, require
from registry.ids import new_ulid
from registry.lifecycle import RECHECK, RESUME_FROM, resume_actions_for
from registry.nodes.review import action_id as make_action_id
from registry.proposals import followup
from registry.proposals.digest import content_digest
from registry.proposals.judgement import decision_options
from registry.proposals.records import (
    WEB_DECISIONS, DecisionRecord, DigestMismatch, ProposalDecision, ProposalRecord, ProposalStatus, is_replay,
)
from registry.split import InvalidSplitDecision, SplitDecision, SplitTooFew
from registry.stores.doc_plan import PLAN_PROPOSED
from registry.stores.ops_repo import NoDraftEdits, PendingDraftEdits, ReviewTaskRecord, SourceDocRecord
from registry.uploads import policy

log = logging.getLogger(__name__)

PROCESSABLE = {"uploaded": "start", "failed": "retry"}  # A-02: 상태 → 작업 종류
EDITABLE = ("in_review", "processing")  # 저장(A-05)을 받는 상태. 반영을 넣은 뒤(실행 전) 저장분은 다음 라운드 것으로 남는다


def queue_full(exc: QueueFull) -> ApiException:
    return ApiException(429, "QUEUE_FULL", "처리 대기열이 가득 찼습니다. 잠시 뒤 다시 시도해 주세요", {"detail": str(exc)})


# ---------------------------------------------------------------- 응답 조립(views에 제안 묶음을 넘긴다)


def document(svc: ApiServices, task: ReviewTaskRecord) -> DocumentView:
    """A-01·A-02·A-03. 제안 요약(proposal_state)을 채운다."""
    return documents(svc, [task])[0]


def document_detail(svc: ApiServices, doc_id: str) -> DocumentView:
    """A-03. task_of_doc(후보 번호가 가장 작은 검토 건)의 뷰에 같은 문서의 후보 줄(candidates)을 더한다. 후보가 2개 이상으로
    확정된 문서(candidate가 있는 뷰)만 채우고, 아니면 빈 목록이다."""
    view = document(svc, task_of_doc(svc, doc_id))
    if view.candidate is None:
        return view
    return view.model_copy(update={"candidates": candidate_summaries(require(svc.ctx.ops, "ops").tasks_of_doc(doc_id))})


def documents(svc: ApiServices, tasks: list[ReviewTaskRecord]) -> list[DocumentView]:
    """A-11·A-21. 제안 행, 저장분 수·재확인 힌트(CR-004), 묶음 업로드(CR-006), 문서·payload·먼저 올린 문서·마지막 작업
    (B2-FIX-B)은 검토 건 묶음·id로 한 번에 읽는다. 쪽 크기와 상관없이 문장 수가 일정하다."""
    ops = require(svc.ctx.ops, "ops")
    docs = ops.source_docs_by_ids([t["doc_id"] for t in tasks])
    reads = page_reads(svc.ctx, tasks, docs)
    states = proposal_states(svc.ctx, svc.proposals, tasks, payloads=reads.payloads)
    queue = queue_facts(svc.ctx, tasks)
    batches = ops.upload_batches_by_ids(sorted({d["batch_id"] for d in docs.values() if d["batch_id"]}))
    return [document_view(svc.ctx, t, states[t["review_id"]], doc=docs.get(t["doc_id"]), batches=batches, queue=queue,
                          reads=reads)
            for t in tasks]


def draft(svc: ApiServices, review_id: str) -> DraftView:
    """A-04. 옛 계약 버전 payload면 PayloadOutdated(라우트가 409로 바꾼다)."""
    return draft_view(svc.ctx, *review_of(svc, review_id), svc.proposals, svc.proposal_prompt_version)


# ---------------------------------------------------------------- 문서(A-01·A-02)


def rejected(exc: policy.UploadRejected) -> ApiException:
    """업로드 정책 위반 → HTTP 오류. 415(형식, zip은 묶음 업로드 안내), 413(크기), 422(이름 길이, CR-006 H11)."""
    if exc.reason == "too_large":
        return ApiException(413, "FILE_TOO_LARGE", str(exc), {"max_bytes": exc.limit})
    if exc.reason == "name_too_long":
        return ApiException(422, "FILENAME_TOO_LONG", str(exc), {"max_chars": exc.limit})
    return ApiException(415, "UNSUPPORTED_FILE_TYPE", str(exc), {"filename": exc.filename})


def upload(svc: ApiServices, filename: str | None, stream: BinaryIO, supplier: str | None,
           supplier_part_no: str | None) -> DocumentView:
    """A-01. 검사 순서: 확장자(415) → 이름 길이(422) → 크기(413) → xlsx 매직(415) → 협력사(422). 통과하면 원본을 보관소에 두고
    문서를 기록한다(service.register_upload, CR-006)."""
    limits = svc.settings.upload
    name = policy.display_name(filename)
    try:
        policy.check_name(name, limits)
        data = policy.read_capped(stream, limits.max_bytes, name)
        ext = policy.check_document(name, data, limits)
    except policy.UploadRejected as exc:
        raise rejected(exc) from exc
    try:
        supplier = service.check_supplier(svc.ctx, supplier)
    except service.UnknownSupplier as exc:
        raise ApiException(422, "UNKNOWN_SUPPLIER", str(exc), {"supplier": exc.supplier}) from exc
    review_id, _ = service.register_upload(svc.ctx, data, ext=ext, filename=name, supplier=supplier,
                                           supplier_part_no=supplier_part_no or None, status="uploaded")
    view = document(svc, _task(svc, review_id))
    svc.runner.notify()  # 자동 시작을 깨운다(KAN-96). 응답은 기록한 그대로(uploaded)
    return view


def task_of_doc(svc: ApiServices, doc_id: str) -> ReviewTaskRecord:
    task = require(svc.ctx.ops, "ops").task_of_doc(doc_id)
    if task is None:
        raise ApiException(404, "DOCUMENT_NOT_FOUND", "문서를 찾을 수 없습니다")
    return task


def _not_processable(status: str | None) -> ApiException:
    return ApiException(409, "INVALID_STATE", "지금 상태에서는 처리할 수 없습니다", {"status": status})


def process(svc: ApiServices, doc_id: str) -> DocumentView:
    """A-02(문서 단위). 분할 확인 대기 문서면 409 SPLIT_CONFIRM_REQUIRED(작업을 넣지 않는다). 아니면 처리 가능한(uploaded·failed)
    검토 건을 후보 번호 순으로 대기열 자리가 있는 만큼 submit_start한다. 하나도 못 넣었으면 409 INVALID_STATE(처리 가능한
    검토 건이 없거나 모두 진입에서 졌다. details.status는 다시 읽은 값)나 429(대기열이 가득 참, 상태 그대로)다.
    응답은 task_of_doc(후보 1)의 뷰다."""
    ops = require(svc.ctx.ops, "ops")
    tasks = ops.tasks_of_doc(doc_id)
    if not tasks:
        raise ApiException(404, "DOCUMENT_NOT_FOUND", "문서를 찾을 수 없습니다")
    first = tasks[0]  # task_of_doc과 같다: 후보 번호가 가장 작은 검토 건
    doc = ops.get_source_doc(doc_id)
    if doc is not None and doc["plan_status"] == PLAN_PROPOSED:
        raise ApiException(409, "SPLIT_CONFIRM_REQUIRED", "여러 부품일 수 있는 문서라 분할안을 확인한 뒤에 처리할 수 있습니다",
                           {"doc_id": doc_id})
    todo = [t for t in tasks if t["status"] in PROCESSABLE]
    if not todo:
        raise _not_processable(first["status"])
    submitted, refusal = 0, None
    for task in todo:
        try:
            submit_start(svc, task)
            submitted += 1
        except service.ReviewBusy as exc:  # 진입에 졌다(다른 요청·자동 시작이 먼저 시작). 다음 후보를 본다
            refusal = refusal or _not_processable(exc.status)
        except QueueFull as exc:  # 자리가 없다. 뒤 후보도 넣을 수 없다
            refusal = queue_full(exc)
            break
    if not submitted and refusal is not None:
        raise refusal
    return document(svc, _task(svc, first["review_id"]))


def submit_start(svc: ApiServices, task: ReviewTaskRecord) -> None:
    """A-02와 자동 시작(api/auto_start.py, KAN-96)이 함께 쓰는 넣기. 대기열 자리를 먼저 잡고(가득 차면 QueueFull, 상태 그대로)
    그 안에서 읽은 상태 → processing 조건부 전이(CR-008 P10). 진 쪽은 service.ReviewBusy이고 자리를 돌려준다."""
    kind = PROCESSABLE[task["status"]]
    with svc.runner.slot() as submit:
        service.claim_review(svc.ctx, task["review_id"], from_={task["status"]})
        _submit_claimed(svc, submit, Job(task["review_id"], kind), task)  # type: ignore[arg-type]


def _submit_claimed(svc: ApiServices, submit: Callable[[Job], None], job: Job, before: ReviewTaskRecord) -> None:
    """'처리 중' 진입을 커밋한 뒤 작업을 넣는다. 넣기가 실패하면(B2-FIX, CR-008 U3 위험) 작업 없는 processing을 남기지 않는다:
    processing일 때만 진입 전 상태(와 실패 사유)로 되돌리고, 재개 작업이면 작업 행을 failed로 쓴 뒤 원래 예외를 올린다.
    되돌리기·작업 기록이 실패하면 로그만 남긴다(남은 processing은 registry retry --from-processing, reconcile 검사 12)."""
    try:
        submit(job)
    except BaseException as exc:
        log.exception("작업을 대기열에 넣지 못해 진입을 되돌린다: %s %s", job.kind, job.review_id)
        _release_claim(svc, job, before, f"{type(exc).__name__}: {exc}")
        raise


def _release_claim(svc: ApiServices, job: Job, before: ReviewTaskRecord, reason: str) -> None:
    ops = require(svc.ctx.ops, "ops")
    try:
        ops.transition_review_task(job.review_id, from_={"processing"}, to=before["status"],
                                   failed_reason=before["failed_reason"])
        if job.action_id:
            ops.update_action(job.action_id, status="failed", error=reason)
    except Exception:
        log.exception("진입 되돌리기 실패(processing이 남을 수 있다): %s %s", job.kind, job.review_id)


# ---------------------------------------------------------------- 분할 확인(A-36·A-37, CR-012 v1.4)


def _source_doc(svc: ApiServices, doc_id: str) -> SourceDocRecord:
    doc = require(svc.ctx.ops, "ops").get_source_doc(doc_id)
    if doc is None:
        raise ApiException(404, "DOCUMENT_NOT_FOUND", "문서를 찾을 수 없습니다")
    return doc


def split_proposal(svc: ApiServices, doc_id: str) -> SplitProposalView:
    """A-36. 운영 DB의 문서 행과 계획(doc_plan의 plan_proposal)만 읽는다(체크포인터·원본 파일을 읽지 않는다)."""
    doc = _source_doc(svc, doc_id)
    return split_proposal_view(doc, require(svc.ctx.ops, "ops").doc_plan(doc_id))


def confirm_split(svc: ApiServices, doc_id: str, body: SplitDecisionIn) -> DocumentView:
    """A-37. service.confirm_split을 부르고 실행기를 깨운다(자동 시작이 후보 1부터 형제까지 처리한다). 결정 적용은 service·split의
    몫이다: 확인 대기가 아니거나 후보 1이 처리 중이거나 다른 확인에 졌으면 409 SPLIT_NOT_PENDING, 남은 후보가 2개 미만이면
    422 SPLIT_TOO_FEW, 없는 후보 번호·고를 수 없는 안이면 422 INVALID_REQUEST. 응답은 후보 1의 뷰다."""
    _source_doc(svc, doc_id)
    decision = SplitDecision(action=body.action, use=body.use, exclude=tuple(body.exclude))
    try:
        service.confirm_split(svc.ctx, doc_id, decision, decided_by=body.reviewer)
    except service.SplitNotPending as exc:
        raise ApiException(409, "SPLIT_NOT_PENDING", "이미 확인됐거나 지금 확인할 수 없는 문서입니다. 새로 고쳐 주세요",
                           {"doc_id": exc.doc_id}) from exc
    except SplitTooFew as exc:
        raise ApiException(422, "SPLIT_TOO_FEW", f"{exc}. '나누지 않기'를 고르세요", {"doc_id": doc_id}) from exc
    except InvalidSplitDecision as exc:
        raise ApiException(422, "INVALID_REQUEST", str(exc), {"doc_id": doc_id}) from exc
    svc.runner.notify()
    return document(svc, task_of_doc(svc, doc_id))


# ---------------------------------------------------------------- 검토 초안(A-04·A-05)


def _task(svc: ApiServices, review_id: str) -> ReviewTaskRecord:
    task = require(svc.ctx.ops, "ops").get_review_task(review_id)
    if task is None:
        raise ApiException(404, "DRAFT_NOT_FOUND", "검토 초안을 찾을 수 없습니다")
    return task


def review_of(svc: ApiServices, review_id: str) -> tuple[ReviewTaskRecord, dict[str, Any]]:
    """검토 건과 현재 라운드 payload(운영 DB review_payload). 체크포인터는 읽지 않는다."""
    task = _task(svc, review_id)
    payload = require(svc.ctx.ops, "ops").current_payload(review_id)
    if payload is None:
        raise ApiException(404, "DRAFT_NOT_FOUND", "검토 초안이 아직 없습니다(처리 중이거나 처리 전)")
    return task, payload


def _stale(round_seen: int, payload: dict[str, Any]) -> ApiException:
    current = payload["review_round"]
    return ApiException(409, "STALE_ROUND",
                        f"화면이 본 라운드({round_seen})가 현재 라운드({current})와 다릅니다. 새로 고쳐 주세요",
                        {"review_round": round_seen, "current_round": current})


def save_edits(svc: ApiServices, review_id: str, edits: dict[str, Any], reviewer: str, round_seen: int) -> None:
    task, payload = review_of(svc, review_id)
    if task["status"] not in EDITABLE:
        raise ApiException(409, "INVALID_STATE", "검토 대기 상태가 아닙니다", {"status": task["status"]})
    if round_seen != payload["review_round"]:
        raise _stale(round_seen, payload)
    known = {p["prop_key"] for p in payload["properties"]}
    unknown = sorted(set(edits) - known)
    if unknown:
        raise ApiException(422, "UNKNOWN_PROPERTY", f"이 검토 화면에 없는 속성입니다: {', '.join(unknown)}",
                           {"prop_keys": unknown})
    _check_value_length(svc, edits)
    require(svc.ctx.ops, "ops").save_draft_edits(review_id, round_seen, edits, reviewer)


def _check_value_length(svc: ApiServices, edits: dict[str, Any]) -> None:
    """문자열 값이 normalize.max_value_length를 넘으면 422(CR-004 D25). 값 원문은 응답에 싣지 않는다.
    normalize는 이 길이에서 값을 잘라 정규식을 적용하므로 더 긴 값은 잘린 채 검증된다. 숫자 값은 검사 밖이다."""
    limit = svc.settings.normalize.max_value_length
    too_long = sorted(k for k, v in edits.items() if isinstance(v, str) and len(v) > limit)
    if too_long:
        raise ApiException(422, "INVALID_REQUEST", f"값이 {limit}자를 넘습니다: {', '.join(too_long)}",
                           {"prop_keys": too_long, "max_length": limit})


# ---------------------------------------------------------------- 검토 대기 목록(A-21, CR-004 D12·D13)


def review_queue(svc: ApiServices, query: ReviewQueueQuery) -> ReviewQueuePage:
    """in_review 검토 건의 쪽과 개수. 탭·묶음·클래스·협력사 필터와 쪽 나눔은 운영 DB SQL이 한다(payload를 더 읽지 않는다).
    class는 현재 스냅샷의 하위 전부로 펼친다(A-08과 같은 뜻, 모르는 클래스면 빈 목록 → 0건). 묶음이 비어 있는 건
    (migrate review-queue 전)은 '전체' 탭에서 묶음을 고르지 않았을 때만 나온다. counts는 탭·묶음 필터 전 값이다."""
    ops = require(svc.ctx.ops, "ops")
    class_codes = current_snapshot(svc.ctx).descendants(query.class_code) if query.class_code else None
    rows, total = ops.list_review_queue(groups=_queue_groups(query),
                                        include_unsummarized=query.tab == "all" and query.group is None,
                                        class_codes=class_codes, supplier=query.supplier, order=query.order,
                                        page=query.page, size=query.size)
    counts = ops.review_queue_counts(class_codes=class_codes, supplier=query.supplier)
    return ReviewQueuePage(items=documents(svc, rows), total=total, page=query.page, size=query.size,
                           counts=queue_counts(counts))


def _queue_groups(query: ReviewQueueQuery) -> set[str] | frozenset[str] | None:
    """거를 유효 묶음. 묶음을 주면 그 하나(계약 검증기가 탭 안의 묶음임을 보장한다), 아니면 탭의 묶음, '전체' 탭은 거르지 않는다."""
    if query.group is not None:
        return {query.group}
    return None if query.tab == "all" else QUEUE_TAB_GROUPS[query.tab]


def queue_counts(counts: dict[str, int]) -> ReviewQueueCounts:
    """ops.review_queue_counts(유효 묶음 전부 + unsummarized + recheck) → 탭 합계를 더한 응답. 탭의 묶음은 계약 표를 쓴다."""
    approvable = sum(counts[g] for g in QUEUE_TAB_GROUPS["approvable"])
    needs_action = sum(counts[g] for g in QUEUE_TAB_GROUPS["needs_action"])
    return ReviewQueueCounts(total=approvable + needs_action + counts["unsummarized"], approvable_total=approvable,
                             needs_action_total=needs_action, **counts)


# ---------------------------------------------------------------- 재개 요청(A-12·A-06·A-07·A-13)

DECISION_ACTION: dict[str, str] = {"apply": "edit", "approve": "approve", "reject": "reject", "class": "set_class",
                                   "recheck": "recheck"}
# 반영하지 않은 저장분이 있으면 막는 재개(409 PENDING_EDITS)와 그 문장. 재확인은 저장분을 버리지 않는다(CR-004 D8)
PENDING_EDITS_MESSAGES: dict[str, str] = {
    "approve": "반영하지 않은 저장분이 있습니다. 서버에 반영한 뒤 승인하세요",
    "recheck": "반영하지 않은 저장분이 있습니다. 서버에 반영하면 중복도 다시 확인합니다",
}


def resume(svc: ApiServices, review_id: str, kind: JobKind, body: dict[str, Any]) -> tuple[ActionView, int]:
    """(ActionView, HTTP 상태). 같은 action_id의 같은 종류는 이미 있는 작업을 200으로(이중 클릭은 무해하다).

    검사 순서: 같은 요청 → 200, 라운드가 다르면 409 STALE_ROUND, 같은 라운드의 다른 종류면 409 ACTION_EXISTS,
    검토 대기가 아니면 409 INVALID_STATE, 그래프가 이 라운드에서 멈춰 있지 않으면(service.paused_round: 이 라운드 결정이 이미 있다.
    CLI 등 다른 쪽이 재개해 다음 라운드를 처리 중이고 stage_review가 in_review를 먼저 썼다) 409 INVALID_STATE(CR-008 I1. 진입을
    이긴 뒤에도 _confirm_paused가 다시 본다), 재확인인데 추출 전이면 409 INVALID_STATE(reason not_extracted),
    승인·재확인인데 저장분이 있으면 409 PENDING_EDITS, 반영인데 저장분이 없으면 409 NO_PENDING_EDITS.
    재확인 가능 여부는 화면의 DraftView.resume_actions와 같은 함수(lifecycle.resume_actions_for)로 본다(CR-004 D8).
    다른 종류의 허용 조치 검사는 그래프에 맡긴다(invalid_decision)."""
    ops = require(svc.ctx.ops, "ops")
    task, payload = review_of(svc, review_id)
    round_seen = int(body["review_round"])
    action_id = make_action_id(review_id, round_seen)
    existing = ops.get_action(action_id)
    if existing is not None and existing["kind"] == kind:
        return action_view(existing), 200
    if round_seen != payload["review_round"]:
        raise _stale(round_seen, payload)
    if existing is not None:
        raise ApiException(409, "ACTION_EXISTS", f"이 라운드({round_seen})에는 이미 {existing['kind']} 요청이 있습니다",
                           {"action_id": action_id, "kind": existing["kind"]})
    if task["status"] != "in_review":
        raise ApiException(409, "INVALID_STATE", "검토 대기 상태가 아닙니다", {"status": task["status"]})
    if service.paused_round(ops, review_id) != round_seen:
        raise _not_paused(task)
    if kind == "recheck" and RECHECK not in resume_actions_for(payload["allowed_actions"]):
        raise ApiException(409, "INVALID_STATE",
                           "속성을 추출하기 전에는 중복을 다시 확인할 수 없습니다. 클래스를 먼저 지정하세요",
                           {"reason": "not_extracted", "status": task["status"]})
    if kind in PENDING_EDITS_MESSAGES:  # 자리를 잡기 전의 빠른 거절. 정본 검사는 _create의 트랜잭션 안(refuse_drafts)
        pending = ops.list_draft_edits(review_id)
        if pending:
            raise _pending_edits(kind, sorted(pending))
    decision = {"action": DECISION_ACTION[kind], **body}
    try:
        with svc.runner.slot() as submit:
            record, created = _create(svc, review_id, kind, action_id, round_seen, decision)
            if created:
                job = Job(review_id, kind, action_id, record["request"])
                _confirm_paused(svc, job, task, round_seen)
                _submit_claimed(svc, submit, job, task)
    except QueueFull as exc:
        raise queue_full(exc) from exc
    if not created and record["kind"] != kind:  # 검사 뒤에 다른 요청이 같은 라운드의 다른 종류를 먼저 만들었다
        raise ApiException(409, "ACTION_EXISTS", f"이 라운드({round_seen})에는 이미 {record['kind']} 요청이 있습니다",
                           {"action_id": action_id, "kind": record["kind"]})
    return action_view(record), 202 if created else 200


def _pending_edits(kind: JobKind, prop_keys: list[str]) -> ApiException:
    return ApiException(409, "PENDING_EDITS", PENDING_EDITS_MESSAGES[kind], {"prop_keys": prop_keys})


def _not_paused(task: ReviewTaskRecord) -> ApiException:
    return ApiException(409, "INVALID_STATE", "이 라운드는 다른 곳(CLI 등)에서 이미 결정해 처리 중입니다. 잠시 뒤 새로 고쳐 주세요",
                        {"status": task["status"]})


def _confirm_paused(svc: ApiServices, job: Job, before: ReviewTaskRecord, round_seen: int) -> None:
    """진입(create_action의 in_review → processing)을 이긴 뒤 그래프가 아직 이 라운드에서 멈춰 있는지 다시 본다(CLI의
    service.claim_resume과 같은 순서). 검사와 진입 사이에 다른 쪽이 이 라운드를 재개해 다음 라운드의 in_review까지 썼으면 그
    그래프는 아직 돈다: 작업을 넣지 않고 진입을 되돌린 뒤(api_action failed) 409. 진입을 쥔 뒤라 이 확인이 맞으면 그래프는
    작업이 돌 때까지 이 라운드에서 멈춰 있다(I1)."""
    if service.paused_round(require(svc.ctx.ops, "ops"), job.review_id) == round_seen:
        return
    exc = service.ReviewNotPaused(job.review_id, before["status"])
    _release_claim(svc, job, before, f"{type(exc).__name__}: {exc}")
    raise _not_paused(before) from exc


# 웹 재개의 '처리 중' 진입(CR-008 P18)은 lifecycle.RESUME_FROM(검토 대기에서만, service·cli와 같은 상수)


def _create(svc: ApiServices, review_id: str, kind: JobKind, action_id: str, round_seen: int,
            decision: dict[str, Any]) -> tuple[Any, bool]:
    """작업 행을 만든다. 같은 운영 DB 트랜잭션에서 in_review → processing 조건부 전이를 한다(CR-008 P18). 그래서 작업 없는
    processing이 생기지 않고, 반영할 저장분이 없으면(A-12) 전이도 롤백돼 되돌릴 일이 없다. 전이에 지면(다른 요청·CLI가 먼저
    진입) 같은 action_id·같은 종류의 작업이 있으면 그것을, 없으면 409 INVALID_STATE(details.status는 다시 읽은 값).
    승인·재확인은 같은 트랜잭션에서 저장분이 없음을 확인한다(refuse_drafts, B2-FIX). 바깥 검사 뒤에 커밋된 저장분이 있으면
    409 PENDING_EDITS이고 전이도 롤백된다."""
    ops = require(svc.ctx.ops, "ops")
    try:
        if kind != "apply":
            return ops.create_action(action_id=action_id, review_id=review_id, review_round=round_seen, kind=kind,
                                     request=decision, claim=RESUME_FROM, refuse_drafts=kind in PENDING_EDITS_MESSAGES)
        # 한 운영 DB 트랜잭션에서 저장분을 edit 작업에 담고 지운다
        try:
            return ops.take_draft_edits_into_action(review_id, action_id=action_id, review_round=round_seen,
                                                    request=decision, claim=RESUME_FROM)
        except NoDraftEdits:
            if not decision.get("quote_edits"):
                raise
            # 견적 값(quote_edits)은 저장분 표가 없어 요청에 실려 온다. 속성 저장분이 없어도 견적 값만으로 반영한다(전이는 롤백됐으니 다시 건다)
            return ops.create_action(action_id=action_id, review_id=review_id, review_round=round_seen, kind=kind,
                                     request={**decision, "edits": {}}, claim=RESUME_FROM, refuse_drafts=False)
    except NoDraftEdits as exc:
        raise ApiException(409, "NO_PENDING_EDITS", "반영할 저장분이 없습니다") from exc
    except PendingDraftEdits as exc:
        raise _pending_edits(kind, exc.prop_keys) from exc
    except service.ReviewBusy as exc:
        existing = ops.get_action(action_id)
        if existing is not None and existing["kind"] == kind:
            return existing, False
        raise ApiException(409, "INVALID_STATE", "검토 대기 상태가 아닙니다", {"status": exc.status}) from exc


def action_of(svc: ApiServices, action_id: str) -> ActionView:
    record = require(svc.ctx.ops, "ops").get_action(action_id)
    if record is None:
        raise ApiException(404, "ACTION_NOT_FOUND", "작업을 찾을 수 없습니다")
    return action_view(record)


# ---------------------------------------------------------------- 온톨로지 제안(A-17·A-18, CR-003 4.1절)

REFUSED_MESSAGES: dict[followup.RefuseReason, str] = {
    "not_in_review": "검토 대기 상태가 아닙니다",
    "extracted": "이미 속성을 추출한 검토 건입니다. 온톨로지 제안은 추출 전(클래스 미정)에만 요청할 수 있습니다",
    "no_low_confidence": "클래스 매핑이 저신뢰가 아니라 온톨로지 제안을 요청할 수 없습니다",
}


def _refused(reason: followup.RefuseReason, task: ReviewTaskRecord) -> ApiException:
    return ApiException(409, "INVALID_STATE", REFUSED_MESSAGES[reason], {"reason": reason, "status": task["status"]})


def request_proposal(svc: ApiServices, review_id: str, reviewer: str, round_seen: int) -> tuple[OntologyProposalView, int]:
    """(제안, HTTP 상태). 202는 새 작업, 200은 같은 키의 기존 행. 체크포인터는 읽지 않고, 쓰기는 제안 행 하나뿐이다.

    순서(4.1절): 검토 건이 없으면 404, 검토 대기(in_review)가 아니면 payload를 보기 전에 409 INVALID_STATE(not_in_review. 저장분
    A-05처럼 상태를 먼저 본다, R1), 옛 payload → 409 PAYLOAD_OUTDATED(PayloadOutdated), 라운드가 다르면 409 STALE_ROUND,
    request_state가 거부하면 409 INVALID_STATE, 기존 행이면 200. 새 작업이면 대기열 자리를 먼저 잡고(가득 차면 429, 쓰지 않음)
    그 안에서 행을 만든다. 그 사이 다른 요청이 먼저 만들었으면 제출 없이 200."""
    current = _task(svc, review_id)
    if current["status"] != "in_review":
        raise _refused("not_in_review", current)
    task, payload = review_of(svc, review_id)
    check_payload_version(task, payload)
    if round_seen != payload["review_round"]:
        raise _stale(round_seen, payload)
    deps = svc.proposals
    base_version, prompt_version, key = proposal_key_of(svc.ctx, review_id, round_seen, svc.proposal_prompt_version)
    state = followup.request_state(task, payload, deps.store.for_review(review_id), key)
    if state.outcome == "refused":
        assert state.reason is not None
        raise _refused(state.reason, task)
    if state.existing is not None:
        last = deps.store.last_decisions([state.existing.proposal_id]).get(state.existing.proposal_id)
        return proposal_view(state.existing, last), 200
    try:
        with svc.runner.slot() as submit:
            record, created = deps.store.request(
                proposal_id=new_ulid(), proposal_key=key, review_id=review_id, doc_id=task["doc_id"],
                review_round=round_seen, base_version=base_version, prompt_version=prompt_version,
                requested_by=reviewer)
            if created:
                submit(Job(review_id, "propose", proposal_id=record.proposal_id))
    except QueueFull as exc:
        raise queue_full(exc) from exc
    if created:
        return proposal_view(record), 202
    # 경합으로 기존 행을 돌려받았다. 위 기존 행 경로처럼 마지막 웹 판단을 싣는다(B3-FIX-A S1)
    return proposal_view(record, deps.store.last_decisions([record.proposal_id]).get(record.proposal_id)), 200


def _proposal_not_found(proposal_id: str) -> ApiException:
    return ApiException(404, "PROPOSAL_NOT_FOUND", "온톨로지 제안을 찾을 수 없습니다", {"proposal_id": proposal_id})


def _state(svc: ApiServices, proposal_id: str) -> tuple[ProposalRecord, DecisionRecord | None]:
    """(제안 행, 마지막 판단)을 한 읽기 세션에서(store.state). 없으면 404."""
    found = svc.proposals.store.state(proposal_id)
    if found is None:
        raise _proposal_not_found(proposal_id)
    return found


def proposal_of(svc: ApiServices, proposal_id: str) -> OntologyProposalView:
    """A-18. 마지막 웹 판단(last_decision)을 같은 읽기 세션에서 읽는다(CR-010)."""
    return proposal_view(*_state(svc, proposal_id))


# ---------------------------------------------------------------- 온톨로지 제안 목록·그래프·웹 판단(A-33~A-35, CR-010)

DEFAULT_LIST_STATUSES: frozenset[ProposalStatus] = frozenset({"draft", "invalid", "accepted", "declined"})  # A-33 생략 시


def proposal_page(svc: ApiServices, statuses: Sequence[ProposalStatus], page: int, size: int | None
                  ) -> OntologyProposalPage:
    """A-33. 상태 필터(생략하면 판단할 것: draft·invalid·accepted·declined), 정렬 requested_at DESC, proposal_id DESC.
    요약 행·총수·마지막 판단은 한 읽기 세션(store.page, X10), 검토 번호는 documents_by_ids 한 번이다."""
    conf = svc.settings.proposal_review
    if size is not None and size > conf.max_page_size:
        raise ApiException(422, "INVALID_REQUEST", "요청 형식이 계약과 맞지 않습니다",
                           {"errors": [{"loc": ["query", "size"], "msg": f"size는 {conf.max_page_size} 이하여야 합니다"}]})
    size = size or conf.default_page_size
    rows, total, last = svc.proposals.store.page(set(statuses) or set(DEFAULT_LIST_STATUSES), (page - 1) * size, size)
    docs = require(svc.ctx.ops, "ops").documents_by_ids(sorted({r.doc_id for r in rows})) if rows else []
    review_no = {d["review_id"]: d["review_no"] for d in docs}  # CR-012 v1.3: 문서 하나에 검토 건이 여럿일 수 있다
    return OntologyProposalPage(items=[proposal_summary(r, review_no.get(r.review_id), last.get(r.proposal_id))
                                       for r in rows], total=total, page=page, size=size)


def _decision_state(svc: ApiServices, record: ProposalRecord, check_ok: bool | None,
                    history: Sequence[DecisionRecord]) -> ProposalDecisionState:
    """판단 가능 여부(judgement.decision_options)와 이력. demo는 데모 백엔드(판단이 서버와 함께 사라진다, X8)."""
    enabled = svc.settings.proposal_review.web_decisions
    options = decision_options(record.status, check_ok, enabled)
    digest = content_digest(record)
    return ProposalDecisionState(enabled=enabled, demo=svc.settings.REGISTRY_BACKEND == GOLD_BACKEND,
                                 allowed=list(options.allowed), blockers=list(options.blockers),
                                 history=[decision_view(d, record.status, digest) for d in history])


def proposal_graph(svc: ApiServices, proposal_id: str) -> ProposalGraphView:
    """A-34. 상태·마지막 판단(한 읽기 세션) → 판단 이력 → 그래프(현재 기준, ProposalGraphService의 캐시). 예외 → 응답은
    ontology_errors 하나(409 PROPOSAL_NOT_READY·SNAPSHOT_UNREADABLE·ONTOLOGY_NOT_SYNCED, 503 ONTOLOGY_BUSY).
    지문은 읽은 행에서 계산한다(A-35 expected_digest로 그대로 돌아온다)."""
    record, last = _state(svc, proposal_id)
    history = svc.proposals.store.decisions(proposal_id, svc.settings.proposal_review.max_decisions_shown)
    with ontology_errors(svc):
        built = svc.proposal_graphs.build(record)
    task = require(svc.ctx.ops, "ops").get_review_task(record.review_id)
    return ProposalGraphView(
        proposal=proposal_view(record, last), review_no=task["review_no"] if task else None,
        content_digest=content_digest(record), basis=built.basis, nodes=list(built.nodes), edges=list(built.edges),
        truncated=built.truncated, findings=list(built.findings), changes=list(built.changes),
        total_changes=built.total_changes, changes_truncated=built.changes_truncated,
        decision=_decision_state(svc, record, built.basis.check_ok, history))


def _state_changed(status: str, digest: str) -> ApiException:
    return ApiException(409, "PROPOSAL_STATE_CHANGED",
                        "다른 곳에서 제안의 상태나 내용이 바뀌었습니다. 다시 불러온 뒤 판단하세요",
                        {"status": status, "content_digest": digest})


def _replayed(record: ProposalRecord, last: DecisionRecord | None, body: ProposalDecisionIn) -> bool:
    return is_replay(record.status, last, decision=body.decision, reviewer=body.reviewer, comment=body.comment,
                     digest=body.expected_digest)


def _result(svc: ApiServices, proposal_id: str, decided: DecisionRecord, replayed: bool) -> ProposalDecisionResult:
    record, last = _state(svc, proposal_id)
    digest = content_digest(record)
    return ProposalDecisionResult(proposal=proposal_view(record, last),
                                  decision=decision_view(decided, record.status, digest), replayed=replayed,
                                  content_digest=digest)


def _allowed(svc: ApiServices, record: ProposalRecord, decision: ProposalDecision) -> str | None:
    """4.7절 5. 허용이면 basis_version을, 아니면 409 DECISION_NOT_ALLOWED. accept는 지금 계산한 그래프의 기준(현재 기준
    검사, 25 D1)으로 판정하고, decline은 기준 없이 판정하며 graph_service가 메모리에 둔 마지막 기준을 쓴다(Neo4j를 부르지
    않는다, 없으면 None, 25 v2 S2). 출발 상태가 아닌 accept는 그래프를 계산하지 않는다."""
    enabled = svc.settings.proposal_review.web_decisions
    check_ok: bool | None = None
    basis: str | None = None
    if decision == "accept" and record.status in WEB_DECISIONS["accept"][0]:
        with ontology_errors(svc):
            built = svc.proposal_graphs.build(record)
        check_ok, basis = built.basis.check_ok, built.basis.basis_version
    elif decision == "decline":
        basis = svc.proposal_graphs.last_basis_version()
    options = decision_options(record.status, check_ok, enabled)
    if decision not in options.allowed:
        raise ApiException(409, "DECISION_NOT_ALLOWED", "지금 상태에서는 이 판단을 할 수 없습니다",
                           {"status": record.status, "blockers": list(options.blockers)})
    return basis


def decide_proposal(svc: ApiServices, proposal_id: str, body: ProposalDecisionIn) -> ProposalDecisionResult:
    """A-35 웹 등록 판단(4.7절). 제안 상태와 판단 기록만 쓴다(apply·sync를 부르지 않는다). 체크포인터·실행기를 쓰지 않는다.
    순서: 상태·마지막 판단(한 읽기 세션, 404) → 꺼짐 403 → 같은 판단 반복이면 200 replayed → 상태·지문이 기대와 다르면
    409 PROPOSAL_STATE_CHANGED → 허용 판정(accept만 그래프, 409 DECISION_NOT_ALLOWED) → decide(조건부 UPDATE + 판단 행 한
    트랜잭션). decide에 지면 1~3을 한 번 더 보고 같은 판단이면 200, 아니면 409. 트랜잭션 안에서 지문이 달라졌으면
    (DigestMismatch, 행 0) 409. 쓰기 트랜잭션 안에는 컴파일·Neo4j 대기가 없다(5가 6보다 먼저 끝난다)."""
    record, last = _state(svc, proposal_id)
    if not svc.settings.proposal_review.web_decisions:
        raise ApiException(403, "WEB_DECISION_DISABLED", "이 서버에서는 웹 판단을 껐습니다. 관리자가 CLI로 처리합니다")
    if _replayed(record, last, body):
        assert last is not None
        return _result(svc, proposal_id, last, replayed=True)
    digest = content_digest(record)
    if record.status != body.expected_status or digest != body.expected_digest:
        raise _state_changed(record.status, digest)
    basis = _allowed(svc, record, body.decision)
    try:
        decided = svc.proposals.store.decide(
            proposal_id, decision=body.decision, expected=body.expected_status, reviewer=body.reviewer,
            comment=body.comment, expected_digest=body.expected_digest, basis_version=basis)
    except DigestMismatch as exc:
        raise _state_changed(body.expected_status, exc.current) from exc
    if decided is not None:
        return _result(svc, proposal_id, decided, replayed=False)
    record, last = _state(svc, proposal_id)  # 조건부 UPDATE에 졌다: 같은 판단이 먼저 들어갔는지 한 번 더 본다
    if _replayed(record, last, body):
        assert last is not None
        return _result(svc, proposal_id, last, replayed=True)
    raise _state_changed(record.status, content_digest(record))
