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


def run(ctx: RegistryContext, blocks: list[Block], out: ClassMappingOutput, **state: Any) -> tuple[dict[str, Any], FakeLLM]:
    llm = FakeLLM({ClassMappingOutput: [out]})
    runtime = Runtime(context=dataclasses.replace(ctx, llm=llm),
                      execution_info=ExecutionInfo(checkpoint_id="c", checkpoint_ns="", task_id="t", thread_id="th",
                                                   run_id=str(uuid.uuid4())))
    return map_class({"blocks": blocks, "ontology_version": BASE.version, **state}, runtime), llm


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
    assert [c["class_code"] for c in result["class_candidates"]] == ["HexFlangeBolt", "FlatWasher", "HexBolt", "HexFlangeNut",
                                                                      "HexNut", "SpringWasher", "ToothLockWasher", "WingBolt",
                                                                      "WingNut"]  # 나비·톱니와셔(KAN-121)
    assert [c["rank_score"] for c in result["class_candidates"]] == [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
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


# ------------------------------------------------------------------ 공통 블록(CR-012 M7)

COMMON = block("육각볼트 육각플랜지볼트 견적서. 전 품목 플랜지 지름 17mm", "c1")
OWN = block("품명: 육각볼트 M8", "b1")


def test_without_common_blocks_values_are_identical(ctx: RegistryContext) -> None:
    """공통 블록이 없으면(키가 없거나 비었거나 None, 블록에 없는 id) 지금과 같은 값·같은 프롬프트다."""
    blocks = [block("HEX BOLT W/ FLANGE M8×25"), block("플랜지 지름 17mm", "b2")]
    base, base_llm = run(ctx, blocks, output("HexBolt", quotes=[("b1", "HEX BOLT")]))
    for extra in ({"common_block_ids": []}, {"common_block_ids": None}, {"common_block_ids": ["nope"]}):
        result, llm = run(ctx, blocks, output("HexBolt", quotes=[("b1", "HEX BOLT")]), **extra)
        assert result == base and llm.prompts[0][1].content == base_llm.prompts[0][1].content, extra
    assert base["class_signals"]["sibling_evidence"] == ["flangeDiameter"]


def test_candidate_ranking_ignores_common_block_terms(ctx: RegistryContext) -> None:
    both, _ = run(ctx, [COMMON, OWN], output("HexBolt"))
    own_only, llm = run(ctx, [COMMON, OWN], output("HexBolt"), common_block_ids=["c1"])
    assert [c["rank_score"] for c in both["class_candidates"]] == [1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]  # 나머지 리프는 표기가 없다
    assert [(c["class_code"], c["rank_score"]) for c in own_only["class_candidates"]] == [
        ("HexBolt", 1.0), ("FlatWasher", 0.0), ("HexFlangeBolt", 0.0), ("HexFlangeNut", 0.0), ("HexNut", 0.0),
        ("SpringWasher", 0.0), ("ToothLockWasher", 0.0), ("WingBolt", 0.0), ("WingNut", 0.0)]  # 나비·톱니와셔(KAN-121)
    assert '"block_id": "c1"' in llm.prompts[0][1].content  # 프롬프트에는 공통 블록도 들어간다


def test_direct_term_and_sibling_evidence_come_from_own_only_blocks(ctx: RegistryContext) -> None:
    out = output("HexBolt", quotes=[("b1", "육각볼트")])
    with_common, _ = run(ctx, [COMMON, OWN], out)
    own_only, _ = run(ctx, [COMMON, OWN], out, common_block_ids=["c1"])
    assert with_common["class_signals"]["sibling_evidence"] == ["flangeDiameter"]  # 공통 블록의 플랜지 지름
    assert own_only["class_signals"]["sibling_evidence"] == [] and own_only["class_signals"]["direct_term"] is True
    assert own_only["class_confidence"] > with_common["class_confidence"]


def test_class_term_only_in_common_block_is_not_a_direct_term(ctx: RegistryContext) -> None:
    result, _ = run(ctx, [COMMON, block("품명: 볼트 M8", "b1")], output("HexBolt"), common_block_ids=["c1"])
    assert result["class_signals"]["direct_term"] is False


def test_quotes_from_common_blocks_are_valid_evidence(ctx: RegistryContext) -> None:
    own = block("품명: 플랜지볼트 M8", "b1")
    good, _ = run(ctx, [COMMON, own], output("HexFlangeBolt", flange=("c1", "플랜지 지름 17mm")), common_block_ids=["c1"])
    bad, _ = run(ctx, [COMMON, own], output("HexFlangeBolt", flange=("c1", "플랜지 지름 99mm")), common_block_ids=["c1"])
    assert good["class_signals"]["distinguishing_ok"] is True
    assert bad["class_signals"]["distinguishing_ok"] is False
