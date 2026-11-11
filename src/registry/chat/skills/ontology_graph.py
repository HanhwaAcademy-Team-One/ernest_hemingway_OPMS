"""온톨로지 관계 그래프(챗봇 KAN-118): 스키마 뷰에서 노드·간선을 만들고 이웃 조회·다단계 확장·최단 경로를 계산하는 순수 함수 모음.

- 읽기 통로도 YAML도 모른다. OntologySchemaView 한 개를 받아 계산만 한다(원칙 2). 클래스·속성·개념 이름으로 분기하지 않는다(원칙 1):
  이 파일에 적힌 이름은 관계 **종류**(subclass_of 등)와 노드 **종류**(class·property·concept·scheme·rule)뿐이고 모델 수준 상수다.
- 확장 지점: 간선은 EdgeExtractor(뷰 -> 간선 반복자) 함수가 만든다(EDGE_EXTRACTORS). 온톨로지에 새 관계 정의가 생겨 스키마 뷰가 그 필드를 싣게 되면
  **추출기 한 개와 RELATION_TYPE_LIST 한 줄만 더하면** 이웃 조회·경로 탐색·설명이 그대로 동작한다. 스키마 뷰에 없는 필드는 읽지 않는다(추측 금지).
- 탐색은 표준 라이브러리 BFS다. 방문 노드 수·단계 수·경로 수 상한이 있고 상한에 닿으면 결과가 알린다. 같은 입력이면 같은 순서로 낸다
  (정렬 규칙: 관계 종류의 카탈로그 순서 -> 정방향 먼저 -> 노드의 스키마 순서).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any, Literal, NamedTuple

from registry.contracts import ChatScalar, OntologySchemaView, SchemaClassView

NodeKind = Literal["class", "property", "concept", "scheme", "rule"]
Direction = Literal["out", "in", "both"]
NODE_KINDS: tuple[NodeKind, ...] = ("class", "property", "concept", "scheme", "rule")  # 노드 종류의 앞뒤(후보 정렬)
NODE_KIND_LABELS: Mapping[str, str] = {"class": "클래스", "property": "속성", "concept": "개념", "scheme": "개념 체계", "rule": "규칙"}
DIRECTIONS: tuple[Direction, ...] = ("out", "in", "both")
RULE_PROP_KEY = "prop"  # 규칙 spec_json에서 속성 코드를 담는 필드 이름(규칙 유형이 공유하는 모델 수준 이름)


class Node(NamedTuple):
    """그래프의 점. kind와 code로 정해진다(같은 코드가 속성과 체계에 함께 있어도 다른 점이다)."""

    kind: NodeKind
    code: str


Attrs = tuple[tuple[str, ChatScalar], ...]


@dataclass(frozen=True)
class Edge:
    """방향 있는 간선: src --rel--> dst. attrs는 간선에 붙은 값(필수 여부 등, 정렬된 쌍)이다."""

    src: Node
    rel: str
    dst: Node
    attrs: Attrs = ()


@dataclass(frozen=True)
class RelationType:
    """관계 종류 한 줄. out_label은 src에서 dst를 부르는 말, in_label은 dst에서 src를 부르는 말이다.

    synonyms는 방향을 가리지 않는 동의어, out_synonyms·in_synonyms는 방향이 정해지는 동의어다(질문의 관계 거르기에 쓴다).
    """

    code: str
    out_label: str
    in_label: str
    synonyms: tuple[str, ...] = ()
    out_synonyms: tuple[str, ...] = ()
    in_synonyms: tuple[str, ...] = ()


# ---------------------------------------------------------------- 관계 종류 카탈로그(스키마 뷰에서 읽을 수 있는 것만)

SUBCLASS_OF, BROADER, IN_SCHEME, USES_SCHEME = "subclass_of", "broader", "in_scheme", "uses_scheme"
HAS_PROPERTY, KEY_PROPERTY, DISTINGUISHED_BY = "has_property", "key_property", "distinguished_by"
APPLIES_TO, RULE_PROPERTY = "applies_to", "rule_property"

RELATION_TYPE_LIST: tuple[RelationType, ...] = (
    RelationType(SUBCLASS_OF, "상위 클래스", "하위 클래스", ("클래스 계층", "계층", "상속"),
                 ("부모 클래스", "부모", "상위"), ("자식 클래스", "자식", "하위")),
    RelationType(BROADER, "상위 개념", "하위 개념", ("개념 계층", "상하위 개념"),
                 ("부모 개념", "broader", "상위"), ("자식 개념", "narrower", "하위")),
    RelationType(IN_SCHEME, "개념 체계", "소속 개념", ("체계", "값 체계", "scheme"),
                 ("소속 체계", "속한 체계"), ("체계의 개념", "체계에 속한 개념")),
    RelationType(USES_SCHEME, "값 범위 체계", "값 범위로 쓰는 속성", ("값 범위", "허용 값 체계"),
                 (), ("체계를 쓰는 속성", "체계를 값 범위로 쓰는 속성")),
    RelationType(HAS_PROPERTY, "선언한 속성", "선언한 클래스", ("속성", "속성 선언"),
                 ("가진 속성", "쓰는 속성", "사용하는 속성"), ("속성을 쓰는 클래스", "속성을 쓰는", "쓰는 클래스", "사용하는 클래스")),
    RelationType(KEY_PROPERTY, "핵심 속성", "핵심 속성으로 쓰는 클래스", ("식별 속성", "키 속성")),
    RelationType(DISTINGUISHED_BY, "구분 속성", "구분 속성으로 쓰는 클래스", ("구분", "구별 속성")),
    RelationType(APPLIES_TO, "적용 클래스", "적용 규칙", ("규칙", "검증 규칙"), (), ("적용되는 규칙",)),
    RelationType(RULE_PROPERTY, "검사하는 속성", "검사하는 규칙", ("규칙 속성", "검증 속성")),
)
RELATION_TYPES: Mapping[str, RelationType] = {t.code: t for t in RELATION_TYPE_LIST}


# ---------------------------------------------------------------- 간선 추출기


EdgeExtractor = Callable[[OntologySchemaView], Iterable[Edge]]


def _node(kind: NodeKind, code: str) -> Node:
    return Node(kind, code)


def _attrs(values: Mapping[str, Any]) -> Attrs:
    """스칼라 값만 골라 키순으로 정렬한 쌍."""
    return tuple(sorted((k, v) for k, v in values.items() if v is None or isinstance(v, (str, int, float, bool))))


def subclass_edges(view: OntologySchemaView) -> Iterable[Edge]:
    """클래스 -> 상위 클래스(SchemaClassView.parent)."""
    for cls in view.classes:
        if cls.parent:
            yield Edge(_node("class", cls.code), SUBCLASS_OF, _node("class", cls.parent))


def broader_edges(view: OntologySchemaView) -> Iterable[Edge]:
    """개념 -> 상위 개념(SchemaConceptView.broader)."""
    for concept in view.concepts:
        if concept.broader:
            yield Edge(_node("concept", concept.code), BROADER, _node("concept", concept.broader))


def in_scheme_edges(view: OntologySchemaView) -> Iterable[Edge]:
    """개념 -> 개념 체계(SchemaConceptView.scheme)."""
    for concept in view.concepts:
        yield Edge(_node("concept", concept.code), IN_SCHEME, _node("scheme", concept.scheme))


def uses_scheme_edges(view: OntologySchemaView) -> Iterable[Edge]:
    """속성 -> 값 범위 개념 체계(SchemaPropertyView.scheme)."""
    for prop in view.properties:
        if prop.scheme:
            yield Edge(_node("property", prop.key), USES_SCHEME, _node("scheme", prop.scheme))


def _class_index(view: OntologySchemaView) -> dict[str, SchemaClassView]:
    return {c.code: c for c in view.classes}


def _declared(cls: SchemaClassView, parent: SchemaClassView | None) -> dict[str, dict[str, Any]]:
    """클래스에 직접 적힌 속성 제약(declared_json). 읽을 수 없으면 상위 클래스에 없던 유효 속성을 직접 적은 것으로 본다."""
    try:
        loaded = json.loads(cls.declared_json)
    except ValueError:
        loaded = None
    if isinstance(loaded, dict):
        return {key: value if isinstance(value, dict) else {} for key, value in loaded.items()}
    inherited = {e.prop_key for e in parent.properties} if parent else set()
    return {e.prop_key: {"required": e.required, "min": e.min, "max": e.max} for e in cls.properties if e.prop_key not in inherited}


def has_property_edges(view: OntologySchemaView) -> Iterable[Edge]:
    """클래스 -> 직접 선언한 속성. 상위 클래스에서 물려받은 속성은 간선이 아니다(상위 클래스를 따라가면 닿는다, Neo4j의 HAS_PROPERTY와 같다)."""
    by_code = _class_index(view)
    for cls in view.classes:
        for key, constraint in _declared(cls, by_code.get(cls.parent or "")).items():
            keep = {k: v for k, v in constraint.items() if k in ("required", "min", "max", "fixed")}  # fixed: 클래스가 고정한 개념 코드(CR-NEXT)
            yield Edge(_node("class", cls.code), HAS_PROPERTY, _node("property", key), _attrs(keep))


def key_property_edges(view: OntologySchemaView) -> Iterable[Edge]:
    """클래스 -> 핵심 식별 속성. 상위 클래스와 같은 값으로 물려받은 것은 뺀다(처음 정한 클래스에만 간선이 있다)."""
    by_code = _class_index(view)
    for cls in view.classes:
        parent = by_code.get(cls.parent or "")
        inherited = {k.prop: k for k in parent.key_properties} if parent else {}
        for key in cls.key_properties:
            if inherited.get(key.prop) != key:
                attrs = _attrs({"blocking": key.blocking, "weight": key.weight})
                yield Edge(_node("class", cls.code), KEY_PROPERTY, _node("property", key.prop), attrs)


def distinguished_by_edges(view: OntologySchemaView) -> Iterable[Edge]:
    """클래스 -> 이 클래스에 직접 적힌 구분 속성(own_distinguishing)."""
    for cls in view.classes:
        for key in cls.own_distinguishing:
            yield Edge(_node("class", cls.code), DISTINGUISHED_BY, _node("property", key))


def applies_to_edges(view: OntologySchemaView) -> Iterable[Edge]:
    """규칙 -> 적용 클래스(SchemaRuleView.applies_to)."""
    for rule in view.rules:
        yield Edge(_node("rule", rule.rule_id), APPLIES_TO, _node("class", rule.applies_to))


def _prop_refs(node: Any) -> list[str]:
    """규칙 spec_json 어디서든 'prop' 필드에 적힌 문자열 값(중복 없이 나온 순서)."""
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == RULE_PROP_KEY and isinstance(value, str):
                found.append(value)
            else:
                found.extend(_prop_refs(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_prop_refs(item))
    return list(dict.fromkeys(found))


def rule_property_edges(view: OntologySchemaView) -> Iterable[Edge]:
    """규칙 -> 규칙이 검사하는 속성(spec_json의 prop 필드). 스키마에 있는 속성 코드만 잇는다."""
    known = {p.key for p in view.properties}
    for rule in view.rules:
        try:
            spec = json.loads(rule.spec_json)
        except ValueError:
            continue
        for key in _prop_refs(spec):
            if key in known:
                yield Edge(_node("rule", rule.rule_id), RULE_PROPERTY, _node("property", key))


EDGE_EXTRACTORS: tuple[EdgeExtractor, ...] = (
    subclass_edges, broader_edges, in_scheme_edges, uses_scheme_edges, has_property_edges,
    key_property_edges, distinguished_by_edges, applies_to_edges, rule_property_edges,
)


# ---------------------------------------------------------------- 그래프


@dataclass(frozen=True)
class RelationGraph:
    """한 버전의 관계 그래프. labels의 순서가 스키마 순서이고 모든 정렬의 기준이다."""

    version: str
    labels: Mapping[Node, str]
    edges: tuple[Edge, ...]
    catalog: Mapping[str, RelationType]
    out_edges: Mapping[Node, tuple[Edge, ...]]
    in_edges: Mapping[Node, tuple[Edge, ...]]
    order: Mapping[Node, int]

    def has(self, node: Node) -> bool:
        return node in self.labels

    def label(self, node: Node) -> str:
        return self.labels.get(node, node.code)

    def relation_codes(self) -> list[str]:
        """그래프에 실제 간선이 있는 관계 종류(카탈로그 순서, 카탈로그에 없는 것은 뒤)."""
        present = {e.rel for e in self.edges}
        return [*[c for c in self.catalog if c in present], *sorted(present - set(self.catalog))]

    def step_label(self, step: Step) -> str:
        """걸음에 붙이는 관계 이름: 정방향이면 out_label, 역방향이면 in_label. 카탈로그에 없으면 관계 코드.
        같은 두 노드를 잇는 다른 관계(Step.also)가 있으면 ' / '로 이어 붙인다."""
        names = [self._label_of(step.edge.rel, step.reverse), *(self._label_of(rel, reverse) for rel, reverse in step.also)]
        return " / ".join(dict.fromkeys(names))

    def _label_of(self, code: str, reverse: bool) -> str:
        rel = self.catalog.get(code)
        if rel is None:
            return code
        return rel.in_label if reverse else rel.out_label

    def step_key(self, step: Step) -> tuple[int, int, int]:
        """결정적 정렬 키: (관계 종류 순서, 정방향 먼저, 도착 노드의 스키마 순서)."""
        codes = list(self.catalog)
        rel = codes.index(step.edge.rel) if step.edge.rel in self.catalog else len(codes)
        return (rel, int(step.reverse), self.order.get(step.to, len(self.order)))


@dataclass(frozen=True)
class Step:
    """간선을 따라 한 칸 가는 것. reverse가 True면 간선의 dst에서 src로 거슬러 간다.

    also는 같은 두 노드를 잇는 다른 관계들(관계 코드, 거슬러 가는가)이다. 최단 경로 탐색만 채운다(같은 노드 열을 한 경로로 세려고 합친다).
    """

    edge: Edge
    reverse: bool = False
    also: tuple[tuple[str, bool], ...] = ()

    @property
    def origin(self) -> Node:
        return self.edge.dst if self.reverse else self.edge.src

    @property
    def to(self) -> Node:
        return self.edge.src if self.reverse else self.edge.dst


def _scheme_codes(view: OntologySchemaView) -> list[str]:
    codes = [c.scheme for c in view.concepts] + [p.scheme for p in view.properties if p.scheme]
    return list(dict.fromkeys(codes))


def build_graph(view: OntologySchemaView, extractors: Iterable[EdgeExtractor] = EDGE_EXTRACTORS,
                catalog: Mapping[str, RelationType] = RELATION_TYPES) -> RelationGraph:
    """스키마 뷰 -> 관계 그래프. 노드는 뷰의 클래스·속성·개념·체계·규칙 전부(간선이 없어도 있다), 간선은 추출기들이 만든다.

    추출기가 뷰에 없는 노드를 가리키면 그 노드를 코드 이름으로 더한다. 같은 (출발, 관계, 도착)은 한 번만 둔다.
    """
    labels: dict[Node, str] = {}
    for cls in view.classes:
        labels[Node("class", cls.code)] = cls.label
    for prop in view.properties:
        labels[Node("property", prop.key)] = prop.label
    for concept in view.concepts:
        labels[Node("concept", concept.code)] = concept.pref_label
    for scheme in _scheme_codes(view):
        labels[Node("scheme", scheme)] = scheme
    for rule in view.rules:
        labels[Node("rule", rule.rule_id)] = rule.rule_id
    edges: list[Edge] = []
    seen: set[tuple[Node, str, Node]] = set()
    for extract in extractors:
        for edge in extract(view):
            key = (edge.src, edge.rel, edge.dst)
            if key in seen:
                continue
            seen.add(key)
            edges.append(edge)
            labels.setdefault(edge.src, edge.src.code)
            labels.setdefault(edge.dst, edge.dst.code)
    order = {node: i for i, node in enumerate(labels)}
    out: dict[Node, list[Edge]] = {}
    into: dict[Node, list[Edge]] = {}
    for edge in edges:
        out.setdefault(edge.src, []).append(edge)
        into.setdefault(edge.dst, []).append(edge)
    return RelationGraph(view.version, labels, tuple(edges), catalog,
                         {k: tuple(v) for k, v in out.items()}, {k: tuple(v) for k, v in into.items()}, order)


# ---------------------------------------------------------------- 탐색

RelationFilter = Collection[str] | Mapping[str, Direction] | None  # 관계 종류 코드 모음, 또는 관계별 방향, 또는 전부(None)


def _permit(relations: RelationFilter, direction: Direction) -> Callable[[str, Direction], bool]:
    """(관계 코드, 이 노드가 간선의 어느 쪽인가) -> 따라가도 되는가. 관계별 방향을 주면 그 관계는 그 방향만 본다."""
    if relations is None:
        return lambda rel, side: direction in ("both", side)
    if isinstance(relations, Mapping):
        return lambda rel, side: rel in relations and relations[rel] in ("both", side)
    wanted = frozenset(relations)
    return lambda rel, side: rel in wanted and direction in ("both", side)


def neighbors(graph: RelationGraph, node: Node, relations: RelationFilter = None, direction: Direction = "both") -> list[Step]:
    """node에서 한 칸 가는 걸음들(자기 자신으로 돌아오는 간선은 뺀다). 정렬은 RelationGraph.step_key."""
    permit = _permit(relations, direction)
    steps = [Step(e) for e in graph.out_edges.get(node, ()) if permit(e.rel, "out") and e.dst != node]
    steps += [Step(e, True) for e in graph.in_edges.get(node, ()) if permit(e.rel, "in") and e.src != node]
    return sorted(steps, key=graph.step_key)


@dataclass(frozen=True)
class Expansion:
    """다단계 확장 결과. levels[0]이 1단계다. truncated는 노드 상한에 닿아 더 퍼지지 못했다는 뜻이다."""

    levels: tuple[tuple[Step, ...], ...]
    truncated: bool

    @property
    def nodes(self) -> list[Node]:
        """발견한 노드(시작 제외, 발견 순서)."""
        return list(dict.fromkeys(step.to for level in self.levels for step in level))


def expand(graph: RelationGraph, start: Node, relations: RelationFilter = None, direction: Direction = "both",
           depth: int = 1, max_nodes: int | None = None) -> Expansion:
    """start에서 depth단계까지 BFS로 퍼진다. 이미 본 노드는 다시 담지 않는다(순환 안전).

    한 단계 안에서 같은 (관계, 방향, 도착)은 한 번만 담는다. 서로 다른 관계로 같은 노드에 닿으면 각각 담는다.
    max_nodes(시작 제외 발견 노드 수)에 닿으면 새 노드를 더하지 않고 truncated로 표시한다.
    """
    seen = {start}
    frontier = [start]
    levels: list[tuple[Step, ...]] = []
    truncated = False
    for _ in range(depth):
        steps: list[Step] = []
        found: dict[Node, None] = {}
        keys: set[tuple[str, bool, Node]] = set()
        for node in frontier:
            for step in neighbors(graph, node, relations, direction):
                target = step.to
                if target in seen:
                    continue
                if target not in found:
                    if max_nodes is not None and len(seen) - 1 + len(found) >= max_nodes:
                        truncated = True
                        continue
                    found[target] = None
                key = (step.edge.rel, step.reverse, target)
                if key not in keys:
                    keys.add(key)
                    steps.append(step)
        if not found:
            break
        seen.update(found)
        levels.append(tuple(steps))
        frontier = list(found)
    return Expansion(tuple(levels), truncated)


@dataclass(frozen=True)
class PathSearch:
    """최단 경로 탐색 결과. paths는 앞에서 max_paths개, total은 찾은 최단 경로의 전체 수(상한 안에서), length는 최단 길이(없으면 0)다.

    node_limit_hit면 방문 노드 상한 때문에 탐색이 일부를 건너뛰었다(더 짧은 경로가 있을 수 있다).
    """

    paths: tuple[tuple[Step, ...], ...]
    total: int
    length: int
    visited: int
    node_limit_hit: bool

    @property
    def found(self) -> bool:
        return bool(self.paths)

    @property
    def more_paths(self) -> bool:
        return self.total > len(self.paths)

    @property
    def truncated(self) -> bool:
        return self.more_paths or self.node_limit_hit


def shortest_paths(graph: RelationGraph, a: Node, b: Node, relations: RelationFilter = None, direction: Direction = "both",
                   max_depth: int = 1, max_paths: int = 1, max_nodes: int | None = None) -> PathSearch:
    """a에서 b까지 최단 경로를 최대 max_paths개(정렬 순서대로). max_depth는 걸음 수 상한, max_nodes는 방문 노드 수 상한이다.

    BFS로 각 노드의 최단 거리와 직전 걸음들을 모은 뒤, b에 닿는 길만 남겨 앞에서부터 센다(경로 수는 세기만 하고 다 펼치지 않는다).
    경로는 노드 열 단위로 센다: 같은 두 노드를 잇는 관계가 여럿이면 한 걸음으로 합쳐 Step.also에 담는다.
    """
    dist = {a: 0}
    parents: dict[Node, list[Step]] = {a: []}
    frontier = [a]
    limit_hit = False
    level = 0
    while frontier and level < max_depth and b not in dist:
        nxt: list[Node] = []
        for node in frontier:
            for step in neighbors(graph, node, relations, direction):
                target = step.to
                if target not in dist:
                    if max_nodes is not None and len(dist) >= max_nodes:
                        limit_hit = True
                        continue
                    dist[target] = level + 1
                    parents[target] = [step]
                    nxt.append(target)
                elif dist[target] == level + 1:
                    _add_parent(parents[target], step)
        frontier = nxt
        level += 1
    if b not in dist or a == b:
        return PathSearch((), 0, 0, len(dist), limit_hit)
    count = {a: 1}
    for node in sorted(dist, key=dist.__getitem__):
        if node != a:
            count[node] = sum(count[step.origin] for step in parents[node])
    children = _children_to(graph, parents, b)
    return PathSearch(tuple(_first_paths(children, a, b, max_paths)), count[b], dist[b], len(dist), limit_hit)


def _add_parent(steps: list[Step], step: Step) -> None:
    """직전 걸음 목록에 더한다. 같은 출발 노드에서 오는 걸음이 이미 있으면(다른 관계로 같은 두 노드를 잇는 경우) 하나로 합친다."""
    for i, known in enumerate(steps):
        if known.origin == step.origin:
            steps[i] = replace(known, also=(*known.also, (step.edge.rel, step.reverse)))
            return
    steps.append(step)


def _children_to(graph: RelationGraph, parents: Mapping[Node, list[Step]], b: Node) -> dict[Node, list[Step]]:
    """b로 이어지는 최단 걸음만 출발 노드별로 모은다(정렬 순서)."""
    children: dict[Node, list[Step]] = {}
    stack, done = [b], {b}
    while stack:
        node = stack.pop()
        for step in parents[node]:
            children.setdefault(step.origin, []).append(step)
            if step.origin not in done:
                done.add(step.origin)
                stack.append(step.origin)
    for steps in children.values():
        steps.sort(key=graph.step_key)
    return children


def _first_paths(children: Mapping[Node, list[Step]], a: Node, b: Node, limit: int) -> list[tuple[Step, ...]]:
    """a에서 b까지의 경로를 걸음 정렬 순서대로 앞에서 limit개(반복 깊이 우선)."""
    found: list[tuple[Step, ...]] = []
    stack: list[tuple[Step, ...]] = [(step,) for step in reversed(children.get(a, []))]
    while stack and len(found) < limit:
        path = stack.pop()
        tip = path[-1].to
        if tip == b:
            found.append(path)
            continue
        stack.extend((*path, step) for step in reversed(children.get(tip, [])))
    return found


__all__ = [
    "APPLIES_TO", "BROADER", "DIRECTIONS", "DISTINGUISHED_BY", "EDGE_EXTRACTORS", "HAS_PROPERTY", "IN_SCHEME", "KEY_PROPERTY",
    "NODE_KIND_LABELS", "NODE_KINDS", "RELATION_TYPE_LIST", "RELATION_TYPES", "RULE_PROPERTY", "SUBCLASS_OF", "USES_SCHEME",
    "Direction", "Edge", "EdgeExtractor", "Expansion", "Node", "NodeKind", "PathSearch", "RelationFilter", "RelationGraph",
    "RelationType", "Step", "applies_to_edges", "broader_edges", "build_graph", "distinguished_by_edges", "expand",
    "has_property_edges", "in_scheme_edges", "key_property_edges", "neighbors", "rule_property_edges", "shortest_paths",
    "subclass_edges", "uses_scheme_edges",
]
