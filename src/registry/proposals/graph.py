"""제안 관계 그래프(CR-010 G1~G12, 4.3절). 순수 함수 build_graph(record, basis, *, settings, history) -> BuiltGraph.

순서(4.3절)
1. 본문 = edited 또는 draft. 없으면 ProposalNotReady, 정규형 ProposalDraft로 읽지 못하면 ProposalBodyInvalid
2. check_with_virtual(본문, src=source_of(기준), current=기준, history, settings) → (현재 기준 검사, 가상 적용 또는 None).
   None이면 덮어 그리기 모드(G10): 기준 스냅샷 + 제안 본문으로 만든 읽기용 스냅샷(_overlay)으로 그리고 변경 목록은 비운다
3. N = draft_codes(본문), P = N ∩ codes_of(기준)(already_present), C = diff_compiled(기준, 가상)의 기존 코드 변경(changed)
4. 후보 노드(G4) → 상태·플래그(G7) → 등급 A·B → 접기(G5) → 상세(G12) → 검사 붙이기(G8)
5. 배치 칸(class_layout, 옆 차선 order) → 정렬(차선, order / 간선 id)

등급 B는 세 묶음뿐이다: 부모별 기존 형제, 체계별 기존 선택 가능 개념, 물려받은 일반 속성(참조 클래스 기준). 그 밖은 모두 A다.
참조 클래스 = 목표 클래스, 없으면 코드순 첫 새 리프. 정렬은 모두 코드순이라 입력 순서와 무관하다(G11).
노드 id는 draft.target_text(diff.Change.target·LintFinding.target과 같은 꼴, 같은 이스케이프)다(G6).
클래스·속성·개념 이름으로 분기하지 않는다. 상한은 settings.proposal_review, 변경 목록 상한은 ontology_versions.max_diff_changes.
neo4j·sqlalchemy·ontology.loader를 import하지 않는다(G15).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, get_args

from pydantic import ValidationError

from registry.config import Settings
from registry.contracts import (
    GraphEdgeKind, GraphEdgeView, GraphEffectiveProperty, GraphFinding, GraphFindingSeverity, GraphFindingSource,
    GraphLane, GraphNodeFlag, GraphNodeKind, GraphNodeView, GraphStatus, OntologyChangeView, ProposalGraphBasis,
    ProposalQuote,
)
from registry.ontology.compare import compare
from registry.ontology.compiled import (
    CompiledClass, CompiledConcept, CompiledOntology, CompiledProperty, EffectiveProperty, KeyProperty,
)
from registry.ontology.diff import Change, CodeHistory, codes_of, diff_compiled
from registry.ontology.terms import normalize_term
from registry.proposals.check import check_with_virtual, source_of
from registry.proposals.digest import content_digest
from registry.proposals.draft import ProposalDraft, ProposedClass, draft_codes, new_leaves, target_text
from registry.proposals.graph_types import BuiltGraph, ProposalBodyInvalid, ProposalNotReady
from registry.proposals.records import ProposalRecord

LANES: tuple[GraphLane, ...] = get_args(GraphLane)
FLAGS: tuple[GraphNodeFlag, ...] = get_args(GraphNodeFlag)
STATUS_RANK: Mapping[GraphStatus, int] = {"new": 0, "changed": 1, "existing": 2}  # 같은 깊이 개념의 순서(4.3절)
PREFIX = {"class": "Class", "property": "Property", "scheme": "Scheme", "concept": "Concept", "term": "Term"}
TERM_TARGET_KIND: Mapping[str, GraphNodeKind] = {"class": "class", "property": "property", "concept": "concept"}
SPECIAL_EDGE_KINDS: frozenset[GraphEdgeKind] = frozenset({"key_property", "distinguished_by"})  # changed가 되는 간선
MORE_PREFIX = "More"
DEFAULT_KEY_WEIGHT = 1.0  # 덮어 그리기에서 weight가 없는 핵심 속성(KeyPropertySpec 기본값과 같다). 판정에 쓰지 않는다
Layout = dict[str, tuple[int, float, int]]  # id -> (layer, slot, order)


# ---------------------------------------------------------------- 공개: 클래스 차선 칸 매기기(4.3절)


def ordered_children(existing: Iterable[str], new: Iterable[str], more: str | None) -> list[str]:
    """자식 순서: 기존 자식(코드순) → 새 자식(코드순) → more 노드(25 S6)."""
    return [*sorted(existing), *sorted(new), *([more] if more else [])]


def class_layout(roots: Sequence[str], children: Mapping[str, Sequence[str]]) -> Layout:
    """깊이 우선 전위 순서로 order·layer, 리프는 다음 정수 slot, 부모는 첫·끝 자식 slot의 가운데. roots·children은 이미 정렬된
    순서다(호출자가 코드순·ordered_children으로 정한다). 같은 layer의 slot은 엄격히 늘어난다. roots에서 닿지 않는 노드도
    roots 뒤에 코드순으로 루트처럼 방문해, 입력의 모든 노드(children의 키·값)에 칸이 있다."""
    out: Layout = {}
    next_slot = 0

    def visit(node: str, depth: int) -> None:
        nonlocal next_slot
        order = len(out)
        out[node] = (depth, 0.0, order)
        kids = [c for c in children.get(node, ()) if c not in out]
        if not kids:
            out[node] = (depth, float(next_slot), order)
            next_slot += 1
            return
        for kid in kids:
            visit(kid, depth + 1)
        out[node] = (depth, (out[kids[0]][1] + out[kids[-1]][1]) / 2, order)

    for root in roots:
        if root not in out:
            visit(root, 0)
    for node in sorted({*children, *(k for kids in children.values() for k in kids)}):
        if node not in out:  # 방어(B3-FIX-A D1): 루트에서 닿지 않는 노드(순환 등)도 코드순으로 루트처럼 둔다
            visit(node, 0)
    return out


# ---------------------------------------------------------------- 덮어 그리기 모드의 읽기용 스냅샷(G10)


def _label(ko: str | None, en: str | None) -> dict[str, str | None]:
    return {"ko": ko, "en": en}


def _overlay_class(code: str, c: ProposedClass, parent: CompiledClass | None, current: CompiledOntology,
                   draft: ProposalDraft) -> CompiledClass:
    """부모의 유효 속성 + 이 제안의 제약으로만 만든 클래스(유효 속성은 부분이다, effective_partial). 부모를 만들지 못했으면
    (모르는 부모·순환·자기 부모) parent도 None이라 path([code])와 같은 루트다(B3-FIX-A D1: 칸 매기기는 parent를 본다)."""
    declared: dict[str, dict[str, Any]] = dict(current.classes[code].declared) if code in current.classes else {}
    declared |= {r.prop: r.declared() for r in draft.constraints if r.class_code == code}
    props = dict(parent.properties) if parent else {}
    for prop, spec in declared.items():
        base = props.get(prop)
        props[prop] = EffectiveProperty(required=bool(spec.get("required", base.required if base else False)),
                                        min=base.min if base else None, max=base.max if base else None,
                                        severity=dict(base.severity) if base else {},
                                        fixed=spec.get("fixed", base.fixed if base else None))
    keys = [KeyProperty(prop=k.prop, blocking=k.blocking, weight=k.weight or DEFAULT_KEY_WEIGHT, tolerance=k.tolerance,
                        tolerance_type=k.tolerance_type) for k in c.key_properties]
    inherited = list(parent.distinguishing) if parent else []
    return CompiledClass(
        label=_label(c.label_ko, c.label_en), definition=c.definition, parent=c.parent if parent is not None else None,
        leaf=True,
        path=[*(parent.path if parent else []), code], family_root=code if keys else (parent.family_root if parent else None),
        properties=props, declared=declared, key_properties=keys or (list(parent.key_properties) if parent else []),
        distinguishing=[*inherited, *(d for d in c.distinguishing if d not in inherited)],
        own_distinguishing=list(c.distinguishing), sibling_markers=[], rules=[], terms=[])


def _overlay(current: CompiledOntology, draft: ProposalDraft) -> CompiledOntology:
    """기준 스냅샷 + 제안 본문. 해시·검증이 없는 읽기용이다(그리기만 한다). 부모를 따라 위에서부터 만들고, 모르는 부모나
    순환이면 그 클래스를 루트(parent None)로 둔다. 순환은 코드순으로 처음 들어간 클래스에서 따라가 되돌아온 자리에서 끊는다."""
    by_code = {c.code: c for c in draft.classes}
    classes: dict[str, CompiledClass] = {k: v for k, v in current.classes.items() if k not in by_code}

    def build(code: str, seen: frozenset[str]) -> CompiledClass | None:
        if code in classes:
            return classes[code]
        if code not in by_code or code in seen:
            return None
        c = by_code[code]
        classes[code] = _overlay_class(code, c, build(c.parent, seen | {code}), current, draft)
        return classes[code]

    for code in sorted(by_code):
        build(code, frozenset())
    parents = {c.parent for c in classes.values()}
    classes = {k: v.model_copy(update={"leaf": k not in parents}) if k in by_code else v for k, v in classes.items()}
    properties = dict(current.properties) | {p.key: CompiledProperty(
        label=_label(p.label_ko, p.label_en), datatype=p.datatype, canonical_unit=p.canonical_unit,
        assume_unit=False, scheme=p.scheme, pattern=None, value_patterns=[], terms=[]) for p in draft.properties}
    concepts = dict(current.concepts) | {k.code: CompiledConcept(
        scheme=k.scheme, pref_label=k.pref_label, broader=k.broader, selectable=True, is_none=False, terms=[])
        for k in draft.concepts}
    return current.model_copy(update={"classes": classes, "properties": properties, "concepts": concepts})


# ---------------------------------------------------------------- 노드·간선 작업 모형


@dataclass
class _Node:
    id: str
    kind: GraphNodeKind
    code: str
    label: str
    status: GraphStatus
    lane: GraphLane
    flags: set[GraphNodeFlag] = field(default_factory=set)
    grade_b: str | None = None  # 등급 B 묶음 id(= more 노드 id). None이면 등급 A
    definition: str | None = None
    datatype: Any = None
    canonical_unit: str | None = None
    scheme: str | None = None
    quote: ProposalQuote | None = None
    effective: list[GraphEffectiveProperty] | None = None
    effective_partial: bool = False
    findings: list[GraphFinding] = field(default_factory=list)


@dataclass(frozen=True)
class _Edge:
    kind: GraphEdgeKind
    source: str
    target: str
    required: bool | None = None
    blocking: bool | None = None

    @property
    def id(self) -> str:
        return f"{self.kind}:{self.source}->{self.target}"


def node_id(kind: str, code: str) -> str:
    return target_text(PREFIX[kind], code)


def more_id(parent_id: str, kind: GraphNodeKind) -> str:
    return f"{MORE_PREFIX}:{parent_id}:{kind}"


def _text_label(label: Mapping[str, str | None], code: str) -> str:
    return label.get("ko") or label.get("en") or code


def _quote(q: Any) -> ProposalQuote:
    return ProposalQuote(block_id=q.block_id, quote=q.quote)


# ---------------------------------------------------------------- 빌더


class _Builder:
    """후보 노드·간선을 모으고 상태·플래그·등급을 매긴다. 한 번 쓰고 버린다."""

    def __init__(self, draft: ProposalDraft, current: CompiledOntology, view: CompiledOntology,
                 changes: Sequence[Change], partial: bool) -> None:
        self.draft, self.current, self.view, self.partial = draft, current, view, partial
        self.new = draft_codes(draft) - codes_of(current)
        self.present = draft_codes(draft) & codes_of(current)
        self.changed = {(c.section, c.code) for c in changes if c.kind != "added" and c.code is not None}
        self.proposal_classes = sorted(c.code for c in draft.classes if c.code in view.classes)
        self.draft_classes = {c.code: c for c in draft.classes}
        self.referenced = self._referenced_props()
        self.ref = self._reference()
        self.nodes: dict[str, _Node] = {}
        self.edges: dict[str, _Edge] = {}
        self.terms_of: dict[str, list[str]] = {}  # 표기 노드 id -> 그 표기를 가진 제안 클래스(코드순)
        self.collisions: dict[str, set[str]] = {}  # 표기 노드 id -> 충돌 상대 노드 id

    # ------------------------------------------------------------ 상태

    def _reference(self) -> str | None:
        target = self.draft.target_class
        if target in self.view.classes and target in {c.code for c in self.draft.classes}:
            return target
        leaves = sorted(new_leaves(self.draft) & set(self.view.classes))
        return leaves[0] if leaves else None

    def status(self, kind: str, code: str) -> GraphStatus:
        section_codes = {"class": self.new.classes, "property": self.new.properties, "concept": self.new.concepts,
                         "scheme": self.new.schemes}
        if code in section_codes[kind]:
            return "new"
        return "changed" if (kind, code) in self.changed else "existing"

    def is_present(self, kind: str, code: str) -> bool:
        present = {"class": self.present.classes, "property": self.present.properties,
                   "concept": self.present.concepts}
        return code in present.get(kind, frozenset())

    # ------------------------------------------------------------ 후보(G4)

    def collect(self) -> None:
        for code in self.proposal_classes:
            self.add_class_path(code)
        for code in self.proposal_classes:
            self.add_siblings(code)
        for section, code in sorted(self.changed):
            if section == "class" and code in self.view.classes:
                self.add_class_path(code)
        self.add_properties()
        self.add_concepts()
        self.add_terms()
        self.add_schemes()
        self.mark_ancestors()

    def add_class(self, code: str) -> _Node:
        nid = node_id("class", code)
        if nid in self.nodes:
            return self.nodes[nid]
        cls = self.view.classes[code]
        node = _Node(id=nid, kind="class", code=code, label=_text_label(cls.label, code),
                     status=self.status("class", code), lane="class")
        if cls.family_root == code:
            node.flags.add("family_root")
        if cls.leaf:
            node.flags.add("leaf")
        if code == self.draft.target_class and code in self.draft_classes:
            node.flags.add("target")
        if self.is_present("class", code):
            node.flags.add("already_present")
        if code in self.draft_classes:
            node.definition = cls.definition
            node.quote = _quote(self.draft_classes[code].quote)
        self.nodes[nid] = node
        return node

    def add_class_path(self, code: str) -> None:
        for step in self.view.classes[code].path:
            if step in self.view.classes:
                self.add_class(step)

    def add_siblings(self, code: str) -> None:
        parent = self.view.classes[code].parent
        if parent is None or parent not in self.current.classes:
            return
        path_codes = {c for p in self.proposal_classes for c in self.view.classes[p].path}
        for other, cls in self.current.classes.items():
            if cls.parent == parent and other not in path_codes and other in self.view.classes:
                node = self.add_class(other)
                node.flags.add("sibling")
                if self._is_plain(node):
                    node.grade_b = more_id(node_id("class", parent), "class")

    def _is_plain(self, node: _Node) -> bool:
        """등급 B가 될 수 있는 기존 문맥인가(새·변경·이미 있음·목표·조상·충돌이 아니다)."""
        return node.status == "existing" and not node.flags & {"already_present", "target", "ancestor", "collision"}

    def mark_ancestors(self) -> None:
        """새 클래스·변경 클래스·충돌 상대의 경로는 등급 A다. 제안 클래스의 경로(자신 밖)에는 ancestor 플래그."""
        for code in self.proposal_classes:
            for step in self.view.classes[code].path[:-1]:
                if (nid := node_id("class", step)) in self.nodes:
                    self.nodes[nid].flags.add("ancestor")
        anchors = [n for n in self.nodes.values() if n.kind == "class" and n.grade_b is None]
        for node in anchors:
            for step in self.view.classes[node.code].path:
                if (nid := node_id("class", step)) in self.nodes:
                    self.nodes[nid].grade_b = None
        for node in self.nodes.values():
            if node.grade_b is not None and not self._is_plain(node):
                node.grade_b = None

    # ------------------------------------------------------------ 속성

    def _referenced_props(self) -> set[str]:
        """제안이 제약·핵심 속성·구분 속성으로 쓰는 속성(기존이면 reused)."""
        out = {r.prop for r in self.draft.constraints}
        for c in self.draft.classes:
            out |= {k.prop for k in c.key_properties} | set(c.distinguishing)
        return out

    def add_properties(self) -> None:
        wanted: set[str] = {p.key for p in self.draft.properties} | self.referenced
        for code in self.proposal_classes:
            wanted |= set(self.view.classes[code].properties)
        if self.ref is not None:
            ref = self.view.classes[self.ref]
            wanted |= set(ref.sibling_markers) | set(ref.distinguishing)
        wanted |= {code for section, code in self.changed if section == "property"}
        for key in sorted(wanted):
            if key in self.view.properties:
                self.add_property(key)

    def add_property(self, key: str) -> _Node:
        nid = node_id("property", key)
        if nid in self.nodes:
            return self.nodes[nid]
        spec = self.view.properties[key]
        node = _Node(id=nid, kind="property", code=key, label=_text_label(spec.label, key),
                     status=self.status("property", key), lane="property", datatype=spec.datatype,
                     canonical_unit=spec.canonical_unit, scheme=spec.scheme)
        node.flags |= self.property_flags(key)
        draft_prop = next((p for p in self.draft.properties if p.key == key), None)
        if draft_prop is not None:
            node.quote = _quote(draft_prop.quote)
        self.nodes[nid] = node
        if self._is_plain(node) and not node.flags & {"key", "blocking", "distinguishing", "sibling_marker", "reused"} \
                and draft_prop is None and self.ref is not None:
            node.grade_b = more_id(node_id("class", self.ref), "property")
        return node

    def property_flags(self, key: str) -> set[GraphNodeFlag]:
        flags: set[GraphNodeFlag] = set()
        if self.is_present("property", key):
            flags.add("already_present")
        if key in self.current.properties and key in self.referenced:
            flags.add("reused")
        if self.ref is None:
            return flags
        ref = self.view.classes[self.ref]
        for kp in ref.key_properties:
            if kp.prop == key:
                flags |= {"key", "blocking"} if kp.blocking else {"key"}
        if key in ref.distinguishing:
            flags.add("distinguishing")
        if key in ref.sibling_markers:
            flags.add("sibling_marker")
        if key in ref.properties and ref.properties[key].required:
            flags.add("required")
        return flags

    # ------------------------------------------------------------ 개념·체계

    def broader_chain(self, code: str) -> list[str]:
        """자신부터 위로(순환·모르는 상위에서 멈춘다)."""
        chain: list[str] = []
        while code in self.view.concepts and code not in chain:
            chain.append(code)
            code = self.view.concepts[code].broader or ""
        return chain

    def visible_schemes(self) -> set[str]:
        schemes = {n.scheme for n in self.nodes.values() if n.kind in ("property", "concept") and n.scheme}
        return schemes | {k.scheme for k in self.draft.concepts}

    def add_concepts(self) -> None:
        chains = {c for k in self.draft.concepts for c in self.broader_chain(k.code)}
        chains |= {c for section, code in self.changed if section == "concept" for c in self.broader_chain(code)}
        for code in sorted(chains):
            self.add_concept(code)
        schemes = self.visible_schemes()
        for code, concept in sorted(self.current.concepts.items()):
            if concept.scheme in schemes and concept.selectable and code in self.view.concepts:
                node = self.add_concept(code)
                if self._is_plain(node) and code not in chains:
                    node.grade_b = more_id(node_id("scheme", concept.scheme), "concept")

    def add_concept(self, code: str) -> _Node:
        nid = node_id("concept", code)
        if nid in self.nodes:
            return self.nodes[nid]
        concept = self.view.concepts[code]
        node = _Node(id=nid, kind="concept", code=code, label=concept.pref_label or code,
                     status=self.status("concept", code), lane="concept", scheme=concept.scheme)
        if concept.selectable:
            node.flags.add("selectable")
        if concept.is_none:
            node.flags.add("none_concept")
        if self.is_present("concept", code):
            node.flags.add("already_present")
        draft_concept = next((k for k in self.draft.concepts if k.code == code), None)
        if draft_concept is not None:
            node.quote = _quote(draft_concept.quote)
        self.nodes[nid] = node
        return node

    def add_schemes(self) -> None:
        for scheme in sorted(self.visible_schemes()):
            nid = node_id("scheme", scheme)
            if nid not in self.nodes:
                status: GraphStatus = "existing" if scheme in codes_of(self.current).schemes else "new"
                self.nodes[nid] = _Node(id=nid, kind="scheme", code=scheme, label=scheme, status=status, lane="concept")

    # ------------------------------------------------------------ 표기

    def class_terms(self, c: ProposedClass) -> dict[str, str]:
        """정규화 표기 -> 원문. 제안 표기 전부와, 코드·라벨 중 기존 대상과 충돌하는 것."""
        out: dict[str, str] = {}
        for text in c.terms:
            out.setdefault(normalize_term(text), text)
        for text in (c.code, c.label_ko, c.label_en):
            norm = normalize_term(text) if text else ""
            if norm and norm not in out and self.partners(norm, c.code):
                out[norm] = text or norm
        return out

    def partners(self, norm: str, code: str) -> list[tuple[str, str]]:
        entry = self.current.terms.get(norm)
        if entry is None:
            return []
        return sorted((t.type, t.code) for t in entry.targets if (t.type, t.code) != ("class", code))

    def add_terms(self) -> None:
        for c in sorted(self.draft.classes, key=lambda x: x.code):
            if c.code not in self.view.classes:
                continue
            for norm, text in sorted(self.class_terms(c).items()):
                self.add_term(norm, text, c.code)

    def add_term(self, norm: str, text: str, owner: str) -> None:
        nid = node_id("term", norm)
        node = self.nodes.get(nid)
        if node is None:
            entry = self.current.terms.get(norm)
            own = entry is not None and any((t.type, t.code) == ("class", owner) for t in entry.targets)
            node = _Node(id=nid, kind="term", code=norm, label=text, status="existing" if own else "new", lane="term")
            self.nodes[nid] = node
        else:
            node.flags.add("collision")  # 같은 정규화 표기를 이 제안의 두 클래스가 쓴다
        self.terms_of.setdefault(nid, []).append(owner)
        for kind, code in self.partners(norm, owner):
            partner = self.add_partner(kind, code)
            if partner is not None:
                node.flags.add("collision")
                partner.flags.add("collision")
                partner.grade_b = None
                self.collisions.setdefault(nid, set()).add(partner.id)

    def add_partner(self, kind: str, code: str) -> _Node | None:
        if kind == "class" and code in self.view.classes:
            self.add_class_path(code)
            return self.nodes[node_id("class", code)]
        if kind == "property" and code in self.view.properties:
            return self.add_property(code)
        if kind == "concept" and code in self.view.concepts:
            return self.add_concept(code)
        return None

    # ------------------------------------------------------------ 간선

    def edge(self, kind: GraphEdgeKind, source: str, target: str, *, required: bool | None = None,
             blocking: bool | None = None) -> None:
        if source in self.nodes and target in self.nodes:
            e = _Edge(kind, source, target, required, blocking)
            self.edges.setdefault(e.id, e)

    def collect_edges(self) -> None:
        classes = [n.code for n in self.nodes.values() if n.kind == "class"]
        for code in classes:
            cls = self.view.classes[code]
            if cls.parent is not None:
                self.edge("subclass_of", node_id("class", code), node_id("class", cls.parent))
            for prop in cls.own_distinguishing:
                self.edge("distinguished_by", node_id("class", code), node_id("property", prop))
        self.declares_edges()
        self.key_edges()
        for n in [n for n in self.nodes.values() if n.kind in ("property", "concept") and n.scheme]:
            self.edge("uses_scheme" if n.kind == "property" else "in_scheme", n.id, node_id("scheme", n.scheme or ""))
        for n in [n for n in self.nodes.values() if n.kind == "concept"]:
            broader = self.view.concepts[n.code].broader
            if broader:
                self.edge("broader", n.id, node_id("concept", broader))
        for term, owners in self.terms_of.items():
            for owner in owners:
                self.edge("labels", term, node_id("class", owner))
            for partner in sorted(self.collisions.get(term, ())):
                self.edge("collides_with", term, partner)

    def declares_edges(self) -> None:
        on_path = sorted({c for p in self.proposal_classes for c in self.view.classes[p].path if c in self.view.classes})
        for code in on_path:
            for prop, spec in sorted(self.view.classes[code].declared.items()):
                self.edge("declares", node_id("class", code), node_id("property", prop), required=spec.get("required"))
        for r in self.draft.constraints:
            self.edge("declares", node_id("class", r.class_code), node_id("property", r.prop), required=r.required)

    def key_edges(self) -> None:
        roots = sorted({self.view.classes[p].family_root for p in self.proposal_classes} - {None})
        for root in roots:
            if root in self.view.classes:
                for kp in self.view.classes[root].key_properties:
                    self.edge("key_property", node_id("class", root), node_id("property", kp.prop), blocking=kp.blocking)

    def new_constraints(self) -> set[str]:
        return {_Edge("declares", node_id("class", r.class_code), node_id("property", r.prop)).id
                for r in self.draft.constraints}

    def edge_status(self, e: _Edge, new_constraints: set[str]) -> GraphStatus:
        ends = (self.nodes[e.source].status, self.nodes[e.target].status)
        if "new" in ends or e.id in new_constraints:
            return "new"
        if e.kind in SPECIAL_EDGE_KINDS and "changed" in ends:
            return "changed"
        return "existing"


# ---------------------------------------------------------------- 접기(G5)


@dataclass
class _Folded:
    visible: set[str]
    hidden: dict[str, list[str]]  # more 노드 id -> 접힌 노드 id(코드순)
    truncated: bool


def _incident(edges: Iterable[_Edge]) -> dict[str, list[_Edge]]:
    out: dict[str, list[_Edge]] = {}
    for e in edges:
        out.setdefault(e.source, []).append(e)
        out.setdefault(e.target, []).append(e)
    return out


def fold(nodes: Mapping[str, _Node], edges: Mapping[str, _Edge], caps: Mapping[GraphNodeKind, int], *,
         max_nodes: int, max_edges: int) -> _Folded:
    """묶음마다 설정 상한까지 남기고(코드순 앞) 나머지를 more로. 그래도 상한을 넘으면 남은 B가 가장 많은 묶음(동률은 묶음
    id순)에서 코드순 뒤 하나씩 more로. 남은 B가 없으면 truncated. 등급 A는 접지 않는다."""
    groups: dict[str, list[str]] = {}
    for n in sorted(nodes.values(), key=lambda n: n.code):
        if n.grade_b is not None:
            groups.setdefault(n.grade_b, []).append(n.id)
    visible, hidden = set(nodes), {g: [] for g in groups}
    incident = _incident(edges.values())
    edge_count = len(edges)

    def hide(group: str, nid: str) -> None:
        nonlocal edge_count
        edge_count -= sum(1 for e in incident.get(nid, ()) if e.source in visible and e.target in visible)
        visible.discard(nid)
        groups[group].remove(nid)
        hidden[group].insert(0, nid)

    for group, members in groups.items():
        cap = caps.get(nodes[members[0]].kind)
        if cap is not None:
            for nid in reversed(members[cap:]):  # 코드순 뒤부터 접어 more의 목록이 코드순으로 남는다
                hide(group, nid)
    truncated = False
    while len(visible) + sum(1 for h in hidden.values() if h) > max_nodes or edge_count > max_edges:
        remaining = [g for g in sorted(groups) if groups[g]]
        if not remaining:
            truncated = True
            break
        group = max(remaining, key=lambda g: len(groups[g]))  # max는 동률이면 앞(묶음 id순)을 고른다
        hide(group, groups[group][-1])
    return _Folded(visible=visible, hidden={g: h for g, h in hidden.items() if h}, truncated=truncated)


# ---------------------------------------------------------------- 상세(G12)·검사(G8)


def _depth(view: CompiledOntology, cls: CompiledClass, prop: str) -> tuple[int, str]:
    """(선언한 클래스의 경로 깊이, 그 클래스). 원본에 적은 가장 가까운 클래스(자신 포함)."""
    for depth in range(len(cls.path) - 1, -1, -1):
        code = cls.path[depth]
        if code in view.classes and prop in view.classes[code].declared:
            return depth, code
    return len(cls.path) - 1, cls.path[-1] if cls.path else ""


def property_order(view: CompiledOntology, cls: CompiledClass) -> list[str]:
    """핵심 속성(핵심 속성 순서) → 나머지 유효 속성(선언한 클래스의 깊이, 코드)."""
    keys = [kp.prop for kp in cls.key_properties if kp.prop in cls.properties]
    rest = sorted((p for p in cls.properties if p not in keys), key=lambda p: (_depth(view, cls, p)[0], p))
    return [*keys, *rest]


def effective_rows(b: _Builder, code: str) -> list[GraphEffectiveProperty]:
    view = b.view
    cls = view.classes[code]
    keys = {kp.prop: kp.blocking for kp in cls.key_properties}
    rows = []
    for prop in property_order(view, cls):
        eff = cls.properties[prop]
        spec = view.properties.get(prop)
        rows.append(GraphEffectiveProperty(
            prop=prop, label=_text_label(spec.label, prop) if spec else prop, required=eff.required, min=eff.min,
            max=eff.max, declared_at=_depth(view, cls, prop)[1], key=prop in keys, blocking=keys.get(prop, False),
            distinguishing=prop in cls.distinguishing, status=b.status("property", prop), fixed=eff.fixed))
    return rows


def _findings(items: Iterable[Mapping[str, Any]], severity: GraphFindingSeverity, source: GraphFindingSource
              ) -> list[GraphFinding]:
    return [GraphFinding(source=source, severity=severity, code=str(i["code"]), target=i.get("target"),
                         message=str(i["message"])) for i in items]


def connect_findings(check: Mapping[str, Any], stored: Mapping[str, Any] | None) -> list[GraphFinding]:
    """현재 기준 검사(check_basis) 전부 + 저장된 검사 중 같은 (code, target, message)가 ①에 없는 것(check_base)."""
    basis = [*_findings(check["errors"], "error", "check_basis"), *_findings(check["warnings"], "warning", "check_basis")]
    seen = {(f.code, f.target, f.message) for f in basis}
    stored = stored or {}
    base = [*_findings(stored.get("errors", []), "error", "check_base"),
            *_findings(stored.get("warnings", []), "warning", "check_base")]
    return [*basis, *(f for f in base if (f.code, f.target, f.message) not in seen)]


def change_view(change: Change) -> OntologyChangeView:
    """api.ontology_views.change_view와 같다(테스트로 고정). proposals는 api를 import하지 않으므로 여기 둔다."""
    def dump(value: Any) -> str:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    return OntologyChangeView(
        section=change.section, code=change.code, field=change.field, kind=change.kind,  # type: ignore[arg-type]
        level=change.level, target=change.target,  # type: ignore[arg-type]
        before_json=dump(change.before) if change.before_present else None,
        after_json=dump(change.after) if change.after_present else None)


# ---------------------------------------------------------------- 배치(G11)


def _class_positions(b: _Builder, folded: _Folded) -> Layout:
    visible = [b.nodes[i] for i in sorted(folded.visible) if b.nodes[i].kind == "class"]
    ids = {n.id for n in visible}
    existing: dict[str, list[str]] = {}
    new: dict[str, list[str]] = {}
    roots = []
    for n in visible:
        parent = b.view.classes[n.code].parent
        pid = node_id("class", parent) if parent else None
        if pid is None or pid not in ids:
            roots.append(n.id)
        else:
            (existing if n.code in b.current.classes else new).setdefault(pid, []).append(n.id)
    children = {pid: ordered_children(existing.get(pid, ()), new.get(pid, ()),
                                      more_id(pid, "class") if more_id(pid, "class") in folded.hidden else None)
                for pid in ids}
    return class_layout(sorted(roots), children)


def _property_positions(b: _Builder, folded: _Folded) -> list[str]:
    visible = {b.nodes[i].code for i in folded.visible if b.nodes[i].kind == "property"}
    order: list[str] = []

    def take(codes: Iterable[str]) -> None:
        order.extend(c for c in codes if c in visible and c not in order)

    anchors = ([b.ref] if b.ref else []) + [c for c in b.proposal_classes if c != b.ref]
    for code in anchors:
        take(property_order(b.view, b.view.classes[code]))
    take(sorted(p.key for p in b.draft.properties))
    take(sorted(visible))
    ids = [node_id("property", c) for c in order]
    if b.ref is not None and (more := more_id(node_id("class", b.ref), "property")) in folded.hidden:
        ids.append(more)
    return ids


def _concept_positions(b: _Builder, folded: _Folded) -> list[str]:
    nodes = [b.nodes[i] for i in folded.visible if b.nodes[i].kind in ("scheme", "concept")]
    ids: list[str] = []
    for scheme in sorted(n.code for n in nodes if n.kind == "scheme"):
        sid = node_id("scheme", scheme)
        members = [n for n in nodes if n.kind == "concept" and n.scheme == scheme]
        members.sort(key=lambda n: (len(b.broader_chain(n.code)), STATUS_RANK[n.status], n.code))
        ids += [sid, *(n.id for n in members)]
        if (more := more_id(sid, "concept")) in folded.hidden:
            ids.append(more)
    return ids


def _term_positions(b: _Builder, folded: _Folded) -> list[str]:
    ids: list[str] = []
    for code in sorted(b.draft_classes):
        terms = sorted(t for t, owners in b.terms_of.items() if code in owners and t in folded.visible)
        ids += [t for t in terms if t not in ids]
    return ids


# ---------------------------------------------------------------- 조립


def _more_node(b: _Builder, mid: str, hidden: Sequence[str]) -> _Node:
    first = b.nodes[hidden[0]]
    lane = "class" if first.kind == "class" else first.lane
    return _Node(id=mid, kind="more", code=mid.split(":", 1)[1], label=f"외 {len(hidden)}개", status="existing",
                 lane=lane)


def _view(n: _Node, position: tuple[int | None, float | None, int], hidden_count: int | None) -> GraphNodeView:
    layer, slot, order = position
    return GraphNodeView(
        id=n.id, kind=n.kind, code=n.code, label=n.label, status=n.status, lane=n.lane, layer=layer, slot=slot,
        order=order, flags=[f for f in FLAGS if f in n.flags], definition=n.definition, datatype=n.datatype,
        canonical_unit=n.canonical_unit, scheme=n.scheme, quote=n.quote, hidden_count=hidden_count,
        effective=n.effective, effective_partial=n.effective_partial, findings=n.findings)


def _positions(b: _Builder, folded: _Folded) -> dict[str, tuple[int | None, float | None, int]]:
    out: dict[str, tuple[int | None, float | None, int]] = dict(_class_positions(b, folded).items())
    for ids in (_property_positions(b, folded), _concept_positions(b, folded), _term_positions(b, folded)):
        out |= {nid: (None, None, i) for i, nid in enumerate(ids)}
    return out


def _attach(b: _Builder, folded: _Folded, findings: Sequence[GraphFinding]) -> list[GraphFinding]:
    head = []
    for f in findings:
        if f.target is not None and f.target in folded.visible:
            b.nodes[f.target].findings.append(f)
        else:
            head.append(f)
    return head


def _details(b: _Builder) -> None:
    for code in sorted(set(b.draft_classes) & set(b.view.classes)):
        node = b.nodes.get(node_id("class", code))
        if node is not None:
            node.effective = effective_rows(b, code)
            node.effective_partial = b.partial


def _assemble(b: _Builder, folded: _Folded) -> tuple[list[GraphNodeView], list[GraphEdgeView]]:
    for mid, hidden in folded.hidden.items():
        b.nodes[mid] = _more_node(b, mid, hidden)
    positions = _positions(b, folded)
    shown = [*folded.visible, *folded.hidden]
    views = [_view(b.nodes[i], positions[i], len(folded.hidden[i]) if i in folded.hidden else None) for i in shown]
    views.sort(key=lambda v: (LANES.index(v.lane), v.order))
    new_constraints = b.new_constraints()
    edges = [GraphEdgeView(id=e.id, kind=e.kind, source=e.source, target=e.target,
                           status=b.edge_status(e, new_constraints), required=e.required if e.kind == "declares" else None,
                           blocking=e.blocking if e.kind == "key_property" else None)
             for e in b.edges.values() if e.source in folded.visible and e.target in folded.visible]
    return views, sorted(edges, key=lambda e: e.id)


def build_graph(record: ProposalRecord, basis: CompiledOntology, *, settings: Settings,
                history: CodeHistory) -> BuiltGraph:
    """basis = 현재 버전 스냅샷(G2), history = OntologyHistory.codes_ever(). 제안 상태에 기대지 않는다(G1)."""
    body = record.edited or record.draft
    if not body:
        raise ProposalNotReady(record.proposal_id, record.status)
    try:
        draft = ProposalDraft.model_validate(body)
    except ValidationError as exc:  # 저장된 데이터의 문제만 도메인 예외로(B3-FIX-A R1). 그 밖의 ValidationError는 결함이다
        raise ProposalBodyInvalid(record.proposal_id, exc.error_count()) from exc
    check, virtual = check_with_virtual(draft, src=source_of(basis), current=basis, history=history, settings=settings)
    diff = diff_compiled(basis, virtual).changes if virtual is not None else []
    b = _Builder(draft, basis, virtual if virtual is not None else _overlay(basis, draft), diff, virtual is None)
    b.collect()
    b.collect_edges()
    cfg = settings.proposal_review
    folded = fold(b.nodes, b.edges, {"class": cfg.max_siblings, "concept": cfg.max_concepts_per_scheme},
                  max_nodes=cfg.max_nodes, max_edges=cfg.max_edges)
    _details(b)
    head = _attach(b, folded, connect_findings(check.model_dump(mode="json"), record.check_result))
    nodes, edges = _assemble(b, folded)
    result = compare(basis, virtual, max_changes=settings.ontology_versions.max_diff_changes) if virtual else None
    return BuiltGraph(
        content_digest=content_digest(record),
        basis=ProposalGraphBasis(base_version=record.base_version, basis_version=basis.version,
                                 stale=basis.version != record.base_version, virtual_compiled=virtual is not None,
                                 check_ok=not check.errors, required_bump=result.required_bump if result else None),
        nodes=tuple(nodes), edges=tuple(edges), truncated=folded.truncated, findings=tuple(head),
        changes=tuple(change_view(c) for c in result.changes) if result else (),
        total_changes=result.total_changes if result else 0,
        changes_truncated=result.truncated if result else False)
