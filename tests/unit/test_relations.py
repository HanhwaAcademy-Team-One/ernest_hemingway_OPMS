"""부품 관계(KAN-126): relations.yaml 읽기·검사·컴파일과 짝 판정. Neo4j 없이."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from registry.config import PROJECT_ROOT, Settings
from registry.ontology.compile import CompileError, compile_ontology, compile_source
from registry.ontology.compiled import CompiledOntology
from registry.proposals.check import source_of
from tests.ontology_util import FIXTURE_DIR, compile_dir, copy_fixture

MATES = {
    "label": {"ko": "체결 짝", "en": "Mates with"},
    "symmetric": True,
    "terms": ["짝"],
    "pairs": [
        {"from": "Bolt", "to": "Nut", "match": ["threadSize", "pitch"], "prefer": ["material", "surfaceTreatment"]},
        {"from": "Bolt", "to": "Washer", "match": ["threadSize"], "prefer": ["material"]},
    ],
}
BOLT = {"threadSize": "M8", "pitch": 1.25, "material": "SUS304", "surfaceTreatment": "ZincPlated"}


def _with_relations(tmp_path: Path, relations: dict[str, Any]) -> Path:
    src = copy_fixture(tmp_path / "ontology")
    (src / "relations.yaml").write_text(yaml.safe_dump({"relations": relations}, allow_unicode=True), encoding="utf-8")
    return src


@pytest.fixture
def onto(tmp_path: Path) -> CompiledOntology:
    return compile_dir(_with_relations(tmp_path, {"matesWith": MATES}))


def _errors(tmp_path: Path, relations: dict[str, Any]) -> str:
    with pytest.raises(CompileError) as exc:
        compile_dir(_with_relations(tmp_path, relations))
    return "\n".join(exc.value.errors)


def _pair(**override: Any) -> dict[str, Any]:
    return {**MATES, "pairs": [{**MATES["pairs"][0], **override}]}


# ---------------------------------------------------------------- 실제 원본


def test_real_ontology_relations(settings: Settings) -> None:
    compiled = compile_ontology(PROJECT_ROOT / "ontology", issue_levels=settings.issue_levels)
    assert sorted(compiled.relations) == ["SUPPLIES", "matesWith"]  # SUPPLIES는 저장형(협력사 단가, 0.16.0)
    assert compiled.relations["matesWith"].kind == "computed" and compiled.relations["SUPPLIES"].kind == "stored"
    assert compiled.relations["matesWith"].symmetric
    for bolt in compiled.descendants("Bolt"):  # 하위 볼트 모두 너트·와셔와 짝 규칙이 있다
        assert compiled.relation_rule("matesWith", bolt, "Nut") is not None
        assert compiled.relation_rule("matesWith", bolt, "Washer") is not None


# ---------------------------------------------------------------- 해시 호환


def test_no_relations_file_keeps_old_hash(tmp_path: Path) -> None:
    """relations.yaml이 없으면 content()·JSON에 relations가 없어 옛 스냅샷의 해시·저장 형식이 그대로다."""
    src = copy_fixture(tmp_path / "none")
    (src / "relations.yaml").unlink()
    base = compile_dir(src)
    assert base.relations == {} and "relations" not in base.content() and '"relations"' not in base.to_json()
    assert CompiledOntology.from_json(base.to_json()) == base
    assert compile_dir(_with_relations(tmp_path / "empty", {})).hash == base.hash


def test_fixture_has_the_real_relations() -> None:
    assert compile_dir(FIXTURE_DIR).relations == compile_ontology(PROJECT_ROOT / "ontology").relations


def test_relations_change_hash_and_round_trip(tmp_path: Path, onto: CompiledOntology, settings: Settings) -> None:
    assert onto.hash != compile_dir(_with_relations(tmp_path / "empty", {})).hash
    assert CompiledOntology.from_json(onto.to_json()) == onto
    again = compile_source(source_of(onto), issue_levels=settings.issue_levels)  # 제안 검사의 원본 되살리기
    assert again.hash == onto.hash and again.relations == onto.relations


# ---------------------------------------------------------------- 컴파일 검사


@pytest.mark.parametrize(("relations", "message"), [
    ({"MatesWith": MATES}, "camelCase"),
    ({"matesWith": _pair(to="Screw")}, "클래스 'Screw'이(가) 없다"),
    ({"matesWith": _pair(match=["threadDiameter"])}, "속성 'threadDiameter'이(가) 없다"),
    ({"matesWith": _pair(prefer=["pitch"])}, "같은 속성이 두 번"),
    ({"matesWith": {**MATES, "pairs": [{"from": "Bolt", "to": "Washer", "match": ["threadSize", "pitch"]}]}},
     "pitch은(는) FlatWasher의 속성이 아니다"),
    ({"matesWith": _pair(prefer=["length"])}, "length은(는) HexNut의 속성이 아니다"),
])
def test_relation_errors(tmp_path: Path, relations: dict[str, Any], message: str) -> None:
    assert message in _errors(tmp_path, relations)


def test_overlapping_pairs_are_error(tmp_path: Path) -> None:
    """Bolt→HexNut과 HexBolt→Nut은 서로 포함하지 않지만 HexBolt·HexNut에서 함께 맞는다."""
    pairs = [{"from": "Bolt", "to": "HexNut", "match": ["threadSize"]},
             {"from": "HexBolt", "to": "Nut", "match": ["threadSize", "pitch"]}]
    assert "겹치는 규칙" in _errors(tmp_path, {"matesWith": {**MATES, "pairs": pairs}})


def test_symmetric_overlap_checks_flipped_direction(tmp_path: Path) -> None:
    pairs = [{"from": "Bolt", "to": "Nut", "match": ["threadSize"]}, {"from": "Nut", "to": "HexBolt", "match": ["threadSize"]}]
    assert "겹치는 규칙" in _errors(tmp_path, {"matesWith": {**MATES, "pairs": pairs}})
    compile_dir(_with_relations(tmp_path / "asym", {"matesWith": {**MATES, "symmetric": False, "pairs": pairs}}))


def test_missing_pairs_is_source_error(tmp_path: Path) -> None:
    from registry.ontology.spec import SourceError

    with pytest.raises(SourceError):
        compile_dir(_with_relations(tmp_path, {"matesWith": {**MATES, "pairs": []}}))


# ---------------------------------------------------------------- 상속과 방향


def test_rule_is_inherited_and_symmetric(onto: CompiledOntology) -> None:
    forward = onto.relation_rule("matesWith", "HexFlangeBolt", "HexNut")
    assert forward is not None and (forward.from_class, forward.to_class) == ("Bolt", "Nut")
    backward = onto.relation_rule("matesWith", "HexNut", "HexBolt")
    assert backward is not None and (backward.from_class, backward.to_class) == ("Nut", "Bolt")
    assert onto.relation_rule("matesWith", "HexNut", "FlatWasher") is None  # 너트·와셔 사이 규칙은 없다
    assert onto.relation_rule("nope", "HexBolt", "HexNut") is None


def test_related_classes(onto: CompiledOntology) -> None:
    assert onto.related_classes("matesWith", "HexBolt") == sorted(onto.descendants("Nut") + onto.descendants("Washer"))
    assert onto.related_classes("matesWith", "SpringWasher") == onto.descendants("Bolt")
    assert onto.related_classes("matesWith", "Nope") == []


# ---------------------------------------------------------------- 판정


def _status(onto: CompiledOntology, other_class: str, other: dict[str, Any]) -> str:
    result = onto.relation_match("matesWith", "HexBolt", BOLT, other_class, other)
    assert result is not None
    return str(result["status"])


def test_match_mismatch_unknown(onto: CompiledOntology) -> None:
    assert _status(onto, "HexNut", {"threadSize": "M8", "pitch": 1.25}) == "match"
    assert _status(onto, "HexNut", {"threadSize": "M8", "pitch": 1.0}) == "mismatch"  # 가는 나사
    assert _status(onto, "HexNut", {"threadSize": "M8"}) == "unknown"  # 피치를 모른다. 짝이라고 추측하지 않는다
    assert _status(onto, "HexNut", {"threadSize": "M10"}) == "mismatch"  # 하나라도 다르면 모르는 값이 있어도 안 맞음
    assert _status(onto, "FlatWasher", {"threadSize": "M8"}) == "match"  # 와셔는 피치를 보지 않는다


def test_type_mismatch_is_unknown_not_mismatch(onto: CompiledOntology) -> None:
    """숫자와 문자열은 비교하지 않는다. 짝인데 안 맞는다고 답하지 않게 '알 수 없음'으로 둔다."""
    assert _status(onto, "HexNut", {"threadSize": "M8", "pitch": "1.25"}) == "unknown"
    assert _status(onto, "HexNut", {"threadSize": "M8", "pitch": True}) == "unknown"  # bool은 숫자로 보지 않는다
    assert _status(onto, "HexNut", {"threadSize": "M8", "pitch": "1.25", "material": 1}) == "unknown"
    assert _status(onto, "HexNut", {"threadSize": "M10", "pitch": "1.25"}) == "mismatch"  # 다른 조건이 다르면 안 맞음


def test_int_and_float_compare_as_numbers(onto: CompiledOntology) -> None:
    result = onto.relation_match("matesWith", "HexBolt", {"threadSize": "M6", "pitch": 1.0},
                                 "HexNut", {"threadSize": "M6", "pitch": 1})
    assert result is not None and result["status"] == "match"


def test_prefer_does_not_decide_and_uses_concept_root(onto: CompiledOntology) -> None:
    result = onto.relation_match("matesWith", "HexBolt", BOLT, "HexNut",
                                 {"threadSize": "M8", "pitch": 1.25, "material": "SUS316", "surfaceTreatment": "Plain"})
    assert result is not None and result["status"] == "match"
    prefer = {c["prop_key"]: c["hit"] for c in result["conditions"] if not c["required"]}
    assert prefer == {"material": True, "surfaceTreatment": False}  # SUS304·SUS316은 같은 Stainless


def test_required_concept_is_exact(tmp_path: Path) -> None:
    """성립 조건의 개념은 정확 일치다(상위 개념으로 넓히지 않는다)."""
    onto = compile_dir(_with_relations(tmp_path, {"matesWith": _pair(match=["threadSize", "material"], prefer=[])}))
    result = onto.relation_match("matesWith", "HexBolt", BOLT, "HexNut", {"threadSize": "M8", "material": "SUS316"})
    assert result is not None and result["status"] == "mismatch"
