"""02 map_class(PRD 7절 매핑 점수, 부록 A.1 후처리). 가짜 모델 + 기준 스냅샷, Neo4j·LLM 없이."""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

from langgraph.runtime import ExecutionInfo, Runtime

from registry.config import PROJECT_ROOT
from registry.context import RegistryContext, require
from registry.llm.schemas import ClassMappingOutput, DistinguishingEvidence, Quote
from registry.nodes.map_class import map_class
from registry.state import Block
from tests.fakes import FakeLLM
from tests.ontology_util import BASE

SPEC_04 = PROJECT_ROOT / "data" / "specs" / "spec_04_flange_inch.md"


def block(text: str, block_id: str = "b1") -> Block:
    return {"block_id": block_id, "kind": "text", "text": text, "page": None, "sheet": None, "cell": None}


def output(class_code: str | None, *, quotes: list[tuple[str, str]] = (), flange: tuple[str, str] | None = None,
           competing: list[str] = ()) -> ClassMappingOutput:
    return ClassMappingOutput(
        evidence=[Quote(block_id=b, quote=q) for b, q in quotes], reason="테스트", class_code=class_code,
        distinguishing_found=[DistinguishingEvidence(prop_key="flangeDiameter", quote=Quote(block_id=flange[0], quote=flange[1]))]
        if flange else [], competing=list(competing))


def run(ctx: RegistryContext, blocks: list[Block], out: ClassMappingOutput) -> tuple[dict[str, Any], FakeLLM]:
    llm = FakeLLM({ClassMappingOutput: [out]})
    runtime = Runtime(context=dataclasses.replace(ctx, llm=llm),
                      execution_info=ExecutionInfo(checkpoint_id="c", checkpoint_ns="", task_id="t", thread_id="th",
                                                   run_id=str(uuid.uuid4())))
    return map_class({"blocks": blocks, "ontology_version": BASE.version}, runtime), llm


def threshold(ctx: RegistryContext) -> float:
    return require(ctx.settings, "settings").mapping.threshold


def spec04_blocks(ctx: RegistryContext) -> list[Block]:
    assert ctx.parsers is not None
    return ctx.parsers.parse(SPEC_04)


def test_out_of_candidate_class_becomes_null_with_zero_score(ctx: RegistryContext) -> None:
    result, _ = run(ctx, [block("육각볼트 M8")], output("Admin", competing=["HexFlangeBolt", "Nope"]))
    assert result["class_code"] is None and result["class_confidence"] == 0.0
    assert result["class_signals"] == {"direct_term": False, "distinguishing_ok": False, "competing": ["HexFlangeBolt"],
                                       "sibling_evidence": []}
    assert [i["code"] for i in result["issues_by_stage"]["map_class"]] == ["low_confidence"]


def test_all_leaves_are_candidates_ranked_by_terms(ctx: RegistryContext) -> None:
    result, llm = run(ctx, [block("육각플랜지볼트 M8")], output("HexFlangeBolt"))
    assert [c["class_code"] for c in result["class_candidates"]] == ["HexFlangeBolt", "HexBolt"]
    assert [c["rank_score"] for c in result["class_candidates"]] == [1.0, 0.0]
    user = llm.prompts[0][1].content
    assert "HexBolt | 육각볼트 |" in user and "flangeDiameter(플랜지 지름)" in user


def test_bolt_only_document_scores_below_threshold(ctx: RegistryContext) -> None:
    result, _ = run(ctx, [block("BOLT M8x30 SUS304")], output("HexBolt", quotes=[("b1", "BOLT")]))
    assert result["class_signals"]["direct_term"] is False
    assert result["class_confidence"] == 0.6 < threshold(ctx)


def test_spec04_with_flange_evidence_maps_confidently(ctx: RegistryContext) -> None:
    blocks = spec04_blocks(ctx)
    result, _ = run(ctx, blocks, output("HexFlangeBolt", flange=("b6", "플랜지 지름: 17 mm")))
    assert result["class_code"] == "HexFlangeBolt"
    assert result["class_signals"]["distinguishing_ok"] is True
    assert result["class_confidence"] == 0.9 >= threshold(ctx)
    assert result["issues_by_stage"]["map_class"] == []


def test_spec04_without_flange_evidence_is_capped(ctx: RegistryContext) -> None:
    result, _ = run(ctx, spec04_blocks(ctx), output("HexFlangeBolt", quotes=[("b3", "육각플랜지볼트")]))
    assert result["class_signals"]["direct_term"] is True and result["class_signals"]["distinguishing_ok"] is False
    assert result["class_confidence"] <= 0.6


def test_flange_quote_not_in_source_is_dropped(ctx: RegistryContext) -> None:
    good, _ = run(ctx, spec04_blocks(ctx), output("HexFlangeBolt", flange=("b6", "플랜지 지름: 17 mm")))
    bad, _ = run(ctx, spec04_blocks(ctx), output("HexFlangeBolt", flange=("b6", "플랜지 지름: 21 mm")))
    wrong_block, _ = run(ctx, spec04_blocks(ctx), output("HexFlangeBolt", flange=("b2", "플랜지 지름: 17 mm")))
    assert good["class_confidence"] > bad["class_confidence"] == wrong_block["class_confidence"] == 0.6


def test_hexbolt_with_flange_marker_has_sibling_evidence(ctx: RegistryContext) -> None:
    blocks = [block("HEX BOLT W/ FLANGE M8×25"), block("플랜지 지름 17mm", "b2")]
    result, _ = run(ctx, blocks, output("HexBolt", quotes=[("b1", "HEX BOLT")]))
    assert result["class_signals"]["direct_term"] is True
    assert result["class_signals"]["sibling_evidence"] == ["flangeDiameter"]
    assert result["class_confidence"] <= 0.6


def test_competing_candidates_lower_the_score(ctx: RegistryContext) -> None:
    result, _ = run(ctx, [block("육각볼트 M8")], output("HexBolt", competing=["HexFlangeBolt", "HexBolt"]))
    assert result["class_signals"]["competing"] == ["HexFlangeBolt"]  # 자기 자신은 빼고 센다
    assert result["class_confidence"] == 0.75
