"""제안 후처리(CR-003 draft.py): 인용 대조(원문·최소 길이·넣은 블록), 근거 없는 요소 제외, NFKC, 핵심 속성 기본값,
required 규칙(E32), 정렬 결정성, llm_output 상한. 출력 스키마에 자기평가 숫자·weight·tolerance가 없음.
U3c: escape_text 규칙, 코드 필드 형식(F2), 목록·문장·바이트 상한(R1), 인용의 Cf 제거(R4)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from registry.config import PROJECT_ROOT, OntologyProposalSettings, Settings
from registry.llm.schemas import OntologyProposalOutput, ProposedKey
from registry.ontology.diff import codes_of
from registry.parsing.base import build_parsers
from registry.proposals.check import ProposalCheck, check_proposal, source_of
from registry.proposals.draft import (
    MAX_CODE_LENGTH, DraftBuild, build_draft, cap_llm_output, code_problem, escape_target, escape_text, new_codes,
    target_text,
)
from registry.state import Block
from tests.proposal_util import BASE  # 제안 테스트의 기준(너트 없는 사본, tests/proposal_util)

FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "proposals"


def nut_output() -> dict[str, Any]:
    """너트 사양서 픽스처의 가짜 응답(OntologyProposalOutput dict). 테스트가 고쳐 쓴다."""
    data = json.loads((FIXTURES / "nut_spec.llm.json").read_text(encoding="utf-8"))
    return data["ontology_proposal"][0]


@pytest.fixture
def blocks(settings: Settings) -> dict[str, Block]:
    return {b["block_id"]: b for b in build_parsers(settings.upload, settings.split).parse(FIXTURES / "nut_spec.md")}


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
    raw["constraints"] += [{"class_code": "HexNut", "prop": "widthAcrossFlats", "is_required": False, "fixed_concept": None}]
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
    raw["constraints"].append({"class_code": "Nut", "prop": "threadSize", "is_required": False, "fixed_concept": None})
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


# ---- 신뢰할 수 없는 문자열(U3c): escape_text, 코드 필드 형식(F2), 크기 상한(R1), 인용의 Cf(R4)


def is_safe_ascii(text: str) -> bool:
    return text.isascii() and text.isprintable()


def report_of(result: DraftBuild, code: str) -> set[tuple[str | None, str]]:
    return {(d.target, d.message.split(":")[0]) for d in result.dropped if d.code == code}


def set_path(raw: dict[str, Any], path: tuple[Any, ...], value: Any) -> None:
    node: Any = raw
    for step in path[:-1]:
        node = node[step]
    node[path[-1]] = value


@pytest.mark.parametrize(("text", "expected"), [
    ("HexNut", "HexNut"),
    ("육각\u202e너트", "\\uc721\\uac01\\u202e\\ub108\\ud2b8"),
    ("a\\b\x1b[31m", "a\\\\b\\x1b[31m"),
    ("\U000e0041\u3164", "\\U000e0041\\u3164"),
    ("x" * 40, "x" * 32 + "..."),
])
def test_escape_text_is_ascii_and_bounded(text: str, expected: str) -> None:
    assert escape_text(text) == expected and is_safe_ascii(escape_text(text))


def test_escape_text_keep_printable_keeps_hangul_but_not_hidden_characters() -> None:
    assert escape_text("육각\u202e\u3164너트\u2028", None, keep_printable=True) == "육각\\u202e\\u3164너트\\u2028"
    assert escape_text("가" * 5, 3, keep_printable=True) == "가가가..."
    assert target_text("Term", "육각\u200b볼트") == "Term:육각\\u200b볼트"
    assert target_text("Class", "\u0412olt") == "Class:\\u0412olt"  # 코드는 늘 ASCII로(동형 문자를 그대로 보이지 않는다)
    assert escape_target("Class:" + "A" * 70) == "Class:" + "A" * MAX_CODE_LENGTH + "..."


def test_code_problem_accepts_printable_ascii_up_to_the_limit() -> None:
    assert code_problem("A" * MAX_CODE_LENGTH) is None
    assert code_problem("A" * (MAX_CODE_LENGTH + 1)) is not None
    for bad in ("", "\u0412olt", "Hex\u200bNut", "Hex\tNut", "육각너트"):
        assert code_problem(bad) is not None


@pytest.mark.parametrize(("path", "value", "target", "field"), [
    (("classes", 0, "parent"), "F\u0430stener", "Class:Nut", "parent"),  # 키릴 \u0430
    (("classes", 0, "key_properties", 1, "prop"), "nutHeight\u2800", "Class:Nut", "key_properties.prop"),
    (("classes", 0, "distinguishing"), ["A" * (MAX_CODE_LENGTH + 1)], "Class:Nut", "distinguishing"),
], ids=["parent", "key_properties.prop", "distinguishing"])
def test_bad_class_code_fields_drop_the_class_and_its_dependents(path: tuple[Any, ...], value: Any, target: str,
                                                                field: str, blocks: dict[str, Block],
                                                                cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    set_path(raw, path, value)
    result = build(raw, blocks, cfg)
    assert result.draft.classes == [] and result.draft.constraints == []  # Nut이 빠지면 HexNut도 빠진다
    assert report_of(result, "text_rejected") == {(target, field)}
    assert any(d.target == "Class:HexNut" and d.message == "빠진 Class:Nut에 기댄다" for d in result.dropped)
    assert all(is_safe_ascii(d.target or "") for d in result.dropped)


def test_bad_class_code_is_rejected_with_an_escaped_target(blocks: dict[str, Block],
                                                          cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["classes"][0]["code"] = "Nut\u202e"
    result = build(raw, blocks, cfg)
    assert [c.code for c in result.draft.classes] == ["HexNut"]  # 부모 Nut이 없는 것은 가상 적용 compile이 잡는다
    assert report_of(result, "text_rejected") == {("Class:Nut\\u202e", "code")}
    assert next(d.message for d in result.dropped).endswith("(Nut\\u202e)")


def test_bad_property_concept_constraint_and_target_codes_are_rejected(blocks: dict[str, Block],
                                                                      cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["target_class"] = "Hex\u2028Nut"
    raw["properties"][0]["canonical_unit"] = "m\u200bm"
    sus = {"block_id": "b3", "quote": "재질=SUS304"}
    raw["concepts"] = [
        {"quote": sus, "scheme": "material\u3164", "code": "Steel", "pref_label": "강", "broader": None},
        {"quote": sus, "scheme": "material", "code": "Bronze", "pref_label": "청동", "broader": "Steel"}]
    raw["constraints"].append({"class_code": "Nut", "prop": "x" * (MAX_CODE_LENGTH + 1), "is_required": False, "fixed_concept": None})
    result = build(raw, blocks, cfg)
    draft = result.draft
    assert draft.target_class is None and draft.properties == [] and draft.concepts == []
    assert draft.classes == [] and draft.constraints == []  # nutHeight가 빠져 Nut·HexNut이 빠졌다
    assert report_of(result, "text_rejected") == {
        (None, "target_class"), ("Property:nutHeight", "canonical_unit"), ("Concept:Steel", "scheme"),
        ("Constraint:Nut." + "x" * (MAX_CODE_LENGTH - 4) + "...", "prop")}
    assert {d.target for d in result.dropped if d.code == "no_evidence"} == {
        "Concept:Bronze", "Class:Nut", "Class:HexNut"}
    assert all(d.message.isprintable() for d in result.dropped)
    assert next(d.message for d in result.dropped if d.target is None).endswith("(Hex\\u2028Nut)")


def test_long_block_id_is_escaped_and_cut_in_the_report(blocks: dict[str, Block],
                                                        cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["properties"][0]["quote"]["block_id"] = "b\u202e" + "9" * 1000
    dropped = next(d for d in build(raw, blocks, cfg).dropped if d.target == "Property:nutHeight")
    assert dropped.message.endswith("(block_id b\\u202e" + "9" * 30 + "...)")


def test_lists_over_the_limit_keep_the_first_ones(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    extra = {**raw["classes"][1], "terms": []}
    raw["classes"] += [{**extra, "code": f"Extra{i}Nut"} for i in range(3)]  # 클래스 5개 > 3
    raw["classes"][1]["terms"] = [f"육각너트{i}호" for i in range(cfg.max_terms_per_target + 2)]
    sus = {"block_id": "b3", "quote": "재질=SUS304"}
    raw["concepts"] = [{"quote": sus, "scheme": "material", "code": f"M{i}", "pref_label": f"재질{i}", "broader": None}
                       for i in range(cfg.max_new_concepts + 1)]
    result = build(raw, blocks, cfg)
    assert [c.code for c in result.draft.classes] == ["Nut", "Extra0Nut", "HexNut"]
    assert by_code(result)["HexNut"].terms == sorted(f"육각너트{i}호" for i in range(cfg.max_terms_per_target))
    assert len(result.draft.concepts) == cfg.max_new_concepts
    limits = {(d.target, d.message) for d in result.dropped if d.code == "limit"}
    assert limits == {
        (None, f"제안한 클래스이(가) 5개라 상한 {cfg.max_new_classes}개를 넘어 앞 {cfg.max_new_classes}개만 남겼다"),
        (None, f"제안한 개념이(가) {cfg.max_new_concepts + 1}개라 상한 {cfg.max_new_concepts}개를 넘어 "
               f"앞 {cfg.max_new_concepts}개만 남겼다"),
        ("Class:HexNut", f"표기이(가) {cfg.max_terms_per_target + 2}개라 상한 {cfg.max_terms_per_target}개를 넘어 "
                         f"앞 {cfg.max_terms_per_target}개만 남겼다")}


def test_key_properties_and_constraints_are_bounded(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    cap = len(BASE.properties) + cfg.max_new_properties  # 한 클래스가 쓸 수 있는 속성 수
    raw = nut_output()
    raw["classes"][0]["key_properties"] += [{"prop": f"p{i}", "blocking": False} for i in range(cap)]
    raw["constraints"] += [{"class_code": "Nut", "prop": f"p{i}", "is_required": False, "fixed_concept": None}
                           for i in range(cfg.max_new_classes * cap)]
    result = build(raw, blocks, cfg)
    assert len(by_code(result)["Nut"].key_properties) == cap
    assert len(result.draft.constraints) == cfg.max_new_classes * cap
    assert {d.target for d in result.dropped if d.code == "limit"} == {"Class:Nut", None}


def test_long_sentences_are_cut_at_the_limit(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["reason"] = "가" * (cfg.max_reason_length + 10)
    raw["classes"][1]["label_ko"] = "나" * (cfg.max_label_length + 1)
    raw["classes"][1]["definition"] = "다" * (cfg.max_definition_length + 1)
    raw["classes"][1]["terms"] = ["라" * (cfg.max_label_length + 1)]
    raw["properties"][0]["label_en"] = "e" * (cfg.max_label_length + 1)
    result = build(raw, blocks, cfg)
    hexnut = by_code(result)["HexNut"]
    assert len(result.draft.reason) == cfg.max_reason_length
    assert (len(hexnut.label_ko), len(hexnut.definition), len(hexnut.terms[0])) == (
        cfg.max_label_length, cfg.max_definition_length, cfg.max_label_length)
    assert report_of(result, "text_rejected") == {
        (None, "reason"), ("Class:HexNut", "label_ko"), ("Class:HexNut", "definition"), ("Class:HexNut", "terms"),
        ("Property:nutHeight", "label_en")}


def test_long_quote_is_cut_after_matching(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    raw = nut_output()
    raw["classes"][0]["quote"]["quote"] = blocks["b5"]["text"]
    result = build(raw, blocks, cfg.model_copy(update={"max_quote_chars": 10}))
    assert len(by_code(result)["Nut"].quote.quote) == 10
    assert report_of(result, "text_rejected") == {("Class:Nut", "quote"), ("Property:nutHeight", "quote")}


def test_draft_over_the_byte_limit_becomes_empty(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    result = build(nut_output(), blocks, cfg.model_copy(update={"max_llm_output_bytes": 200}))
    assert result.draft.model_dump(mode="json") == {"target_class": None, "reason": "", "classes": [], "properties": [],
                                                    "constraints": [], "concepts": []}
    assert [d.code for d in result.dropped] == ["limit"]


@pytest.mark.parametrize("cf", ["\u200b", "\u00ad", "\u2060", "\U000e0041"], ids=["ZWSP", "SHY", "WJ", "TAG"])
def test_format_characters_in_a_matching_quote_are_removed(cf: str, blocks: dict[str, Block],
                                                           cfg: OntologyProposalSettings) -> None:
    """PDF 블록에는 soft hyphen·제로폭 문자가 섞인다. 원문 대조를 통과하면 Cf를 지운 값으로 두고 막지 않는다(R4)."""
    pdf_blocks = {**blocks, "b3": {**blocks["b3"], "text": blocks["b3"]["text"].replace("육각너트", f"육각{cf}너트", 1)}}
    raw = nut_output()
    raw["classes"][1]["quote"]["quote"] = f"품명=육각{cf}너트"
    result = build(raw, pdf_blocks, cfg)
    assert result.dropped == () and by_code(result)["HexNut"].quote.quote == "품명=육각너트"


def test_quote_of_only_format_characters_is_too_short(blocks: dict[str, Block], cfg: OntologyProposalSettings) -> None:
    pdf_blocks = {**blocks, "b3": {**blocks["b3"], "text": blocks["b3"]["text"] + "\u200b" * 8}}
    raw = nut_output()
    raw["classes"][1]["quote"]["quote"] = "\u200b" * 8
    dropped = build(raw, pdf_blocks, cfg).dropped
    assert dropped[0].target == "Class:HexNut" and dropped[0].message.startswith("인용이 너무 짧다")


def test_other_rejected_characters_in_a_quote_are_left_to_the_check(blocks: dict[str, Block],
                                                                   cfg: OntologyProposalSettings) -> None:
    """Cf가 아닌 거부 문자(점자 공백 등)는 지우지 않는다. 제안 검사가 text_rejected로 막는다."""
    pdf_blocks = {**blocks, "b3": {**blocks["b3"], "text": blocks["b3"]["text"].replace("육각너트", "육각\u2800너트", 1)}}
    raw = nut_output()
    raw["classes"][1]["quote"]["quote"] = "품명=육각\u2800너트"
    assert by_code(build(raw, pdf_blocks, cfg))["HexNut"].quote.quote == "품명=육각\u2800너트"


def _check(result: DraftBuild, settings: Settings) -> ProposalCheck:
    return check_proposal(result.draft, src=source_of(BASE), current=BASE, history=codes_of(BASE),
                          settings=settings.model_copy(update={"issue_levels": {}}), dropped=result.dropped)


@pytest.mark.parametrize("brk", ["\n", "\r\n", "\t", " \n ", "\u2028"], ids=["LF", "CRLF", "TAB", "SP-LF-SP", "LS"])
def test_line_breaks_in_a_matching_quote_become_one_space(brk: str, blocks: dict[str, Block],
                                                          cfg: OntologyProposalSettings, settings: Settings) -> None:
    """엑셀 셀 안 줄바꿈(Alt+Enter)처럼 원문에 있는 줄바꿈·탭을 그대로 옮긴 인용은 원문 대조를 통과한 근거다.
    제안 검사가 그 인용 때문에 제안 전체를 invalid로 만들지 않는다(maint-1 B2)."""
    doc = {**blocks, "b5": {**blocks["b5"], "text": blocks["b5"]["text"].replace("부품끼리 고정", f"부품끼리{brk}고정", 1)}}
    raw = nut_output()
    raw["classes"][0]["quote"]["quote"] = f"볼트와 짝을 이루어 부품끼리{brk}고정하는 암나사 체결 부품"
    result = build(raw, doc, cfg)
    check = _check(result, settings)
    assert (check.status, [(e.code, e.target, e.message) for e in check.errors]) == ("draft", [])
    assert by_code(result)["Nut"].quote.quote == "볼트와 짝을 이루어 부품끼리 고정하는 암나사 체결 부품"  # 한 칸 공백


def test_other_control_characters_in_a_matching_quote_are_still_rejected(blocks: dict[str, Block],
                                                                         cfg: OntologyProposalSettings,
                                                                         settings: Settings) -> None:
    """줄바꿈·탭이 아닌 제어 문자(NUL 등)는 원문에 있어도 바꾸지 않고 제안 검사가 text_rejected로 막는다."""
    doc = {**blocks, "b5": {**blocks["b5"], "text": blocks["b5"]["text"].replace("부품끼리 고정", "부품끼리\x00고정", 1)}}
    raw = nut_output()
    raw["classes"][0]["quote"]["quote"] = "볼트와 짝을 이루어 부품끼리\x00고정하는 암나사 체결 부품"
    check = _check(build(raw, doc, cfg), settings)
    assert check.status == "invalid"
    assert [(e.code, e.target) for e in check.errors] == [("text_rejected", "Class:Nut")]
    assert "U+0000" in check.errors[0].message
