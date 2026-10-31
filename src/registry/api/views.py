"""운영 DB·제품 마스터 기록 → 9.2절 응답 모델. 판단하지 않고 그래프·스냅샷이 계산한 값을 옮긴다.

처리 단계(stages)는 실행기가 남긴 status·current_stage로만 그린다. 부품 제목·표시값은 스냅샷(part_label·property_specs)이 정한다.
"""

from __future__ import annotations

from typing import Any

from registry.api.errors import ApiException
from registry.contracts import (
    CONTRACT_VERSION, PIPELINE_STAGES, ActionView, ClassNode, DocumentRef, DocumentView, DraftView, PartExport, PartSummary, PartView,
    StageView,
)
from registry.context import RegistryContext, require
from registry.ontology.compiled import CompiledOntology
from registry.stores.ops_repo import ActionRecord, ReviewTaskRecord

REVIEW = PIPELINE_STAGES.index("review")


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


def document_view(ctx: RegistryContext, task: ReviewTaskRecord) -> DocumentView:
    ops = require(ctx.ops, "ops")
    doc = ops.get_source_doc(task["doc_id"])
    if doc is None:
        raise ApiException(404, "DOCUMENT_NOT_FOUND", "문서를 찾을 수 없습니다")
    payload = ops.current_payload(task["review_id"])
    earlier = ops.find_earlier_doc(doc["sha256"], doc["doc_id"])
    last = ops.latest_action(task["review_id"])
    current = "upload" if task["status"] == "uploaded" else task["current_stage"]
    return DocumentView(
        doc_id=doc["doc_id"], doc_no=doc["doc_no"], review_id=task["review_id"], review_no=task["review_no"],
        filename=doc["filename"], supplier=doc["supplier"], supplier_part_no=doc["supplier_part_no"],
        status=task["status"], current_stage=current, stages=stages(task["status"], current),  # type: ignore[arg-type]
        review_round=payload["review_round"] if payload else 0,
        part_no=task["part_no"] if task["status"] == "registered" else None, failed_reason=task["failed_reason"],
        last_action=action_view(last) if last else None,
        duplicate_of=DocumentRef(doc_id=earlier["doc_id"], doc_no=earlier["doc_no"], filename=earlier["filename"],
                                 uploaded_at=earlier["uploaded_at"]) if earlier else None,
        uploaded_at=doc["uploaded_at"], updated_at=task["updated_at"],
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


def draft_view(ctx: RegistryContext, task: ReviewTaskRecord, payload: dict[str, Any]) -> DraftView:
    check_payload_version(task, payload)
    drafts = require(ctx.ops, "ops").list_draft_edits(task["review_id"])
    return DraftView.model_validate({
        **payload, "document": document_view(ctx, task).model_dump(mode="json"),
        "pending_edits": {k: d["value"] for k, d in drafts.items()},
        "pending_edits_stale": any(d["review_round"] != payload["review_round"] for d in drafts.values()),
    })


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
    documents = require(ctx.ops, "ops").documents_by_ids(detail["doc_ids"])
    return PartView.model_validate({
        "part_no": detail["part_no"], "label": snapshot.part_label(detail["class_code"], detail["values"]),
        "class_code": detail["class_code"], "class_label": label, "path": path, "path_labels": path_labels,
        "values": values, "supplier_parts": detail["supplier_parts"], "documents": documents,
        "created_at": detail["created_at"] or "", "created_by_review": detail["created_by_review"],
        "origin": detail["record_origin"],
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
