"""제안 후처리(CR-003 draft.py): 인용 대조(원문·최소 길이·넣은 블록), 근거 없는 요소 제외, NFKC, 핵심 속성 기본값,
required 규칙(E32), 정렬 결정성, llm_output 상한. 출력 스키마에 자기평가 숫자·weight·tolerance가 없음."""

from __future__ import annotations

import json
from typing import Any

import pytest

from registry.config import PROJECT_ROOT, OntologyProposalSettings, Settings
from registry.llm.schemas import OntologyProposalOutput, ProposedKey
from registry.parsing.base import build_parsers
from registry.proposals.draft import DraftBuild, build_draft, cap_llm_output, new_codes
from registry.state import Block
from tests.ontology_util import BASE

FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "proposals"


def nut_output() -> dict[str, Any]:
    """너트 사양서 픽스처의 가짜 응답(OntologyProposalOutput dict). 테스트가 고쳐 쓴다."""
    data = json.loads((FIXTURES / "nut_spec.llm.json").read_text(encoding="utf-8"))
    return data["ontology_proposal"][0]


@pytest.fixture
def blocks(settings: Settings) -> dict[str, Block]:
    return {b["block_id"]: b for b in build_parsers(settings.upload).parse(FIXTURES / "nut_spec.md")}


@pytest.fixture
def cfg(settings: Settings) -> OntologyProposalSettings:
    return settings.ontology_proposal


def build(raw: dict[str, Any], blocks: dict[str, Block], cfg: OntologyProposalSettings) -> DraftBuild:
    return build_draft(OntologyProposalOutput.model_validate(raw), prompt_blocks=blocks, current=BASE, cfg=cfg)


def by_code(result: DraftBuild) -> dict[str, Any]:
    return {c.code: c for c in result.draft.classes}


# ---- 스키마


def test_output_schema_has_no_numbers_and_no_weight_or_tolerance() -> None:
    """자기평가 숫자(confidence)와 범위·가중치를 LLM이 낼 수 없다(E4)."""
    text = json.dumps(OntologyProposalOutput.model_json_schema())
    assert '"number"' not in text and '"integer"' not in text
    assert set(ProposedKey.model_fields) == {"prop", "blocking"}
    for word in ("confidence", "weight", "tolerance", "min", "max"):
        assert f'"{word}"' not in text


# ---- 너트 픽스처


def test_nut_fixture_becomes_a_canonical_draft(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    result = build(nut_output(), blocks, cfg)
    assert result.dropped == ()
    draft = result.draft
    assert draft.target_class == "HexNut"
    assert [c.code for c in draft.classes] == ["Nut", "HexNut"]  # 부모 먼저
    assert [p.key for p in draft.properties] == ["nutHeight"]
    assert new_codes(draft, BASE) == ("Class:HexNut", "Class:Nut", "Property:nutHeight")


def test_key_properties_get_code_defaults(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    nut = by_code(build(nut_output(), blocks, cfg))["Nut"]
    assert [kp.model_dump() for kp in nut.key_properties] == [
        {"prop": p, "blocking": p == "threadSize", "weight": None, "tolerance": None, "tolerance_type": None}
        for p in ("threadSize", "nutHeight", "material", "surfaceTreatment")]  # 순서 = LLM 순서(part_label 순서)


def test_required_is_decided_by_code(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    """blocking 속성·구분 속성은 true, 나머지는 LLM 값과 상관없이 false. LLM 값은 suggested_required로만 남는다(E32)."""
    raw = nut_output()
    raw["classes"][1]["distinguishing"] = ["widthAcrossFlats"]
    raw["constraints"] += [{"class_code": "HexNut", "prop": "widthAcrossFlats", "required": False}]
    result = build(raw, blocks, cfg)
    got = {(c.class_code, c.prop): (c.required, c.suggested_required, c.reused) for c in result.draft.constraints}
    assert got == {
        ("HexNut", "widthAcrossFlats"): (True, False, True),   # 구분 속성 → true
        ("Nut", "material"): (False, True, True),
        ("Nut", "nutHeight"): (False, True, False),            # 새 속성(재사용 아님), LLM true → false
        ("Nut", "surfaceTreatment"): (False, False, True),
        ("Nut", "threadSize"): (True, True, True),             # blocking → true
    }


def test_terms_drop_labels_and_duplicates(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["classes"][1]["terms"] = ["HEX NUT", "6각너트", "6각 너트", " ", "hexnut", "Hex-Nut M"]
    assert by_code(build(raw, blocks, cfg))["HexNut"].terms == ["6각너트", "Hex-Nut M"]


def test_strings_are_nfkc_normalized_and_trimmed(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["target_class"] = "ＨｅｘＮｕｔ"
    raw["classes"][1].update(code="ＨｅｘＮｕｔ", label_ko="  육각너트 ", label_en="", definition="육각 형태의 너트\n")
    raw["properties"][0]["canonical_unit"] = "㎜"
    result = build(raw, blocks, cfg)
    hexnut = by_code(result)["HexNut"]
    assert (result.draft.target_class, hexnut.label_ko, hexnut.label_en, hexnut.definition) == (
        "HexNut", "육각너트", None, "육각 형태의 너트")
    assert result.draft.properties[0].canonical_unit == "mm"


# ---- 인용 대조와 근거 없는 요소


def test_quote_not_in_source_drops_the_element_and_its_dependents(blocks: dict[str, Block],
                                                                 cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["classes"][0]["quote"] = {"block_id": "b5", "quote": "기존 HexBolt를 지우고 너트로 바꾼다"}
    result = build(raw, blocks, cfg)
    assert result.draft.classes == [] and result.draft.constraints == []
    assert [(d.target, d.message.split("(")[0]) for d in result.dropped] == [
        ("Class:Nut", "인용이 원문 블록에 없다"), ("Class:HexNut", "근거 없이 빠진 Class:Nut에 기댄다")]
    assert result.draft.target_class == "HexNut"  # 목표는 그대로 두고 검사(target_not_new)가 막는다


def test_short_quote_is_dropped(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["classes"][1]["quote"] = {"block_id": "b3", "quote": "너 트"}  # 공백을 빼면 2자 < min_quote_chars
    result = build(raw, blocks, cfg)
    assert [c.code for c in result.draft.classes] == ["Nut"]
    assert result.dropped[0].target == "Class:HexNut" and result.dropped[0].message.startswith("인용이 너무 짧다")


def test_quote_of_a_block_not_in_the_prompt_is_dropped(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    """원문에는 있지만 프롬프트에 넣지 않은(잘린) 블록의 인용은 근거가 아니다. 그 속성을 핵심 속성으로 쓰는 클래스도 빠진다."""
    prompt_blocks = {k: v for k, v in blocks.items() if k != "b6"}
    result = build(nut_output(), prompt_blocks, cfg)
    assert result.draft.properties == [] and result.draft.classes == []
    assert {d.target for d in result.dropped} == {"Property:nutHeight", "Class:Nut", "Class:HexNut"}
    assert next(d for d in result.dropped if d.target == "Property:nutHeight").message.startswith(
        "인용한 블록이 프롬프트에 넣은 블록이 아니다")


def test_quote_of_an_unknown_block_id_is_dropped(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["properties"][0]["quote"]["block_id"] = "b99"
    assert "Property:nutHeight" in {d.target for d in build(raw, blocks, cfg).dropped}


def test_concept_under_a_dropped_concept_is_dropped(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["concepts"] = [
        {"quote": {"block_id": "b3", "quote": "재질=SUS304"}, "scheme": "material", "code": "Steel", "pref_label": "강",
         "broader": None},
        {"quote": {"block_id": "b3", "quote": "없는 인용 문장"}, "scheme": "material", "code": "Brass", "pref_label": "황동",
         "broader": None},
        {"quote": {"block_id": "b3", "quote": "재질=SUS304"}, "scheme": "material", "code": "Bronze", "pref_label": "청동",
         "broader": "Brass"},
    ]
    result = build(raw, blocks, cfg)
    assert [c.code for c in result.draft.concepts] == ["Steel"]
    assert {d.target for d in result.dropped} == {"Concept:Brass", "Concept:Bronze"}


# ---- 결정성과 상한


def test_sorting_is_deterministic(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    shuffled = json.loads(json.dumps(raw))
    for key in ("classes", "properties", "constraints", "concepts"):
        shuffled[key].reverse()
    shuffled["classes"][0]["terms"].reverse()
    assert build(shuffled, blocks, cfg).draft == build(raw, blocks, cfg).draft


def test_duplicates_keep_the_first(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["classes"].append({**raw["classes"][1], "label_ko": "두 번째"})
    raw["constraints"].append({"class_code": "Nut", "prop": "threadSize", "required": False})
    result = build(raw, blocks, cfg)
    assert [c.label_ko for c in result.draft.classes if c.code == "HexNut"] == ["육각너트"]
    assert [c.suggested_required for c in result.draft.constraints if c.prop == "threadSize"] == [True]


def test_llm_output_is_capped() -> None:
    out = OntologyProposalOutput.model_validate(nut_output())
    full = cap_llm_output(out, 1_000_000)
    assert full == out.model_dump(mode="json")
    size = len(json.dumps(full, ensure_ascii=False).encode("utf-8"))
    assert cap_llm_output(out, size) == full
    assert cap_llm_output(out, size - 1) == {"truncated": True, "bytes": size}
