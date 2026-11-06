"""02 map_class. 코드가 후보를 정렬하고 LLM이 클래스와 근거를 고르며, 점수는 코드가 계산한다(PRD 7절, 부록 A.1).

LLM 출력 후처리: ① 후보 밖 class_code → null ② 원문에 없는 quote 버림 ③ 인용이 버려졌거나 구분 속성이 아닌 구분 근거 버림
④ 후보 밖 competing 버림 ⑤ direct_term은 term_in_text로 코드가 판정 ⑥ 7절 공식(구분 근거·형제 근거 게이트, 반올림)
LLM이 낸 confidence 같은 숫자는 쓰지 않는다(스키마에 없다).
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from registry.config import MappingSettings
from registry.context import RegistryContext, require, resolve_context
from registry.evidence import in_block
from registry.issues import make_issue
from registry.llm.client import invoke_structured, load_prompt
from registry.llm.render import blocks_json, candidates_table
from registry.llm.schemas import ClassMappingOutput
from registry.ontology.compiled import CompiledOntology
from registry.ontology.terms import term_in_text
from registry.state import Block, Issue, PipelineState


def rank_candidates(snapshot: CompiledOntology, blocks: list[Block], limit: int) -> list[dict[str, Any]]:
    """리프 클래스 전부를 표기가 원문에 있는지로 정렬한다. 거르지 않고, 상한을 넘을 때만 자른다."""
    ranked = []
    for leaf in snapshot.leaf_classes():
        hit = any(term_in_text(t, b["text"]) for t in leaf["terms"] for b in blocks)
        ranked.append({"class_code": leaf["class_code"], "label": leaf["label"], "rank_score": 1.0 if hit else 0.0})
    ranked.sort(key=lambda c: (-c["rank_score"], c["class_code"]))
    return ranked[:limit]


def score(cfg: MappingSettings, direct: bool, distinguishing_ok: bool, competing: list[str],
          gated: bool) -> float:
    """base + 직접 표기 + 구분 근거 − 경쟁 후보. 0~1로 자르고, 게이트에 걸리면 상한을 건 뒤 반올림한다."""
    w = cfg.score
    value = w.base + w.direct_term * direct + w.distinguishing * distinguishing_ok - w.competing_penalty * len(competing)
    value = min(max(value, 0.0), 1.0)
    if gated:
        value = min(value, w.distinguishing_missing_cap)
    return round(value, w.round_digits)


def own_only_blocks(state: PipelineState) -> list[Block]:
    """표기 신호(후보 정렬·직접 표기·형제 근거)를 볼 블록. 모든 후보가 함께 읽는 공통 블록은 뺀다(CR-012 M7)."""
    common = set(state.get("common_block_ids") or [])
    return [b for b in state["blocks"] if b["block_id"] not in common]


def postprocess(snapshot: CompiledOntology, blocks: list[Block], candidates: list[dict[str, Any]],
                out: ClassMappingOutput, cfg: MappingSettings, own: list[Block] | None = None) -> dict[str, Any]:
    """blocks는 인용 검증용(모든 블록), own은 직접 표기·형제 근거를 볼 블록(없으면 blocks)."""
    own = blocks if own is None else own
    by_id = {b["block_id"]: b for b in blocks}
    codes = {c["class_code"] for c in candidates}
    chosen = out.class_code if out.class_code in codes else None  # ①
    competing = sorted({c for c in out.competing if c in codes and c != chosen})  # ④
    if chosen is None:
        signals = {"direct_term": False, "distinguishing_ok": False, "competing": competing, "sibling_evidence": []}
        return {"class_code": None, "class_confidence": 0.0, "class_signals": signals}
    leaf = next(c for c in snapshot.leaf_classes() if c["class_code"] == chosen)
    distinguishing = list(leaf["distinguishing"])
    found = {d.prop_key for d in out.distinguishing_found  # ②·③
             if d.prop_key in distinguishing and in_block(by_id, d.quote.block_id, d.quote.quote)}
    distinguishing_ok = all(p in found for p in distinguishing)
    direct = any(term_in_text(t, b["text"]) for t in leaf["terms"] for b in own)  # ⑤
    sibling_evidence = [p for p in snapshot.sibling_markers(chosen) if snapshot.property_seen(p, own)]
    signals = {"direct_term": direct, "distinguishing_ok": distinguishing_ok, "competing": competing,
               "sibling_evidence": sibling_evidence}
    return {"class_code": chosen, "class_signals": signals,
            "class_confidence": score(cfg, direct, distinguishing_ok, competing,
                                      gated=not distinguishing_ok or bool(sibling_evidence))}


def low_confidence(confidence: float, threshold: float) -> list[Issue]:
    if confidence >= threshold:
        return []
    return [make_issue("map_class", "low_confidence", None,
                       f"클래스 매핑 점수 {confidence:g}이(가) 기준 {threshold:g}보다 낮습니다. 클래스를 확인해 주세요",
                       data={"score": confidence, "threshold": threshold})]


def map_class(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    cfg = require(ctx.settings, "settings").mapping
    snapshot = require(ctx.ontology, "ontology").load(state["ontology_version"])
    blocks = state["blocks"]
    own = own_only_blocks(state)
    candidates = rank_candidates(snapshot, own, cfg.max_candidates)
    prompt = load_prompt("class_mapping")
    messages = prompt.chat().format_messages(candidates=candidates_table(snapshot, candidates), blocks_json=blocks_json(blocks))
    info = runtime.execution_info
    out: ClassMappingOutput = invoke_structured(
        require(ctx.llm, "llm"), require(ctx.llm_budget, "llm_budget"), info.run_id if info else None,
        info.thread_id if info else None, prompt, ClassMappingOutput, messages)
    result = postprocess(snapshot, blocks, candidates, out, cfg, own)
    return {**result, "class_candidates": candidates, "class_reason": out.reason,
            "issues_by_stage": {"map_class": low_confidence(result["class_confidence"], cfg.threshold)}}
