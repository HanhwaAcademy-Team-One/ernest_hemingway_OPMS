"""온톨로지 0.22.0: 관계 matesWith에 케이블 ↔ 커넥터 쌍(접점 수 pinCount가 같아야 접속)을 더했다.

실제 ontology/를 컴파일해 본다. 기존 세 쌍(볼트-너트·볼트-와셔·너트-와셔)은 그대로여야 하고, 새 볼트 머리 3종(0.20.0)은 상위 Bolt의 쌍을 물려받는다.
"""

from __future__ import annotations

import pytest

from registry.config import PROJECT_ROOT, load_settings
from registry.ontology.compile import compile_ontology
from registry.ontology.compiled import CompiledOntology
from tests.conftest import TEST_ENV


@pytest.fixture(scope="module")
def onto() -> CompiledOntology:
    cfg = load_settings(environ=TEST_ENV, dotenv_path=None)
    return compile_ontology(PROJECT_ROOT / "ontology", issue_levels=cfg.issue_levels)


def test_pairs_are_the_three_fastener_pairs_plus_cable_connector(onto: CompiledOntology) -> None:
    pairs = {(p.from_class, p.to_class): p.match for p in onto.relations["matesWith"].pairs}
    assert pairs == {("Bolt", "Nut"): ["threadSize", "pitch", "threadDirection"], ("Bolt", "Washer"): ["threadSize"],
                     ("Nut", "Washer"): ["threadSize"], ("Cable", "Connector"): ["pinCount"]}


def test_cable_and_connector_relate_in_both_directions(onto: CompiledOntology) -> None:
    assert onto.related_classes("matesWith", "Cable") == ["Connector"]
    assert onto.related_classes("matesWith", "Connector") == ["Cable"]  # symmetric: true
    assert onto.relation_rule("matesWith", "Connector", "Cable") is not None


def test_cable_connector_match_follows_the_pin_count(onto: CompiledOntology) -> None:
    fits = onto.relation_match("matesWith", "Cable", {"pinCount": 8}, "Connector", {"pinCount": 8})
    assert fits is not None and fits["status"] == "match"
    other = onto.relation_match("matesWith", "Cable", {"pinCount": 8}, "Connector", {"pinCount": 12})
    assert other is not None and other["status"] == "mismatch"


def test_missing_pin_count_is_unknown_not_a_guess(onto: CompiledOntology) -> None:
    """핀 수는 두 클래스 모두 선택 속성이다. 값이 없으면 맞는다고도 어긋난다고도 하지 않는다(원칙 4)."""
    for cable, connector in (({}, {"pinCount": 8}), ({"pinCount": 8}, {}), ({}, {})):
        result = onto.relation_match("matesWith", "Cable", cable, "Connector", connector)
        assert result is not None and result["status"] == "unknown"


def test_cable_and_connector_do_not_relate_to_fasteners(onto: CompiledOntology) -> None:
    assert onto.relation_rule("matesWith", "Cable", "Nut") is None
    assert onto.relation_rule("matesWith", "Connector", "HexBolt") is None
    assert "Cable" not in onto.related_classes("matesWith", "HexBolt")


@pytest.mark.parametrize("head", ["SocketHeadBolt", "ButtonHeadBolt", "CountersunkHeadBolt"])
def test_new_head_shapes_inherit_the_bolt_pairs(onto: CompiledOntology, head: str) -> None:
    assert onto.related_classes("matesWith", head) == onto.related_classes("matesWith", "HexBolt")
