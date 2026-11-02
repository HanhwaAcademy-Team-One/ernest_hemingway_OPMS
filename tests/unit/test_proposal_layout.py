"""클래스 차선 칸 매기기(CR-010 G11, 4.3절 class_layout): 같은 layer의 slot 엄격 증가, 부모 = 첫·끝 자식의 가운데, 리프는 연속
정수, 깊이 우선 전위 order, 자식 순서(기존 → 새 → more, 각 코드순), 루트 여럿, 무작위 트리 속성(고정 시드)."""

from __future__ import annotations

import random
from collections import defaultdict

import pytest

from registry.proposals.graph import Layout, class_layout, ordered_children


def check_properties(layout: Layout, roots: list[str], children: dict[str, list[str]]) -> None:
    by_layer: dict[int, list[tuple[int, float]]] = defaultdict(list)
    for _node, (layer, slot, order) in layout.items():
        by_layer[layer].append((order, slot))
    for items in by_layer.values():
        slots = [slot for _order, slot in sorted(items)]
        assert slots == sorted(slots) and len(set(slots)) == len(slots)  # 같은 layer에서 엄격히 늘어난다
    leaves = sorted(slot for node, (_l, slot, _o) in layout.items() if not children.get(node))
    assert leaves == [float(i) for i in range(len(leaves))]  # 리프는 0부터 연속 정수
    for parent, kids in children.items():
        if kids:
            assert layout[parent][1] == (layout[kids[0]][1] + layout[kids[-1]][1]) / 2
            assert all(layout[k][0] == layout[parent][0] + 1 for k in kids)
    assert sorted(o for _l, _s, o in layout.values()) == list(range(len(layout)))
    assert all(layout[r][0] == 0 for r in roots)


def test_nut_tree() -> None:
    roots = ["Class:MechanicalPart"]
    children = {"Class:MechanicalPart": ["Class:Fastener"], "Class:Fastener": ["Class:Bolt", "Class:Nut"],
                "Class:Nut": ["Class:HexNut"]}
    layout = class_layout(roots, children)
    assert layout == {"Class:MechanicalPart": (0, 0.5, 0), "Class:Fastener": (1, 0.5, 1), "Class:Bolt": (2, 0.0, 2),
                      "Class:Nut": (2, 1.0, 3), "Class:HexNut": (3, 1.0, 4)}
    check_properties(layout, roots, children)


def test_child_order_is_existing_then_new_then_more_each_by_code() -> None:
    assert ordered_children(["Class:Washer", "Class:Bolt"], ["Class:Pin", "Class:Nut"], "More:Class:Fastener:class") == [
        "Class:Bolt", "Class:Washer", "Class:Nut", "Class:Pin", "More:Class:Fastener:class"]
    assert ordered_children([], ["Class:B", "Class:A"], None) == ["Class:A", "Class:B"]


def test_several_roots_are_laid_out_in_the_given_order() -> None:
    roots = ["A", "B"]
    children = {"A": ["A1", "A2"], "B": ["B1"]}
    layout = class_layout(roots, children)
    assert [layout[n] for n in ("A", "A1", "A2", "B", "B1")] == [
        (0, 0.5, 0), (1, 0.0, 1), (1, 1.0, 2), (0, 2.0, 3), (1, 2.0, 4)]
    check_properties(layout, roots, children)


def test_nodes_unreachable_from_the_roots_still_get_a_slot() -> None:
    """방어(B3-FIX-A D1): 루트에서 닿지 않는 노드(순환 등)도 코드순으로 루트처럼 방문해 모든 입력 노드에 칸이 있다."""
    children = {"R": ["R1"], "B": ["A"], "A": ["B"], "S": ["S"]}
    layout = class_layout(["R"], children)
    assert [layout[n] for n in ("R", "R1", "A", "B", "S")] == [
        (0, 0.0, 0), (1, 0.0, 1), (0, 1.0, 2), (1, 1.0, 3), (0, 2.0, 4)]
    assert set(layout) == {"R", "R1", "A", "B", "S"} and class_layout(["R"], children) == layout


def random_forest(rng: random.Random, size: int) -> tuple[list[str], dict[str, list[str]]]:
    nodes = [f"N{i:03d}" for i in range(size)]
    children: dict[str, list[str]] = defaultdict(list)
    roots = []
    for i, node in enumerate(nodes):
        if i == 0 or rng.random() < 0.1:
            roots.append(node)
        else:
            children[nodes[rng.randrange(i)]].append(node)
    return roots, dict(children)


@pytest.mark.parametrize("seed", range(20))
def test_random_trees_keep_the_properties(seed: int) -> None:
    rng = random.Random(seed)
    roots, children = random_forest(rng, rng.randrange(1, 60))
    layout = class_layout(roots, children)
    assert set(layout) == set(roots) | {k for kids in children.values() for k in kids}
    check_properties(layout, roots, children)
    assert class_layout(roots, children) == layout  # 같은 입력이면 같은 칸
