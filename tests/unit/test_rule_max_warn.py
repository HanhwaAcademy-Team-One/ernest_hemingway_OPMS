"""max_warn 규칙(볼트 길이 300 mm 초과 경고, KAN-102). 픽스처 온톨로지(ontology/와 같은 내용)로 LLM·Neo4j 없이."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology.rules import max_warn
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml

BOLT = {"threadSize": "M10", "material": "SUS304", "surfaceTreatment": "ZincPlated", "strengthGrade": "A2-70",
        "pitch": 1.5, "threadDirection": "RightHand"}  # 나사 방향은 필수(KAN-126)
SPEC = max_warn.Spec(id="r", type="max_warn", applies_to="Bolt", severity="warning", message="m", prop="length",
                     max=300)


@pytest.mark.parametrize(("value", "warned"), [(300, False), (300.0, False), (300.5, True), (301, True)])
def test_threshold_itself_is_not_over(value: float, warned: bool) -> None:
    assert bool(max_warn.evaluate(SPEC, {"length": value})) is warned


@pytest.mark.parametrize("value", [None, "삼백", True])
def test_null_or_non_number_is_not_evaluated(value: Any) -> None:
    """값의 유무는 required가, 형식은 format 이슈가 맡는다."""
    assert max_warn.evaluate(SPEC, {"length": value}) == []


def test_issue_shape() -> None:
    [issue] = max_warn.evaluate(SPEC, {"length": 400.0})
    assert (issue["code"], issue["prop_key"], issue["level"]) == ("cross_rule", "length", "warning")
    assert issue["message"] == "m"
    assert issue["data"] == {"rule": "r", "max": 300.0}


@pytest.mark.parametrize("class_code", ["HexBolt", "HexFlangeBolt"])
def test_bolt_length_bands(class_code: str) -> None:
    """3 mm 미만은 오류(승인 불가), 300 mm 초과는 길이와 관계없이 경고(승인 가능). 위 한도는 없다."""
    extra = {"flangeDiameter": 21.0} if class_code == "HexFlangeBolt" else {}

    def at(length: float) -> list[tuple[str, str]]:
        return [(i["code"], i["level"]) for i in BASE.validate(class_code, {**BOLT, **extra, "length": length})]

    assert at(2.0) == [("out_of_range", "error")]
    assert at(3.0) == at(300.0) == []
    assert at(301.0) == at(1000.0) == at(5000.0) == [("cross_rule", "warning")]


def test_rule_is_inherited_by_bolt_leaves() -> None:
    assert "length_over_300" in BASE.classes["HexBolt"].rules
    assert "length_over_300" in BASE.classes["HexFlangeBolt"].rules


def test_unknown_prop_is_a_compile_error(tmp_path: Path) -> None:
    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "rules.yaml", lambda d: next(r for r in d["rules"] if r["id"] == "length_over_300").__setitem__("prop", "noSuchProp"))
    with pytest.raises(Exception, match="noSuchProp"):
        compile_dir(src)
