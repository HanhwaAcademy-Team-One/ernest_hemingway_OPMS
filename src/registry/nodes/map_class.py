"""02 map_class. 코드가 후보를 정렬하고 LLM이 클래스와 근거를 고르며, 점수는 코드가 계산한다(PRD 7절, 부록 A.1).

LLM 출력 후처리: ① 후보 밖 class_code → null ② 원문에 없는 quote 버림 ③ 인용이 버려졌거나 구분 속성이 아닌 구분 근거 버림
④ 후보 밖 competing 버림 ⑤ direct_term은 term_in_text로 코드가 판정 ⑥ 7절 공식(구분 근거·형제 근거 게이트, 반올림)
LLM이 낸 confidence 같은 숫자는 쓰지 않는다(스키마에 없다).

사양서가 아닌 문서(KAN-119): 클래스가 없고, LLM이 부품 값이 없다고 답하고, 값 인용도 원문에서 확인되지 않으면 MappingFailed를
올린다(재시도하지 않는 오류라 service가 failed와 이유를 기록한다). 하나라도 어긋나면 지금처럼 검토 대기로 간다.
예외로 끝나면 이 노드의 출력은 State에 합쳐지지 않으므로, 판정 근거(LLM 판단 문장)는 예외 메시지에 싣고 모델·프롬프트 버전은
예외 직전에 review_task에 쓴다.
"""

from __future__ import annotations

import re
from typing import Any

from langgraph.runtime import Runtime

from registry.config import MappingSettings
from registry.context import RegistryContext, require, resolve_context
from registry.evidence import in_block
from registry.issues import make_issue
from registry.llm.client import invoke_structured, load_prompt, prompt_versions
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


_KEY_HEAD = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def evidence_key(prop_key: str) -> str:
    """LLM이 구분 근거의 속성 키에 라벨을 붙여 낸 경우('socketSize(육각구멍 크기)')의 키 부분. 키로 시작하지 않으면 그대로 둔다.
    판정은 키가 구분 속성과 같고 인용이 원문에 있을 때만 근거로 쓰므로, 라벨을 떼는 것만으로 근거가 느슨해지지 않는다."""
    head = _KEY_HEAD.match(prop_key.strip())
    return head.group() if head else prop_key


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
    found = {key for d in out.distinguishing_found  # ②·③
             if (key := evidence_key(d.prop_key)) in distinguishing and in_block(by_id, d.quote.block_id, d.quote.quote)}
    distinguishing_ok = all(p in found for p in distinguishing)
    direct = any(term_in_text(t, b["text"]) for t in leaf["terms"] for b in own)  # ⑤
    sibling_evidence = [p for p in snapshot.sibling_markers(chosen) if snapshot.property_seen(p, own)]
    signals = {"direct_term": direct, "distinguishing_ok": distinguishing_ok, "competing": competing,
               "sibling_evidence": sibling_evidence}
    return {"class_code": chosen, "class_signals": signals,
            "class_confidence": score(cfg, direct, distinguishing_ok, competing,
                                      gated=not distinguishing_ok or bool(sibling_evidence))}


class MappingFailed(ValueError):
    """클래스 매핑을 끝낼 수 없다: 사양서가 아니다(KAN-119). 같은 문서는 다시 해도 같으므로 재시도하지 않는 오류다
    (retry.TRANSIENT_ERRORS에 없다). service._drive가 failed_reason에 '{예외 이름}: {메시지}'로 남긴다."""


NOT_A_SPEC = "사양서가 아닙니다(사양·속성 값이 적힌 부분이 없음)"


def non_spec_reason(cfg: MappingSettings, out: ClassMappingOutput, blocks: list[Block], class_code: str | None) -> str | None:
    """사양서가 아니라고 실패로 끝낼 이유. 아래를 모두 만족할 때만 문구를, 아니면 None(검토 대기로 보낸다).
    ① 스위치가 켜졌다 ② 후처리 뒤 클래스가 없다 ③ LLM이 부품 값이 없다고 답했다 ④ 값 인용 중 원문에서 확인된 것이 없다.
    값이 있거나 애매한 문서는 사람이 보고, 실패는 검토 화면에서 구제할 수 없으므로 어긋나는 쪽은 모두 사람에게 보낸다."""
    if not cfg.fail_non_spec or class_code is not None or out.states_part_values:
        return None
    by_id = {b["block_id"]: b for b in blocks}
    if any(in_block(by_id, q.block_id, q.quote) for q in out.value_evidence):
        return None
    judged = " ".join(out.reason.split())
    if len(judged) > cfg.non_spec_reason_max_chars:
        judged = judged[:cfg.non_spec_reason_max_chars] + "…"
    return f"{NOT_A_SPEC}. LLM 판단: {judged}" if judged else NOT_A_SPEC


def record_failure_basis(ctx: RegistryContext, state: PipelineState) -> None:
    """실패 건의 판정 조건(모델·프롬프트 버전·고정 규칙 버전)을 review_task에 남긴다. 같은 값을 덮어쓰므로 다시 실행돼도 같다.
    운영 DB에 검토 건이 없는 실행(Studio에서 직접 입력)은 쓰지 않는다."""
    review_id = state.get("review_id")
    if ctx.ops is None or ctx.settings is None or not review_id or ctx.ops.get_review_task(review_id) is None:
        return
    ctx.ops.update_review_task(review_id, ontology_version=state.get("ontology_version"), model=ctx.settings.LLM_MODEL,
                               prompt_versions=prompt_versions())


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
    if (reason := non_spec_reason(cfg, out, blocks, result["class_code"])) is not None:
        record_failure_basis(ctx, state)
        raise MappingFailed(reason)
    return {**result, "class_candidates": candidates, "class_reason": out.reason,
            "issues_by_stage": {"map_class": low_confidence(result["class_confidence"], cfg.threshold)}}
