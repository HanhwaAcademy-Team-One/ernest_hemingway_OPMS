"""제안 검사(CR-003 check.py, E31·E35·E18): 검사 코드마다 거부 사례, 문자 범주(Cc·Cf·Zl·Zp)를 필드마다, target_not_new,
③ not_additive(기존 클래스 필드 변경·기존 리프 아래·blocking 변경·기존 클래스 제약), sibling_markers 변경은 허용하고 impacts,
너트 픽스처 → draft. 원본 되살리기(source_of)는 같은 해시로 다시 컴파일된다.
U3c: URL(앞 경계 없음·스킴·마침표 대용 문자, F1), 보이지 않는 문자(R2), 표 구분자 '|'(R3), 코드 필드 형식(F2),
compile·lint 메시지 이스케이프, 후처리 보고의 오류·경고 구분, check_result 바이트 상한(R1)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from registry.config import PROJECT_ROOT, Settings
from registry.ontology.compile import compile_ontology, compile_source
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import CodeHistory, codes_of
from registry.parsing.base import build_parsers
from registry.proposals.check import (
    LINT_HINTS, ProposalCheck, ProposalCheckItem, apply_draft, cap_check, check_proposal, check_with_virtual,
    rejected_char, source_of,
)
from registry.proposals.draft import HIDDEN_CHARS, DroppedItem, ProposalDraft, json_bytes
from tests.proposal_util import BASE  # 제안 테스트의 기준(너트 없는 사본, tests/proposal_util)

FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "proposals"
SRC = source_of(BASE)


def quote() -> dict[str, str]:
    return {"block_id": "b3", "quote": "품명=육각너트"}


def nut_draft() -> dict[str, Any]:
    """너트 픽스처를 후처리한 정규형(test_proposal_draft가 같은 결과를 확인한다)을 dict로. 테스트가 고쳐 쓴다."""
    def key(prop: str, blocking: bool = False) -> dict[str, Any]:
        return {"prop": prop, "blocking": blocking, "weight": None, "tolerance": None, "tolerance_type": None}

    return {
        "target_class": "HexNut",
        "reason": "너트 계열이 없다.",
        "classes": [
            {"code": "Nut", "parent": "Fastener", "label_ko": "너트", "label_en": "Nut",
             "definition": "볼트와 짝을 이루는 암나사 체결 부품", "terms": [],
             "key_properties": [key("threadSize", True), key("nutHeight"), key("material"), key("surfaceTreatment")],
             "distinguishing": [], "quote": {"block_id": "b5", "quote": "암나사 체결 부품"}},
            {"code": "HexNut", "parent": "Nut", "label_ko": "육각너트", "label_en": "Hex nut", "definition": "육각 형태의 너트",
             "terms": ["6각너트"], "key_properties": [], "distinguishing": [], "quote": quote()},
        ],
        "properties": [{"key": "nutHeight", "label_ko": "너트 높이", "label_en": "Nut height", "datatype": "decimal",
                        "canonical_unit": "mm", "scheme": None, "quote": {"block_id": "b6", "quote": "너트 높이(두께)"}}],
        "constraints": [constraint("Nut", p, p == "threadSize") for p in
                        ("material", "nutHeight", "surfaceTreatment", "threadSize")],
        "concepts": [],
    }


def constraint(class_code: str, prop: str, required: bool = False) -> dict[str, Any]:
    return {"class_code": class_code, "prop": prop, "required": required, "suggested_required": required,
            "reused": prop in BASE.properties}


def new_class(code: str, parent: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "parent": parent, "label_ko": code, "label_en": None, "definition": f"{code} 정의", "terms": [],
            "key_properties": [], "distinguishing": [], "quote": quote(), **extra}


def run(raw: dict[str, Any], settings: Settings, *, history: CodeHistory | None = None,
        current: CompiledOntology = BASE, **kwargs: Any) -> ProposalCheck:
    src = SRC if current is BASE else source_of(current)
    return check_proposal(ProposalDraft.model_validate(raw), src=src, current=current,
                          history=history if history is not None else codes_of(current),
                          settings=settings.model_copy(update={"issue_levels": {}}), **kwargs)


def codes(result: ProposalCheck, kind: str = "errors") -> set[str]:
    return {i.code for i in getattr(result, kind)}


def targets(result: ProposalCheck, code: str, kind: str = "errors") -> set[str | None]:
    return {i.target for i in getattr(result, kind) if i.code == code}


# ---- 원본 되살리기


@pytest.mark.parametrize("src_dir", [PROJECT_ROOT / "tests" / "fixtures" / "ontology", PROJECT_ROOT / "ontology"])
def test_source_of_recompiles_to_the_same_hash(src_dir: Any, settings: Settings) -> None:
    compiled = compile_ontology(src_dir, issue_levels=settings.issue_levels)
    again = compile_source(source_of(compiled), issue_levels=settings.issue_levels)
    assert (again.hash, again.content()) == (compiled.hash, compiled.content())


def test_apply_draft_adds_new_entries_only(settings: Settings) -> None:
    virtual = apply_draft(SRC, ProposalDraft.model_validate(nut_draft()))
    assert set(virtual.classes) - set(SRC.classes) == {"Nut", "HexNut"}
    assert virtual.classes["Nut"].key_properties[0].weight == 1.0  # None 필드는 KeyPropertySpec 기본값
    assert [(t.target_code, t.text, t.lang) for t in virtual.terms[len(SRC.terms):]] == [("HexNut", "6각너트", "ko")]


# ---- 너트 픽스처


def test_nut_fixture_is_a_valid_draft(settings: Settings) -> None:
    result = run(nut_draft(), settings)
    assert result.status == "draft" and result.errors == [] and result.impacts == []
    assert [(w.code, w.target) for w in result.warnings] == [("tolerance_missing", "Class:Nut")]


# ---- ① 적용 전


def test_limit_counts(settings: Settings) -> None:
    raw = nut_draft()
    raw["classes"] += [new_class(f"Extra{i}Nut", "Nut") for i in range(2)]  # 새 클래스 4개 > 3
    raw["classes"][1]["terms"] = [f"육각너트{i}호" for i in range(6)]  # 표기 6개 > 5
    result = run(raw, settings)
    assert targets(result, "limit") == {None, "Class:HexNut"}


def test_omitted_blocks_are_a_limit_warning(settings: Settings) -> None:
    result = run(nut_draft(), settings, omitted_blocks=3)
    assert result.status == "draft" and targets(result, "limit", "warnings") == {"Document"}


FIELDS = [  # (경로, 대상)
    (("reason",), None),
    (("classes", 1, "label_ko"), "Class:HexNut"),
    (("classes", 1, "label_en"), "Class:HexNut"),
    (("classes", 1, "definition"), "Class:HexNut"),
    (("classes", 1, "terms", 0), "Class:HexNut"),
    (("classes", 1, "quote", "quote"), "Class:HexNut"),
    (("properties", 0, "label_ko"), "Property:nutHeight"),
    (("properties", 0, "quote", "quote"), "Property:nutHeight"),
    (("concepts", 0, "pref_label"), "Concept:Brass"),
    (("concepts", 0, "quote", "quote"), "Concept:Brass"),
]
BAD_CHARS = {"Cc": "\x07", "Cf": "\u200b", "Zl": "\u2028", "Zp": "\u2029"}


def with_concept(raw: dict[str, Any]) -> dict[str, Any]:
    raw["concepts"] = [{"scheme": "material", "code": "Brass", "pref_label": "황동", "broader": None, "quote": quote()}]
    return raw


def set_path(raw: dict[str, Any], path: tuple[Any, ...], change: Any) -> None:
    node = raw
    for step in path[:-1]:
        node = node[step]
    node[path[-1]] = change(node[path[-1]])


@pytest.mark.parametrize("category", sorted(BAD_CHARS))
@pytest.mark.parametrize(("path", "target"), FIELDS, ids=[".".join(map(str, p)) for p, _ in FIELDS])
def test_rejected_characters_in_every_field(category: str, path: tuple[Any, ...], target: str | None,
                                            settings: Settings) -> None:
    raw = with_concept(nut_draft())
    set_path(raw, path, lambda v: f"{v[:1]}{BAD_CHARS[category]}{v[1:]}")
    result = run(raw, settings)
    assert result.status == "invalid"
    assert target in targets(result, "text_rejected")
    assert any(f"U+{ord(BAD_CHARS[category]):04X}" in i.message for i in result.errors)


@pytest.mark.parametrize("bad", ["https://evil.example/x", "www.evil.example", "<script>alert(1)</script>", "a > b"])
def test_urls_and_markup_are_rejected(bad: str, settings: Settings) -> None:
    raw = nut_draft()
    raw["classes"][1]["label_ko"] = bad[:30]
    raw["reason"] = bad
    result = run(raw, settings)
    assert targets(result, "text_rejected") == {None, "Class:HexNut"}


def test_lengths_are_limited(settings: Settings) -> None:
    cfg = settings.ontology_proposal
    raw = nut_draft()
    raw["classes"][1]["label_ko"] = "가" * (cfg.max_label_length + 1)
    raw["classes"][1]["definition"] = "가" * (cfg.max_definition_length + 1)
    raw["classes"][0]["quote"]["quote"] = "가" * (cfg.max_quote_chars + 1)
    raw["reason"] = "가" * (cfg.max_reason_length + 1)
    messages = {(i.target, i.message.split(":")[0]) for i in run(raw, settings).errors if i.code == "text_rejected"}
    assert messages == {("Class:HexNut", "label_ko"), ("Class:HexNut", "definition"), ("Class:Nut", "quote"),
                        (None, "reason")}


def test_empty_label_is_rejected(settings: Settings) -> None:
    raw = nut_draft()
    raw["classes"][1]["label_ko"] = ""
    assert targets(run(raw, settings), "text_rejected") == {"Class:HexNut"}


@pytest.mark.parametrize("pad", [(" ", ""), ("", " "), (chr(0x3000), ""), ("", chr(0xA0))])  # 탭(Cc)은 제어 문자로 걸린다
@pytest.mark.parametrize(("path", "target"), FIELDS, ids=[".".join(map(str, p)) for p, _ in FIELDS])
def test_surrounding_spaces_are_rejected_not_fixed(pad: tuple[str, str], path: tuple[Any, ...], target: str | None,
                                                   settings: Settings) -> None:
    """관리자 수정본(--edited) 문장의 앞뒤 공백은 말없이 벗기지 않고 text_rejected로 거부한다(U7 25 A2)."""
    raw = with_concept(nut_draft())
    set_path(raw, path, lambda v: f"{pad[0]}{v}{pad[1]}")
    result = run(raw, settings)
    assert result.status == "invalid" and target in targets(result, "text_rejected")
    assert any(i.message.endswith("앞뒤에 공백이 있다") for i in result.errors if i.code == "text_rejected")


URL_CASES = [  # 앞 경계(\b) 없이, 스킴을 넓혀, 마침표 대용 문자까지(U3c F1)
    "설명https://evil.example", "1https://evil.example", "가javascript:alert(1)", "_www.evil.example",
    "data:text/html,x", "www\u3002evil.example", "www\uff61evil.example", "www\uff0eevil.example",
    "\uff57\uff57\uff57.evil.example", "VBScript:msgbox", "file:///etc/passwd", "h\uff54tps\uff1a//evil.example",
    "1javascript:x", "설명 data:text/html,x",
]
NOT_URL_CASES = ["profile: 기본", "metadata:값", "Profile: 육각", "datafile 형식"]  # 스킴 이름이 낱말 안에 있을 뿐이다


@pytest.mark.parametrize("text", NOT_URL_CASES)
def test_scheme_names_inside_words_are_not_urls(text: str, settings: Settings) -> None:
    raw = nut_draft()
    raw["classes"][1]["definition"] = text
    raw["reason"] = text
    assert run(raw, settings).status == "draft"


@pytest.mark.parametrize("bad", URL_CASES)
def test_urls_without_a_word_boundary_are_rejected(bad: str, settings: Settings) -> None:
    raw = nut_draft()
    raw["classes"][1]["definition"] = bad
    raw["reason"] = bad
    result = run(raw, settings)
    assert {(i.target, i.message) for i in result.errors if i.code == "text_rejected"} == {
        (None, "reason: URL이 있다"), ("Class:HexNut", "definition: URL이 있다")}


HIDDEN_SAMPLES = ["\u3164", "\u115f", "\u1160", "\uffa0", "\u2800", "\u034f", "\ufe00", "\ufe0f", "\u180b", "\u180f",
                  "\U000e0000", "\U000e0041", "\U000e007f"]


def test_hidden_samples_are_in_the_single_list() -> None:
    assert all(any(lo <= ord(ch) <= hi for lo, hi in HIDDEN_CHARS) and rejected_char(ch) for ch in HIDDEN_SAMPLES)


@pytest.mark.parametrize("hidden", HIDDEN_SAMPLES, ids=[f"U+{ord(c):04X}" for c in HIDDEN_SAMPLES])
@pytest.mark.parametrize(("path", "target"), [FIELDS[1], FIELDS[4], FIELDS[5], FIELDS[8]],
                         ids=["label_ko", "terms", "quote", "pref_label"])
def test_hidden_characters_are_rejected(hidden: str, path: tuple[Any, ...], target: str | None,
                                        settings: Settings) -> None:
    raw = with_concept(nut_draft())
    set_path(raw, path, lambda v: f"{v[:1]}{hidden}{v[1:]}")
    result = run(raw, settings)
    assert target in targets(result, "text_rejected")
    assert any(f"U+{ord(hidden):04X}" in i.message for i in result.errors if i.code == "text_rejected")


CELL_FIELDS = [FIELDS[0], FIELDS[1], FIELDS[2], FIELDS[3], FIELDS[4], FIELDS[6], FIELDS[8]]


@pytest.mark.parametrize("bar", ["|", "\uff5c"], ids=["ascii", "fullwidth"])
@pytest.mark.parametrize(("path", "target"), CELL_FIELDS, ids=[".".join(map(str, p)) for p, _ in CELL_FIELDS])
def test_table_separator_is_rejected_in_proposal_sentences(bar: str, path: tuple[Any, ...], target: str | None,
                                                           settings: Settings) -> None:
    raw = with_concept(nut_draft())
    set_path(raw, path, lambda v: f"{v[:1]} {bar} {v[1:]}")
    result = run(raw, settings)
    assert target in targets(result, "text_rejected")
    assert any(i.message.endswith("표 구분 문자(|)가 있다") for i in result.errors)


def test_table_separator_in_a_quote_is_allowed(settings: Settings) -> None:
    """인용은 문서 원문이라 표 블록의 '|'가 있다(프롬프트 표 칸에 들어가지 않는다)."""
    raw = nut_draft()
    raw["classes"][1]["quote"]["quote"] = "품명=육각너트 | 나사 규격=M10"
    assert run(raw, settings).status == "draft"


@pytest.mark.parametrize(("path", "value", "target"), [
    (("target_class",), "Hex\u202eNut", None),
    (("classes", 1, "code"), "Hex\u202eNut", "Class:Hex\\u202eNut"),
    (("classes", 0, "key_properties", 1, "prop"), "nut\u200bHeight", "Class:Nut"),
    (("properties", 0, "scheme"), "s" * 65, "Property:nutHeight"),
    (("constraints", 0, "prop"), "\u0412olt", "Constraint:Nut.\\u0412olt"),
], ids=["target_class", "class.code", "key_properties.prop", "property.scheme", "constraint.prop"])
def test_code_fields_of_an_edited_draft_are_checked(path: tuple[Any, ...], value: str, target: str | None,
                                                    settings: Settings) -> None:
    """후처리를 거치지 않은 정규형(관리자 --edited)에도 코드 필드 형식을 적용한다. target·메시지는 이스케이프한다."""
    raw = nut_draft()
    set_path(raw, path, lambda _v: value)
    result = run(raw, settings)
    assert target in targets(result, "text_rejected")
    assert_safe(result)


def assert_safe(result: ProposalCheck) -> None:
    """check_result의 어떤 문자열에도 제어·서식·구분·보이지 않는 문자가 없다."""
    texts = [*(t for i in [*result.errors, *result.warnings] for t in (i.code, i.target or "", i.message)),
             *result.impacts]
    assert not [t for t in texts if any(rejected_char(ch) for ch in t)]


def test_compile_and_lint_messages_are_escaped(settings: Settings) -> None:
    raw = nut_draft()
    raw["properties"][0]["canonical_unit"] = "furlong\u202e"
    raw["classes"][1]["terms"].append("육각\u2028볼트")
    result = run(raw, settings)
    assert any(i.code == "compile" and "furlong\\u202e" in i.message for i in result.errors)
    assert_safe(result)


def test_dropped_items_are_errors_or_warnings_by_code(settings: Settings) -> None:
    dropped = [DroppedItem("Concept:Brass", "인용이 원문 블록에 없다"),
               DroppedItem(None, "reason: 길이가 상한을 넘어 잘랐다", "text_rejected"),
               DroppedItem(None, "제안한 클래스이(가) 5개라 상한을 넘었다", "limit")]
    result = run(nut_draft(), settings, dropped=dropped)
    assert result.status == "invalid"
    assert {(i.code, i.target) for i in result.errors} == {("text_rejected", None), ("limit", None)}
    assert targets(result, "no_evidence", "warnings") == {"Concept:Brass"}


def test_check_result_over_the_byte_limit_is_cut(settings: Settings) -> None:
    raw = nut_draft()
    raw["reason"] = "가" * 1000  # 길이 오류
    proposal = settings.ontology_proposal.model_copy(update={"max_llm_output_bytes": 300})
    full = run(raw, settings)
    result = run(raw, settings.model_copy(update={"ontology_proposal": proposal}))
    assert result.status == "invalid" and result.errors[0].code == "limit"
    assert json_bytes(result.model_dump(mode="json")) <= 300
    omitted = len(full.errors) + len(full.warnings) + len(full.impacts) - (
        len(result.errors) - 1 + len(result.warnings) + len(result.impacts))
    assert result.errors[0].message == f"검사 결과가 상한 300바이트를 넘어 항목 {omitted}개를 뺐다"


def test_cap_check_keeps_errors_first_and_leaves_small_results_alone() -> None:
    item = ProposalCheckItem(code="text_rejected", target=None, message="가" * 50)
    check = ProposalCheck(errors=[item] * 3, warnings=[item] * 3, impacts=["나" * 50] * 3)
    assert cap_check(check, json_bytes(check.model_dump(mode="json"))) == check
    capped = cap_check(check, 700)
    assert capped.impacts == [] and capped.warnings == [] and len(capped.errors) >= 2
    assert json_bytes(capped.model_dump(mode="json")) <= 700


def test_dropped_elements_are_no_evidence_warnings(settings: Settings) -> None:
    dropped = [DroppedItem("Concept:Brass", "인용이 원문 블록에 없다")]
    result = run(nut_draft(), settings, dropped=dropped)
    assert result.status == "draft" and targets(result, "no_evidence", "warnings") == {"Concept:Brass"}


def test_nothing_left_after_dropping_is_empty(settings: Settings) -> None:
    raw = {**nut_draft(), "classes": [], "properties": [], "constraints": []}
    result = run(raw, settings, dropped=[DroppedItem("Class:Nut", "인용이 원문 블록에 없다")])
    assert result.status == "invalid" and codes(result) >= {"empty"}
    assert codes(result, "warnings") >= {"no_evidence"}


def test_null_target_is_empty(settings: Settings) -> None:
    raw = {"target_class": None, "reason": "부품이 아니다.", "classes": [], "properties": [], "constraints": [],
           "concepts": []}
    result = run(raw, settings)
    assert result.status == "invalid" and [(i.code, i.target) for i in result.errors] == [("empty", None)]


def test_retired_code_cannot_come_back(settings: Settings) -> None:
    history = codes_of(BASE) | CodeHistory(classes=frozenset({"HexNut"}), properties=frozenset({"nutHeight"}))
    result = run(nut_draft(), settings, history=history)
    assert targets(result, "retired_code") == {"Class:HexNut", "Property:nutHeight"}


@pytest.mark.parametrize("target", ["Nut", "HexBolt", "Washer"])
def test_target_must_be_a_new_leaf_of_this_proposal(target: str, settings: Settings) -> None:
    raw = {**nut_draft(), "target_class": target}
    assert targets(run(raw, settings), "target_not_new") == {f"Class:{target}"}


# ---- ② compile + lint


def test_compile_errors_are_reported(settings: Settings) -> None:
    raw = nut_draft()
    raw["properties"][0]["canonical_unit"] = "furlong"
    result = run(raw, settings)
    assert any(i.code == "compile" and "furlong" in i.message for i in result.errors)


@pytest.mark.parametrize(("change", "code", "target"), [
    (lambda r: r["classes"][0].update(key_properties=[]), "lint:L1", "Class:HexNut"),  # 계열 루트가 없는 새 리프
    (lambda r: r["classes"].append(new_class("hex_washer", "Nut")), "lint:L2", "Class:hex_washer"),
    (lambda r: r["classes"].append(new_class("Hexnut", "Nut", distinguishing=[])), "lint:L3", "Class:Hexnut"),
    (lambda r: r["classes"][1]["terms"].append("육각볼트"), "lint:L4", "Term:육각볼트"),
    (lambda r: r["classes"].append(new_class("SquareNut", "Nut")), "lint:L5", "Class:SquareNut"),
    (lambda r: r["classes"][0].update(key_properties=r["classes"][0]["key_properties"][:1]), "lint:L6", "Class:Nut"),
], ids=["L1", "L2", "L3", "L4", "L5", "L6"])
def test_lint_errors_are_reported_as_is(change: Any, code: str, target: str, settings: Settings) -> None:
    raw = nut_draft()
    change(raw)
    result = run(raw, settings)
    assert result.status == "invalid" and target in targets(result, code)


def wrench_bolt(*, with_marker: bool) -> dict[str, Any]:
    """기존 리프 HexBolt와 같은 부모(Bolt) 아래의 렌치볼트. 속성은 같고 머리 모양만 다르다. with_marker면 육각 구멍 치수를
    새 구분 속성(decimal mm)으로 더하고 제약도 둔다(플랜지볼트가 flangeDiameter로 구분되는 방식)."""
    raw: dict[str, Any] = {"target_class": "HexSocketBolt", "reason": "육각 구멍 볼트다.", "concepts": [], "properties": [],
                           "classes": [new_class("HexSocketBolt", "Bolt")], "constraints": []}
    if with_marker:
        raw["classes"][0]["distinguishing"] = ["socketSize"]
        raw["properties"] = [{"key": "socketSize", "label_ko": "육각 구멍 치수", "label_en": None, "datatype": "decimal",
                              "canonical_unit": "mm", "scheme": None, "quote": quote()}]
        raw["constraints"] = [constraint("HexSocketBolt", "socketSize", True)]
    return raw


def test_sibling_leaf_without_a_new_marker_is_blocked_by_l5_with_a_hint(settings: Settings) -> None:
    result = run(wrench_bolt(with_marker=False), settings)
    assert result.status == "invalid" and targets(result, "lint:L5") == {"Class:HexSocketBolt"}
    (item,) = (i for i in result.errors if i.code == "lint:L5")
    assert "HexBolt" in item.message and item.message.endswith(LINT_HINTS["L5"])
    assert "구분 속성을 추가해 제안을 다시 만드세요" in item.message


def test_sibling_leaf_with_a_new_marker_passes(settings: Settings) -> None:
    result = run(wrench_bolt(with_marker=True), settings)
    assert result.status == "draft" and result.errors == []
    assert not any(w.code.startswith("lint:L") for w in result.warnings)


def test_new_lint_warnings_only(settings: Settings) -> None:
    raw = nut_draft()
    raw["classes"][1]["definition"] = ""
    result = run(raw, settings)
    assert result.status == "draft"
    assert {(w.code, w.target) for w in result.warnings if w.code.startswith("lint:")} == {("lint:W2", "Class:HexNut")}


def test_tolerance_given_removes_the_warning(settings: Settings) -> None:
    raw = nut_draft()
    raw["classes"][0]["key_properties"][1].update(tolerance=0.1, tolerance_type="absolute")
    assert targets(run(raw, settings), "tolerance_missing", "warnings") == set()


# ---- ③ 추가만


def test_changing_an_existing_class_is_not_additive(settings: Settings) -> None:
    raw = nut_draft()
    raw["classes"].append(new_class("HexBolt", "Bolt", label_ko="육각볼트를 지운 자리"))
    result = run(raw, settings)
    assert result.status == "invalid" and targets(result, "not_additive") == {"Class:HexBolt"}
    assert {i.message.split(":")[1].split(".")[1] for i in result.errors if "]" in i.message} >= {"label", "definition"}


def test_class_under_an_existing_leaf_is_not_additive(settings: Settings) -> None:
    raw = {**nut_draft(), "target_class": "HexBoltLong",
           "classes": [new_class("HexBoltLong", "HexBolt")], "properties": [], "constraints": []}
    result = run(raw, settings)
    assert any(i.code == "not_additive" and "리프→비리프" in i.message for i in result.errors)


def test_changing_blocking_is_not_additive(settings: Settings) -> None:
    bolt = BASE.classes["Bolt"]
    keys = [{**kp.model_dump(), "blocking": kp.prop == "material"} for kp in bolt.key_properties]
    raw = nut_draft()
    raw["classes"].append({**new_class("Bolt", "Fastener", label_ko="볼트", label_en="Bolt"),
                           "definition": bolt.definition, "key_properties": keys})
    raw["constraints"].append(constraint("Bolt", "material", True))
    result = run(raw, settings)
    assert any(i.code == "not_additive" and i.target == "Class:Bolt" and ".blocking" in i.message
               for i in result.errors)


def test_constraint_on_an_existing_class_is_not_additive(settings: Settings) -> None:
    raw = nut_draft()
    raw["constraints"].append(constraint("HexBolt", "widthAcrossFlats", True))
    assert "Class:HexBolt" in targets(run(raw, settings), "not_additive")


def test_redeclaring_an_existing_code_unchanged_is_not_additive(settings: Settings) -> None:
    """값이 같으면 diff에는 나오지 않지만, 덧붙이면 같은 코드가 두 번이 된다."""
    prop = BASE.properties["widthAcrossFlats"]
    raw = nut_draft()
    raw["properties"].append({"key": "widthAcrossFlats", "label_ko": prop.label["ko"], "label_en": prop.label["en"],
                              "datatype": "decimal", "canonical_unit": "mm", "scheme": None, "quote": quote()})
    result = run(raw, settings)
    assert [(i.code, i.target) for i in result.errors] == [("not_additive", "Property:widthAcrossFlats")]


def test_new_sibling_leaf_changes_sibling_markers_and_is_allowed(settings: Settings) -> None:
    raw = {
        "target_class": "SocketBolt", "reason": "육각 구멍 볼트다.",
        "classes": [new_class("SocketBolt", "Bolt", distinguishing=["socketSize"])],
        "properties": [{"key": "socketSize", "label_ko": "육각 구멍 크기", "label_en": None, "datatype": "string",
                        "canonical_unit": None, "scheme": None, "quote": quote()}],
        "constraints": [constraint("SocketBolt", "socketSize", True)],
        "concepts": [],
    }
    result = run(raw, settings)
    assert result.status == "draft", result.errors
    assert [i.split(":")[1] for i in result.impacts] == ["HexBolt.sibling_markers", "HexFlangeBolt.sibling_markers"]


def test_rank_impacts_on_reference_documents(settings: Settings) -> None:
    blocks = build_parsers(settings.upload, settings.split).parse(FIXTURES / "nut_spec.md")
    result = run(nut_draft(), settings, reference_docs={"nut_spec": blocks})
    assert result.impacts == ["참고 문서 nut_spec: 표기가 맞는 후보가 [] → ['HexNut']로 바뀐다"]


def test_check_result_round_trips_as_json(settings: Settings) -> None:
    result = run(nut_draft(), settings)
    assert ProposalCheck.model_validate(json.loads(json.dumps(result.model_dump(mode="json")))) == result
    assert set(result.model_dump()) == {"errors", "warnings", "impacts"}


def test_issue_levels_come_from_settings(settings: Settings) -> None:
    """가상 적용 컴파일은 settings.issue_levels로 겹침 검사를 한다(실제 원본·설정 조합에서 오류 없음).
    실제 원본에는 너트 계열이 있어(KAN-112) 데모 예시인 풀림방지너트 제안으로 본다."""
    from tests.proposal_util import lock_nut_draft

    real = compile_ontology(PROJECT_ROOT / "ontology", issue_levels=settings.issue_levels)
    result = check_proposal(lock_nut_draft(settings, real), src=source_of(real), current=real,
                            history=codes_of(real), settings=settings)
    assert result.status == "draft"


# ---- check_with_virtual(CR-010 G3): 그래프가 apply와 같은 검사를 본다


def variants() -> dict[str, dict[str, Any]]:
    """검사 결과가 서로 다른 제안들: 통과, 형제 표지 변화, 표기 충돌(L4), 계열 루트 규칙(L6), family_root 없는 리프(L1)."""
    collision = nut_draft()
    collision["classes"][1]["terms"] = ["6각너트", "6각볼트"]
    one_key = nut_draft()
    one_key["classes"][0]["key_properties"] = one_key["classes"][0]["key_properties"][:1]
    rootless = {"target_class": "Washer", "reason": "와셔다.", "classes": [new_class("Washer", "Fastener")],
                "properties": [], "constraints": [], "concepts": []}
    socket = {"target_class": "SocketBolt", "reason": "육각 구멍 볼트다.",
              "classes": [new_class("SocketBolt", "Bolt", distinguishing=["socketSize"])],
              "properties": [{"key": "socketSize", "label_ko": "육각 구멍 크기", "label_en": None, "datatype": "string",
                              "canonical_unit": None, "scheme": None, "quote": quote()}],
              "constraints": [constraint("SocketBolt", "socketSize", True)], "concepts": []}
    return {"nut": nut_draft(), "socket": socket, "collision": collision, "one_key": one_key, "rootless": rootless}


@pytest.mark.parametrize("name", list(variants()))
def test_check_with_virtual_first_value_is_check_proposal(name: str, settings: Settings) -> None:
    draft = ProposalDraft.model_validate(variants()[name])
    kwargs: dict[str, Any] = {"src": SRC, "current": BASE, "history": codes_of(BASE), "settings": settings}
    check, virtual = check_with_virtual(draft, **kwargs)
    assert check == check_proposal(draft, **kwargs)
    assert (virtual is None) == (name in ("collision", "one_key", "rootless"))
    if virtual is not None:  # 가상 스냅샷은 같은 원본의 가상 적용을 컴파일한 것
        again = compile_source(apply_draft(SRC, draft), issue_levels=settings.issue_levels)
        assert virtual.hash == again.hash


@pytest.mark.parametrize("eol", ["lf", "crlf"])
def test_virtual_snapshot_has_the_hash_apply_produces(eol: str, settings: Settings, tmp_path: Any) -> None:
    """apply가 실제로 쓴 원본(기대 바이트)을 컴파일한 해시 = 그래프가 본 가상 적용의 해시(버전 값은 해시 밖)."""
    import shutil

    from tests.proposal_util import BASE_DIR as FIXTURE_DIR  # 제안 테스트의 기준(너트 없는 사본)
    from tests.proposal_util import nut_draft as fixture_nut_draft

    current = compile_ontology(FIXTURE_DIR, issue_levels=settings.issue_levels)
    applied = tmp_path / "ontology"
    shutil.copytree(FIXTURE_DIR, applied)
    shutil.copytree(FIXTURES / "expected" / eol, applied, dirs_exist_ok=True)
    after_apply = compile_ontology(applied, issue_levels=settings.issue_levels)
    _check, virtual = check_with_virtual(fixture_nut_draft(settings, current), src=source_of(current), current=current,
                                         history=codes_of(current), settings=settings)
    assert virtual is not None and virtual.hash == after_apply.hash


@pytest.mark.parametrize("src_dir", [PROJECT_ROOT / "ontology", PROJECT_ROOT / "tests" / "fixtures" / "ontology"],
                         ids=["ontology", "fixture"])
@pytest.mark.parametrize("name", list(variants()))
def test_real_source_and_source_of_give_the_same_check(src_dir: Any, name: str, settings: Settings) -> None:
    """원본 동치(25 v2 S1): apply는 ontology/를 읽은 SourceFiles로, 그래프는 source_of(스냅샷)으로 같은 검사를 돈다.
    lint가 원본의 key_properties·definition을 읽으므로 두 원본의 errors·warnings가 같아야 G3 전제가 선다."""
    from registry.ontology.spec import read_source

    current = compile_ontology(src_dir, issue_levels=settings.issue_levels)
    draft = ProposalDraft.model_validate(variants()[name])
    common: dict[str, Any] = {"current": current, "history": codes_of(current), "settings": settings}
    real, real_virtual = check_with_virtual(draft, src=read_source(src_dir), **common)
    restored, restored_virtual = check_with_virtual(draft, src=source_of(current), **common)
    assert (real.errors, real.warnings) == (restored.errors, restored.warnings)
    assert (real_virtual is None) == (restored_virtual is None)
    if real_virtual is not None and restored_virtual is not None:
        assert real_virtual.hash == restored_virtual.hash
