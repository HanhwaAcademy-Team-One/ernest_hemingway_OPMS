from __future__ import annotations

import pytest
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from registry.config import PROJECT_ROOT
from registry.llm.gold_llm import GoldLLM, GoldLLMExhausted
from registry.llm.schemas import ClassMappingOutput, ExtractionOutput

GOLD = PROJECT_ROOT / "data" / "gold"


def test_returns_responses_in_order_by_schema() -> None:
    llm = GoldLLM.from_file(GOLD / "spec_01_hexbolt_clean.llm.json")
    mapped = llm.with_structured_output(ClassMappingOutput, method="json_schema", strict=True).invoke("프롬프트")
    assert isinstance(mapped, ClassMappingOutput) and mapped.class_code == "HexBolt"
    extract = llm.with_structured_output(ExtractionOutput, method="json_schema", strict=True)
    first, second = extract.invoke("1차"), extract.invoke("재추출")
    assert {p.prop_key: p.presence for p in first.props}["strengthGrade"] == "not_found"
    assert [(p.prop_key, p.value) for p in second.props] == [("strengthGrade", "A4-80")]
    assert llm.calls == {"class_mapping": 1, "extract": 2}
    assert llm.kwargs[0] == {"method": "json_schema", "strict": True}


def test_calling_more_than_prepared_fails() -> None:
    llm = GoldLLM.from_file(GOLD / "spec_07_not_a_part.llm.json")
    assert llm.with_structured_output(ClassMappingOutput).invoke("x").class_code is None
    with pytest.raises(GoldLLMExhausted):
        llm.with_structured_output(ClassMappingOutput).invoke("x")
    with pytest.raises(GoldLLMExhausted):
        llm.with_structured_output(ExtractionOutput).invoke("x")


def test_unused_responses_are_not_an_error() -> None:
    llm = GoldLLM.from_file(GOLD / "spec_06_bolt_generic.llm.json")
    llm.with_structured_output(ClassMappingOutput).invoke("x")
    assert llm.remaining("extract") == 1


def test_composes_with_a_prompt_and_supports_include_raw() -> None:
    llm = GoldLLM.from_file(GOLD / "spec_05_supplier_known.llm.json")
    chain = RunnableLambda(lambda blocks: f"문서 {blocks}") | llm.with_structured_output(ClassMappingOutput, include_raw=True)
    out = chain.invoke(["b1"])
    assert out["parsing_error"] is None and out["parsed"].class_code == "HexBolt"


def test_unknown_schema_is_rejected() -> None:
    class Other(BaseModel):
        x: int

    with pytest.raises(TypeError):
        GoldLLM({}).with_structured_output(Other)
