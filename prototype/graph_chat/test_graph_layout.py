"""근거 그래프 배치 확인(Neo4j·LLM 없이). 실행: python -m pytest prototype/graph_chat/test_graph_layout.py"""

from __future__ import annotations

from typing import Any

from graph_layout import MatesGraph

LABELS = {"threadSize": "나사 규격", "material": "재질"}
BOLT_CHAIN = [{"code": "HexBolt", "label": "육각볼트", "virtual": False}, {"code": "Bolt", "label": "볼트", "virtual": False}]
NUT_CHAIN = [{"code": "HexNut", "label": "육각너트", "virtual": True}, {"code": "Nut", "label": "너트", "virtual": True}]


def material(code: str, *broader: str) -> list[dict[str, Any]]:
    chain = [{"code": c, "label": c} for c in (code, *broader)]
    return [{"prop": "material", "chain": chain}]


def pair(b: str, b_material: list[dict[str, Any]], preferred: bool) -> dict[str, Any]:
    return {"a": "P-1", "b": b, "preferred": preferred, "a_virtual": False, "b_virtual": True,
            "a_chain": BOLT_CHAIN, "b_chain": NUT_CHAIN,
            "rule_from": "Bolt", "rule_to": "Nut", "rule_virtual": True, "match_on": ["threadSize"],
            "a_values": material("SUS304", "Stainless"), "b_values": b_material}


def build() -> dict[str, Any]:
    graph = MatesGraph(LABELS)
    graph.add(pair("X-NUT-002", material("SUS304", "Stainless"), True))
    graph.add(pair("X-NUT-004", material("SUS316", "Stainless"), True))
    graph.add(pair("X-NUT-003", material("SCM435"), False))
    return graph.layout(truncated=False)


def nodes_by_id(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {n["id"]: n for n in result["nodes"]}


def test_층은_규칙_클래스_부품_개념_상위개념_순이다() -> None:
    nodes = nodes_by_id(build())
    assert nodes["class:Bolt"]["layer"] == nodes["class:Nut"]["layer"] == 0
    assert nodes["class:HexBolt"]["layer"] == nodes["class:HexNut"]["layer"] == 1
    assert {nodes[f"part:{p}"]["layer"] for p in ("P-1", "X-NUT-002", "X-NUT-003", "X-NUT-004")} == {2}
    assert nodes["concept:SUS304"]["layer"] == nodes["concept:SCM435"]["layer"] == 3
    assert nodes["concept:Stainless"]["layer"] == 4


def test_기준_쪽은_왼쪽_맞는_쪽은_오른쪽이다() -> None:
    nodes = nodes_by_id(build())
    assert nodes["part:P-1"]["order"] == 0
    assert nodes["class:Bolt"]["order"] < nodes["class:Nut"]["order"]


def test_간선은_중복_없이_있는_노드만_잇는다() -> None:
    result = build()
    ids = {n["id"] for n in result["nodes"]}
    keys = [(e["source"], e["target"], e["kind"]) for e in result["edges"]]
    assert len(keys) == len(set(keys))
    assert all(e["source"] in ids and e["target"] in ids for e in result["edges"])
    rules = [e for e in result["edges"] if e["kind"] == "mates_with"]
    assert rules == [{"source": "class:Bolt", "target": "class:Nut", "kind": "mates_with", "label": "조합 규칙 · 나사 규격 같음",
                      "virtual": True}]
    assert result["layers"] == [2, 2, 4, 3, 1]


def test_더_적합_표시와_개념의_속성_이름() -> None:
    nodes = nodes_by_id(build())
    assert nodes["part:X-NUT-002"]["preferred"] is True
    assert nodes["part:X-NUT-003"]["preferred"] is False
    assert nodes["part:P-1"]["preferred"] is None
    assert nodes["concept:SUS304"]["sub"] == "재질"
    assert nodes["concept:Stainless"]["sub"] == "상위 개념"


def test_가상_표시는_데이터의_표시를_따른다() -> None:
    result = build()
    nodes = nodes_by_id(result)
    virtual_nodes = sorted(n["id"] for n in result["nodes"] if n["virtual"])
    assert virtual_nodes == ["class:HexNut", "class:Nut", "part:X-NUT-002", "part:X-NUT-003", "part:X-NUT-004"]
    assert not nodes["concept:SUS304"]["virtual"]  # 개념은 프로젝트 온톨로지다
    edges = {(e["source"], e["target"]): e["virtual"] for e in result["edges"]}
    assert edges[("part:P-1", "class:HexBolt")] is False
    assert edges[("part:X-NUT-002", "class:HexNut")] is True
    assert edges[("class:HexNut", "class:Nut")] is True
    assert edges[("class:HexBolt", "class:Bolt")] is False
    assert edges[("part:X-NUT-002", "concept:SUS304")] is True  # 가상 부품의 값
    assert edges[("part:P-1", "concept:SUS304")] is False
    assert edges[("concept:SUS304", "concept:Stainless")] is False
