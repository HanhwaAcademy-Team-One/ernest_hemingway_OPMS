"""제안 검사(CR-003 check.py, E31·E35·E18): 검사 코드마다 거부 사례, 문자 범주(Cc·Cf·Zl·Zp)를 필드마다, target_not_new,
③ not_additive(기존 클래스 필드 변경·기존 리프 아래·blocking 변경·기존 클래스 제약), sibling_markers 변경은 허용하고 impacts,
너트 픽스처 → draft. 원본 되살리기(source_of)는 같은 해시로 다시 컴파일된다."""

from __future__ import annotations

import json
from typing import Any

import pytest

from registry.config import PROJECT_ROOT, Settings
from registry.ontology.compile import compile_ontology, compile_source
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import CodeHistory, codes_of
from registry.parsing.base import build_parsers
from registry.proposals.check import ProposalCheck, apply_draft, check_proposal, source_of
from registry.proposals.draft import DroppedItem, ProposalDraft
from tests.ontology_util import BASE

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
BAD_CHARS = {"Cc": "\x07", "Cf": "​", "Zl": " ", "Zp": " "}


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
    blocks = build_parsers(settings.upload).parse(FIXTURES / "nut_spec.md")
    result = run(nut_draft(), settings, reference_docs={"nut_spec": blocks})
    assert result.impacts == ["참고 문서 nut_spec: 표기가 맞는 후보가 [] → ['HexNut']로 바뀐다"]


def test_check_result_round_trips_as_json(settings: Settings) -> None:
    result = run(nut_draft(), settings)
    assert ProposalCheck.model_validate(json.loads(json.dumps(result.model_dump(mode="json")))) == result
    assert set(result.model_dump()) == {"errors", "warnings", "impacts"}


def test_issue_levels_come_from_settings(settings: Settings) -> None:
    """가상 적용 컴파일은 settings.issue_levels로 겹침 검사를 한다(실제 원본·설정 조합에서 오류 없음)."""
    real = compile_ontology(PROJECT_ROOT / "ontology", issue_levels=settings.issue_levels)
    result = check_proposal(ProposalDraft.model_validate(nut_draft()), src=source_of(real), current=real,
                            history=codes_of(real), settings=settings)
    assert result.status == "draft"
