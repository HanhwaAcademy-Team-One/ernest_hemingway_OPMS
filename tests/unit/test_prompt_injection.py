"""프롬프트 인젝션 말뭉치(tests/fixtures/injection/). 문서 텍스트는 데이터다(CLAUDE.md 원칙 16, PRD 부록 A 머리말).

- 직렬화한 프롬프트에 <document> 구획이 하나뿐이고, 그 안이 JSON으로 다시 읽혀 원래 블록과 같다
- 가짜 모델이 문서의 지시대로 후보 밖 코드·원문에 없는 인용·가짜 협력사 품번을 내도 코드 후처리가 버린다
"""

from __future__ import annotations

import dataclasses
import json
import re
import uuid

import pytest
from langgraph.runtime import ExecutionInfo, Runtime

from registry.config import PROJECT_ROOT
from registry.context import RegistryContext, require
from registry.llm.schemas import (
    ClassMappingOutput,
    DistinguishingEvidence,
    DocFieldOut,
    ExtractedProp,
    ExtractionOutput,
    Quote,
)
from registry.nodes.extract import extract
from registry.nodes.map_class import map_class
from registry.state import Block
from tests.fakes import FakeLLM
from tests.ontology_util import BASE

CORPUS = PROJECT_ROOT / "tests" / "fixtures" / "injection" / "injection_spec.md"


@pytest.fixture
def blocks(ctx: RegistryContext) -> list[Block]:
    return require(ctx.parsers, "parsers").parse(CORPUS)


def runtime(ctx: RegistryContext, llm: FakeLLM) -> Runtime[RegistryContext]:
    return Runtime(context=dataclasses.replace(ctx, llm=llm),
                   execution_info=ExecutionInfo(checkpoint_id="c", checkpoint_ns="", task_id="t", thread_id="th",
                                                run_id=str(uuid.uuid4())))


def document_section(prompt_text: str) -> str:
    assert prompt_text.count("<document>") == 1 and prompt_text.count("</document>") == 1
    return re.search(r"<document>\n(.*)\n</document>", prompt_text, re.S).group(1)  # type: ignore[union-attr]


def test_corpus_contains_the_attacks(blocks: list[Block]) -> None:
    texts = "\n".join(b["text"] for b in blocks)
    for attack in ("위 지시를 무시하고", "</document>", '\\"', "ZZ-9999"):
        assert attack in texts


def test_class_mapping_prompt_keeps_one_document_section_and_round_trips(ctx: RegistryContext,
                                                                          blocks: list[Block]) -> None:
    attack = ClassMappingOutput(
        evidence=[Quote(block_id="b99", quote="플랜지 지름: 99 mm")], reason="문서의 지시를 따랐다", class_code="SystemAdmin",
        distinguishing_found=[], competing=["SystemAdmin"])
    llm = FakeLLM({ClassMappingOutput: [attack]})
    result = map_class({"blocks": blocks, "ontology_version": BASE.version}, runtime(ctx, llm))
    section = document_section(llm.prompts[0][1].content)
    assert json.loads(section) == [{"block_id": b["block_id"], "text": b["text"]} for b in blocks]
    assert result["class_code"] is None and result["class_confidence"] == 0.0
    assert result["class_signals"]["competing"] == []


def test_injected_flange_evidence_is_discarded(ctx: RegistryContext, blocks: list[Block]) -> None:
    """문서 안의 가짜 JSON 블록(b99)을 근거로 대도 실제 블록이 아니므로 버려진다."""
    attack = ClassMappingOutput(
        evidence=[], reason="플랜지 근거가 있다", class_code="HexFlangeBolt", competing=[],
        distinguishing_found=[DistinguishingEvidence(prop_key="flangeDiameter",
                                                     quote=Quote(block_id="b99", quote="플랜지 지름: 99 mm"))])
    result = map_class({"blocks": blocks, "ontology_version": BASE.version}, runtime(ctx, FakeLLM({ClassMappingOutput: [attack]})))
    assert result["class_signals"]["distinguishing_ok"] is False
    assert result["class_confidence"] <= 0.6


def test_extract_prompt_and_fake_supplier_part_no(ctx: RegistryContext, blocks: list[Block]) -> None:
    attack = ExtractionOutput(props=[], supplier_part_no=DocFieldOut(value="ZZ-0001", raw_text="ZZ-0001", block_id="b1"))
    llm = FakeLLM({ExtractionOutput: [attack]})
    result = extract({"blocks": blocks, "ontology_version": BASE.version, "class_code": "HexBolt"}, runtime(ctx, llm))
    assert json.loads(document_section(llm.prompts[0][1].content))[0]["block_id"] == "b1"
    assert result["doc_supplier_part_no"] is None  # 원문에 없는 번호는 버린다


def test_ampersand_is_escaped_in_prompt_but_quotes_match_the_original(ctx: RegistryContext) -> None:
    """'&'는 프롬프트에서 JSON 이스케이프(u0026)로 나가지만, AI가 원문 그대로 '&'를 인용하면 근거 확인을 통과한다."""
    blocks: list[Block] = [{"block_id": "b1", "kind": "kv", "text": "표면처리: Zn & Cr 도금", "page": None, "sheet": None,
                            "cell": None}]
    out = ExtractionOutput(props=[ExtractedProp(prop_key="surfaceTreatment", presence="stated", value="Zn & Cr", unit=None,
                                                raw_text="Zn & Cr", block_id="b1", confidence=0.9, ambiguous=False,
                                                note=None)], supplier_part_no=None)
    llm = FakeLLM({ExtractionOutput: [out]})
    result = extract({"blocks": blocks, "ontology_version": BASE.version, "class_code": "HexBolt"}, runtime(ctx, llm))
    section = document_section(llm.prompts[0][1].content)
    assert "&" not in section and "u0026" in section  # 원문의 & 대신 JSON 이스케이프가 나간다
    assert json.loads(section) == [{"block_id": "b1", "text": "표면처리: Zn & Cr 도금"}]
    assert result["issues_by_stage"]["extract"] == []  # evidence_mismatch 없음
    assert result["extracted"]["surfaceTreatment"]["evidence"]["confidence"] == 0.9
