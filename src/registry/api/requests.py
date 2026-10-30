"""웹 요청을 실행기 작업으로 바꾸는 규칙(PRD 9.2절). 파이프라인 판단은 하지 않는다(그래프가 한다).

여기 있는 것은 웹 API 자체의 규칙뿐이다: 업로드 검사, 처리 시작 가능 상태, 재개 요청의 멱등 키(action_id)와
라운드 검사, 저장분(draft_edit)의 반영·버림. 승인 가능 여부·허용 조치는 그래프가 계산해 payload에 둔 값을 그대로 쓴다.
"""

from __future__ import annotations

import logging
from pathlib import PurePosixPath
from typing import Any, BinaryIO

from registry import service
from registry.api.deps import ApiServices
from registry.api.errors import ApiException
from registry.api.runner import Job, JobKind, QueueFull
from registry.api.views import action_view, document_view
from registry.contracts import ActionView, DocumentView
from registry.context import require
from registry.ids import new_ulid
from registry.nodes.review import action_id as make_action_id
from registry.stores.ops_repo import NoDraftEdits, ReviewTaskRecord

log = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = ("md", "txt", "xlsx")
XLSX_MAGIC = b"PK\x03\x04"  # xlsx는 ZIP 파일이다
PROCESSABLE = {"uploaded": "start", "failed": "retry"}  # A-02: 상태 → 작업 종류
EDITABLE = ("in_review", "processing")  # 저장(A-05)을 받는 상태. 반영을 넣은 뒤(실행 전) 저장분은 다음 라운드 것으로 남는다


def queue_full(exc: QueueFull) -> ApiException:
    return ApiException(429, "QUEUE_FULL", "처리 대기열이 가득 찼습니다. 잠시 뒤 다시 시도해 주세요", {"detail": str(exc)})


# ---------------------------------------------------------------- 문서(A-01·A-02)


def display_name(filename: str | None) -> str:
    """표시용 원래 이름. 경로 부분은 버린다(저장 경로는 서버가 정한다)."""
    name = PurePosixPath((filename or "").replace("\\", "/")).name
    return name or "upload"


def _read_capped(stream: BinaryIO, max_bytes: int) -> bytes:
    data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ApiException(413, "FILE_TOO_LARGE", f"파일이 {max_bytes / 1_000_000:g}MB를 넘습니다",
                           {"max_bytes": max_bytes})
    return data


def upload(svc: ApiServices, filename: str | None, stream: BinaryIO, supplier: str | None,
           supplier_part_no: str | None) -> DocumentView:
    name = display_name(filename)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    unsupported = ApiException(415, "UNSUPPORTED_FILE_TYPE", "지원하지 않는 형식입니다. md, txt, xlsx 파일만 올릴 수 있어요.",
                               {"filename": name})
    if ext not in ALLOWED_EXTENSIONS:
        raise unsupported
    data = _read_capped(stream, svc.settings.upload.max_bytes)
    if ext == "xlsx" and not data.startswith(XLSX_MAGIC):  # 확장자만 바꾼 파일
        raise unsupported
    supplier = supplier or None
    products = require(svc.ctx.products, "products")
    if supplier is not None and supplier not in {s["code"] for s in products.list_suppliers()}:
        raise ApiException(422, "UNKNOWN_SUPPLIER", f"협력사 코드 {supplier}가 목록에 없습니다", {"supplier": supplier})
    doc_id = new_ulid()
    svc.upload_dir.mkdir(parents=True, exist_ok=True)
    path = svc.upload_dir / f"{doc_id}.{ext}"
    path.write_bytes(data)
    review_id, _ = service.register_document(svc.ctx, path, filename=name, supplier=supplier,
                                             supplier_part_no=supplier_part_no or None, status="uploaded",
                                             doc_id=doc_id)
    return document_view(svc.ctx, _task(svc, review_id))


def task_of_doc(svc: ApiServices, doc_id: str) -> ReviewTaskRecord:
    task = require(svc.ctx.ops, "ops").task_of_doc(doc_id)
    if task is None:
        raise ApiException(404, "DOCUMENT_NOT_FOUND", "문서를 찾을 수 없습니다")
    return task


def process(svc: ApiServices, doc_id: str) -> DocumentView:
    task = task_of_doc(svc, doc_id)
    kind = PROCESSABLE.get(task["status"])
    if kind is None:
        raise ApiException(409, "INVALID_STATE", "지금 상태에서는 처리할 수 없습니다", {"status": task["status"]})
    try:
        with svc.runner.slot() as submit:
            submit(Job(task["review_id"], kind))  # type: ignore[arg-type]
    except QueueFull as exc:
        raise queue_full(exc) from exc
    return document_view(svc.ctx, _task(svc, task["review_id"]))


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
    require(svc.ctx.ops, "ops").save_draft_edits(review_id, round_seen, edits, reviewer)


# ---------------------------------------------------------------- 재개 요청(A-12·A-06·A-07·A-13)

DECISION_ACTION: dict[str, str] = {"apply": "edit", "approve": "approve", "reject": "reject", "class": "set_class"}


def resume(svc: ApiServices, review_id: str, kind: JobKind, body: dict[str, Any]) -> tuple[ActionView, int]:
    """(ActionView, HTTP 상태). 같은 action_id의 같은 종류는 이미 있는 작업을 200으로(이중 클릭은 무해하다).

    검사 순서: 같은 요청 → 200, 라운드가 다르면 409 STALE_ROUND, 같은 라운드의 다른 종류면 409 ACTION_EXISTS,
    검토 대기가 아니면 409 INVALID_STATE, 승인인데 저장분이 있으면 409 PENDING_EDITS, 반영인데 저장분이 없으면 409 NO_PENDING_EDITS."""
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
    if kind == "approve":
        pending = ops.list_draft_edits(review_id)
        if pending:
            raise ApiException(409, "PENDING_EDITS", "반영하지 않은 저장분이 있습니다. 서버에 반영한 뒤 승인하세요",
                               {"prop_keys": sorted(pending)})
    decision = {"action": DECISION_ACTION[kind], **body}
    try:
        with svc.runner.slot() as submit:
            record, created = _create(svc, review_id, kind, action_id, round_seen, decision)
            if created:
                submit(Job(review_id, kind, action_id, record["request"]))
    except QueueFull as exc:
        raise queue_full(exc) from exc
    return action_view(record), 202 if created else 200


def _create(svc: ApiServices, review_id: str, kind: JobKind, action_id: str, round_seen: int,
            decision: dict[str, Any]) -> tuple[Any, bool]:
    ops = require(svc.ctx.ops, "ops")
    if kind != "apply":
        return ops.create_action(action_id=action_id, review_id=review_id, review_round=round_seen, kind=kind,
                                 request=decision)
    try:  # 한 운영 DB 트랜잭션에서 저장분을 edit 작업에 담고 지운다
        return ops.take_draft_edits_into_action(review_id, action_id=action_id, review_round=round_seen,
                                                request=decision)
    except NoDraftEdits as exc:
        raise ApiException(409, "NO_PENDING_EDITS", "반영할 저장분이 없습니다") from exc


def action_of(svc: ApiServices, action_id: str) -> ActionView:
    record = require(svc.ctx.ops, "ops").get_action(action_id)
    if record is None:
        raise ApiException(404, "ACTION_NOT_FOUND", "작업을 찾을 수 없습니다")
    return action_view(record)
