"""나사 방향(KAN-126): 생략 관례값(omitted_default) 채우기, 표기 해소, 컴파일 검사, 체결 짝 판정. LLM·Neo4j 없이.

표기 관례(KS·ISO): 방향을 적지 않으면 오른나사이고, 왼나사만 LH·좌·왼나사로 표시한다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.context import RegistryContext
from registry.normalizing import Result, apply_omitted_default
from registry.ontology.compile import CompileError
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml
from tests.unit.test_pitch_lookup import pv, run

M8 = {"threadSize": "M8", "pitch": 1.25}


# ---------------------------------------------------------------------------- 정규화


def test_omitted_direction_is_right_hand_by_convention(ctx: RegistryContext) -> None:
    out = run(ctx, pv("threadSize", "M10"), pv("threadDirection", None, presence="not_found"))
    d = out["normalized"]["threadDirection"]
    assert (d["value"], d["presence"], d["raw_value"]) == ("RightHand", "not_found", None)  # not_found 불변식(원문 인용 없음)
    assert d["evidence"]["methods"] == ["llm", "code"] and "관례" in (d["evidence"]["note"] or "")
    assert out["issues_by_stage"]["normalize"] == []  # 관례는 이슈가 아니다(note만)


@pytest.mark.parametrize(("text", "code"), [
    ("LH", "LeftHand"), ("왼나사", "LeftHand"), ("좌나사", "LeftHand"), ("역나사", "LeftHand"), ("Left hand", "LeftHand"),
    ("RH", "RightHand"), ("오른나사", "RightHand"), ("우나사", "RightHand"),
])
def test_stated_direction_terms(ctx: RegistryContext, text: str, code: str) -> None:
    out = run(ctx, pv("threadSize", "M10"), pv("threadDirection", text))
    d = out["normalized"]["threadDirection"]
    assert (d["value"], d["raw_value"]) == (code, text)
    assert "관례" not in (d["evidence"]["note"] or "")


def test_stated_none_and_human_blank_are_not_filled(ctx: RegistryContext) -> None:
    out = run(ctx, pv("threadSize", "M10"), pv("threadDirection", "없음", presence="stated_none"))
    assert out["normalized"]["threadDirection"]["value"] is None  # 원문이 '해당 없음'을 명시했으면 채우지 않는다
    blank = pv("threadDirection", None, presence="not_found", method="human")
    out = run(ctx, pv("threadSize", "M10"), overrides={"threadDirection": blank})
    assert out["normalized"]["threadDirection"]["value"] is None  # 검토자가 일부러 비운 값(원칙 5)


def test_null_token_is_not_filled(ctx: RegistryContext) -> None:
    out = run(ctx, pv("threadSize", "M10"), pv("threadDirection", "-"))
    assert out["normalized"]["threadDirection"]["value"] is None


def test_property_without_omitted_default_is_untouched() -> None:
    result = apply_omitted_default(Result(None), prop_key="material", raw=None, blank_by_human=False, snapshot=BASE)
    assert result.value is None and result.notes == []


def test_direction_is_on_bolts_and_nuts_not_washers() -> None:
    for cls in BASE.descendants("Bolt") + BASE.descendants("Nut"):
        if BASE.is_leaf(cls):
            spec = next(s for s in BASE.property_specs(cls) if s["prop_key"] == "threadDirection")
            assert spec["required"] is False and [a["code"] for a in spec["allowed"]] == ["LeftHand", "RightHand"]
    for cls in BASE.descendants("Washer"):
        assert "threadDirection" not in {s["prop_key"] for s in BASE.property_specs(cls)}


# ---------------------------------------------------------------------------- 컴파일 검사


@pytest.mark.parametrize(("prop", "value", "message"), [
    ("length", "RightHand", "concept 속성만"),          # decimal 속성에는 쓸 수 없다
    ("threadDirection", "Nope", "선택 가능한 개념이 아니다"),
    ("threadDirection", "SUS304", "선택 가능한 개념이 아니다"),  # 다른 체계의 개념
    ("material", "Stainless", "선택 가능한 개념이 아니다"),     # 선택 불가 상위 개념
])
def test_omitted_default_errors(tmp_path: Path, prop: str, value: str, message: str) -> None:
    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "properties.yaml", lambda d: d["properties"][prop].__setitem__("omitted_default", value))
    with pytest.raises(CompileError) as exc:
        compile_dir(src)
    assert message in "\n".join(exc.value.errors)


def test_omitted_default_round_trips_and_keeps_old_hash(tmp_path: Path) -> None:
    from registry.ontology.compiled import CompiledOntology

    assert CompiledOntology.from_json(BASE.to_json()) == BASE
    assert '"omitted_default":null' not in BASE.to_json()  # 관례값이 없는 속성은 JSON에도 필드가 없다
    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["threadDirection"].pop("omitted_default"))
    assert compile_dir(src).hash != BASE.hash  # 관례값은 해시에 들어간다


# ---------------------------------------------------------------------------- 체결 짝


def _status(bolt: dict[str, Any], nut: dict[str, Any]) -> str:
    result = BASE.relation_match("matesWith", "HexBolt", bolt, "HexNut", nut)
    assert result is not None
    return str(result["status"])


def test_mates_need_the_same_direction() -> None:
    right, left = {**M8, "threadDirection": "RightHand"}, {**M8, "threadDirection": "LeftHand"}
    assert _status(right, right) == "match"
    assert _status(left, left) == "match"
    assert _status(right, left) == "mismatch"  # 왼나사 너트는 오른나사 볼트와 맞물리지 않는다
    assert _status(M8, right) == "unknown"  # 방향을 모르는 옛 부품(KAN-126 전 등록)은 추측하지 않는다


def test_washer_mate_ignores_direction() -> None:
    result = BASE.relation_match("matesWith", "HexBolt", {**M8, "threadDirection": "LeftHand"}, "FlatWasher",
                                 {"threadSize": "M8"})
    assert result is not None and result["status"] == "match"
