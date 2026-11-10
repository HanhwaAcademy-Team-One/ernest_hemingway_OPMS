"""KAN-113 비교 실험의 구성 스위치(docs/changes/KAN-113-ontology-ablation.md 7절).

    none  ⓐ LLM만: 분류·추출은 온톨로지 어휘 없이(클래스 코드·속성 키 이름만), 정규화·검증 끔, 중복은 LLM 판정
    vocab ⓑ LLM + 온톨로지 어휘: 분류·추출은 지금 노드, 정규화·검증 끔, 중복은 LLM 판정(ⓐ와 같음)
    full  ⓒ 온톨로지 전체: 지금 그래프 그대로
    full_class  ⓒ + 같은 종류끼리만 비교: 지금 dedupe의 후보 중 문서와 클래스가 다른 품번을 뺀다(제안서 3단계 '후보 비교에 class_code',
                지금 코드에 없는 규칙을 평가에서만 시험한다). 강도 등급 키는 온톨로지 사본(eval/variants.py)으로 따로 바꾼다

평가 전용이다. build_graph(node_overrides=...)로만 끼우고 운영 그래프·src/에는 없다. ⓐ·ⓑ의 LLM 중복 판정은
CLAUDE.md 원칙 3(그래프에서 LLM은 map_class·extract만)의 평가 전용 예외다(사용자 결정 11/09). 바꾼 노드는 State 형식만
지금 노드와 맞추고(검토 화면 payload·auto_decide가 읽는 키), 온톨로지 규칙(개념 해소·단위 변환·값 표·검증·중복 점수)은 쓰지 않는다.
ⓐ·ⓑ는 예약·등록을 건너뛴다(값이 정규형이 아니라 등록 단계의 재검증·재판정이 의미 없고, 실험 지표는 첫 검토 시점과 auto_decide에서 잰다).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml
from langgraph.runtime import Runtime
from pydantic import BaseModel

from registry.context import RegistryContext, require, resolve_context
from registry.issues import make_issue
from registry.nodes.dedupe import dedupe as pipeline_dedupe
from registry.llm.client import Prompt, invoke_structured, parse_prompt
from registry.llm.render import blocks_json
from registry.state import DupCandidate, PipelineState, PropValue
from registry.tracing import current_trace_id

MODES = ("none", "vocab", "full", "full_class")
Mode = Literal["none", "vocab", "full", "full_class"]
PROMPT_DIR = Path(__file__).resolve().parent / "prompts"
EVAL_PROMPTS = ("baseline_class", "baseline_extract", "baseline_dedupe")
DRY_RUN_PART_NO = "DRY-RUN"  # ⓐ·ⓑ의 예약 자리표시(Neo4j에 쓰지 않는다)
NUMBER = re.compile(r"^\s*-?\d+(\.\d+)?\s*$")
NodeFn = Callable[..., dict[str, Any]]


# ---------------------------------------------------------------- 평가 전용 프롬프트·스키마


@cache
def eval_prompt(name: str) -> Prompt:
    return parse_prompt(name, (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8"))


def eval_prompt_versions() -> dict[str, str]:
    return {n: eval_prompt(n).version for n in EVAL_PROMPTS}


def eval_prompt_hashes() -> dict[str, str]:
    return {n: eval_prompt(n).sha256 for n in EVAL_PROMPTS}


class BaselineClassOutput(BaseModel):
    reason: str
    class_code: str | None


class BaselineProp(BaseModel):
    prop_key: str
    value: str | None
    unit: str | None
    raw_text: str | None
    block_id: str | None


class BaselineExtractOutput(BaseModel):
    props: list[BaselineProp]
    supplier_part_no: str | None


class BaselineDedupeOutput(BaseModel):
    reason: str
    duplicate_of: str | None
    verdict: Literal["confirmed", "suspected"] | None


def _call(state: PipelineState, runtime: Runtime[RegistryContext], name: str, schema: type[BaseModel],
          **variables: str) -> Any:
    ctx = resolve_context(runtime)
    info = runtime.execution_info
    prompt = eval_prompt(name)
    return invoke_structured(require(ctx.llm, "llm"), require(ctx.llm_budget, "llm_budget"),
                             info.run_id if info else None, info.thread_id if info else None,
                             prompt, schema, prompt.chat().format_messages(**variables))


# ---------------------------------------------------------------- 카탈로그(ⓐ·ⓑ 중복 판정에 주는 등록 부품 전체)


def load_catalog(seed_dir: Path) -> list[dict[str, Any]]:
    """평가 DB 시드(registry eval prepare --seed-dir과 같은 폴더)의 부품 전체. 평가 하네스가 읽어 노드에 넘긴다."""
    parts = yaml.safe_load((seed_dir / "parts.yaml").read_text(encoding="utf-8"))["parts"]
    return [{"part_no": p["part_no"], "class_code": p["class"], "props": p["props"],
             "supplier_part_nos": [f"{s['supplier']}:{s['supplier_part_no']}" for s in p.get("supplier_parts") or []]}
            for p in parts]


# ---------------------------------------------------------------- ⓐ 분류·추출(온톨로지 어휘 없이)


def baseline_map_class(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    """클래스 코드 목록만 주고 고르게 한다. 코드가 목록 밖이면 null. 점수 공식이 없으므로 고르면 1, 못 고르면 0(저신뢰 경로)."""
    snapshot = require(resolve_context(runtime).ontology, "ontology").load(state["ontology_version"])
    codes = [c["class_code"] for c in snapshot.leaf_classes()]
    out: BaselineClassOutput = _call(state, runtime, "baseline_class", BaselineClassOutput,
                                     class_codes="\n".join(codes), blocks_json=blocks_json(state["blocks"]))
    chosen = out.class_code if out.class_code in codes else None
    issues = [] if chosen else [make_issue("map_class", "low_confidence", None, "ⓐ 구성: 클래스를 고르지 못했습니다")]
    return {"class_code": chosen, "class_confidence": 1.0 if chosen else 0.0, "class_reason": out.reason,
            "class_candidates": [{"class_code": c, "label": c, "rank_score": 0.0} for c in codes],
            "class_signals": {"direct_term": False, "distinguishing_ok": False, "competing": [], "sibling_evidence": []},
            "issues_by_stage": {"map_class": issues}}


def _prop(key: str, p: BaselineProp | None, trace_id: str | None) -> PropValue:
    stated = p is not None and p.value is not None
    return {"prop_key": key, "value": p.value if stated else None, "unit": p.unit if stated else None,
            "raw_value": p.value if stated else None, "raw_unit": p.unit if stated else None, "candidates": None,
            "presence": "stated" if stated else "not_found",
            "evidence": {"raw_text": p.raw_text if stated else None, "block_id": p.block_id if stated else None,
                         "methods": ["llm"], "confidence": 1.0 if stated else 0.0, "trace_id": trace_id, "note": None}}


def baseline_extract(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    """속성 키 이름만 주고 옮겨 적게 한다(라벨·동의어·개념 코드·단위·값 표 없음). 키 목록은 채점과 State 형식을 맞추려고 쓴다."""
    snapshot = require(resolve_context(runtime).ontology, "ontology").load(state["ontology_version"])
    specs = snapshot.property_specs(state.get("class_code") or "")
    keys = [s["prop_key"] for s in specs]
    out: BaselineExtractOutput = _call(state, runtime, "baseline_extract", BaselineExtractOutput,
                                       class_code=str(state.get("class_code")), prop_keys="\n".join(keys),
                                       blocks_json=blocks_json(state["blocks"]))
    trace_id = current_trace_id()
    got: dict[str, BaselineProp] = {}
    for p in out.props:
        got.setdefault(p.prop_key, p)
    props = {k: _prop(k, got.get(k), trace_id) for k in keys}
    spn = out.supplier_part_no
    doc_spn = {"value": spn, "raw_text": spn, "block_id": None, "confidence": 1.0} if spn else None
    return {"property_specs": specs, "extracted": props, "doc_supplier_part_no": doc_spn, "retry_count": 0,
            "retry_targets": [], "extraction_attempts": [{"retry_count": 0, "props": props, "trace_id": trace_id}],
            "issues_by_stage": {"extract": []}}


# ---------------------------------------------------------------- ⓐ·ⓑ 정규화·검증 끔


def plain_value(value: Any) -> Any:
    """숫자 문자열만 숫자로 바꾼다(형식 변환). 단위 변환·개념 해소·값 표 채우기는 하지 않는다."""
    if isinstance(value, str) and NUMBER.match(value):
        return float(value)
    return value


def passthrough_normalize(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    normalized = {k: {**v, "value": plain_value(v["value"])} for k, v in (state.get("extracted") or {}).items()}
    return {"normalized": normalized, "issues_by_stage": {"normalize": []}}


def no_validate(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    return {"retry_targets": [], "issues_by_stage": {"validate": []}}


# ---------------------------------------------------------------- ⓐ·ⓑ 중복은 LLM 판정


def document_values(state: PipelineState) -> dict[str, Any]:
    return {"class_code": state.get("class_code"),
            "props": {k: v["value"] for k, v in (state.get("normalized") or {}).items()},
            "supplier": state.get("supplier"),
            "supplier_part_no": state.get("supplier_part_no") or (state.get("doc_supplier_part_no") or {}).get("value")}


def llm_dedupe(catalog: list[dict[str, Any]]) -> NodeFn:
    by_no = {p["part_no"]: p for p in catalog}
    catalog_json = json.dumps(catalog, ensure_ascii=False)

    def dedupe(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        out: BaselineDedupeOutput = _call(
            state, runtime, "baseline_dedupe", BaselineDedupeOutput, catalog_json=catalog_json,
            document_values_json=json.dumps(document_values(state), ensure_ascii=False),
            blocks_json=blocks_json(state["blocks"]))
        part = by_no.get(out.duplicate_of or "")
        if part is None or out.verdict is None:  # 목록 밖 품번이나 판정 없음은 '후보 없음'
            return {"duplicates": [], "issues_by_stage": {"dedupe": []}}
        dup: DupCandidate = {"part_no": part["part_no"], "class_code": part["class_code"],
                             "score": 1.0 if out.verdict == "confirmed" else 0.8, "verdict": out.verdict, "capped": False,
                             "via": "key_props", "supplier_part_source": None, "matched": {}, "conflicts": {},
                             "part_values": dict(part["props"])}
        issues = ([make_issue("dedupe", "duplicate_confirmed", None, f"ⓐ·ⓑ 구성: LLM이 {part['part_no']}과(와) 같은 부품으로 판정")]
                  if out.verdict == "confirmed" else [])
        return {"duplicates": [dup], "issues_by_stage": {"dedupe": issues}}

    return dedupe


# ---------------------------------------------------------------- ⓐ·ⓑ 예약·등록 건너뜀


def skip_reserve(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    return {"part_no": DRY_RUN_PART_NO, "issues_by_stage": {"reserve": []}}


def skip_register(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    return {"register_outcome": "dry_run", "issues_by_stage": {"register": []}}


# ---------------------------------------------------------------- ⓒ + 같은 종류끼리만 비교(full_class)


def same_class_dedupe(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    """지금 dedupe를 그대로 돌리고, 문서와 클래스가 다른 후보를 뺀다. 확정 중복 이슈는 남은 후보로 다시 만든다."""
    out = pipeline_dedupe(state, runtime)
    cls = state.get("class_code")
    kept = [d for d in out["duplicates"] if d["class_code"] == cls]
    issues = [i for i in out["issues_by_stage"]["dedupe"] if i["code"] != "duplicate_confirmed"]
    confirmed = [d["part_no"] for d in kept if d["verdict"] == "confirmed"]
    if confirmed:
        issues.append(make_issue("dedupe", "duplicate_confirmed", None,
                                 f"기존 품번 {', '.join(confirmed)}과(와) 같은 부품입니다(같은 종류끼리만 비교)",
                                 data={"part_nos": confirmed}))
    return {"duplicates": kept, "issues_by_stage": {"dedupe": issues}}


def node_overrides(mode: Mode, catalog: list[dict[str, Any]]) -> Mapping[str, NodeFn]:
    if mode == "full":
        return {}
    if mode == "full_class":
        # 등록 단계의 중복 재판정(register)은 지금 코드라 다른 종류 후보를 다시 찾아 stale로 되돌린다. 지표는 첫 검토에서 재므로
        # ⓐ·ⓑ처럼 예약·등록을 건너뛴다
        return {"dedupe": same_class_dedupe, "reserve_part_no": skip_reserve, "register": skip_register}
    shared: dict[str, NodeFn] = {"normalize": passthrough_normalize, "validate": no_validate,
                                 "dedupe": llm_dedupe(catalog), "reserve_part_no": skip_reserve,
                                 "register": skip_register}
    if mode == "vocab":
        return shared
    if mode == "none":
        return {**shared, "map_class": baseline_map_class, "extract": baseline_extract}
    raise ValueError(f"알 수 없는 구성: {mode!r}")
