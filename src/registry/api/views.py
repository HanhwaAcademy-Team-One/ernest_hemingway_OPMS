"""운영 DB·제품 마스터 기록 → 9.2절 응답 모델. 판단하지 않고 그래프·스냅샷이 계산한 값을 옮긴다.

처리 단계(stages)는 실행기가 남긴 status·current_stage로만 그린다. 부품 제목·표시값은 스냅샷(part_label·property_specs)이 정한다.
온톨로지 제안 값(DraftView의 넷, DocumentView.proposal_state)은 운영 DB 제안 행·결정 이력과 현재 스냅샷으로
proposals/followup.py의 순수 함수가 계산한다(CR-003 E23·E24·E33). 저장된 payload는 바꾸지 않는다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from registry import agent_review, review_queue
from registry.api.errors import ApiException
from registry.api.split_views import candidate_info  # CR-012
from registry.contracts import (
    CONTRACT_VERSION, PIPELINE_STAGES, ActionView, CandidateSummary, ClassNode, ClassSuggestion, DocumentRef, DocumentView, DraftView,
    OntologyProposalSummary, OntologyProposalView, PartExport, PartSummary, PartView, ProposalCheckItem, ProposalCheckView,
    ProposalDecisionView, ProposalQuote, ProposalSummaryCounts,
    PipelineStage, ProposalState, ProposedClassView, ProposedConceptView, ProposedConstraintView, ProposedKeyProperty,
    ProposedPropertyView, RecheckHint, ResumeAction, ReviewReasons, StageView, UploadBatchRef,
)
from registry.contracts import PartSearchCriterionView, PartSearchHit, PartSearchPage, SearchPropertyView  # CR-005
from registry.contracts import SEARCH_SCHEMA_MAX_PAGE_SIZE
from registry.context import RegistryContext, require
from registry.lifecycle import resume_actions_for
from registry.ontology.compiled import CompiledOntology
from registry.part_search import Criterion, SearchResult  # CR-005
from registry.proposals import followup
from registry.proposals.digest import content_digest
from registry.proposals.records import (
    ERROR_MESSAGES, DecisionRecord, ProposalDeps, ProposalRecord, ProposalSummaryRecord, proposal_key,
)
from registry.sources.media import source_kind_of
from registry.stores.ops_repo import ActionRecord, ReviewTaskRecord, SourceDocRecord, UploadBatchRecord

REVIEW = PIPELINE_STAGES.index("review")


def display_stage(status: str, current_stage: str | None) -> PipelineStage | None:
    """화면에 보일 지금 단계. 업로드만 끝난 건(uploaded)은 upload, 나머지는 실행기가 기록한 단계다(DocumentView·후보 줄 공통)."""
    return "upload" if status == "uploaded" else cast(PipelineStage | None, current_stage)


def candidate_summaries(tasks: Sequence[ReviewTaskRecord]) -> list[CandidateSummary]:
    """A-03의 candidates: 같은 문서의 검토 건을 후보 번호 순(tasks_of_doc 순서 그대로)으로 한 줄씩."""
    return [CandidateSummary(
        review_id=t["review_id"], review_no=t["review_no"], candidate_no=t["candidate_no"],
        label=t["candidate_label"] or None, status=t["status"], current_stage=display_stage(t["status"], t["current_stage"]),
        class_code=t["class_code"], part_no=t["part_no"] if t["status"] == "registered" else None)
        for t in tasks if t["candidate_no"] is not None]


def stages(status: str, current_stage: str | None) -> list[StageView]:
    """status와 current_stage(실행기가 기록한 지금 단계)로 여덟 단계의 상태를 그린다.
    처리 중인데 단계가 없으면 대기열에서 차례를 기다리는 중이다(업로드만 끝남)."""
    if status == "uploaded" or (status == "processing" and current_stage not in PIPELINE_STAGES):
        return [StageView(name=s, state="done" if i == 0 else "waiting") for i, s in enumerate(PIPELINE_STAGES)]
    if status == "registered":
        return [StageView(name=s, state="done") for s in PIPELINE_STAGES]
    if status == "rejected":
        return [StageView(name=s, state="done" if i <= REVIEW else "waiting") for i, s in enumerate(PIPELINE_STAGES)]
    at = REVIEW if status in ("in_review", "needs_review") or current_stage not in PIPELINE_STAGES else (
        PIPELINE_STAGES.index(current_stage))  # type: ignore[arg-type]
    here = "failed" if status == "failed" else "running"
    return [StageView(name=s, state="done" if i < at else here if i == at else "waiting")
            for i, s in enumerate(PIPELINE_STAGES)]


def action_view(record: ActionRecord) -> ActionView:
    return ActionView.model_validate({k: record[k] for k in ("action_id", "review_id", "kind", "status", "result",  # type: ignore[literal-required]
                                                             "error")})


def batch_ref(ctx: RegistryContext, doc: SourceDocRecord,
              batches: Mapping[str, UploadBatchRecord] | None = None) -> UploadBatchRef | None:
    """문서를 올린 묶음(CR-006). batches를 주면(A-11) 그것에서만 찾고, 없으면 운영 DB에서 하나를 읽는다."""
    batch_id = doc["batch_id"]
    if batch_id is None:
        return None
    batch = batches.get(batch_id) if batches is not None else require(ctx.ops, "ops").get_upload_batch(batch_id)
    if batch is None:  # 묶음 행은 문서보다 먼저 쓰므로 정상 경로에는 없다(reconcile이 볼 일)
        return None
    return UploadBatchRef(batch_id=batch["batch_id"], kind=batch["kind"], filename=batch["filename"])  # type: ignore[arg-type]  # DB 문자열


@dataclass(frozen=True)
class PageReads:
    """목록(A-11·A-21)이 쪽 단위로 한 번에 읽은 값(B2-FIX-B). 키가 없으면 없는 것이다(행마다 다시 읽지 않는다)."""

    payloads: Mapping[str, dict[str, Any]]  # review_id → 현재 라운드 payload
    earlier: Mapping[str, SourceDocRecord]  # doc_id → 같은 내용을 먼저 올린 다른 문서
    actions: Mapping[str, ActionRecord]  # review_id → 마지막 작업


def page_reads(ctx: RegistryContext, tasks: Sequence[ReviewTaskRecord],
               docs: Mapping[str, SourceDocRecord]) -> PageReads:
    """쪽의 payload·먼저 올린 문서·마지막 작업을 각각 한 문장으로 읽는다(OpsRepo 묶음 읽기)."""
    ops = require(ctx.ops, "ops")
    ids = [t["review_id"] for t in tasks]
    return PageReads(payloads=ops.current_payloads(ids),
                     earlier=ops.earlier_docs({d["doc_id"]: d["sha256"] for d in docs.values()}),
                     actions=ops.latest_actions(ids))


def document_view(ctx: RegistryContext, task: ReviewTaskRecord, proposal_state: ProposalState | None = None, *,
                  doc: SourceDocRecord | None = None,
                  batches: Mapping[str, UploadBatchRecord] | None = None,
                  queue: QueueFacts | None = None,
                  reads: PageReads | None = None) -> DocumentView:
    """proposal_state는 proposal_states()·draft_view가 계산한 값을 그대로 받는다(제안이 없으면 None).
    doc·batches는 목록(A-11)이 미리 읽은 값이다. source_kind·batch·relative_path(CR-006)는 항상 채운다(보관 안 함·묶음 아님은 null).
    queue는 목록이 쪽 단위로 한 번에 읽은 저장분 수·재확인 힌트다(CR-004 6.6절). 없으면 이 검토 건 하나만 읽는다.
    reads는 목록이 쪽 단위로 읽은 payload·먼저 올린 문서·마지막 작업이다(B2-FIX-B). 없으면 이 검토 건 하나만 읽는다."""
    ops = require(ctx.ops, "ops")
    doc = doc if doc is not None else ops.get_source_doc(task["doc_id"])
    if doc is None:
        raise ApiException(404, "DOCUMENT_NOT_FOUND", "문서를 찾을 수 없습니다")
    if reads is not None:
        payload = reads.payloads.get(task["review_id"])
        earlier = reads.earlier.get(doc["doc_id"])
        last = reads.actions.get(task["review_id"])
    else:
        payload = ops.current_payload(task["review_id"])
        earlier = ops.find_earlier_doc(doc["sha256"], doc["doc_id"])
        last = ops.latest_action(task["review_id"])
    current = display_stage(task["status"], task["current_stage"])
    return DocumentView(
        doc_id=doc["doc_id"], doc_no=doc["doc_no"], review_id=task["review_id"], review_no=task["review_no"],
        filename=doc["filename"], supplier=doc["supplier"], supplier_part_no=doc["supplier_part_no"],
        status=task["status"], current_stage=current, stages=stages(task["status"], current),
        review_round=payload["review_round"] if payload else 0,
        part_no=task["part_no"] if task["status"] == "registered" else None, failed_reason=task["failed_reason"],
        last_action=action_view(last) if last else None,
        duplicate_of=DocumentRef(doc_id=earlier["doc_id"], doc_no=earlier["doc_no"], filename=earlier["filename"],
                                 uploaded_at=earlier["uploaded_at"]) if earlier else None,
        proposal_state=proposal_state, uploaded_at=doc["uploaded_at"], updated_at=task["updated_at"],
        source_kind=source_kind_of(doc["storage_key"]), batch=batch_ref(ctx, doc, batches),
        relative_path=doc["relative_path"],
        candidate=candidate_info(task, doc), plan_state=doc["plan_status"],  # type: ignore[arg-type]  # CR-012. DB 문자열
        **_queue_fields(ctx, task, payload, queue),
    )


class PayloadOutdated(Exception):
    """운영 DB에 저장된 검토 payload의 contract_version이 현재 계약과 다르다. 읽을 때 몰래 바꾸지 않고
    A-04·A-05가 409로 알린다(이전은 운영 명령의 몫)."""

    def __init__(self, review_id: str, stored_version: str | None) -> None:
        super().__init__(review_id)
        self.review_id = review_id
        self.stored_version = stored_version


def check_payload_version(task: ReviewTaskRecord, payload: dict[str, Any]) -> None:
    """저장된 payload가 현재 CONTRACT_VERSION으로 만든 것이 아니면 PayloadOutdated. 검증·쓰기 전에 부른다."""
    stored = payload.get("contract_version")
    if stored != CONTRACT_VERSION:
        raise PayloadOutdated(task["review_id"], None if stored is None else str(stored))


def draft_view(ctx: RegistryContext, task: ReviewTaskRecord, payload: dict[str, Any], proposals: ProposalDeps,
               prompt_version: Callable[[], str]) -> DraftView:
    check_payload_version(task, payload)
    ops = require(ctx.ops, "ops")
    drafts = ops.list_draft_edits(task["review_id"])
    records = proposals.store.for_review(task["review_id"])
    suggestion = suggestion_of(ctx, task, payload, records)
    document = document_view(ctx, task, followup.proposal_state(records, suggestion))
    assignment = followup.class_assignment(ops.list_review_actions(task["review_id"]), payload)
    return DraftView.model_validate({
        **payload, "document": document.model_dump(mode="json"),
        "pending_edits": {k: d["value"] for k, d in drafts.items()},
        "pending_edits_stale": any(d["review_round"] != payload["review_round"] for d in drafts.values()),
        "ontology_proposal": latest_proposal_view(proposals, records),
        "class_suggestion": suggestion.model_dump(mode="json") if suggestion else None,
        "can_request_proposal": can_request_proposal(ctx, task, payload, records, prompt_version),
        "class_assignment": assignment.model_dump(mode="json") if assignment else None,
        "resume_actions": resume_actions(task, payload),
        "agent_assessment": agent_assessment(task, payload),
    })


# ---------------------------------------------------------------- 온톨로지 제안(CR-003)


def latest_proposal_view(proposals: ProposalDeps, records: Sequence[ProposalRecord]) -> dict[str, Any] | None:
    """A-04의 ontology_proposal: 보일 제안 중 최신과 그 마지막 웹 판단(CR-010, 쿼리 하나). 자동 시도 실패만 있으면
    None이다(followup.visible, KAN-88). 화면은 제안이 없을 때처럼 버튼만 그린다."""
    shown = followup.visible(records)
    if not shown:
        return None
    last = proposals.store.last_decisions([shown[0].proposal_id]).get(shown[0].proposal_id)
    return proposal_view(shown[0], last).model_dump(mode="json")


def current_snapshot(ctx: RegistryContext) -> CompiledOntology:
    ontology = require(ctx.ontology, "ontology")
    return ontology.load(ontology.current_version())


def proposal_key_of(ctx: RegistryContext, review_id: str, review_round: int,
                    prompt_version: Callable[[], str]) -> tuple[str, str, str]:
    """(base_version, prompt_version, proposal_key). base_version은 요청 시점의 현재 버전이다(E22)."""
    base = require(ctx.ontology, "ontology").current_version()
    prompt = prompt_version()
    return base, prompt, proposal_key(review_id, review_round, base, prompt)


def can_request_proposal(ctx: RegistryContext, task: ReviewTaskRecord, payload: Mapping[str, Any],
                         records: Sequence[ProposalRecord], prompt_version: Callable[[], str]) -> bool:
    """누르면 새 작업이 생기는가(E2): A-17과 같은 키로 request_state가 '새 작업'인가."""
    *_, key = proposal_key_of(ctx, task["review_id"], int(payload["review_round"]), prompt_version)
    return followup.request_state(task, payload, records, key).outcome == "new"


def suggestion_of(ctx: RegistryContext, task: ReviewTaskRecord, payload: Mapping[str, Any],
                  records: Sequence[ProposalRecord]) -> ClassSuggestion | None:
    """사람이 승인한 제안이 있을 때만 현재 스냅샷을 읽는다(판단은 followup.class_suggestion)."""
    if not any(followup.human_approved(r) for r in records):
        return None
    return followup.class_suggestion(task, payload, records, current_snapshot(ctx))


def proposal_states(ctx: RegistryContext, proposals: ProposalDeps, tasks: Sequence[ReviewTaskRecord], *,
                    payloads: Mapping[str, dict[str, Any]] | None = None) -> dict[str, ProposalState | None]:
    """검토 건마다 목록 배지(A-03·A-11). 제안 행은 한 번에 읽고, payload는 승인된 제안이 있는 건만 읽는다.
    payloads를 주면(목록이 쪽 단위로 읽은 값, B2-FIX-B) 그것에서만 찾는다."""
    by_review = proposals.store.for_reviews([t["review_id"] for t in tasks])
    ops = require(ctx.ops, "ops")
    out: dict[str, ProposalState | None] = {}
    for task in tasks:
        records = by_review.get(task["review_id"], [])
        suggestion = None
        if any(followup.human_approved(r) for r in records):
            payload = payloads.get(task["review_id"]) if payloads is not None else ops.current_payload(task["review_id"])
            suggestion = suggestion_of(ctx, task, payload, records) if payload else None
        out[task["review_id"]] = followup.proposal_state(records, suggestion)
    return out


def _quote(d: Mapping[str, Any]) -> ProposalQuote:
    return ProposalQuote(block_id=d["block_id"], quote=d["quote"])


def _class(d: Mapping[str, Any]) -> ProposedClassView:
    keys = [ProposedKeyProperty(prop=k["prop"], blocking=k["blocking"], weight=k.get("weight"),
                                tolerance=k.get("tolerance"), tolerance_type=k.get("tolerance_type"))
            for k in d.get("key_properties") or []]
    return ProposedClassView(code=d["code"], parent=d["parent"], label_ko=d["label_ko"], label_en=d.get("label_en"),
                             definition=d["definition"], terms=list(d.get("terms") or []), key_properties=keys,
                             distinguishing=list(d.get("distinguishing") or []), quote=_quote(d["quote"]))


def _property(d: Mapping[str, Any]) -> ProposedPropertyView:
    return ProposedPropertyView(key=d["key"], label_ko=d["label_ko"], label_en=d.get("label_en"), datatype=d["datatype"],
                                canonical_unit=d.get("canonical_unit"), scheme=d.get("scheme"), quote=_quote(d["quote"]))


def _constraint(d: Mapping[str, Any]) -> ProposedConstraintView:
    return ProposedConstraintView(class_code=d["class_code"], prop=d["prop"], required=d["required"],
                                  suggested_required=d["suggested_required"], reused=d["reused"])


def _concept(d: Mapping[str, Any]) -> ProposedConceptView:
    return ProposedConceptView(scheme=d["scheme"], code=d["code"], pref_label=d["pref_label"], broader=d.get("broader"),
                               quote=_quote(d["quote"]))


def _check_items(d: Mapping[str, Any], key: str) -> list[ProposalCheckItem]:
    return [ProposalCheckItem(code=i["code"], target=i.get("target"), message=i["message"]) for i in d.get(key) or []]


def _check(d: Mapping[str, Any] | None) -> ProposalCheckView | None:
    if d is None:
        return None
    return ProposalCheckView(errors=_check_items(d, "errors"), warnings=_check_items(d, "warnings"),
                             impacts=list(d.get("impacts") or []))


def decision_view(decided: DecisionRecord, status: str, digest: str) -> ProposalDecisionView:
    """판단 행 → 응답. current는 '이 판단이 지금 유효한가'(도착 상태 = 지금 상태이고 지문 = 지금 지문, J15)를 서버가 정한다."""
    return ProposalDecisionView(
        decision_id=decided.decision_id, seq=decided.seq, decision=decided.decision, from_status=decided.from_status,
        to_status=decided.to_status, reviewer=decided.reviewer, comment=decided.comment,
        content_digest=decided.content_digest, basis_version=decided.basis_version, decided_at=decided.decided_at,
        current=decided.to_status == status and decided.content_digest == digest)


def proposal_view(record: ProposalRecord, last: DecisionRecord | None = None) -> OntologyProposalView:
    """제안 행 → 응답. 내용은 관리자 수정본이 있으면 수정본, 없으면 정규형 제안이다. llm_output(원본)은 내보내지 않는다.
    계약 필드만 골라 옮긴다(정규형에 계약 밖 키가 있어도 응답에 섞이지 않는다). 오류 문장은 코드별 고정 문장이다(E42).
    last는 마지막 웹 판단(CR-010, store.state·last_decisions가 읽은 것)이다."""
    body: Mapping[str, Any] = record.edited or record.draft or {}
    return OntologyProposalView(
        proposal_id=record.proposal_id, review_id=record.review_id, review_round=record.review_round,
        status=record.status, base_version=record.base_version, requested_by=record.requested_by,
        requested_at=record.requested_at, request_count=record.request_count,
        target_class=followup.target_of(record),
        classes=[_class(c) for c in body.get("classes") or []],
        properties=[_property(p) for p in body.get("properties") or []],
        constraints=[_constraint(c) for c in body.get("constraints") or []],
        concepts=[_concept(c) for c in body.get("concepts") or []],
        reason=body.get("reason"), check=_check(record.check_result),
        decided_by=record.decided_by, decision_reason=record.decision_reason, applied_version=record.applied_version,
        superseded_by=record.superseded_by, error_code=record.error_code,
        error=ERROR_MESSAGES[record.error_code] if record.error_code else None,
        last_decision=decision_view(last, record.status, content_digest(record)) if last else None,
    )


def summary_counts(body: Mapping[str, Any] | None, check: Mapping[str, Any] | None) -> ProposalSummaryCounts:
    """A-33 목록의 개수. 표기는 새 클래스의 표기 수 합이다."""
    body = body or {}
    classes = list(body.get("classes") or [])
    return ProposalSummaryCounts(
        classes=len(classes), properties=len(body.get("properties") or []), concepts=len(body.get("concepts") or []),
        terms=sum(len(c.get("terms") or []) for c in classes),
        check_errors=len((check or {}).get("errors") or []), check_warnings=len((check or {}).get("warnings") or []))


def target_label(body: Mapping[str, Any] | None, target: str | None) -> str | None:
    """목표 클래스의 라벨(제안 본문의 label_ko, LLM 문자열). 본문에 없는 클래스(기존 클래스 목표)면 None."""
    for c in (body or {}).get("classes") or []:
        if c.get("code") == target:
            return str(c.get("label_ko") or c.get("label_en") or target)
    return None


def proposal_summary(row: ProposalSummaryRecord, review_no: str | None,
                     last: DecisionRecord | None) -> OntologyProposalSummary:
    """A-33 목록 한 줄. 목표 클래스(target_of 규칙)와 지문은 저장소가 계산한 값이다."""
    target = row.target_class
    return OntologyProposalSummary(
        proposal_id=row.proposal_id, review_id=row.review_id, review_no=review_no, status=row.status,
        base_version=row.base_version, target_class=target, target_label=target_label(row.body, target),
        requested_by=row.requested_by, requested_at=row.requested_at, updated_at=row.updated_at,
        counts=summary_counts(row.body, row.check_result),
        last_decision=decision_view(last, row.status, row.content_digest) if last else None)


def _class_parts(snapshot: CompiledOntology, class_code: str) -> tuple[str, list[str], list[str]]:
    info = snapshot.class_info(class_code) or {"label": class_code, "path": [class_code], "path_labels": [class_code]}
    return info["label"], list(info["path"]), list(info["path_labels"])


def part_summary(snapshot: CompiledOntology, row: dict[str, Any]) -> PartSummary:
    label, _, path_labels = _class_parts(snapshot, row["class_code"])
    return PartSummary(part_no=row["part_no"], label=snapshot.part_label(row["class_code"], row["values"]),
                       class_code=row["class_code"], class_label=label, path_labels=path_labels,
                       created_at=row["created_at"] or "")


def _display(spec: dict[str, Any], value: Any, snapshot: CompiledOntology) -> str:
    if spec["datatype"] == "concept":
        concept = snapshot.concepts.get(str(value))
        return concept.pref_label if concept else str(value)
    if spec["datatype"] == "decimal" and isinstance(value, int | float):
        return f"{value:g} {spec['canonical_unit']}" if spec["canonical_unit"] else f"{value:g}"
    return str(value)


class ProvenanceMissing(Exception):
    """출처 기록(record_origin)이 없는 품목(이전 전 데이터). 추정하지 않고 A-09가 409로 알린다(CR-002 D10)."""

    def __init__(self, part_no: str) -> None:
        super().__init__(part_no)
        self.part_no = part_no


# 부품 상세가 한 번에 읽는 단가 수의 상한. 목록 쪽 크기의 계약 경계(SEARCH_SCHEMA_MAX_PAGE_SIZE)와 같다. 넘으면 supplies_total이 더 크다
PART_SUPPLIES_LIMIT = SEARCH_SCHEMA_MAX_PAGE_SIZE


def supply_groups(ctx: RegistryContext, snapshot: CompiledOntology, part_no: str) -> tuple[list[dict[str, Any]], int]:
    """부품의 협력사별 단가를 통화별 그룹(통화 코드순)으로. (그룹, 저장된 단가 전체 수). 합산·환산은 하지 않는다.
    통화 이름은 스냅샷 개념의 라벨이고 없는 코드(스냅샷에 없는 통화)는 코드 그대로다."""
    products = require(ctx.products, "products")
    rows, total = products.list_supplies(None, part_no, 1, PART_SUPPLIES_LIMIT)
    if not rows:
        return [], total
    names = {s["code"]: s["name"] for s in products.list_suppliers()}
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:  # list_supplies가 협력사 코드순으로 준다
        groups.setdefault(row["currency"], []).append({
            "supplier": row["supplier"], "supplier_name": names.get(row["supplier"]) or row["supplier"],
            "unit_price": row["unit_price"], "source": row["source"], "review_id": row["review_id"]})
    return [{"currency": code, "currency_label": snapshot.concepts[code].pref_label if code in snapshot.concepts else code,
             "rows": groups[code]} for code in sorted(groups)], total


def part_view(ctx: RegistryContext, snapshot: CompiledOntology, detail: dict[str, Any]) -> PartView:
    """상세 dict → PartView. 저장소가 준 record_origin이 None이면 ProvenanceMissing(서버는 출처를 추정하지 않는다)."""
    if detail["record_origin"] is None:
        raise ProvenanceMissing(detail["part_no"])
    label, path, path_labels = _class_parts(snapshot, detail["class_code"])
    values = [{"prop_key": spec["prop_key"], "label": spec["label"], "datatype": spec["datatype"],
               "value": detail["values"][spec["prop_key"]],
               "unit": spec["canonical_unit"] if spec["datatype"] == "decimal" else None,
               "display": _display(spec, detail["values"][spec["prop_key"]], snapshot)}
              for spec in snapshot.property_specs(detail["class_code"])
              if detail["values"].get(spec["prop_key"]) is not None]
    # CR-006: 키 대신 원본 종류. CR-012 v1.3: 그 품번으로 등록·연결된 검토 건만
    linked = require(ctx.ops, "ops").documents_by_ids(detail["doc_ids"], part_no=detail["part_no"])
    documents = [{**{k: v for k, v in d.items() if k != "storage_key"}, "source_kind": source_kind_of(d["storage_key"])}
                 for d in linked]
    supplies, supplies_total = supply_groups(ctx, snapshot, detail["part_no"])
    return PartView.model_validate({
        "part_no": detail["part_no"], "label": snapshot.part_label(detail["class_code"], detail["values"]),
        "class_code": detail["class_code"], "class_label": label, "path": path, "path_labels": path_labels,
        "values": values, "supplier_parts": detail["supplier_parts"], "documents": documents,
        "created_at": detail["created_at"] or "", "created_by_review": detail["created_by_review"],
        "origin": detail["record_origin"], "supplies": supplies, "supplies_total": supplies_total,
    })


def part_export(detail: dict[str, Any]) -> PartExport:
    return PartExport.model_validate({
        "part_no": detail["part_no"], "class_code": detail["class_code"], "values": detail["values"],
        "supplier_parts": [{"supplier": s["supplier"], "supplier_part_no": s["supplier_part_no"]}
                           for s in detail["supplier_parts"]],
        "doc_ids": detail["doc_ids"],
    })


def class_tree(snapshot: CompiledOntology, counts: dict[str, int]) -> list[ClassNode]:
    """스냅샷의 클래스 계층. part_count는 자기와 하위 클래스 품목 수의 합."""
    children: dict[str | None, list[str]] = {}
    for code, cls in snapshot.classes.items():
        children.setdefault(cls.parent, []).append(code)

    def node(code: str) -> ClassNode:
        kids = [node(c) for c in sorted(children.get(code, []))]
        return ClassNode(code=code, label=_class_parts(snapshot, code)[0], leaf=snapshot.is_leaf(code),
                         part_count=counts.get(code, 0) + sum(k.part_count for k in kids), children=kids)

    return [node(code) for code in sorted(children.get(None, []))]


# ---------------------------------------------------------------- 부품 속성 검색(CR-005, A-22·A-23)
# part_search가 계산한 해석·일치·점수를 옮기고 표시 문구만 스냅샷으로 만든다(PS16). 판단하지 않는다


def search_property_views(rows: Sequence[Mapping[str, Any]]) -> list[SearchPropertyView]:
    """A-23. part_search.search_properties가 만든 칸 정의 → 계약 모델(순서 그대로)."""
    return [SearchPropertyView.model_validate(row) for row in rows]


def _criterion_spec(c: Criterion) -> dict[str, Any]:
    return {"datatype": c.datatype, "canonical_unit": c.unit}


def _criterion_display(snapshot: CompiledOntology, c: Criterion) -> str:
    """예: "재질 = SUS304·SUS316", "길이 25~35 mm", "길이 ≥ 25 mm", "길이 ≤ 35 mm"."""
    if c.kind == "equals":
        return f"{c.label} = " + "·".join(_display(_criterion_spec(c), v, snapshot) for v in c.values)
    unit = f" {c.unit}" if c.unit else ""
    if c.low is not None and c.high is not None:
        return f"{c.label} {c.low:g}~{c.high:g}{unit}"
    if c.low is not None:
        return f"{c.label} ≥ {c.low:g}{unit}"
    return f"{c.label} ≤ {c.high:g}{unit}"


def _criterion_view(snapshot: CompiledOntology, c: Criterion) -> PartSearchCriterionView:
    return PartSearchCriterionView.model_validate({
        "prop_key": c.prop_key, "label": c.label, "datatype": c.datatype, "kind": c.kind, "values": list(c.values),
        "min": c.low, "max": c.high, "unit": c.unit, "display": _criterion_display(snapshot, c), "notes": list(c.notes),
        "inferred": c.inferred, "blocking": bool(c.blocking_in)})


def _hit_view(snapshot: CompiledOntology, item: Mapping[str, Any], criteria: Sequence[Criterion]) -> PartSearchHit:
    """행 하나 → PartSummary 필드 + 점수 + 조건별 일치(criteria 순서). 값 표시는 그 부품 클래스의 명세로."""
    specs = {s["prop_key"]: s for s in snapshot.property_specs(item["class_code"])}
    matched = []
    for c, hit in zip(criteria, item["hits"], strict=True):
        value = item["values"].get(c.prop_key)
        display = None if value is None else _display(specs.get(c.prop_key, _criterion_spec(c)), value, snapshot)
        matched.append({"prop_key": c.prop_key, "hit": hit, "display": display})
    summary = part_summary(snapshot, dict(item))
    return PartSearchHit.model_validate({**summary.model_dump(), "score": item["score"], "matched": matched})


def part_search_page(snapshot: CompiledOntology, result: SearchResult) -> PartSearchPage:
    """A-22. part_search.search의 결과 → 응답(조건 문구·값 표시를 붙인다)."""
    return PartSearchPage(
        items=[_hit_view(snapshot, item, result.criteria) for item in result.items], total=result.total,
        page=result.page, size=result.size, class_code=result.class_code, mode=result.mode,
        criteria=[_criterion_view(snapshot, c) for c in result.criteria], scanned=result.scanned)


# ---------------------------------------------------------------- 검토 대기(CR-004 D7·D9·D10)


@dataclass(frozen=True)
class QueueFacts:
    """쪽 단위로 한 번에 읽은 검토 대기 재료. pending은 저장분 수, hints는 OpsRepo.recheck_hints의 값(없는 건은 키가 없다)."""

    pending: Mapping[str, int] = field(default_factory=dict)
    hints: Mapping[str, tuple[list[str], int]] = field(default_factory=dict)


def queue_facts(ctx: RegistryContext, tasks: Sequence[ReviewTaskRecord]) -> QueueFacts:
    """in_review 검토 건의 저장분 수(1문장)와 재확인 힌트(1문장, 창 함수). in_review가 없으면 읽지 않는다."""
    ids = [t["review_id"] for t in tasks if t["status"] == "in_review"]
    if not ids:
        return QueueFacts()
    ops = require(ctx.ops, "ops")
    cap = require(ctx.settings, "settings").review_queue.recheck_part_nos_max
    return QueueFacts(pending=ops.draft_edit_counts(ids), hints=ops.recheck_hints(ids, cap))


def _queue_fields(ctx: RegistryContext, task: ReviewTaskRecord, payload: Mapping[str, Any] | None,
                  queue: QueueFacts | None) -> dict[str, ReviewReasons | RecheckHint | None]:
    """DocumentView.review_reasons·recheck. in_review가 아니면 둘 다 null, payload가 없으면 사유는 null(D10).
    판단은 review_queue의 순수 함수가 한다(묶음·사유·재확인 힌트를 옮길 뿐)."""
    if task["status"] != "in_review":
        return {"review_reasons": None, "recheck": None}
    facts = queue if queue is not None else queue_facts(ctx, [task])
    review_id = task["review_id"]
    reasons = (review_queue.review_reasons(payload, facts.pending.get(review_id, 0), stored_group=task["queue_group"])
               if payload else None)
    return {"review_reasons": reasons, "recheck": review_queue.recheck_hint(facts.hints.get(review_id))}


def agent_assessment(task: ReviewTaskRecord, payload: Mapping[str, Any]) -> dict[str, Any] | None:
    """DraftView.agent_assessment(CR-013): in_review면 저장된 payload의 에이전트 판정(읽을 때 계산, 저장하지 않는다), 아니면 null.
    검토 대기 목록의 review_reasons.agent_assessment와 같은 함수(agent_review.assess)다."""
    if task["status"] != "in_review":
        return None
    return agent_review.assess(payload).model_dump(mode="json")


def resume_actions(task: ReviewTaskRecord, payload: Mapping[str, Any]) -> list[ResumeAction]:
    """DraftView.resume_actions(D7): in_review면 payload allowed_actions에 lifecycle.resume_actions_for를 적용한 값, 아니면 [].
    A-19 사전 검사(requests.resume)와 같은 함수다."""
    if task["status"] != "in_review":
        return []
    return resume_actions_for(payload.get("allowed_actions") or [])  # type: ignore[return-value]
