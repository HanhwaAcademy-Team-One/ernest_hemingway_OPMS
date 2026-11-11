"""컴파일 lint와 명명 규칙(CR-003 E15~E17, 점검 R-2·R-4·R-5). Neo4j 없이."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from registry.config import PROJECT_ROOT
from registry.ontology.compile import RESERVED_KEYS, CompileError, compile_ontology
from registry.ontology.lint import LintResult, lint
from registry.ontology.naming import NameKind, is_valid_name, name_problem
from registry.ontology.spec import read_source
from tests.ontology_util import FIXTURE_DIR, TEST_ISSUE_LEVELS, copy_fixture, copy_head, edit_yaml, replace_text


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


def _lint(src: Path, new_classes: frozenset[str] = frozenset()) -> LintResult:
    """컴파일과 같은 lint 결과. 오류면 CompileError에 실린 결과를, 통과하면 다시 돌린 결과를 돌려준다."""
    try:
        compiled = compile_ontology(src, issue_levels=TEST_ISSUE_LEVELS, new_classes=new_classes)
    except CompileError as exc:
        assert exc.lint is not None and exc.compile_errors == [], exc.errors
        return exc.lint
    result = lint(read_source(src), compiled, new_classes=new_classes)
    assert result.ok and set(result.warning_texts()) <= set(compiled.warnings)
    return result


def _codes(result: LintResult) -> set[tuple[str, str]]:
    return {(f.code, f.target) for f in (*result.errors, *result.warnings)}


def _add_class(src: Path, code: str, spec: dict[str, Any]) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"].__setitem__(code, spec))


def _append(path: Path, lines: str) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(lines)


# ---------------------------------------------------------------- 현행 원본


@pytest.mark.parametrize("src_dir", [PROJECT_ROOT / "ontology", FIXTURE_DIR], ids=["ontology", "fixtures"])
def test_current_sources_have_no_lint_errors(src_dir: Path) -> None:
    compiled = compile_ontology(src_dir, issue_levels=TEST_ISSUE_LEVELS)
    assert lint(read_source(src_dir), compiled).errors == ()


# ---------------------------------------------------------------- 오류


def test_l1_leaf_without_family_root(src: Path) -> None:
    _add_class(src, "Spacer", {"parent": "Fastener", "label": {"ko": "스페이서"}, "definition": "구멍이 있는 판"})
    with pytest.raises(CompileError) as exc:
        compile_ontology(src, issue_levels=TEST_ISSUE_LEVELS)
    assert any(e.startswith("[L1] Class:Spacer:") for e in exc.value.errors)
    assert ("L1", "Class:Spacer") in _codes(_lint(src))


@pytest.mark.parametrize(("change", "target"), [
    (lambda s: _add_class(s, "hexNut", {"parent": "Bolt", "label": {"ko": "너트"}}), "Class:hexNut"),
    (lambda s: _add_class(s, "On", {"parent": "Bolt", "label": {"ko": "온"}}), "Class:On"),
    (lambda s: edit_yaml(s / "properties.yaml", lambda d: d["properties"].__setitem__(
        "nut_height", {"label": {"ko": "너트 높이"}, "datatype": "string"})), "Property:nut_height"),
    (lambda s: edit_yaml(s / "properties.yaml", lambda d: d["properties"].__setitem__(
        "yes", {"label": {"ko": "예"}, "datatype": "string"})), "Property:yes"),
    (lambda s: _append(s / "vocab" / "concepts.csv", "material,SUS-430,SUS430,,true,false\n"), "Concept:SUS-430"),
    (lambda s: _append(s / "vocab" / "concepts.csv", "material,Null,없음,,true,false\n"), "Concept:Null"),
    (lambda s: _append(s / "vocab" / "concepts.csv", "material,rev,개정,,true,false\n"), "Concept:rev"),
    (lambda s: _append(s / "vocab" / "concepts.csv", "material,304,304,,true,false\n"), "Concept:304"),
    (lambda s: _append(s / "vocab" / "concepts.csv", "Finish,Matte,무광,,true,false\n"), "Scheme:Finish"),
    (lambda s: edit_yaml(s / "rules.yaml", lambda d: d["rules"][0].__setitem__("id", "M8Pitch")), "Rule:M8Pitch"),
], ids=["class-case", "class-yaml11", "property-snake", "property-yaml11", "concept-hyphen", "concept-yaml11",
        "concept-reserved-key", "concept-digits", "scheme-case", "rule-case"])
def test_l2_naming(src: Path, change: Any, target: str) -> None:
    change(src)
    assert ("L2", target) in _codes(_lint(src))


def test_l3_codes_differing_only_by_case(src: Path) -> None:
    _append(src / "vocab" / "concepts.csv", "material,sus304,sus304 소문자,,true,false\n")
    codes = _codes(_lint(src))
    assert {("L3", "Concept:SUS304"), ("L3", "Concept:sus304")} <= codes


@pytest.mark.parametrize("change", [
    lambda s: _add_class(s, "SocketBolt", {"parent": "Bolt", "label": {"ko": "육각볼트"}, "definition": "x"}),
    lambda s: _append(s / "vocab" / "terms.csv", "class,HexFlangeBolt,6각 볼트,ko\n"),
], ids=["label", "terms-csv"])
def test_l4_class_term_points_to_two_classes(src: Path, change: Any) -> None:
    change(src)
    result = _lint(src)
    clash = [f for f in result.errors if f.code == "L4"]
    assert len(clash) == 1 and "HexBolt" in clash[0].message


def _key_props(change: Any) -> Any:
    def edit(d: dict[str, Any]) -> None:
        change(d["classes"]["Bolt"]["key_properties"])
    return edit


@pytest.mark.parametrize(("change", "words"), [
    (_key_props(lambda kps: kps[0].__setitem__("blocking", False)), "blocking 속성이"),
    (_key_props(lambda kps: kps.__delitem__(slice(1, None))), "2개 이상"),
], ids=["no-blocking", "one-key-property"])
def test_l6_family_root_key_properties(src: Path, change: Any, words: str) -> None:
    edit_yaml(src / "classes.yaml", change)
    errors = [f for f in _lint(src).errors if f.code == "L6"]
    assert errors and all(f.target == "Class:Bolt" for f in errors) and any(words in f.message for f in errors)


def test_l6_blocking_property_must_be_required_at_root(src: Path) -> None:
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["threadSize"].__setitem__("required", False))
    errors = [f for f in _lint(src).errors if f.code == "L6"]
    assert [f.target for f in errors] == ["Class:Bolt"] and "threadSize" in errors[0].message


def test_compile_error_keeps_compile_and_lint_errors_apart(src: Path) -> None:
    """펼친 뒤의 오류(min>max)와 lint 오류(L1)가 한 CompileError에 함께 실린다."""
    _add_class(src, "Spacer", {"parent": "Fastener", "label": {"ko": "스페이서"}, "definition": "판"})
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].update({"min": 500, "max": 300}))
    with pytest.raises(CompileError) as exc:
        compile_ontology(src, issue_levels=TEST_ISSUE_LEVELS)
    assert exc.value.compile_errors and all("min" in e for e in exc.value.compile_errors)
    assert exc.value.lint is not None and [f.code for f in exc.value.lint.errors] == ["L1"]
    assert exc.value.errors == [*exc.value.compile_errors, *exc.value.lint.error_texts()]


def test_reference_errors_stop_before_lint(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["HexBolt"].__setitem__("parent", "Screw"))
    with pytest.raises(CompileError) as exc:
        compile_ontology(src, issue_levels=TEST_ISSUE_LEVELS)
    assert exc.value.lint is None


# ---------------------------------------------------------------- 경고


def test_w1_unused_property_and_scheme(src: Path) -> None:
    edit_yaml(src / "properties.yaml", lambda d: d["properties"].__setitem__(
        "headHeight", {"label": {"ko": "머리 높이"}, "datatype": "decimal", "canonical_unit": "mm"}))
    _append(src / "vocab" / "concepts.csv", "finish,Matte,무광,,true,false\n")
    result = _lint(src)
    assert {("W1", "Property:headHeight"), ("W1", "Scheme:finish")} <= _codes(result) and result.ok


def test_w2_empty_definition(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["HexBolt"].pop("definition"))
    assert ("W2", "Class:HexBolt") in _codes(_lint(src))


def test_w3_unselectable_concept_without_selectable_children(src: Path) -> None:
    _append(src / "vocab" / "concepts.csv", "material,Steel,강(강종 미상),,false,false\n")
    codes = _codes(_lint(src))
    assert ("W3", "Concept:Steel") in codes and ("W3", "Concept:Stainless") not in codes


def _legacy_src(tmp_path: Path) -> Path:
    """고정 값(fixed)이 없던 0.19.0 원본(tests/fixtures/snapshots의 고정 사본). 기준 픽스처가 머리 모양을 고정한 0.20.0부터,
    '고정 값이 없을 때'의 W4를 보는 시험이 쓴다."""
    return shutil.copytree(PROJECT_ROOT / "tests" / "fixtures" / "snapshots" / "ontology_0.19.0", tmp_path / "legacy")


def test_w4_two_siblings_without_distinguishing(tmp_path: Path) -> None:
    src = _legacy_src(tmp_path)
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["HexFlangeBolt"].pop("distinguishing_properties"))
    result = _lint(src)
    assert result.ok and {f.target for f in result.warnings if f.code == "W4"} == {"Class:HexBolt", "Class:HexFlangeBolt"}


def test_w4_siblings_with_same_distinguishing_set(tmp_path: Path) -> None:
    src = _legacy_src(tmp_path)
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["HexBolt"].__setitem__(
        "distinguishing_properties", ["flangeDiameter"]))
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["HexBolt"].__setitem__(
        "flangeDiameter", {"required": True}))
    result = _lint(src)
    w4 = [f for f in result.warnings if f.code == "W4"]
    assert result.ok and len(w4) == 2 and all("flangeDiameter" in f.message for f in w4)


def test_w5_property_term_points_to_two_properties(src: Path) -> None:
    _append(src / "vocab" / "terms.csv", "property,flangeDiameter,길이,ko\n")
    w5 = [f for f in _lint(src).warnings if f.code == "W5"]
    assert [f.target for f in w5] == ["Term:길이"] and "flangeDiameter" in w5[0].message and "length" in w5[0].message


# ---------------------------------------------------------------- 엄격 모드(새 클래스, E17)


def _socket_bolt(src: Path, distinguishing: list[str] | None = None) -> None:
    spec: dict[str, Any] = {"parent": "Bolt", "label": {"ko": "소켓볼트"}, "definition": "육각 구멍 머리 볼트"}
    constraints: dict[str, Any] = {"strengthGrade": {"required": True}}
    if distinguishing:
        spec["distinguishing_properties"] = distinguishing
        constraints |= {p: {"required": True} for p in distinguishing}
    _add_class(src, "SocketBolt", spec)
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"].__setitem__("SocketBolt", constraints))


def test_strict_mode_turns_new_sibling_w4_into_l5(src: Path) -> None:
    _socket_bolt(src)
    loose = _lint(src)
    assert loose.ok and {("W4", "Class:SocketBolt"), ("W4", "Class:HexBolt")} <= _codes(loose)
    strict = _lint(src, frozenset({"SocketBolt"}))
    assert [(f.code, f.target) for f in strict.errors] == [("L5", "Class:SocketBolt")]
    assert ("W4", "Class:HexBolt") in _codes(strict)  # 기존 리프는 경고 그대로
    with pytest.raises(CompileError, match=r"\[L5\] Class:SocketBolt"):
        compile_ontology(src, issue_levels=TEST_ISSUE_LEVELS, new_classes=frozenset({"SocketBolt"}))


def test_strict_mode_passes_new_leaf_with_own_distinguishing(src: Path) -> None:
    _socket_bolt(src, ["widthAcrossFlats"])
    strict = _lint(src, frozenset({"SocketBolt"}))
    assert strict.ok and not [f for f in strict.warnings if f.code == "W4"]


# ---------------------------------------------------------------- 쌍 단위 판정(CR-NEXT H7, 고정 값)


@pytest.fixture
def head(tmp_path: Path) -> Path:
    return copy_head(tmp_path / "ontology_head")


def _w4(result: LintResult) -> set[str]:
    return {f.target for f in result.warnings if f.code == "W4"}


def _foo_bolt(src: Path, fixed: str | None) -> None:
    """HexBolt와 구분 속성이 같은(둘 다 없음) 새 리프. fixed가 있으면 headType을 고정한다."""
    _add_class(src, "FooBolt", {"parent": "Bolt", "label": {"ko": "푸볼트"}, "definition": "시험용 볼트"})
    constraints: dict[str, Any] = {"strengthGrade": {"required": True}}
    if fixed is not None:
        constraints["headType"] = {"fixed": fixed}
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"].__setitem__("FooBolt", constraints))


def test_head_fixture_has_no_warnings_when_fixed_values_tell_siblings_apart(head: Path) -> None:
    """구분 속성이 모두 [socketSize]인 세 리프도 고정 값(headType)이 다르면 구분된다."""
    result = _lint(head)
    assert result.ok and result.warnings == ()
    assert compile_ontology(head, issue_levels=TEST_ISSUE_LEVELS).warnings == []


def test_head_fixed_values_apart_means_no_finding_even_in_strict_mode(head: Path) -> None:
    _foo_bolt(head, "Carriage")  # HexBolt(Hex)와 구분 속성이 같지만 값이 다르다
    assert _lint(head, frozenset({"FooBolt"})).warnings == ()
    assert _lint(head, frozenset({"FooBolt"})).errors == ()


def test_same_fixed_value_is_not_apart(head: Path) -> None:
    _foo_bolt(head, "Hex")
    loose = _lint(head)
    assert _w4(loose) == {"Class:FooBolt", "Class:HexBolt"}
    foo = next(f for f in loose.warnings if f.target == "Class:FooBolt")
    assert "HexBolt" in foo.message and "headType=Hex" in foo.message
    strict = _lint(head, frozenset({"FooBolt"}))
    assert [(f.code, f.target) for f in strict.errors] == [("L5", "Class:FooBolt")]
    assert _w4(strict) == {"Class:HexBolt"}  # 기존 리프는 경고 그대로


def test_one_sided_fixed_value_is_not_apart(head: Path) -> None:
    _foo_bolt(head, None)  # 고정 없는 새 리프 + 고정을 가진 HexBolt, 구분 속성 같음
    strict = _lint(head, frozenset({"FooBolt"}))
    assert [(f.code, f.target) for f in strict.errors] == [("L5", "Class:FooBolt")]
    assert _w4(strict) == {"Class:HexBolt"}
    assert "고정" in strict.errors[0].message


def test_removing_a_fixed_value_brings_w4_back(head: Path) -> None:
    edit_yaml(head / "constraints.yaml", lambda d: d["constraints"]["ButtonHeadBolt"].pop("headType"))
    loose = _lint(head)
    # 고정 없는 Button은 구분 속성이 같은 Socket·Countersunk 모두와 구분되지 않고, 그 둘도 Button과 짝이다
    assert loose.ok and _w4(loose) == {"Class:ButtonHeadBolt", "Class:SocketHeadBolt", "Class:CountersunkHeadBolt"}
    button = next(f for f in loose.warnings if f.target == "Class:ButtonHeadBolt")
    assert "CountersunkHeadBolt, SocketHeadBolt" in button.message


def test_only_the_pairs_with_the_same_value_are_flagged(head: Path) -> None:
    """리프 셋 중 둘만 고정 값이 같으면 그 둘만 W4다. 값이 다른 셋째는 지목하지 않는다."""
    edit_yaml(head / "constraints.yaml", lambda d: d["constraints"]["ButtonHeadBolt"].__setitem__(
        "headType", {"fixed": "Socket"}))
    result = _lint(head)
    assert _w4(result) == {"Class:ButtonHeadBolt", "Class:SocketHeadBolt"}
    by_target = {f.target: f.message for f in result.warnings}
    assert "ButtonHeadBolt" in by_target["Class:SocketHeadBolt"] and "CountersunkHeadBolt" not in by_target["Class:SocketHeadBolt"]
    assert "SocketHeadBolt" in by_target["Class:ButtonHeadBolt"] and "headType=Socket" in by_target["Class:ButtonHeadBolt"]


def test_without_fixed_values_the_w4_message_is_unchanged(tmp_path: Path) -> None:
    """고정 값이 없는 온톨로지는 W4 문장도 고정 값 도입 전과 같다."""
    src = _legacy_src(tmp_path)
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["HexFlangeBolt"].pop("distinguishing_properties"))
    messages = {f.target: f.message for f in _lint(src).warnings if f.code == "W4"}
    assert messages == {
        "Class:HexBolt": "같은 부모 Bolt의 리프 HexFlangeBolt와(과) 함께 구분 속성(distinguishing_properties)이 없다",
        "Class:HexFlangeBolt": "같은 부모 Bolt의 리프 HexBolt와(과) 함께 구분 속성(distinguishing_properties)이 없다",
    }


def test_real_and_fixture_ontologies_have_no_warnings() -> None:
    for src_dir in (PROJECT_ROOT / "ontology", FIXTURE_DIR):
        compiled = compile_ontology(src_dir, issue_levels=TEST_ISSUE_LEVELS)
        assert lint(read_source(src_dir), compiled).warnings == ()


# ---------------------------------------------------------------- 명명 모듈


@pytest.mark.parametrize(("kind", "code"), [
    ("class", "HexBolt"), ("class", "Nut"), ("property", "threadSize"), ("property", "m8"), ("concept", "SUS304"),
    ("concept", "Plain"), ("concept", "A"), ("concept", "A2"), ("scheme", "surface_treatment"), ("rule", "m8_pitch"),
])
def test_valid_names(kind: NameKind, code: str) -> None:
    assert is_valid_name(kind, code)


@pytest.mark.parametrize(("kind", "code"), [
    ("class", "hexBolt"), ("class", "Hex-Bolt"), ("class", "H"), ("class", "HexBolt\n"), ("class", "Ｈexbolt"),
    ("class", "X" * 65), ("property", "ThreadSize"), ("property", "thread_size"), ("concept", "SUS 304"),
    ("concept", ""), ("concept", "304"), ("concept", "0304"), ("concept", "1_000"), ("concept", "3A"),
    ("scheme", "Material"), ("scheme", "surface-treatment"), ("rule", "m8-pitch"),
])
def test_invalid_names(kind: NameKind, code: str) -> None:
    assert "규칙" in (name_problem(kind, code) or "")


@pytest.mark.parametrize("word", ["yes", "No", "TRUE", "False", "On", "oFF", "NULL", "null"])
@pytest.mark.parametrize("kind", ["class", "property", "concept", "scheme", "rule"])
def test_yaml11_words_are_rejected_in_any_case(kind: NameKind, word: str) -> None:
    assert not is_valid_name(kind, word)


@pytest.mark.parametrize(("kind", "word"), [
    ("class", "On"), ("class", "Null"), ("property", "yes"), ("concept", "no"), ("concept", "TRUE"), ("scheme", "off"),
    ("rule", "null"),
])
def test_yaml11_words_that_pass_the_regex(kind: NameKind, word: str) -> None:
    """정규식에는 맞지만 pyyaml이 불·null로 읽는 이름은 예약어 사유로 막는다."""
    assert "YAML 1.1" in (name_problem(kind, word) or "")


@pytest.mark.parametrize("key", sorted(RESERVED_KEYS))
@pytest.mark.parametrize("kind", ["class", "property", "concept", "scheme", "rule"])
def test_reserved_keys_are_rejected(kind: NameKind, key: str) -> None:
    assert not is_valid_name(kind, key)


@pytest.mark.parametrize("kind", ["property", "concept", "scheme", "rule"])
def test_reserved_key_that_passes_the_regex(kind: NameKind) -> None:
    problem = name_problem(kind, "rev") or ""
    assert "예약어" in problem and "YAML 1.1" not in problem
