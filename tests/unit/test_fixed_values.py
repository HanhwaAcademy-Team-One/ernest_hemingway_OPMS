"""고정 값(constraints의 fixed, CR-NEXT H1~H6·H15): 컴파일 검사, 상속·덮어쓰기, 스냅샷, 읽기 API, diff, 제품 보호.

규칙이 필요한 시험은 tests/fixtures/ontology_head(headType을 클래스가 고정하는 별도 온톨로지)를 복사해 쓴다.
고정 값이 없을 때 해시·JSON이 변하지 않는 것은 test_snapshot_compat가 본다.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from registry.ontology.compile import CompileError, compile_source
from registry.ontology.compiled import CompiledOntology, content_hash
from registry.ontology.diff import FIXED_CHANGE, PartUsage, bump_of, diff_compiled, expand_nested, protection_violations
from registry.ontology.loader import graph_rows
from registry.ontology.spec import SourceError
from registry.proposals.check import source_of
from tests.ontology_util import BASE, compile_dir, copy_head, edit_yaml, head_snapshot, legacy_snapshot, no_fixed

HEAD = head_snapshot()


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_head(tmp_path / "ontology")


def _constraints(src: Path, change: Callable[[dict[str, Any]], None]) -> None:
    edit_yaml(src / "constraints.yaml", lambda d: change(d["constraints"]))


def _errors(src: Path) -> str:
    with pytest.raises(CompileError) as exc:
        compile_dir(src)
    return "\n".join(exc.value.errors)


def _add_class(src: Path, code: str, parent: str) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"].__setitem__(
        code, {"parent": parent, "label": {"ko": f"{code}(시험)"}}))


# ---------------------------------------------------------------- 픽스처

def test_head_fixture_compiles_without_errors_and_differs_from_base() -> None:
    assert HEAD.version == "0.3.1"
    assert HEAD.hash != BASE.hash
    assert BASE.fixed_values("HexBolt") == {}  # 0.20.0도 육각볼트는 고정하지 않는다(소켓·버튼·접시 머리 볼트만 고정, gold 불변)
    assert BASE.fixed_values("SocketHeadBolt") == {"headType": "Socket"}
    assert no_fixed(BASE).fixed_values("HexBolt") == {}


def test_head_fixture_values() -> None:
    expected = {"HexBolt": "Hex", "HexFlangeBolt": "HexFlange", "SocketHeadBolt": "Socket",
                "ButtonHeadBolt": "Button", "CountersunkHeadBolt": "Countersunk"}
    assert {c: HEAD.fixed_values(c) for c in expected} == {c: {"headType": v} for c, v in expected.items()}
    assert {c for c in HEAD.classes if HEAD.fixed_values(c)} == set(expected)
    assert HEAD.classes["Bolt"].properties["headType"].fixed is None
    assert not HEAD.classes["Bolt"].properties["headType"].required


# ---------------------------------------------------------------- 컴파일 검사(H2·H3·H18)

def test_fixed_on_string_property_is_error(src: Path) -> None:
    _constraints(src, lambda c: c["HexBolt"].__setitem__("strengthGrade", {"required": True, "fixed": "Hex"}))
    assert "constraints.HexBolt.strengthGrade: fixed는 concept 속성만 된다(string)" in _errors(src)


def test_fixed_on_decimal_property_is_error(src: Path) -> None:
    _constraints(src, lambda c: c["HexBolt"].__setitem__("widthAcrossFlats", {"fixed": "Hex"}))
    assert "constraints.HexBolt.widthAcrossFlats: fixed는 concept 속성만 된다(decimal)" in _errors(src)


def test_fixed_unknown_concept_is_error(src: Path) -> None:
    _constraints(src, lambda c: c["HexBolt"].__setitem__("headType", {"fixed": "Nope"}))
    assert "constraints.HexBolt.headType: fixed 'Nope'은(는) 개념 코드가 아니다" in _errors(src)


def test_fixed_non_selectable_concept_is_error(src: Path) -> None:
    with (src / "vocab" / "concepts.csv").open("a", encoding="utf-8") as fh:
        fh.write("head_type,RoundGroup,둥근 머리 묶음,,false,false\n")
    _constraints(src, lambda c: c["HexBolt"].__setitem__("headType", {"fixed": "RoundGroup"}))
    assert "fixed 'RoundGroup'은(는) 체계 head_type의 선택 가능한 개념이 아니다" in _errors(src)


def test_fixed_concept_of_other_scheme_is_error(src: Path) -> None:
    _constraints(src, lambda c: c["HexBolt"].__setitem__("headType", {"fixed": "SUS304"}))
    assert "fixed 'SUS304'은(는) 체계 head_type의 선택 가능한 개념이 아니다" in _errors(src)


def test_fixed_on_missing_property_or_class_is_error(src: Path) -> None:
    def add(c: dict[str, Any]) -> None:
        c["HexBolt"]["noSuchProp"] = {"fixed": "Hex"}
        c["NoSuchClass"] = {"headType": {"fixed": "Hex"}}

    _constraints(src, add)
    errors = _errors(src)
    assert "constraints.HexBolt.noSuchProp: 속성이 없다" in errors
    assert "constraints.NoSuchClass: 클래스가 없다" in errors


def test_unknown_constraint_field_is_still_rejected(src: Path) -> None:
    """fixed만 허용 목록에 들어갔다. 철자가 다른 필드는 지금처럼 읽기 오류다."""
    _constraints(src, lambda c: c["HexBolt"].__setitem__("headType", {"fixd": "Hex"}))
    with pytest.raises(SourceError):
        compile_dir(src)


def test_descendant_cannot_override_ancestor_fixed(src: Path) -> None:
    _add_class(src, "HexSubBolt", "HexBolt")
    _constraints(src, lambda c: c.__setitem__("HexSubBolt", {"headType": {"fixed": "Socket"}}))
    assert "classes.HexSubBolt.headType: 조상 HexBolt이(가) 고정한 Hex와 다른 Socket(으)로 덮어쓸 수 없다" in _errors(src)


def test_descendant_cannot_override_fixed_skipping_a_level(src: Path) -> None:
    """중간 클래스가 아무것도 적지 않아도 조상 경로 전체에서 비교한다."""
    _add_class(src, "HexMidBolt", "HexBolt")
    _add_class(src, "HexLeafBolt", "HexMidBolt")
    _constraints(src, lambda c: c.__setitem__("HexLeafBolt", {"headType": {"fixed": "Button"}}))
    assert "classes.HexLeafBolt.headType: 조상 HexBolt이(가) 고정한 Hex와 다른 Button(으)로 덮어쓸 수 없다" in _errors(src)


def test_descendant_may_repeat_same_fixed_and_inherit_it(src: Path) -> None:
    _add_class(src, "HexSubBolt", "HexBolt")
    _add_class(src, "HexSameBolt", "HexBolt")
    _constraints(src, lambda c: c.__setitem__("HexSameBolt", {"headType": {"fixed": "Hex", "required": True}}))
    compiled = compile_dir(src)
    assert compiled.fixed_values("HexSubBolt") == {"headType": "Hex"}  # 적지 않으면 상속
    assert compiled.fixed_values("HexSameBolt") == {"headType": "Hex"}
    assert compiled.classes["HexSameBolt"].properties["headType"].required is True  # 같이 적은 필드는 덮어쓴다


def test_descendant_cannot_clear_fixed(src: Path) -> None:
    """고정을 지우는 값이 없다(None = 상속). required만 적은 후손도 고정을 그대로 물려받는다."""
    _add_class(src, "HexSubBolt", "HexBolt")
    _constraints(src, lambda c: c.__setitem__("HexSubBolt", {"headType": {"required": False}}))
    assert compile_dir(src).fixed_values("HexSubBolt") == {"headType": "Hex"}


def test_errors_are_collected_in_one_compile_error(src: Path) -> None:
    _constraints(src, lambda c: (c["HexBolt"].__setitem__("headType", {"fixed": "Nope"}),
                                 c["HexFlangeBolt"].__setitem__("strengthGrade", {"fixed": "Hex"})))
    with pytest.raises(CompileError) as exc:
        compile_dir(src)
    assert len(exc.value.compile_errors) == 2


# ---------------------------------------------------------------- 상속·덮어쓰기·선언

def test_inherited_fixed_merges_by_field(src: Path) -> None:
    """부모가 고정하면 자식은 물려받고, 자식이 required만 적어도 fixed는 남는다. 부모의 required는 그대로다."""
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"].__setitem__("headType", {"required": True}))
    _add_class(src, "HexSubBolt", "HexBolt")
    compiled = compile_dir(src)
    for code in ("HexBolt", "HexSubBolt"):
        eff = compiled.classes[code].properties["headType"]
        assert (eff.fixed, eff.required) == ("Hex", True)
    assert compiled.classes["Bolt"].properties["headType"].fixed is None
    assert compiled.classes["WingBolt"].properties["headType"].fixed is None


def test_fixed_on_ancestor_is_inherited_by_all_descendants(src: Path) -> None:
    """부모(비리프)가 고정하면 하위 클래스 모두가 그 값을 쓴다(구분 속성이 다른 형제여도)."""
    _constraints(src, lambda c: (c["HexBolt"].pop("headType"), c["HexFlangeBolt"].pop("headType")))
    _constraints(src, lambda c: c["Bolt"].__setitem__("headType", {"fixed": "Hex"}))
    _constraints(src, lambda c: (c["SocketHeadBolt"].pop("headType"), c["ButtonHeadBolt"].pop("headType"),
                                 c["CountersunkHeadBolt"].pop("headType")))
    compiled = compile_dir(src)
    assert compiled.fixed_values("Bolt") == {"headType": "Hex"}
    assert compiled.fixed_values("WingBolt") == {"headType": "Hex"}
    assert compiled.fixed_values("ButtonHeadBolt") == {"headType": "Hex"}
    assert compiled.fixed_values("Nut") == {}


def test_declared_carries_fixed_only_where_written() -> None:
    assert HEAD.classes["HexBolt"].declared["headType"] == {"fixed": "Hex"}
    assert "headType" not in HEAD.classes["WingBolt"].declared
    assert HEAD.classes["Bolt"].declared["headType"] == {"required": False}


def test_graph_rows_carry_fixed_to_has_property() -> None:
    """:HAS_PROPERTY 관계 속성으로 fixed가 그대로 간다(loader 코드 변경 없음)."""
    rows = {(r["class_code"], r["prop"]): r["props"] for r in graph_rows(HEAD)["has_property"]}
    assert rows[("HexBolt", "headType")]["fixed"] == "Hex"
    assert rows[("SocketHeadBolt", "headType")]["fixed"] == "Socket"
    assert "fixed" not in rows[("Bolt", "headType")]
    assert not any("fixed" in props for key, props in rows.items() if key[1] != "headType")
    assert all("fixed" not in r["props"] for r in graph_rows(legacy_snapshot())["has_property"])


# ---------------------------------------------------------------- 스냅샷(H5)

def test_content_has_fixed_only_where_set() -> None:
    classes = HEAD.content()["classes"]
    assert classes["HexBolt"]["properties"]["headType"]["fixed"] == "Hex"
    assert "fixed" not in classes["Bolt"]["properties"]["headType"]
    assert "fixed" not in classes["WingBolt"]["properties"]["headType"]
    assert "fixed" not in classes["HexBolt"]["properties"]["length"]


def test_json_round_trip_keeps_fixed_and_hash() -> None:
    text = HEAD.to_json()
    restored = CompiledOntology.from_json(text)
    assert restored == HEAD
    assert restored.fixed_values("HexFlangeBolt") == {"headType": "HexFlange"}
    assert content_hash(restored.content()) == restored.hash == HEAD.hash
    assert restored.to_json() == text


def test_json_has_fixed_only_for_fixed_properties() -> None:
    classes = json.loads(HEAD.to_json())["classes"]
    assert classes["HexBolt"]["properties"]["headType"]["fixed"] == "Hex"
    assert "fixed" not in classes["Bolt"]["properties"]["headType"]
    assert "fixed" not in classes["HexBolt"]["properties"]["length"]
    assert "fixed" not in classes["Nut"]["properties"]["threadSize"]


def test_hash_changes_with_fixed_value(src: Path) -> None:
    _constraints(src, lambda c: c["HexBolt"].__setitem__("headType", {"fixed": "Anchor"}))
    assert compile_dir(src).hash != HEAD.hash


def test_hash_without_any_fixed_has_no_fixed_key(src: Path) -> None:
    """고정을 모두 지우면 content()에 fixed 키가 없다(None이면 뺀다)."""
    def strip(c: dict[str, Any]) -> None:
        for by_prop in c.values():
            for spec in by_prop.values():
                spec.pop("fixed", None)

    _constraints(src, strip)
    stripped = compile_dir(src)
    assert '"fixed"' not in json.dumps(stripped.content(), ensure_ascii=False)
    assert '"fixed"' not in stripped.to_json()


def test_source_of_round_trip_keeps_fixed_and_hash() -> None:
    again = compile_source(source_of(HEAD), issue_levels=frozenset())
    assert again.hash == HEAD.hash
    assert again.fixed_values("SocketHeadBolt") == {"headType": "Socket"}


# ---------------------------------------------------------------- 읽기 API(H6·H8)

def test_fixed_values_of_unknown_or_unfixed_class_is_empty() -> None:
    assert HEAD.fixed_values("NoSuchClass") == {}
    assert HEAD.fixed_values("Bolt") == {}
    assert HEAD.fixed_values("Nut") == {}


def test_fixed_values_are_sorted_by_property_key(src: Path) -> None:
    """속성이 둘 이상 고정되면 키순이다(다른 개념 속성을 고정해도 읽기 API는 이름을 가리지 않는다)."""
    _constraints(src, lambda c: c["HexBolt"].__setitem__("material", {"fixed": "SUS304"}))
    assert list(compile_dir(src).fixed_values("HexBolt").items()) == [("headType", "Hex"), ("material", "SUS304")]


def test_dedupe_class_codes_without_fixed_equals_descendants() -> None:
    """고정 값이 없는 온톨로지(기준 픽스처에서 고정 값만 지운 사본)에서는 계열 전체다(회귀). 자신이 먼저, 나머지는 코드순이다."""
    base = no_fixed(BASE)
    for code, cls in base.classes.items():
        got = base.dedupe_class_codes(code)
        if cls.family_root is None:
            assert got == [code]
            continue
        assert got[0] == code
        assert got == [code, *sorted(c for c in base.descendants(cls.family_root) if c != code)]
        assert sorted(got) == sorted(base.descendants(cls.family_root))
    assert base.dedupe_class_codes("Bolt") == base.descendants("Bolt")


def test_dedupe_class_codes_splits_by_fixed_values() -> None:
    assert HEAD.dedupe_class_codes("HexBolt") == ["HexBolt"]
    assert HEAD.dedupe_class_codes("SocketHeadBolt") == ["SocketHeadBolt"]
    assert HEAD.dedupe_class_codes("ButtonHeadBolt") == ["ButtonHeadBolt"]
    # 고정이 없는 클래스끼리는 같은 범위다(자신이 먼저)
    assert HEAD.dedupe_class_codes("WingBolt") == ["WingBolt", "Bolt", "HandTightBolt"]
    assert HEAD.dedupe_class_codes("Bolt") == ["Bolt", "HandTightBolt", "WingBolt"]


def test_dedupe_class_codes_groups_same_fixed(src: Path) -> None:
    """같은 값을 고정한 클래스(상속 포함)는 한 범위다. 다른 계열의 클래스는 들어오지 않는다."""
    _constraints(src, lambda c: c["HexFlangeBolt"].__setitem__("headType", {"fixed": "Hex"}))
    _add_class(src, "HexSubBolt", "HexBolt")
    compiled = compile_dir(src)
    assert compiled.dedupe_class_codes("HexBolt") == ["HexBolt", "HexFlangeBolt", "HexSubBolt"]
    assert compiled.dedupe_class_codes("HexSubBolt") == ["HexSubBolt", "HexBolt", "HexFlangeBolt"]
    assert compiled.dedupe_class_codes("SocketHeadBolt") == ["SocketHeadBolt"]
    assert "HexNut" not in compiled.dedupe_class_codes("HexBolt")


def test_dedupe_class_codes_without_family_root_or_unknown_class() -> None:
    assert HEAD.dedupe_class_codes("Fastener") == ["Fastener"]  # key_properties를 정의한 조상이 없다
    assert HEAD.dedupe_class_codes("NoSuchClass") == ["NoSuchClass"]


def test_dedupe_class_codes_follow_class_not_class_name(src: Path) -> None:
    """고정 값만 본다. 클래스 이름을 바꿔도(고정은 그대로) 범위가 같다."""
    text = (src / "constraints.yaml").read_text(encoding="utf-8")
    assert "HexBolt:\n    headType" in text
    _constraints(src, lambda c: c["WingBolt"].__setitem__("headType", {"fixed": "Hex"}))
    compiled = compile_dir(src)
    assert compiled.dedupe_class_codes("WingBolt") == ["WingBolt", "HexBolt"]
    assert compiled.dedupe_class_codes("HexBolt") == ["HexBolt", "WingBolt"]


# ---------------------------------------------------------------- diff(H15)

def _rows(diff_changes: list[Any], field: str) -> list[Any]:
    return [c for c in diff_changes if c.field == field]


def test_new_head_ontology_over_base_is_minor_without_fixed_change_rows() -> None:
    """속성·개념·클래스 추가와 없음→값(좁힘)은 minor다. 특수 행은 없다. 기준은 고정 값이 없던 0.19.0 스냅샷이다(0.20.0이 반영된 BASE는 HEAD와 같은 고정 값을 이미 가진다)."""
    diff = diff_compiled(legacy_snapshot(), HEAD)
    assert diff.level == "minor"
    assert _rows(diff.changes, FIXED_CHANGE) == []
    assert any(c.target == "Property:headType" and c.kind == "added" for c in diff.changes)
    assert any(c.target == "Class:ButtonHeadBolt" and c.kind == "added" for c in diff.changes)
    assert bump_of("0.3.0", "0.4.0") == "minor"


def test_narrowing_none_to_fixed_is_minor(src: Path) -> None:
    _constraints(src, lambda c: c["HexBolt"].pop("headType"))
    old = compile_dir(src)
    assert old.fixed_values("HexBolt") == {}
    diff = diff_compiled(old, HEAD)
    assert diff.level == "minor"
    assert _rows(diff.changes, FIXED_CHANGE) == []
    # 일반 필드 행에는 변경이 나온다(properties·declared)
    assert {c.field for c in diff.changes if c.code == "HexBolt"} == {"properties", "declared"}


def test_fixed_to_other_value_is_major_with_special_row(src: Path) -> None:
    _constraints(src, lambda c: c["HexBolt"].__setitem__("headType", {"fixed": "Anchor"}))
    diff = diff_compiled(HEAD, compile_dir(src))
    assert diff.level == "major"
    (row,) = _rows(diff.changes, FIXED_CHANGE)
    assert (row.level, row.kind, row.section, row.code) == ("major", "changed", "class", "HexBolt")
    assert row.target == "Class:HexBolt.headType.fixed(고정 값 변경)"
    assert (row.before, row.after) == ("Hex", "Anchor")
    # 일반 필드 행(properties·declared)은 그대로 minor로 나온다. 특수 행과 겹치지 않는다
    general = [c for c in diff.changes if c.code == "HexBolt" and c.field != FIXED_CHANGE]
    assert {c.field for c in general} == {"properties", "declared"} and {c.level for c in general} == {"minor"}


def test_fixed_to_none_is_major(src: Path) -> None:
    _constraints(src, lambda c: c["HexBolt"].pop("headType"))
    diff = diff_compiled(HEAD, compile_dir(src))
    assert diff.level == "major"
    (row,) = _rows(diff.changes, FIXED_CHANGE)
    assert (row.before, row.after, row.after_present) == ("Hex", None, True)


def test_ancestor_fixed_change_marks_each_descendant(src: Path) -> None:
    """조상이 고정 값을 바꾸면 그것을 물려받는 클래스마다 행이 나온다(제품 보호도 클래스 단위로 본다)."""
    _add_class(src, "HexSubBolt", "HexBolt")
    old = compile_dir(src)
    _constraints(src, lambda c: c["HexBolt"].__setitem__("headType", {"fixed": "Eye"}))
    diff = diff_compiled(old, compile_dir(src))
    assert sorted(c.code for c in _rows(diff.changes, FIXED_CHANGE)) == ["HexBolt", "HexSubBolt"]


def test_unchanged_fixed_has_no_rows() -> None:
    assert diff_compiled(HEAD, HEAD).changes == []
    assert diff_compiled(HEAD, CompiledOntology.from_json(HEAD.to_json())).level == "none"


def test_added_class_or_removed_class_has_no_fixed_change_row(src: Path) -> None:
    """한쪽에만 있는 클래스는 추가·삭제 행이 맡는다(고정 값 행을 따로 만들지 않는다)."""
    _add_class(src, "NewBolt", "Bolt")
    assert _rows(diff_compiled(HEAD, compile_dir(src)).changes, FIXED_CHANGE) == []
    removed = diff_compiled(compile_dir(src), HEAD)
    assert _rows(removed.changes, FIXED_CHANGE) == []
    assert removed.level == "major"


def test_expand_nested_shows_new_field_without_changing_levels(src: Path) -> None:
    _constraints(src, lambda c: c["HexBolt"].__setitem__("headType", {"fixed": "Anchor"}))
    diff = diff_compiled(HEAD, compile_dir(src))
    expanded = expand_nested(diff.changes)
    fixed_rows = [c for c in expanded if c.field is not None and c.field.endswith("headType.fixed")]
    assert fixed_rows and all(c.level == "minor" for c in fixed_rows)  # 일반 필드 행의 잎(properties.headType.fixed 등)
    assert [(c.before, c.after) for c in fixed_rows if c.field == "properties.headType.fixed"] == [("Hex", "Anchor")]
    assert {c.level for c in expanded if c.field == FIXED_CHANGE} == {"major"}
    assert [c.level for c in expanded] != []
    assert max((c.level for c in expanded), key=("none", "patch", "minor", "major").index) == diff.level


def test_old_snapshot_without_fixed_diffs_cleanly() -> None:
    """고정한 옛 스냅샷(JSON)과 현재 컴파일 결과를 비교해도 오류 없이 none이다(필드 없음 = None)."""
    frozen = CompiledOntology.from_json((Path(__file__).resolve().parents[1] / "fixtures" / "snapshots"
                                         / "snapshot_0.19.0.json").read_text(encoding="utf-8"))
    assert diff_compiled(frozen, frozen).level == "none"
    assert frozen.fixed_values("HexBolt") == {}
    assert sorted(frozen.dedupe_class_codes("HexBolt")) == sorted(frozen.descendants("Bolt"))


# ---------------------------------------------------------------- 제품 보호(H15)

def test_protection_blocks_fixed_value_change_when_class_is_used(src: Path) -> None:
    _constraints(src, lambda c: c["HexBolt"].__setitem__("headType", {"fixed": "Anchor"}))
    new = compile_dir(src)
    usage = PartUsage(classes={"HexBolt": ["P-00000000001", "P-00000000002"]})
    assert protection_violations(HEAD, new, usage) == [
        "클래스 HexBolt의 고정 값 변경(headType: Hex→Anchor): 품목 2건(예: P-00000000001, P-00000000002)"]
    assert protection_violations(HEAD, new, PartUsage()) == []  # 쓰는 품목이 없으면 막지 않는다
    assert protection_violations(HEAD, new, PartUsage(classes={"WingBolt": ["B-1"]})) == []  # 다른 클래스를 쓰는 품목은 무관


def test_protection_blocks_fixed_removal_but_not_narrowing(src: Path) -> None:
    _constraints(src, lambda c: c["HexBolt"].pop("headType"))
    without = compile_dir(src)
    usage = PartUsage(classes={"HexBolt": ["B-10234"]})
    assert protection_violations(HEAD, without, usage) == ["클래스 HexBolt의 고정 값 변경(headType: Hex→None): 품목 1건(예: B-10234)"]
    assert protection_violations(without, HEAD, usage) == []  # 없음→값(좁힘)은 막지 않는다
    assert protection_violations(None, HEAD, usage) == []  # 처음 반영


def test_protection_reports_fixed_change_together_with_other_violations(src: Path) -> None:
    """블로킹 속성 변경과 고정 값 변경이 함께 있으면 둘 다 나온다(elif로 가리지 않는다)."""
    _constraints(src, lambda c: c["HexBolt"].__setitem__("headType", {"fixed": "Anchor"}))
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][1].__setitem__("blocking", False))
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][3].__setitem__("blocking", True))
    new = compile_dir(src)
    out = protection_violations(HEAD, new, PartUsage(classes={"HexBolt": ["P-00000000001"]}))
    assert len(out) == 2
    assert any("블로킹 속성 변경" in line for line in out) and any("고정 값 변경" in line for line in out)
