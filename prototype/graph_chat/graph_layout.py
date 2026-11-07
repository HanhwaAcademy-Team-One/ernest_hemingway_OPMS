"""근거 그래프: 맞는 부품 찾기의 조회 경로를 노드·간선으로 만들고 층(layer)·순서(order)를 정한다.

화면은 이 값을 그리기만 한다(팀 웹의 제안 그래프와 같은 나눔). 층은 위에서부터
조합 규칙이 걸린 클래스 → 하위 클래스 → 부품 → 부품의 개념 값 → 상위 개념 순이다.
같은 층 안에서는 기준 쪽을 왼쪽, 맞는 쪽을 오른쪽에 두고, 이웃의 평균 위치(barycenter)로 정렬해 선이 덜 꼬이게 한다.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

SOURCE, TARGET = "source", "target"
SIDE = {SOURCE: -1, TARGET: 1}
ORDER_PASSES = 2


@dataclass
class GraphNode:
    id: str
    kind: str  # part | class | concept
    label: str
    sub: str  # 작은 보조 표기(클래스 코드, 개념의 속성 이름 등)
    role: str = ""  # 부품: source | target
    preferred: bool | None = None  # 맞는 쪽 부품: 재질 계열 등 prefer_same을 만족하는지
    virtual: bool = False  # 실험용 가상 데이터(그래프의 demo 표시)
    side: int = 0
    layer: int = 0
    order: int = 0


@dataclass
class GraphEdge:
    source: str
    target: str
    kind: str  # instance_of | subclass_of | mates_with | has_value | broader
    label: str = ""
    virtual: bool = False  # 가상 데이터가 만든 연결(가상 부품·클래스에서 나가는 선, 가상 규칙)


class MatesGraph:
    """그래프 조회 레코드(쌍 하나씩)를 모아 노드·간선을 만든다."""

    def __init__(self, prop_labels: dict[str, str]) -> None:
        self.prop_labels = prop_labels
        self.nodes: dict[str, GraphNode] = {}
        self.edges: dict[tuple[str, str, str], GraphEdge] = {}
        self._class_rank: dict[str, int] = {}
        self._concept_step: dict[str, int] = {}

    def _node(self, node: GraphNode) -> GraphNode:
        existing = self.nodes.setdefault(node.id, node)
        if existing.side != node.side:
            existing.side = 0  # 양쪽에 다 나오면 가운데
        if node.preferred:
            existing.preferred = True
        return existing

    def _edge(self, source: str, target: str, kind: str, label: str = "", virtual: bool = False) -> None:
        self.edges.setdefault((source, target, kind), GraphEdge(source, target, kind, label, virtual))

    def add(self, record: dict[str, Any]) -> None:
        """record: a, b, preferred, a_virtual, b_virtual, a_chain, b_chain(원소에 virtual),
        rule_from, rule_to, rule_virtual, match_on, a_values, b_values."""
        for role, key in ((SOURCE, "a"), (TARGET, "b")):
            side = SIDE[role]
            preferred = record["preferred"] if role == TARGET else None
            virtual = bool(record[f"{key}_virtual"])
            part = self._node(GraphNode(f"part:{record[key]}", "part", record[key], "", role, preferred, virtual, side))
            self._add_chain(part.id, record[f"{key}_chain"], side, virtual)
            self._add_values(part.id, record[f"{key}_values"], virtual)
        rule = "조합 규칙 · " + ", ".join(f"{self.prop_labels.get(k, k)} 같음" for k in record["match_on"])
        self._edge(f"class:{record['rule_from']}", f"class:{record['rule_to']}", "mates_with", rule, bool(record["rule_virtual"]))

    def _add_chain(self, part_id: str, chain: list[dict[str, Any]], side: int, part_virtual: bool) -> None:
        # chain은 부품의 클래스(맨 아래)부터 규칙이 걸린 클래스(맨 위)까지다
        for index, cls in enumerate(chain):
            node_id = f"class:{cls['code']}"
            virtual = bool(cls["virtual"])
            self._node(GraphNode(node_id, "class", cls["label"] or cls["code"], cls["code"], virtual=virtual, side=side))
            rank = len(chain) - 1 - index
            self._class_rank[node_id] = max(self._class_rank.get(node_id, 0), rank)
            if index == 0:
                self._edge(part_id, node_id, "instance_of", virtual=part_virtual)
            else:
                # 하위 클래스가 가상이면 그 상위 연결도 가상 데이터가 만든 것이다
                self._edge(f"class:{chain[index - 1]['code']}", node_id, "subclass_of",
                           virtual=bool(chain[index - 1]["virtual"]))

    def _add_values(self, part_id: str, values: list[dict[str, Any]], part_virtual: bool) -> None:
        # chain은 부품이 가진 개념(맨 앞)부터 가장 위의 상위 개념(맨 뒤)까지다
        for value in values:
            chain = value["chain"]
            for index, concept in enumerate(chain):
                node_id = f"concept:{concept['code']}"
                sub = self.prop_labels.get(value["prop"], value["prop"]) if index == 0 else "상위 개념"
                node = self._node(GraphNode(node_id, "concept", concept["label"] or concept["code"], sub))
                if index == 0 and node.sub == "상위 개념":
                    node.sub = sub  # 어떤 부품이 직접 가진 값이면 속성 이름을 보인다
                self._concept_step[node_id] = max(self._concept_step.get(node_id, 0), index)
                if index == 0:
                    self._edge(part_id, node_id, "has_value", virtual=part_virtual)
                else:
                    self._edge(f"concept:{chain[index - 1]['code']}", node_id, "broader")

    def layout(self, truncated: bool) -> dict[str, Any]:
        part_layer = max(self._class_rank.values(), default=-1) + 1
        for node in self.nodes.values():
            if node.kind == "class":
                node.layer = self._class_rank[node.id]
            elif node.kind == "part":
                node.layer = part_layer
            else:
                node.layer = part_layer + 1 + self._concept_step[node.id]
        layers = self._order()
        return {"nodes": [asdict(n) for n in self.nodes.values()],
                "edges": [asdict(e) for e in self.edges.values()],
                "layers": [len(layer) for layer in layers], "truncated": truncated}

    def _order(self) -> list[list[GraphNode]]:
        count = max((n.layer for n in self.nodes.values()), default=-1) + 1
        layers = [sorted((n for n in self.nodes.values() if n.layer == i), key=lambda n: (n.side, n.label)) for i in range(count)]
        neighbors: dict[str, list[str]] = {node_id: [] for node_id in self.nodes}
        for edge in self.edges.values():
            neighbors[edge.source].append(edge.target)
            neighbors[edge.target].append(edge.source)

        def place() -> dict[str, float]:
            return {n.id: i - (len(layer) - 1) / 2 for layer in layers for i, n in enumerate(layer)}

        def sweep(indexes: range, direction: int) -> None:
            for i in indexes:
                position = place()
                def key(node: GraphNode) -> tuple[int, float, str]:
                    near = [position[m] for m in neighbors[node.id] if self.nodes[m].layer == i - direction]
                    return node.side, (sum(near) / len(near) if near else position[node.id]), node.label
                layers[i].sort(key=key)

        for _ in range(ORDER_PASSES):
            sweep(range(1, count), 1)
            sweep(range(count - 2, -1, -1), -1)
        for layer in layers:
            for index, node in enumerate(layer):
                node.order = index
        return layers
