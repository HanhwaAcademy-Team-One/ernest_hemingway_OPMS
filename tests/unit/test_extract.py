"""03 extract(PRD 부록 A.4 안전장치). 가짜 모델 + 기준 스냅샷, Neo4j·LLM 없이."""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any, Literal

from langgraph.runtime import ExecutionInfo, Runtime

from registry.config import PROJECT_ROOT
from registry.context import RegistryContext, require
from registry.llm.schemas import DocFieldOut, ExtractedProp, ExtractionOutput
from registry.nodes.extract import extract
from registry.state import Block
from tests.fakes import FakeLLM
from tests.ontology_util import BASE

SPECS = PROJECT_ROOT / "data" / "specs"
HEXBOLT_KEYS = [s["prop_key"] for s in BASE.property_specs("HexBolt") if s["prop_key"] not in BASE.fixed_values("HexBolt")]  # 고정 값(headType)은 묻지 않는다(0.20.0)


def prop(key: str, value: str | None, raw: str | None, block_id: str | None = "b2", *, presence: Literal["stated", "stated_none", "not_found"] = "stated",
         ambiguous: bool = False, confidence: float = 0.9, unit: str | None = None) -> ExtractedProp:
    return ExtractedProp(prop_key=key, presence=presence, value=value, unit=unit, raw_text=raw, block_id=block_id,
                         confidence=confidence, ambiguous=ambiguous, note=None)


def blocks_of(ctx: RegistryContext, name: str) -> list[Block]:
    return require(ctx.parsers, "parsers").parse(SPECS / name)


def run(ctx: RegistryContext, state: dict[str, Any], *outputs: ExtractionOutput) -> tuple[dict[str, Any], FakeLLM]:
    llm = FakeLLM({ExtractionOutput: list(outputs)})
    runtime = Runtime(context=dataclasses.replace(ctx, llm=llm),
                      execution_info=ExecutionInfo(checkpoint_id="c", checkpoint_ns="", task_id="t", thread_id="th",
                                                   run_id=str(uuid.uuid4())))
    return extract({"ontology_version": BASE.version, "class_code": "HexBolt", **state}, runtime), llm


def codes(result: dict[str, Any]) -> list[str]:
    return sorted(f"{i['code']}:{i['prop_key']}" for i in result["issues_by_stage"]["extract"])


def test_spec03_values_are_copied_as_written(ctx: RegistryContext) -> None:
    out = ExtractionOutput(props=[prop("threadSize", "M8", "M8-30"), prop("material", "STS", "STS", ambiguous=True)],
                           supplier_part_no=None)
    result, llm = run(ctx, {"blocks": blocks_of(ctx, "spec_03_bom_sts.txt")}, out)
    material = result["extracted"]["material"]
    assert (material["value"], material["raw_value"], material["evidence"]["methods"]) == ("STS", "STS", ["llm"])
    assert codes(result) == ["ambiguous:material"]
    assert result["property_specs"] == BASE.property_specs("HexBolt")
    assert '"block_id": "b2", "text": "BOLT, HEX M8-30 STS Zn"' in llm.prompts[0][1].content


def test_raw_text_not_in_block_caps_confidence(ctx: RegistryContext) -> None:
    out = ExtractionOutput(props=[prop("length", "30", "L=30mm", confidence=0.95)], supplier_part_no=None)
    result, _ = run(ctx, {"blocks": blocks_of(ctx, "spec_03_bom_sts.txt")}, out)
    assert result["extracted"]["length"]["evidence"]["confidence"] <= require(ctx.settings, "settings").extract.evidence_mismatch_confidence_cap
    assert codes(result) == ["evidence_mismatch:length"]


def test_unknown_props_dropped_missing_filled_confidence_clamped_duplicates_flagged(ctx: RegistryContext) -> None:
    out = ExtractionOutput(props=[prop("headHeight", "5", "M8"), prop("threadSize", "M8", "M8-30", confidence=1.7),
                                  prop("threadSize", "M10", "M8-30")], supplier_part_no=None)
    result, _ = run(ctx, {"blocks": blocks_of(ctx, "spec_03_bom_sts.txt")}, out)
    assert list(result["extracted"]) == HEXBOLT_KEYS
    assert result["extracted"]["threadSize"]["value"] == "M8"
    assert result["extracted"]["threadSize"]["evidence"]["confidence"] == 1.0
    assert result["extracted"]["strengthGrade"]["presence"] == "not_found"
    assert codes(result) == ["ambiguous:threadSize"]


def test_retry_replaces_only_targets_and_appends_attempt(ctx: RegistryContext) -> None:
    blocks = blocks_of(ctx, "spec_01_hexbolt_clean.md")
    first, _ = run(ctx, {"blocks": blocks, "retry_count": 0},
                   ExtractionOutput(props=[prop("threadSize", "M10", "M10×50", "b4"), prop("strengthGrade", None, None, None,
                                                                                        presence="not_found")],
                                    supplier_part_no=None))
    overrides = {"length": {"value": "55"}}
    state = {"blocks": blocks, **first, "retry_targets": ["strengthGrade"], "overrides": overrides,
             "issues_by_stage": {"extract": first["issues_by_stage"]["extract"]}}
    second, llm = run(ctx, state, ExtractionOutput(props=[prop("strengthGrade", "A4-80", "A4-80", "b6"),
                                                          prop("threadSize", "M12", "M10×50", "b4")], supplier_part_no=None))
    assert second["extracted"]["strengthGrade"]["value"] == "A4-80"
    assert second["extracted"]["threadSize"]["value"] == "M10"  # 대상이 아닌 속성은 직전 값 그대로
    assert (second["retry_count"], second["retry_targets"]) == (1, [])
    assert [a["retry_count"] for a in second["extraction_attempts"]] == [0, 1]
    assert second["extraction_attempts"][0]["props"]["strengthGrade"]["presence"] == "not_found"  # 첫 시도 값이 남는다
    assert list(second["extraction_attempts"][1]["props"]) == ["strengthGrade"]
    assert "overrides" not in second and state["overrides"] == overrides
    user = llm.prompts[0][1].content
    assert "### 재추출 요청" in user and "- strengthGrade(강도 등급)" in user


def test_spec05_supplier_part_no_from_document(ctx: RegistryContext) -> None:
    blocks = blocks_of(ctx, "spec_05_supplier_known.xlsx")
    out = ExtractionOutput(props=[], supplier_part_no=DocFieldOut(value="HB-0830", raw_text="HB-0830", block_id="Sheet1!A2"))
    result, _ = run(ctx, {"blocks": blocks}, out)
    assert result["doc_supplier_part_no"] == {"value": "HB-0830", "raw_text": "HB-0830", "block_id": "Sheet1!A2",
                                              "confidence": 1.0}


def test_supplier_part_no_not_in_document_is_dropped(ctx: RegistryContext) -> None:
    out = ExtractionOutput(props=[], supplier_part_no=DocFieldOut(value="ZZ-9999", raw_text="ZZ-9999", block_id="b2"))
    result, _ = run(ctx, {"blocks": blocks_of(ctx, "spec_03_bom_sts.txt")}, out)
    assert result["doc_supplier_part_no"] is None


def test_vocabulary_resolves_llm_ambiguity_for_concepts(ctx: RegistryContext) -> None:
    """'Zn'은 어휘표에서 아연도금 하나로 풀린다. LLM이 모호하다고 해도 이슈를 내지 않고 note만 남긴다."""
    out = ExtractionOutput(props=[prop("surfaceTreatment", "Zn", "Zn", ambiguous=True)], supplier_part_no=None)
    result, llm = run(ctx, {"blocks": blocks_of(ctx, "spec_03_bom_sts.txt")}, out)
    assert codes(result) == []
    assert result["extracted"]["surfaceTreatment"]["evidence"]["note"] == "LLM은 모호로 답했으나 어휘표로 해소"
    assert result["extracted"]["surfaceTreatment"]["value"] == "Zn"  # 값은 원문 그대로(변환은 normalize)
    assert "아연도금(Zn, Zn plating)" in llm.prompts[0][1].content  # 허용값 힌트에 개념별 표기


def test_ambiguity_stays_when_vocabulary_is_ambiguous(ctx: RegistryContext) -> None:
    out = ExtractionOutput(props=[prop("material", "STS", "STS", ambiguous=True)], supplier_part_no=None)
    result, _ = run(ctx, {"blocks": blocks_of(ctx, "spec_03_bom_sts.txt")}, out)
    assert codes(result) == ["ambiguous:material"]


def test_unflagged_unselectable_concept_is_left_to_normalize(ctx: RegistryContext) -> None:
    """'Stainless'를 LLM이 모호하지 않다고 해도 extract는 값을 바꾸지 않는다. 선택 불가 개념이라 normalize가
    candidates와 ambiguous를 낸다(5절 불변식, Step 6). 여기서는 extract가 이슈를 만들지 않고 어휘표가 모호로 보는 것까지 본다."""
    blocks = [{"block_id": "b1", "kind": "text", "text": "재질: Stainless", "page": None, "sheet": None, "cell": None}]
    out = ExtractionOutput(props=[prop("material", "Stainless", "Stainless", "b1")], supplier_part_no=None)
    result, _ = run(ctx, {"blocks": blocks}, out)
    assert codes(result) == [] and result["extracted"]["material"]["value"] == "Stainless"
    assert BASE.resolve_term("material", "Stainless") == {"code": None, "candidates": ["SUS304", "SUS316"], "ambiguous": True}


# ------------------------------------------------------------------ 여러 부품 문서의 협력사 품번(CR-012 M9)

def _spn_out() -> ExtractionOutput:
    return ExtractionOutput(props=[], supplier_part_no=DocFieldOut(value="HB-0830", raw_text="HB-0830", block_id="Sheet1!A2"))


def test_multi_candidate_document_drops_supplier_part_no(ctx: RegistryContext) -> None:
    """후보 블록이 기록된 입력이면 LLM이 문서에서 읽은 협력사 품번을 State에 남기지 않는다."""
    blocks = blocks_of(ctx, "spec_05_supplier_known.xlsx")
    result, _ = run(ctx, {"blocks": blocks, "candidate_block_ids": [b["block_id"] for b in blocks]}, _spn_out())
    assert result["doc_supplier_part_no"] is None
    plain, _ = run(ctx, {"blocks": blocks}, _spn_out())
    assert plain["doc_supplier_part_no"]["value"] == "HB-0830"  # 후보가 하나인 문서는 지금과 같다


def test_multi_candidate_reextract_and_after_set_class_also_drop_it(ctx: RegistryContext) -> None:
    blocks = blocks_of(ctx, "spec_05_supplier_known.xlsx")
    multi = {"blocks": blocks, "candidate_block_ids": [b["block_id"] for b in blocks]}
    stale = {"value": "HB-0830", "raw_text": "HB-0830", "block_id": "Sheet1!A2", "confidence": 1.0}
    reextract, _ = run(ctx, {**multi, "retry_targets": ["length"], "doc_supplier_part_no": stale, "extracted": {}},
                       _spn_out())  # 재추출: 앞 시도의 값이 있어도 비운다
    assert reextract["doc_supplier_part_no"] is None
    after_set_class, _ = run(ctx, {**multi, "class_code": "HexFlangeBolt", "doc_supplier_part_no": None}, _spn_out())
    assert after_set_class["doc_supplier_part_no"] is None
    single, _ = run(ctx, {"blocks": blocks, "retry_targets": ["length"], "doc_supplier_part_no": stale, "extracted": {}},
                    _spn_out())
    assert single["doc_supplier_part_no"] == stale  # 후보가 하나면 재추출이 기존 값을 지킨다(지금 동작)
