from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from registry.config import PROJECT_ROOT
from registry.llm.gold_llm import GoldLibrary, GoldLLM, GoldLLMExhausted, GoldNotFound
from registry.llm.schemas import ClassMappingOutput, ExtractionOutput, OntologyProposalOutput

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


def test_ontology_proposal_responses_are_read_when_present() -> None:
    """CR-003 E28: .llm.json의 ontology_proposal(목록)을 OntologyProposalOutput 응답으로 준다."""
    llm = GoldLLM.from_file(PROJECT_ROOT / "tests" / "fixtures" / "proposals" / "nut_spec.llm.json")
    out = llm.with_structured_output(OntologyProposalOutput, method="json_schema", strict=True).invoke("x")
    assert isinstance(out, OntologyProposalOutput) and out.target_class == "HexNut"
    assert llm.calls == {"class_mapping": 0, "extract": 0, "ontology_proposal": 1}
    with pytest.raises(GoldLLMExhausted):
        llm.with_structured_output(OntologyProposalOutput).invoke("x")


def test_gold_files_without_proposals_have_no_proposal_response() -> None:
    llm = GoldLLM.from_file(GOLD / "spec_07_not_a_part.llm.json")
    assert llm.calls == {"class_mapping": 0, "extract": 0} and llm.remaining("ontology_proposal") == 0
    with pytest.raises(GoldLLMExhausted):
        llm.with_structured_output(OntologyProposalOutput).invoke("x")


# ---------------------------------------------------------------- 데모 전용 짝(CR-010 X8)


def test_library_finds_extra_pairs_by_hash() -> None:
    demo = PROJECT_ROOT / "data" / "demo" / "proposals"
    sha = hashlib.sha256((demo / "nut_spec.md").read_bytes()).hexdigest()
    library = GoldLibrary(PROJECT_ROOT / "data" / "specs", GOLD, lambda review_id: sha, extra=((demo, demo),))
    out = library.for_review("R1").with_structured_output(OntologyProposalOutput).invoke("x")
    assert out.target_class == "HexNut"
    plain = GoldLibrary(PROJECT_ROOT / "data" / "specs", GOLD, lambda review_id: sha)
    with pytest.raises(GoldNotFound):
        plain.for_review("R1")


def test_library_refuses_two_specs_with_the_same_hash(tmp_path: Path) -> None:
    copy = tmp_path / "copy"
    copy.mkdir()
    spec = next(p for p in sorted((PROJECT_ROOT / "data" / "specs").iterdir()) if (GOLD / f"{p.stem}.llm.json").is_file())
    shutil.copy(spec, copy / "same.md")
    shutil.copy(GOLD / f"{spec.stem}.llm.json", copy / "same.llm.json")
    with pytest.raises(ValueError, match="같은 해시"):
        GoldLibrary(PROJECT_ROOT / "data" / "specs", GOLD, lambda review_id: None, extra=((copy, copy),))
