from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from registry.config import PROJECT_ROOT
from registry.llm.gold_llm import (
    GoldLibrary, GoldLLM, GoldLLMExhausted, GoldNotFound, is_multi_candidate, is_multi_candidate_file, single_form_stems,
)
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
    sha = hashlib.sha256((demo / "lock_nut_spec.md").read_bytes()).hexdigest()  # 데모 예시(KAN-112)
    library = GoldLibrary(PROJECT_ROOT / "data" / "specs", GOLD, lambda review_id: (sha, None), extra=((demo, demo),))
    out = library.for_review("R1").with_structured_output(OntologyProposalOutput).invoke("x")
    assert out.target_class == "LockNut"
    plain = GoldLibrary(PROJECT_ROOT / "data" / "specs", GOLD, lambda review_id: (sha, None))
    with pytest.raises(GoldNotFound):
        plain.for_review("R1")


def test_library_refuses_two_specs_with_the_same_hash(tmp_path: Path) -> None:
    copy = tmp_path / "copy"
    copy.mkdir()
    spec = next(p for p in sorted((PROJECT_ROOT / "data" / "specs").iterdir()) if (GOLD / f"{p.stem}.llm.json").is_file())
    shutil.copy(spec, copy / "same.md")
    shutil.copy(GOLD / f"{spec.stem}.llm.json", copy / "same.llm.json")
    with pytest.raises(ValueError, match="같은 해시"):
        GoldLibrary(PROJECT_ROOT / "data" / "specs", GOLD, lambda review_id: (None, None), extra=((copy, copy),))


# ---------------------------------------------------------------- 여러 부품 사양서(CR-012 4.9절)

MULTI = GOLD / "spec_09_mixed_table.llm.json"


def test_candidate_file_gives_each_candidate_its_own_responses() -> None:
    first, fourth, fifth = (GoldLLM.from_file(MULTI, no) for no in (1, 4, 5))
    assert first.with_structured_output(ClassMappingOutput).invoke("x").class_code == "HexBolt"
    assert fourth.with_structured_output(ClassMappingOutput).invoke("x").class_code == "HexFlangeBolt"
    assert fifth.with_structured_output(ClassMappingOutput).invoke("x").class_code == "SpringWasher"  # KAN-115 전에는 None
    assert first.remaining("extract") == 1 and fifth.remaining("extract") == 1
    assert {first.name, fourth.name} == {"spec_09_mixed_table.llm.json#1", "spec_09_mixed_table.llm.json#4"}


@pytest.mark.parametrize("candidate_no", [None, 0, 6])
def test_candidate_file_without_that_candidate_is_exhausted(candidate_no: int | None) -> None:
    with pytest.raises(GoldLLMExhausted):
        GoldLLM.from_file(MULTI, candidate_no)


def test_gold_form_is_decided_in_one_place() -> None:
    """다중 후보 형식 판정(최상위 candidates): 파일·딕셔너리·시험 도구의 단일 형식 거르기가 같은 함수를 쓴다."""
    assert is_multi_candidate({"candidates": []}) and not is_multi_candidate({"class_mapping": None, "extract": []})
    assert is_multi_candidate_file(MULTI) and not is_multi_candidate_file(GOLD / "spec_01_hexbolt_clean.llm.json")
    notes: list[str] = []
    stems = ["spec_01_hexbolt_clean", "spec_09_mixed_table", "spec_10_mixed_sections", "spec_03_bom_sts"]
    assert single_form_stems(stems, GOLD, notes.append) == ["spec_01_hexbolt_clean", "spec_03_bom_sts"]
    assert notes == ["다중 후보 사양서는 건너뜀: spec_09_mixed_table, spec_10_mixed_sections"]
    notes.clear()
    assert single_form_stems(["spec_01_hexbolt_clean"], GOLD, notes.append) == ["spec_01_hexbolt_clean"] and notes == []


def test_single_file_ignores_the_candidate_number() -> None:
    llm = GoldLLM.from_file(GOLD / "spec_01_hexbolt_clean.llm.json", 3)
    assert llm.with_structured_output(ClassMappingOutput).invoke("x").class_code == "HexBolt"


def test_library_picks_the_candidate_of_the_review() -> None:
    sha = hashlib.sha256((PROJECT_ROOT / "data" / "specs" / "spec_09_mixed_table.csv").read_bytes()).hexdigest()
    sources = {"R1": (sha, 1), "R4": (sha, 4), "R9": (sha, 9), "R0": (sha, None)}
    library = GoldLibrary(PROJECT_ROOT / "data" / "specs", GOLD, lambda review_id: sources[review_id])
    one, four = (library.for_review(r).with_structured_output(ClassMappingOutput).invoke("x") for r in ("R1", "R4"))
    assert (one.class_code, four.class_code) == ("HexBolt", "HexFlangeBolt")
    assert library.for_review("R1") is library.for_review("R1")  # 검토 건마다 하나, 응답을 순서대로 쓴다
    for review_id in ("R9", "R0"):
        with pytest.raises(GoldLLMExhausted):
            library.for_review(review_id)


def test_planned_count_must_match_the_prepared_candidates() -> None:
    """후보 빼기·나누지 않기로 번호가 바뀐 문서는 다른 후보의 응답을 조용히 받지 않고 실패한다."""
    assert GoldLLM.from_file(MULTI, 2, planned_count=5).name.endswith("#2")  # 맞으면 그대로
    assert GoldLLM.from_file(MULTI, 2, planned_count=None).name.endswith("#2")  # 모르면 검사하지 않는다
    for planned in (1, 4):
        with pytest.raises(GoldLLMExhausted, match="후보"):
            GoldLLM.from_file(MULTI, 2, planned_count=planned)
    GoldLLM.from_file(GOLD / "spec_01_hexbolt_clean.llm.json", 1, planned_count=1)  # 단일 파일은 후보 수를 보지 않는다


def test_library_refuses_a_plan_whose_candidate_count_differs() -> None:
    sha = hashlib.sha256((PROJECT_ROOT / "data" / "specs" / "spec_09_mixed_table.csv").read_bytes()).hexdigest()
    counts: dict[str, int | None] = {"R5": 5, "R3": 3, "R1": 1, "RN": None}
    library = GoldLibrary(PROJECT_ROOT / "data" / "specs", GOLD, lambda review_id: (sha, 2),
                          planned_count_of_review=lambda review_id: counts[review_id])
    for ok in ("R5", "RN"):
        assert library.for_review(ok).name.endswith("#2")
    for bad in ("R3", "R1"):
        with pytest.raises(GoldLLMExhausted):
            library.for_review(bad)
