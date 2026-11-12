"""온톨로지 관계 그래프(챗봇 KAN-118): 간선 추출·이웃 조회·다단계 확장·최단 경로·확장 지점.

데이터는 tests/fixtures/ontology를 컴파일한 스키마 뷰(실제 모양), 계약 예시 OntologySchemaView.small(다른 온톨로지), 실제 ontology/(읽기만)이다.
순환·상한·여러 경로는 가짜 추출기로 만든 합성 그래프로 본다(추출기가 곧 확장 지점이라 같은 방법이 확장 시험이다).
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

import pytest

from registry.api.ontology_views import schema_view
from registry.chat.skills import ontology_graph
from registry.chat.skills.ontology_graph import (
    APPLIES_TO, BROADER, DISTINGUISHED_BY, EDGE_EXTRACTORS, HAS_PROPERTY, IN_SCHEME, KEY_PROPERTY, RELATION_TYPE_LIST,
    RELATION_TYPES, RULE_PROPERTY, SUBCLASS_OF, USES_SCHEME, Edge, Node, RelationGraph, RelationType, build_graph, expand,
    neighbors, shortest_paths,
)
from registry.config import PROJECT_ROOT
from registry.contracts import OntologySchemaView
from registry.ontology.compile import compile_ontology
from tests.chat_fakes import example

FIXTURE_ONTOLOGY = PROJECT_ROOT / "tests" / "fixtures" / "ontology"
REAL_ONTOLOGY = PROJECT_ROOT / "ontology"


@lru_cache(maxsize=None)
def compiled_view(path: Path) -> OntologySchemaView:
    return schema_view(compile_ontology(path))


def real_view() -> OntologySchemaView:
    return compiled_view(FIXTURE_ONTOLOGY)


def small_view() -> OntologySchemaView:
    return example("OntologySchemaView.small")


@lru_cache(maxsize=None)
def real_graph() -> RelationGraph:
    return build_graph(real_view())


def cls(code: str) -> Node:
    return Node("class", code)


def prop(code: str) -> Node:
    return Node("property", code)


def concept(code: str) -> Node:
    return Node("concept", code)


def targets(graph: RelationGraph, node: Node, rel: str, direction: str = "both") -> list[Node]:
    return [s.to for s in neighbors(graph, node, [rel], direction)]  # type: ignore[arg-type]


def synthetic(*pairs: tuple[str, str], rel: str = SUBCLASS_OF) -> RelationGraph:
    """클래스 노드끼리의 합성 그래프(코드 a->b 쌍). 뷰의 노드는 쓰지 않고 가짜 추출기로만 만든다."""
    def extract(view: OntologySchemaView) -> Iterable[Edge]:
        for a, b in pairs:
            yield Edge(cls(a), rel, cls(b))
    return build_graph(small_view(), (extract,))


# ---------------------------------------------------------------- 그래프 구성


def test_every_relation_kind_is_extracted_from_the_fixture_ontology() -> None:
    graph = real_graph()
    assert set(graph.relation_codes()) == set(RELATION_TYPES)
    assert [t.code for t in RELATION_TYPE_LIST] == list(RELATION_TYPES)


def test_nodes_cover_classes_properties_concepts_schemes_and_rules() -> None:
    view, graph = real_view(), real_graph()
    expected = ({cls(c.code) for c in view.classes} | {prop(p.key) for p in view.properties} | {concept(c.code) for c in view.concepts}
                | {Node("scheme", c.scheme) for c in view.concepts} | {Node("rule", r.rule_id) for r in view.rules})
    assert set(graph.labels) == expected
    assert graph.label(cls("HexBolt")) == "육각볼트" and graph.label(concept("Stainless")) == next(c.pref_label for c in view.concepts if c.code == "Stainless")
    assert graph.label(Node("scheme", "material")) == "material" and graph.label(Node("class", "없음")) == "없음"


def test_same_code_in_different_kinds_are_different_nodes() -> None:
    graph = real_graph()
    assert prop("material") != Node("scheme", "material") and graph.has(prop("material")) and graph.has(Node("scheme", "material"))


def test_subclass_broader_and_scheme_edges_follow_the_view() -> None:
    graph = real_graph()
    assert targets(graph, cls("HexBolt"), SUBCLASS_OF, "out") == [cls("Bolt")]
    assert targets(graph, cls("Bolt"), SUBCLASS_OF, "in") == [cls("ButtonHeadBolt"), cls("CountersunkHeadBolt"), cls("HandTightBolt"), cls("HexBolt"), cls("HexFlangeBolt"), cls("SocketHeadBolt")]  # 스키마 순서(나비볼트는 손조임볼트 아래, KAN-121. 소켓 헤드는 PDM 시연, 버튼·접시 머리는 0.20.0)
    assert targets(graph, concept("SUS304"), BROADER, "out") == [concept("Stainless")]
    assert targets(graph, concept("Stainless"), BROADER, "in") == [concept("SUS304"), concept("SUS316")]
    assert targets(graph, concept("SUS304"), IN_SCHEME, "out") == [Node("scheme", "material")]
    assert targets(graph, prop("material"), USES_SCHEME, "out") == [Node("scheme", "material")]
    assert prop("material") in targets(graph, Node("scheme", "material"), USES_SCHEME, "in")


def test_has_property_edges_are_the_declared_ones_with_their_values() -> None:
    graph = real_graph()
    assert targets(graph, cls("HexBolt"), HAS_PROPERTY, "out") == [prop("strengthGrade"), prop("widthAcrossFlats")]  # 상위 클래스에서 물려받은 속성은 없다(머리 모양은 소켓·버튼·접시 머리 볼트만 고정한다, 0.20.0)
    bolt = {s.to.code: dict(s.edge.attrs) for s in neighbors(graph, cls("Bolt"), [HAS_PROPERTY], "out")}
    assert bolt["length"] == {"min": 3.0, "required": True} and bolt["material"] == {"required": True}
    assert {c.code for c in targets(graph, prop("material"), HAS_PROPERTY, "in")} == {"Bolt", "Nut", "Washer", "Cover", "LocatingPin"}  # 커버·위치 결정 핀(로봇 부품급, 0.16.0)
    optional = {s.to.code: dict(s.edge.attrs) for s in neighbors(graph, cls("HexBolt"), [HAS_PROPERTY], "out")}
    assert optional["widthAcrossFlats"] == {"required": False}


def test_key_property_edges_appear_only_where_the_key_is_first_defined() -> None:
    graph = real_graph()
    assert {n.code for n in targets(graph, cls("Bolt"), KEY_PROPERTY, "out")} == {"threadSize", "length", "material", "surfaceTreatment", "pitch",
                                                                                 "strengthGrade"}
    assert targets(graph, cls("HexBolt"), KEY_PROPERTY, "out") == []  # Bolt에서 같은 값으로 물려받았다
    attrs = {s.to.code: dict(s.edge.attrs) for s in neighbors(graph, cls("Bolt"), [KEY_PROPERTY], "out")}
    assert attrs["threadSize"] == {"blocking": True, "weight": 1.0}


def test_distinguished_by_applies_to_and_rule_property_edges() -> None:
    graph = real_graph()
    assert targets(graph, cls("HexFlangeBolt"), DISTINGUISHED_BY, "out") == [prop("flangeDiameter")]
    assert targets(graph, cls("HexBolt"), DISTINGUISHED_BY, "out") == []  # 조상 경로의 합(distinguishing)이 아니라 직접 적힌 것만
    rule = Node("rule", "length_over_300")
    assert targets(graph, rule, APPLIES_TO, "out") == [cls("Bolt")]
    # 볼트에 적용되는 규칙: 길이 경고, 짝 규칙 둘(bolt_nut·bolt_washer, mates_with), 분류 특성 하나(bolt_tool, class_trait),
    # 적합성 하나(bolt_length_vs_hole_depth, fit_check, 0.19.0).
    # 너트에는 짝 규칙(nut_washer)과 분류 특성(nut_tool)이 적용된다
    assert {n.code for n in targets(graph, cls("Bolt"), APPLIES_TO, "in")} == {
        "length_over_300", "bolt_nut", "bolt_washer", "bolt_tool", "bolt_length_vs_hole_depth"}
    assert {n.code for n in targets(graph, cls("Nut"), APPLIES_TO, "in")} == {"nut_washer", "nut_tool"}
    assert targets(graph, rule, RULE_PROPERTY, "out") == [prop("length")] and targets(graph, prop("length"), RULE_PROPERTY, "in") == [
        Node("rule", "bolt_length_vs_hole_depth"), rule]  # 길이를 쓰는 규칙은 적합성 규칙(0.19.0)과 길이 경고, 코드순


def test_unreadable_declared_json_falls_back_to_effective_properties_not_inherited() -> None:
    view = real_view()
    broken = view.model_copy(update={"classes": [c.model_copy(update={"declared_json": "{깨짐"}) for c in view.classes]})
    graph = build_graph(broken)
    # 상위 클래스(Bolt)에 없던 속성만 직접 적은 것으로 본다. strengthGrade는 Bolt에도 있어(KAN-131) 빠진다
    assert targets(graph, cls("HexBolt"), HAS_PROPERTY, "out") == [prop("widthAcrossFlats")]


def test_graph_builds_from_another_ontology_and_the_real_one() -> None:
    small = build_graph(small_view())
    assert targets(small, cls("HexBolt"), SUBCLASS_OF, "out") == [cls("Bolt")]
    assert targets(small, cls("Bolt"), HAS_PROPERTY, "out") == [prop("length"), prop("threadSize")]
    assert targets(small, cls("Bolt"), KEY_PROPERTY, "out") == [prop("length"), prop("threadSize")]  # 도착 노드의 스키마 순서
    assert targets(small, cls("HexBolt"), DISTINGUISHED_BY, "out") == [Node("property", "headShape")]  # 뷰에 없는 속성도 코드 이름으로 잇는다
    assert Node("property", "headShape") in small.labels and small.label(Node("property", "headShape")) == "headShape"
    assert targets(small, Node("rule", "R-001"), RULE_PROPERTY, "out") == [prop("length")]
    actual = compiled_view(REAL_ONTOLOGY)
    assert build_graph(actual).version == actual.version


@pytest.mark.parametrize("view", [real_view(), small_view(), compiled_view(REAL_ONTOLOGY)], ids=["fixture", "small", "ontology"])
def test_every_extracted_relation_is_in_the_catalog_and_edges_are_unique(view: OntologySchemaView) -> None:
    edges = [e for extract in EDGE_EXTRACTORS for e in extract(view)]
    assert {e.rel for e in edges} <= set(RELATION_TYPES)
    graph = build_graph(view)
    assert len({(e.src, e.rel, e.dst) for e in graph.edges}) == len(graph.edges)


def test_graph_is_deterministic() -> None:
    a, b = build_graph(real_view()), build_graph(real_view())
    assert a.edges == b.edges and list(a.labels) == list(b.labels)
    assert [s.edge for s in neighbors(a, cls("Bolt"))] == [s.edge for s in neighbors(b, cls("Bolt"))]


def test_catalog_labels_and_synonyms_are_filled() -> None:
    for rel in RELATION_TYPE_LIST:
        assert rel.code and rel.out_label and rel.in_label and rel.out_label != rel.in_label
    assert real_graph().step_label(neighbors(real_graph(), cls("HexBolt"), [SUBCLASS_OF], "out")[0]) == "상위 클래스"
    assert real_graph().step_label(neighbors(real_graph(), cls("Bolt"), [SUBCLASS_OF], "in")[0]) == "하위 클래스"


# ---------------------------------------------------------------- 이웃 조회


def test_neighbors_direction_and_relation_filter() -> None:
    graph = real_graph()
    node = cls("Bolt")
    out = neighbors(graph, node, direction="out")
    into = neighbors(graph, node, direction="in")
    both = neighbors(graph, node, direction="both")
    assert all(not s.reverse for s in out) and all(s.reverse for s in into) and len(both) == len(out) + len(into)
    assert {s.edge.rel for s in neighbors(graph, node, [SUBCLASS_OF])} == {SUBCLASS_OF}
    assert neighbors(graph, node, []) == [] and neighbors(graph, node, ["없는관계"]) == []
    assert neighbors(graph, Node("class", "없는 노드")) == []


def test_neighbors_accept_a_direction_per_relation_and_order_by_catalog_then_forward_first() -> None:
    graph = real_graph()
    steps = neighbors(graph, cls("Bolt"), {SUBCLASS_OF: "out", HAS_PROPERTY: "in"})
    assert [(s.edge.rel, s.reverse) for s in steps] == [(SUBCLASS_OF, False)]  # Bolt는 속성을 가진 쪽이라 has_property의 들어오는 간선이 없다
    ordered = neighbors(graph, cls("Bolt"))
    rels = [s.edge.rel for s in ordered]
    assert rels == sorted(rels, key=list(RELATION_TYPES).index)
    first_sub = [s for s in ordered if s.edge.rel == SUBCLASS_OF]
    assert [s.reverse for s in first_sub] == [False, True, True, True, True, True, True]  # 상위 하나, 하위 여섯(손조임·육각·육각플랜지, KAN-121, 소켓 헤드, 버튼·접시 머리 0.20.0)


# ---------------------------------------------------------------- 다단계 확장


def test_expand_levels_grow_with_depth_and_never_revisit_nodes() -> None:
    graph = real_graph()
    start = concept("SUS304")
    sizes = [len(expand(graph, start, depth=d).nodes) for d in (1, 2, 3, 4)]
    assert sizes[0] == 2 and sizes == sorted(sizes) and sizes[-1] > sizes[0]
    found = expand(graph, start, depth=3)
    nodes = found.nodes
    assert len(nodes) == len(set(nodes)) and start not in nodes
    assert [s.to for s in found.levels[0]] == [concept("Stainless"), Node("scheme", "material")]
    assert expand(graph, start, depth=1).levels == (found.levels[0],)


def test_expand_relation_filter_and_direction() -> None:
    graph = real_graph()
    down = expand(graph, concept("Stainless"), [BROADER], "in", depth=3)
    assert [[s.to for s in level] for level in down.levels] == [[concept("SUS304"), concept("SUS316")]]  # 아래에 더 없으면 멈춘다
    up = expand(graph, cls("HexBolt"), [SUBCLASS_OF], "out", depth=5)
    assert [s.to.code for level in up.levels for s in level] == ["Bolt", "Fastener", "MechanicalPart"]
    assert expand(graph, cls("MechanicalPart"), [SUBCLASS_OF], "out", depth=2).levels == ()


def test_expand_node_limit_marks_truncated() -> None:
    graph = real_graph()
    capped = expand(graph, cls("Bolt"), depth=2, max_nodes=3)
    assert capped.truncated and len(capped.nodes) == 3
    assert not expand(graph, cls("Bolt"), depth=1).truncated and not expand(graph, cls("Bolt"), depth=1, max_nodes=len(real_graph().labels)).truncated


def test_expand_is_safe_on_cycles() -> None:
    graph = synthetic(("a", "b"), ("b", "c"), ("c", "a"))
    found = expand(graph, cls("a"), depth=9)
    assert sorted(n.code for n in found.nodes) == ["b", "c"] and len(found.levels) == 1  # a에서 b·c는 한 단계(양방향)
    assert [n.code for n in expand(graph, cls("a"), direction="out", depth=9).nodes] == ["b", "c"]


# ---------------------------------------------------------------- 최단 경로


def test_shortest_paths_between_two_concepts_lists_both_routes_in_catalog_order() -> None:
    graph = real_graph()
    found = shortest_paths(graph, concept("SUS304"), concept("SUS316"), max_depth=3, max_paths=5)
    assert found.total == 2 and found.length == 2 and not found.truncated
    assert [[s.edge.rel for s in p] for p in found.paths] == [[BROADER, BROADER], [IN_SCHEME, IN_SCHEME]]
    assert [p[0].to.code for p in found.paths] == ["Stainless", "material"]


def test_shortest_paths_from_a_concept_to_a_class_goes_through_the_property() -> None:
    graph = real_graph()
    found = shortest_paths(graph, concept("SUS304"), cls("Bolt"), max_depth=3, max_paths=5)
    assert found.length == 3 and found.total == 1  # 같은 노드 열은 한 경로다
    assert [s.to for s in found.paths[0]] == [Node("scheme", "material"), prop("material"), cls("Bolt")]
    assert [graph.step_label(s) for s in found.paths[0]] == ["개념 체계", "값 범위로 쓰는 속성", "선언한 클래스 / 핵심 속성으로 쓰는 클래스"]  # 같은 두 노드를 잇는 두 관계는 한 걸음에 합친다
    last = found.paths[0][-1]
    assert (last.edge.rel, last.also) == (HAS_PROPERTY, ((KEY_PROPERTY, True),))


def test_shortest_paths_limits_depth_paths_and_reports_no_connection() -> None:
    graph = real_graph()
    assert not shortest_paths(graph, concept("SUS304"), cls("Bolt"), max_depth=2, max_paths=5).found  # 깊이 부족
    many = shortest_paths(graph, cls("Bolt"), cls("Nut"), max_depth=3, max_paths=2)
    assert len(many.paths) == 2 and many.total == 7 and many.more_paths and many.truncated  # 상위 클래스 하나 + 둘 다 쓰는 속성 여섯(나사 방향 KAN-126, 강도 등급 KAN-131)
    assert not shortest_paths(graph, cls("Bolt"), cls("Nut"), [SUBCLASS_OF], "out", max_depth=5, max_paths=2).found  # 위로만 가면 형제에 못 닿는다
    assert shortest_paths(graph, cls("Bolt"), cls("Nut"), [SUBCLASS_OF], "both", max_depth=5, max_paths=2).length == 2
    same = shortest_paths(graph, cls("Bolt"), cls("Bolt"), max_depth=3, max_paths=2)
    assert not same.found and same.total == 0
    assert not shortest_paths(graph, cls("Bolt"), Node("class", "없는 노드"), max_depth=9, max_paths=2).found


def test_shortest_paths_are_identical_between_runs_and_sorted() -> None:
    graph = synthetic(("a", "x"), ("a", "y"), ("x", "z"), ("y", "z"), ("a", "w"), ("w", "z"))
    runs = [shortest_paths(graph, cls("a"), cls("z"), max_depth=4, max_paths=9) for _ in range(3)]
    assert runs[0].paths == runs[1].paths == runs[2].paths
    assert [[s.to.code for s in p] for p in runs[0].paths] == [["x", "z"], ["y", "z"], ["w", "z"]]  # 스키마 순서(뷰 밖 노드는 간선 등장 순서)


def test_shortest_paths_handle_cycles_and_pick_the_shortest_only() -> None:
    graph = synthetic(("a", "b"), ("b", "c"), ("c", "a"), ("c", "d"), ("a", "d"))
    found = shortest_paths(graph, cls("a"), cls("d"), max_depth=6, max_paths=9)
    assert found.length == 1 and found.total == 1 and len(found.paths[0]) == 1


def test_shortest_paths_node_limit_marks_truncated_and_can_miss_the_target() -> None:
    chain = [(f"n{i}", f"n{i + 1}") for i in range(9)]
    graph = synthetic(*chain)
    free = shortest_paths(graph, cls("n0"), cls("n9"), max_depth=20, max_paths=2)
    assert free.found and free.length == 9 and not free.node_limit_hit
    capped = shortest_paths(graph, cls("n0"), cls("n9"), max_depth=20, max_paths=2, max_nodes=4)
    assert not capped.found and capped.node_limit_hit and capped.truncated and capped.visited == 4
    wide = synthetic(("n0", "t"), ("n0", "x1"), ("n0", "x2"))
    reached = shortest_paths(wide, cls("n0"), cls("t"), max_depth=5, max_paths=2, max_nodes=2)
    assert reached.found and reached.node_limit_hit  # 닿았지만 상한 때문에 건너뛴 노드가 있어 더 짧은 길을 놓쳤을 수 있다고 표시한다


def test_shortest_paths_count_stays_exact_when_paths_explode() -> None:
    layers = [[f"l{i}_{j}" for j in range(3)] for i in range(6)]
    pairs = [("s", n) for n in layers[0]] + [(a, b) for lo, hi in zip(layers, layers[1:]) for a in lo for b in hi] + [(n, "t") for n in layers[-1]]
    found = shortest_paths(synthetic(*pairs), cls("s"), cls("t"), max_depth=9, max_paths=2)
    assert found.total == 3 ** 6 and len(found.paths) == 2 and found.length == 7


# ---------------------------------------------------------------- 확장 지점


FAKE_REL = RelationType("compatible_with", "호환 부품", "호환 부품", ("호환",))


def fake_compatibility(view: OntologySchemaView) -> Iterable[Edge]:
    """새 관계 정의가 스키마 뷰에 생겼다고 치고 클래스 둘을 잇는 가짜 추출기(없는 필드를 읽지 않는다: 뷰의 클래스 목록만 쓴다)."""
    codes = [c.code for c in view.classes if c.leaf]
    yield Edge(cls(codes[0]), FAKE_REL.code, cls(codes[-1]), (("tested", True),))


def test_a_new_extractor_and_one_catalog_line_make_the_relation_work_everywhere() -> None:
    catalog = {**RELATION_TYPES, FAKE_REL.code: FAKE_REL}
    graph = build_graph(real_view(), (*EDGE_EXTRACTORS, fake_compatibility), catalog)
    leaves = [c.code for c in real_view().classes if c.leaf]
    a, b = cls(leaves[0]), cls(leaves[-1])
    assert FAKE_REL.code in graph.relation_codes() and graph.relation_codes()[-1] == FAKE_REL.code
    found = neighbors(graph, a, [FAKE_REL.code], "out")
    assert [s.to for s in found] == [b] and graph.step_label(found[0]) == "호환 부품" and dict(found[0].edge.attrs) == {"tested": True}
    assert neighbors(graph, b, [FAKE_REL.code], "in")[0].to == a  # 역방향도 따라간다
    assert any(s.edge.rel == FAKE_REL.code for s in neighbors(graph, a))
    path = shortest_paths(graph, a, b, [FAKE_REL.code], "both", max_depth=2, max_paths=3)
    assert path.length == 1 and path.paths[0][0].edge.rel == FAKE_REL.code
    assert expand(graph, a, [FAKE_REL.code], "out", depth=2).nodes == [b]


def test_relation_missing_from_the_catalog_still_works_with_its_code_as_the_label() -> None:
    graph = build_graph(real_view(), (*EDGE_EXTRACTORS, fake_compatibility))  # 카탈로그 한 줄을 깜빡했을 때도 죽지 않는다
    step = neighbors(graph, cls([c.code for c in real_view().classes if c.leaf][0]), [FAKE_REL.code], "out")[0]
    assert graph.step_label(step) == FAKE_REL.code and graph.relation_codes()[-1] == FAKE_REL.code


# ---------------------------------------------------------------- 원칙 1


def branch_literals(path: str) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(node, (ast.Compare, ast.Dict, ast.Set, ast.List, ast.Tuple)):
            out.update(n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str))
    return out


def ontology_names(view: OntologySchemaView) -> set[str]:
    names = {c.code for c in view.classes} | {p.key for p in view.properties} | {c.code for c in view.concepts} | {r.rule_id for r in view.rules}
    names |= {c.label for c in view.classes} | {p.label for p in view.properties} | {c.pref_label for c in view.concepts}
    return {n for n in names if n}


def test_graph_module_does_not_name_ontology_instances() -> None:
    """비교·목록·사전에 적힌 문자열에 클래스·속성·개념·규칙의 코드나 이름이 없다(관계·노드 종류 이름만 있다, 원칙 1)."""
    literals = branch_literals(ontology_graph.__file__)
    assert literals
    for view in (real_view(), small_view(), compiled_view(REAL_ONTOLOGY)):
        found = {text for text in literals for n in ontology_names(view)
                 if re.search(rf"(?<![A-Za-z0-9_가-힣]){re.escape(n)}(?![A-Za-z0-9_가-힣])", text)}
        assert not found, f"ontology_graph가 {found}를 코드에 적었다"


def test_graph_module_stays_pure_and_import_bounded() -> None:
    tree = ast.parse(Path(ontology_graph.__file__).read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not {m for m in imported if m.startswith(("neo4j", "sqlalchemy", "registry.api", "registry.chat.skills", "yaml"))}
