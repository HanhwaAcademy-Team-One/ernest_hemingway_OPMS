"""03 extract. LLM이 클래스의 속성 명세대로 원문 값을 옮겨 적고, 코드가 안전장치를 건다(PRD 7절, 부록 A.2~A.4).

안전장치: 1 raw_text가 그 블록에 없으면 confidence 상한 + evidence_mismatch(협력사 품번은 버림) 2 명세 밖 속성 버림
3 빠진 속성은 not_found, confidence는 0~1로 자르고 같은 키가 두 번 오면 첫 항목 + ambiguous 4 ambiguous=true → ambiguous 이슈.
  단 개념형 값이 어휘표(resolve_term)로 선택 가능한 개념 하나로 풀리면 모호가 아니다(note만 남긴다. 예: 'Zn' = 아연도금)
5 재추출이면 대상 속성만 교체, retry_count + 1, retry_targets 비움 6 시도마다 extraction_attempts 추가
7 overrides·quote_overrides는 읽지도 쓰지도 않는다 8 Evidence.trace_id, methods=["llm"]
견적(협력사·단가): 협력사 이름은 doc_supplier(원문 블록에 없거나 길이 상한을 넘으면 버리고 evidence_mismatch), 단가·통화·수량·금액은
doc_quote(원문 블록에 없으면 confidence 상한 + evidence_mismatch)에 원문 값 그대로 둔다. 통화가 문서에 없으면 없는 대로 둔다(추측 금지).
재추출이면 직전에 읽은 값을 그대로 둔다(재추출 대상은 속성뿐이다).
"""

from __future__ import annotations

import json
from typing import Any

from langgraph.runtime import Runtime

from registry.config import ExtractSettings
from registry.context import RegistryContext, require, resolve_context
from registry.evidence import in_block
from registry.issues import make_issue
from registry.llm.client import invoke_structured, load_prompt
from registry.llm.render import blocks_json, property_specs_table
from registry.llm.schemas import DocFieldOut, ExtractedProp, ExtractionOutput
from registry.ontology.compiled import CompiledOntology
from registry.quote_rules import QUOTE_KEYS
from registry.state import Block, DocField, Issue, PipelineState, PropValue
from registry.tracing import current_trace_id


def retry_section(state: PipelineState, targets: list[str], specs: dict[str, dict[str, Any]]) -> str:
    """재추출 대상 속성, 그 속성의 직전 문제(이슈 메시지), 직전 값만 넣는다."""
    issues = [i for stage in ("extract", "normalize", "validate") for i in (state.get("issues_by_stage") or {}).get(stage, [])
              if i["prop_key"] in targets]
    lines = []
    for key in targets:
        problems = "; ".join(f"{i['code']}: {i['message']}" for i in issues if i["prop_key"] == key) or "-"
        lines.append(f"- {key}({specs[key]['label'] if key in specs else key}): {problems}")
    extracted = state.get("extracted") or {}
    previous = {k: {"presence": v["presence"], "value": v["value"], "unit": v["unit"], "raw_text": v["evidence"]["raw_text"],
                    "block_id": v["evidence"]["block_id"], "note": v["evidence"]["note"]}
                for k, v in extracted.items() if k in targets}
    return load_prompt("extract_retry").fragment().format(targets="\n".join(lines),
                                                          previous=json.dumps(previous, ensure_ascii=False, indent=2))


def not_found(key: str, trace_id: str | None) -> PropValue:
    return {"prop_key": key, "value": None, "unit": None, "raw_value": None, "raw_unit": None, "candidates": None,
            "presence": "not_found",
            "evidence": {"raw_text": None, "block_id": None, "methods": ["llm"], "confidence": 0.0, "trace_id": trace_id,
                         "note": None}}


RESOLVED_NOTE = "LLM은 모호로 답했으나 어휘표로 해소"


def resolved_by_vocabulary(snapshot: CompiledOntology, spec: dict[str, Any], value: str | None) -> bool:
    """개념형 값이 선택 가능한 개념 하나로 풀리는가. 모호하거나 못 풀면 거짓(LLM의 표시를 따른다)."""
    if spec["datatype"] != "concept" or not value:
        return False
    found = snapshot.resolve_term(spec["prop_key"], value)
    return found["code"] is not None and not found["ambiguous"]


def to_prop(p: ExtractedProp, spec: dict[str, Any], snapshot: CompiledOntology, blocks: dict[str, Block],
            cfg: ExtractSettings, trace_id: str | None) -> tuple[PropValue, list[Issue]]:
    label = spec["label"]
    if p.presence == "not_found":
        pv = not_found(p.prop_key, trace_id)
        pv["evidence"]["note"] = p.note
        return pv, []
    issues: list[Issue] = []
    confidence = min(max(p.confidence, 0.0), 1.0)
    if not in_block(blocks, p.block_id, p.raw_text):
        confidence = min(confidence, cfg.evidence_mismatch_confidence_cap)
        issues.append(make_issue("extract", "evidence_mismatch", p.prop_key,
                                 f"{label}의 근거 '{p.raw_text}'이(가) 원문 블록 {p.block_id}에 없습니다",
                                 data={"raw_text": p.raw_text, "block_id": p.block_id}))
    note = p.note
    if p.ambiguous and resolved_by_vocabulary(snapshot, spec, p.value):
        note = f"{RESOLVED_NOTE}(LLM: {p.note})" if p.note else RESOLVED_NOTE
    elif p.ambiguous:
        issues.append(make_issue("extract", "ambiguous", p.prop_key,
                                 f"{label} '{p.value}'은(는) 여러 값으로 읽힙니다: {p.note or '원문 확인 필요'}",
                                 data={"note": p.note}))
    pv: PropValue = {"prop_key": p.prop_key, "value": p.value, "unit": p.unit, "raw_value": p.value, "raw_unit": p.unit,
                     "candidates": None, "presence": p.presence,
                     "evidence": {"raw_text": p.raw_text, "block_id": p.block_id, "methods": ["llm"], "confidence": confidence,
                                  "trace_id": trace_id, "note": note}}
    return pv, issues


def safeguard(out: ExtractionOutput, snapshot: CompiledOntology, specs: dict[str, dict[str, Any]], wanted: list[str],
              blocks: dict[str, Block], cfg: ExtractSettings, trace_id: str | None) -> tuple[dict[str, PropValue], list[Issue]]:
    """안전장치 1~4. wanted(명세 속성 또는 재추출 대상)만 남기고 빠진 것은 not_found로 채운다."""
    props: dict[str, PropValue] = {}
    issues: list[Issue] = []
    for p in out.props:
        if p.prop_key not in wanted:
            continue
        if p.prop_key in props:
            issues.append(make_issue("extract", "ambiguous", p.prop_key, f"{specs[p.prop_key]['label']} 값이 두 번 나와 첫 값을 썼습니다",
                                     data={"duplicate": p.value}))
            continue
        props[p.prop_key], found = to_prop(p, specs[p.prop_key], snapshot, blocks, cfg, trace_id)
        issues += found
    for key in wanted:
        props.setdefault(key, not_found(key, trace_id))
    return {k: props[k] for k in wanted}, issues


def doc_supplier_part_no(out: ExtractionOutput, blocks: dict[str, Block]) -> DocField | None:
    spn = out.supplier_part_no
    if spn is None or not in_block(blocks, spn.block_id, spn.raw_text):
        return None
    return {"value": spn.value, "raw_text": spn.raw_text, "block_id": spn.block_id, "confidence": 1.0}


SUPPLIER_KEY = "supplier"  # evidence_mismatch 이슈의 prop_key(협력사 이름)


def doc_supplier(out: ExtractionOutput, blocks: dict[str, Block], max_chars: int) -> tuple[DocField | None, list[Issue]]:
    """문서에서 읽은 협력사 이름. 근거가 원문 블록에 없거나 길이 상한(normalize.max_value_length)을 넘으면 버린다."""
    found = out.supplier
    if found is None:
        return None, []
    if not in_block(blocks, found.block_id, found.raw_text) or len(found.value) > max_chars:
        return None, [make_issue("extract", "evidence_mismatch", SUPPLIER_KEY,
                                 f"협력사의 근거 '{found.raw_text}'이(가) 원문 블록 {found.block_id}에 없거나 너무 깁니다",
                                 data={"raw_text": found.raw_text, "block_id": found.block_id})]
    return {"value": found.value, "raw_text": found.raw_text, "block_id": found.block_id, "confidence": 1.0}, []


def quote_prop(key: str, field: DocFieldOut, blocks: dict[str, Block], cfg: ExtractSettings,
               trace_id: str | None) -> tuple[PropValue, list[Issue]]:
    """견적 값 하나를 원문 그대로 PropValue로. 근거가 원문 블록에 없으면 confidence 상한 + evidence_mismatch(값은 남긴다)."""
    confidence, issues = 1.0, []
    if not in_block(blocks, field.block_id, field.raw_text):
        confidence = cfg.evidence_mismatch_confidence_cap
        issues.append(make_issue("extract", "evidence_mismatch", key,
                                 f"견적 {key}의 근거 '{field.raw_text}'이(가) 원문 블록 {field.block_id}에 없습니다",
                                 data={"raw_text": field.raw_text, "block_id": field.block_id}))
    return {"prop_key": key, "value": field.value, "unit": None, "raw_value": field.value, "raw_unit": None,
            "candidates": None, "presence": "stated",
            "evidence": {"raw_text": field.raw_text, "block_id": field.block_id, "methods": ["llm"],
                         "confidence": confidence, "trace_id": trace_id, "note": None}}, issues


def doc_quote(out: ExtractionOutput, blocks: dict[str, Block], cfg: ExtractSettings,
              trace_id: str | None) -> tuple[dict[str, PropValue], list[Issue]]:
    """문서에서 읽은 견적 원문 값(읽은 키만)."""
    quote: dict[str, PropValue] = {}
    issues: list[Issue] = []
    for key in QUOTE_KEYS:
        field = getattr(out, key)
        if field is not None:
            quote[key], found = quote_prop(key, field, blocks, cfg, trace_id)
            issues += found
    return quote, issues


def render(snapshot: CompiledOntology, state: PipelineState, specs: list[dict[str, Any]], targets: list[str]) -> Any:
    info = snapshot.class_info(state["class_code"] or "") or {}
    return load_prompt("extract").chat().format_messages(
        class_label=info.get("label", state["class_code"]), class_code=state["class_code"],
        class_path=" > ".join(info.get("path_labels", [])), property_specs=property_specs_table(snapshot, specs),
        blocks_json=blocks_json(state["blocks"]),
        retry_section=retry_section(state, targets, {s["prop_key"]: s for s in specs}) if targets else "")


def extract(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    settings = require(ctx.settings, "settings")
    cfg = settings.extract
    snapshot = require(ctx.ontology, "ontology").load(state["ontology_version"])
    specs = snapshot.property_specs(state.get("class_code") or "")
    keys = [s["prop_key"] for s in specs]
    targets = [k for k in state.get("retry_targets") or [] if k in keys]
    info = runtime.execution_info
    retry_count = int(state.get("retry_count") or 0) + (1 if targets else 0)  # 이 시도의 번호(첫 시도 0)
    out: ExtractionOutput = invoke_structured(
        require(ctx.llm, "llm"), require(ctx.llm_budget, "llm_budget"), info.run_id if info else None,
        info.thread_id if info else None, load_prompt("extract"), ExtractionOutput, render(snapshot, state, specs, targets),
        retry_count=retry_count)
    trace_id = current_trace_id()
    blocks = {b["block_id"]: b for b in state["blocks"]}
    props, issues = safeguard(out, snapshot, {s["prop_key"]: s for s in specs}, targets or keys, blocks, cfg, trace_id)
    supplier, quote = None, {}
    if targets and (state.get("doc_supplier") or state.get("doc_quote")):  # 재추출: 직전에 읽은 견적을 그대로 둔다(아래 kept가 이슈도 남긴다)
        supplier, quote, quote_issues = state.get("doc_supplier"), state.get("doc_quote") or {}, []
    else:
        supplier, supplier_issues = doc_supplier(out, blocks, settings.normalize.max_value_length)
        quote, quote_issues = doc_quote(out, blocks, cfg, trace_id)
        quote_issues = supplier_issues + quote_issues
    if targets:  # 재추출: 대상 속성만 교체하고, 대상 밖 속성의 직전 extract 이슈는 그대로 둔다
        kept = [i for i in (state.get("issues_by_stage") or {}).get("extract", []) if i["prop_key"] not in targets]
        extracted = {**(state.get("extracted") or {}), **props}
        issues = kept + issues + quote_issues
        doc_spn = state.get("doc_supplier_part_no") or doc_supplier_part_no(out, blocks)
    else:
        extracted, doc_spn = props, doc_supplier_part_no(out, blocks)
        issues = issues + quote_issues
    if state.get("candidate_block_ids"):  # 여러 부품 문서는 문서에서 읽은 협력사 품번을 쓰지 않는다(CR-012 M9)
        doc_spn = None
    return {
        "property_specs": specs,
        "extracted": extracted,
        "extraction_attempts": [*(state.get("extraction_attempts") or []),
                                {"retry_count": retry_count, "props": props, "trace_id": trace_id}],
        "doc_supplier_part_no": doc_spn,
        "doc_supplier": supplier,
        "doc_quote": quote,
        "retry_count": retry_count,
        "retry_targets": [],
        "issues_by_stage": {"extract": issues},
    }
