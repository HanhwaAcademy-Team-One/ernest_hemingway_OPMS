"""온톨로지 관계 추적 스킬 ontology_relations(챗봇 KAN-118): 관계를 따라가며 연결을 찾는다.

- 이웃 모드(end 없음): start에서 depth단계까지 관계 종류별로 묶어 보여 준다. 경로 모드(end 있음): 두 항목 사이 최단 경로를 관계 이름을 붙인 한 줄 사슬로 설명한다.
- 그래프는 읽기 통로의 ontology_schema(버전) 한 번으로 만든다(ontology_graph.build_graph). YAML·Neo4j를 직접 읽지 않고(원칙 2·12),
  클래스·속성·개념 이름으로 분기하지 않는다(원칙 1): 입력 용어는 ontology_search의 색인 도우미로 스키마의 코드·이름·별칭과 맞춰 볼 뿐이다.
- 관계 종류는 ontology_graph.RELATION_TYPES가 정한다. 새 관계가 스키마 뷰에 생기면 추출기와 카탈로그 한 줄만 더하면 이 스킬의 입력 설명·거르기·설명이 따라온다.
- 인스턴스 연결(선택): 끝 항목이 개념이면 그 값을 쓰는 등록 부품 수·예시 품번(search_parts, 같음 조건), 클래스면 등록 부품 수(classes)를 덧붙인다.
  조회가 실패하면 그 사실만 빼고 PARTIAL_FAILURE 경고를 낸다. 쓰는 읽기 함수는 ontology_schema·classes·search_parts뿐이다.
- 온톨로지 제안의 문장은 다루지 않는다(원칙 16). 반영된 현재 스키마만 본다.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from registry.chat import form
from registry.chat.errors import ChatSourceError
from registry.chat.korean import particle
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, flatten_classes
from registry.chat.skills.formtools import compact
from registry.chat.skills.links import button_only
from registry.chat.skills.ontology_graph import (
    NODE_KIND_LABELS, NODE_KINDS, RELATION_TYPE_LIST, Direction, Expansion, Node, NodeKind, PathSearch,
    RelationFilter, RelationGraph, RelationType, Step, build_graph, expand, shortest_paths,
)
from registry.chat.skills.ontology_search import (
    MATCH_LABELS, NONE_TEXT, VIA_CODE, Probe, find_hits, joined, key_rank, make_probe, name_code, topmost, users_of,
)
from registry.chat.skills.registry import TRUNCATED_MESSAGE
from registry.contracts import (
    CHAT_ID_MAX, SEARCH_SCHEMA_MAX_PAGE_SIZE, ChatScalar, ChatWarning, EqualsCriterionIn, OntologySchemaView, PartSearchIn, PartSearchPage,
)
from registry.ontology.terms import normalize_term

log = logging.getLogger(__name__)

TERM_MAX_CHARS = CHAT_ID_MAX  # 용어 길이 상한(1~64자. ontology_search와 같다)
NEIGHBOR_DEPTH_DEFAULT = 2  # 이웃 모드에서 깊이를 주지 않았을 때 따라가는 단계 수(설정 상한 안에서)
RELATIONS_MAX = len(RELATION_TYPE_LIST)  # 관계 거르기에 줄 수 있는 용어 수 상한(관계 종류 수만큼)
CODE_ONLY_KINDS: tuple[NodeKind, ...] = ("scheme", "rule")  # 이름 없이 코드로만 맞추는 종류: 다른 종류와 같은 순위로 겹치면 뒤로 민다
SEARCH_KINDS: tuple[NodeKind, ...] = ("class", "property", "concept")  # ontology_search의 색인 도우미(find_hits)가 맞추는 종류
PARTIAL_MESSAGE = "등록 부품 조회에 실패해 부품 정보는 빠졌어요."
BOTH: Direction = "both"
RELATION_HELP = "·".join(t.out_label for t in RELATION_TYPE_LIST)  # 카탈로그가 늘면 입력 설명(계획 프롬프트)도 따라 늘어난다

# 간선 값(attrs)을 말하는 문구. 키는 간선에 붙는 값의 이름이고 모르는 키는 '키=값'으로 낸다
ATTR_FLAG_LABELS: Mapping[str, tuple[str, str]] = {"required": ("필수", "선택"), "blocking": ("블로킹", "블로킹 아님")}
ATTR_VALUE_LABELS: Mapping[str, str] = {"min": "최소", "max": "최대", "weight": "가중치", "fixed": "고정 값"}
TRAILING_NOTE = re.compile(r"\([^)]*\)\s*$")  # 이름 끝의 괄호 설명
RelationText = Annotated[str, Field(min_length=1, max_length=TERM_MAX_CHARS)]


class OntologyRelationsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: str = Field(min_length=1, max_length=TERM_MAX_CHARS,
                       description="출발 용어 하나. 클래스·속성·개념의 코드·한국어 이름·영문 이름·별칭(예 SUS304, 스테인리스, 볼트, 재질). 문장 전체가 아니라 핵심 용어만.")
    end: str | None = Field(default=None, min_length=1, max_length=TERM_MAX_CHARS,
                            description="도착 용어 하나. 주면 start와 end 사이 연결 경로를 찾는다(경로 모드). 생략하면 start의 이웃을 관계 종류별로 보여 준다.")
    relations: list[RelationText] | None = Field(
        default=None, min_length=1, max_length=RELATIONS_MAX,
        description=f"따라갈 관계 종류로 거른다(코드 또는 한국어 이름·동의어). 가능한 관계: {RELATION_HELP}. 생략하면 모든 관계.")
    direction: Direction = Field(default=BOTH, description="out: start에서 나가는 관계만(예 상위), in: start로 들어오는 관계만(예 하위·쓰는 쪽), both: 양쪽(기본).")
    depth: int | None = Field(default=None, ge=1, description="따라갈 단계 수. 생략하면 이웃 모드는 2단계, 경로 모드는 설정 상한까지. 설정 상한을 넘으면 상한으로 줄인다.")
    start_kind: NodeKind | None = Field(default=None, description="start가 여러 종류에 걸치면 종류를 지정한다: class·property·concept·scheme(개념 체계)·rule.")
    end_kind: NodeKind | None = Field(default=None, description="end가 여러 종류에 걸치면 종류를 지정한다.")
    version: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX, description="온톨로지 버전(예 0.4.0). 생략하면 현재 버전.")


# ---------------------------------------------------------------- 용어 해석


@dataclass(frozen=True)
class Candidate:
    """용어와 맞는 노드 하나. tier는 (일치 순위, 코드 전용 종류면 1)이고 작을수록 먼저다."""

    node: Node
    rank: int
    via: str
    matched: str

    @property
    def tier(self) -> tuple[int, int]:
        return (self.rank, int(self.node.kind in CODE_ONLY_KINDS))


def find_candidates(view: OntologySchemaView, graph: RelationGraph, text: str, kind: NodeKind | None) -> list[Candidate]:
    """용어와 맞는 노드를 가장 잘 맞는 층(정확 일치 > 부분 일치, 이름 있는 종류 > 코드 전용 종류)만 순서대로 낸다. 없으면 빈 목록."""
    probe = make_probe(text)
    wanted = [k for k in NODE_KINDS if kind is None or k == kind]
    found = [Candidate(Node(h.kind, h.code), h.rank, h.via, h.matched)
             for h in find_hits(view, probe, [k for k in SEARCH_KINDS if k in wanted])]
    found += _code_candidates(graph, probe, [k for k in CODE_ONLY_KINDS if k in wanted])
    if not found:
        return []
    found.sort(key=lambda c: (c.tier, NODE_KINDS.index(c.node.kind), graph.order.get(c.node, 0)))
    best = found[0].tier
    return [c for c in found if c.tier == best]


def _code_candidates(graph: RelationGraph, probe: Probe, kinds: Sequence[NodeKind]) -> list[Candidate]:
    out: list[Candidate] = []
    for node in graph.labels:
        if node.kind in kinds and (rank := key_rank(probe, node.code)) is not None:
            out.append(Candidate(node, rank, VIA_CODE, node.code))
    return out


def resolve_relations(catalog: Mapping[str, RelationType], texts: Sequence[str]) -> tuple[dict[str, set[str]], list[str]]:
    """관계 거르기 용어 -> (관계 코드 -> 말에서 정해진 방향 집합, 알 수 없는 용어). 정규화한 정확 일치만 본다.

    코드·동의어는 양방향, out_label·out_synonyms는 out, in_label·in_synonyms는 in이다.
    """
    chosen: dict[str, set[str]] = {}
    unknown: list[str] = []
    for text in texts:
        norm = normalize_term(text) or text.casefold()
        hit = False
        for rel in catalog.values():
            sides = _sides(rel, norm)
            if sides:
                chosen.setdefault(rel.code, set()).update(sides)
                hit = True
        if not hit:
            unknown.append(text)
    return chosen, unknown


def _sides(rel: RelationType, norm: str) -> set[str]:
    """이 관계 종류의 이름들 중 norm과 같은 것이 가리키는 방향들."""
    sides: set[str] = set()
    for names, side in (((rel.code, *rel.synonyms), BOTH), ((rel.out_label, *rel.out_synonyms), "out"), ((rel.in_label, *rel.in_synonyms), "in")):
        if any(normalize_term(n) == norm for n in names):
            sides.add(side)
    return sides


def relation_filter(chosen: Mapping[str, set[str]], direction: Direction) -> dict[str, Direction]:
    """말에서 정해진 방향과 direction 인자의 교집합. 인자가 both면 말이 정한 방향(양쪽이면 both)을 쓰고,
    말과 인자가 서로 어긋나는 관계(예: 하위 개념인데 나가는 방향만)는 뺀다."""
    out: dict[str, Direction] = {}
    for rel, sides in chosen.items():
        if BOTH in sides or {"out", "in"} <= sides:
            out[rel] = direction
        elif direction in (BOTH, *sides):
            out[rel] = "out" if sides == {"out"} else "in"
    return out


# ---------------------------------------------------------------- 이름 붙이기


def short_name(graph: RelationGraph, node: Node) -> str:
    """문장 속 짧은 이름: 이름 있는 종류는 이름, 체계·규칙은 코드."""
    return graph.label(node)


def topic(name: str) -> str:
    """'이름은/는'. 끝에 붙은 괄호 설명은 빼고 받침을 본다(예: '이름(설명)' -> '이름(설명)는')."""
    base = TRAILING_NOTE.sub("", name) or name
    return name + particle(base, "은", "는")


def node_text(graph: RelationGraph, node: Node) -> str:
    """항목 하나의 표기: '이름 (코드)', 체계는 '코드 체계', 규칙은 '코드 규칙'."""
    if node.kind == "scheme":
        return f"{node.code} 체계"
    if node.kind == "rule":
        return f"{node.code} 규칙"
    return name_code(graph.label(node), node.code)


def kind_text(node: Node) -> str:
    return NODE_KIND_LABELS.get(node.kind, node.kind)


def item_text(graph: RelationGraph, node: Node) -> str:
    """'종류 표기'. 체계·규칙은 표기에 종류가 이미 들어 있어 그대로 낸다."""
    text = node_text(graph, node)
    return text if node.kind in CODE_ONLY_KINDS else f"{kind_text(node)} {text}"


def attr_text(attrs: Sequence[tuple[str, ChatScalar]]) -> str:
    """간선 값 -> '필수, 최소 3.0'. 값이 없으면 빈 문자열."""
    parts: list[str] = []
    for key, value in attrs:
        if key in ATTR_FLAG_LABELS and isinstance(value, bool):
            parts.append(ATTR_FLAG_LABELS[key][0 if value else 1])
        elif key in ATTR_VALUE_LABELS and value is not None:
            parts.append(f"{ATTR_VALUE_LABELS[key]} {value}")
        elif value is not None:
            parts.append(f"{key}={value}")
    return ", ".join(parts)


def chain_text(graph: RelationGraph, start: Node, path: Sequence[Step]) -> str:
    """경로 한 줄: 'A → (관계) → B → (관계) → C'."""
    parts = [node_text(graph, start)]
    for step in path:
        parts.append(f"({graph.step_label(step)})")
        parts.append(node_text(graph, step.to))
    return " → ".join(parts)


# ---------------------------------------------------------------- 스킬


class OntologyRelationsSkill(ReadSkill[OntologyRelationsArgs]):
    what = "온톨로지 관계"
    spec = SkillSpec(
        skill_id="ontology_relations",
        description="온톨로지의 관계를 따라가며 연결을 찾는다. 두 용어(start·end)를 주면 둘이 어떻게 이어지는지 최단 경로로, 용어 하나(start)만 주면 "
                    "여러 단계까지 관계 종류별(상위·하위 클래스·개념, 개념 체계, 속성, 핵심·구분 속성, 규칙)로 이어진 항목과 그 값을 쓰는 등록 부품을 알려 준다. "
                    "'SUS304와 볼트는 어떻게 연결돼', '재질은 어디에 쓰여', '이 개념이 이어지는 곳'처럼 연결·관계·영향·쓰임을 묻는 질문에 쓴다. "
                    "용어의 뜻은 ontology_search, 클래스 하나의 규칙은 ontology_rules를 쓴다.",
        suggestion="SUS304와 볼트는 어떻게 연결돼?", input_schema=OntologyRelationsArgs, data_kinds=("ontology", "part_master"))

    def read(self, args: OntologyRelationsArgs, ctx: SkillContext) -> SkillResult:
        return button_only(self._read(args, ctx))  # 규칙·용어·관계 한 건은 스키마 화면이 그대로 보이지 못한다: 버튼만(KAN-130 S11)

    def _read(self, args: OntologyRelationsArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "ontology", "ontology_relations", "온톨로지 관계")
        view = ctx.source.ontology_schema(args.version)
        if view is None:
            which = f"버전 '{args.version}'" if args.version else "현재 버전"
            return draft.finish("empty", f"온톨로지 {which}의 스키마를 찾지 못했어요. '온톨로지 버전 목록 알려줘'로 기록된 버전을 확인할 수 있어요.")
        draft.ref("ontology_version", view.version)
        draft.link("ontology_version", f"스키마 {view.version} 화면 열기", view.version)
        graph = build_graph(view)
        picked = _pick_relations(graph, args.relations, args.direction)
        if isinstance(picked, str):
            return draft.finish("empty", picked)
        run = _Run(draft, ctx, view, graph, args, picked)
        return run.go()


def _pick_relations(graph: RelationGraph, texts: Sequence[str] | None, direction: Direction) -> RelationFilter | str:
    """관계 거르기 인자 -> 따라갈 관계(코드·방향). 알 수 없는 용어가 있으면 쓸 수 있는 관계를 알리는 문장."""
    if texts is None:
        return None
    chosen, unknown = resolve_relations(graph.catalog, texts)
    if unknown:
        names = ", ".join(f"{t.out_label}/{t.in_label}" for t in graph.catalog.values() if t.code in graph.relation_codes())
        return (f"관계 종류 {', '.join(repr(u) for u in unknown)}을(를) 알지 못해요. 이 스키마에서 쓸 수 있는 관계는 {names}예요. "
                "관계 이름을 줄이거나 빼고 다시 물어보세요.")
    return relation_filter(chosen, direction)


@dataclass(frozen=True)
class _Ends:
    """해석한 시작·끝."""

    start: Node
    end: Node | None


class _Run:
    """스킬 한 번의 실행. 용어 해석 -> 이웃 확장 또는 경로 탐색 -> facts·tables."""

    def __init__(self, draft: Draft, ctx: SkillContext, view: OntologySchemaView, graph: RelationGraph, args: OntologyRelationsArgs,
                 relations: RelationFilter) -> None:
        self.draft, self.ctx, self.view, self.graph, self.args, self.relations = draft, ctx, view, graph, args, relations
        self.limit = ctx.max_rows
        self.max_nodes = ctx.relation_max_nodes
        self.depth, self.clamped = self._depth()
        self.class_sid = self.search_sid = ""  # 등록 부품 출처(쓸 때 만든다)
        self.class_counts: dict[str, int] | None = None
        self.search_calls = 0
        self.limit_note: str | None = None  # 탐색 한도에 닿았을 때 사실 `탐색 한도`에 실은 문장(양식이 같은 문장을 인용한다)

    def _depth(self) -> tuple[int, bool]:
        """(따라갈 단계 수, 설정 상한으로 줄였는가). 주지 않으면 이웃 모드는 기본 단계(상한 안), 경로 모드는 상한(없으면 그래프 크기)."""
        cap = self.ctx.relation_max_depth
        requested = self.args.depth
        if requested is None:
            wanted = NEIGHBOR_DEPTH_DEFAULT if self.args.end is None else (cap or len(self.graph.labels))
            return (min(wanted, cap) if cap else wanted), False
        if cap is not None and requested > cap:
            return cap, True
        return requested, False

    # ---- 진행
    def go(self) -> SkillResult:
        ends = self._resolve()
        if isinstance(ends, SkillResult):
            return ends
        if ends.end is None:
            return self._neighbors(ends.start)
        if ends.end == ends.start:
            return self.draft.finish("empty", f"시작과 끝이 같은 항목({node_text(self.graph, ends.start)})이에요. 서로 다른 두 용어로 다시 물어보세요.")
        return self._path(ends.start, ends.end)

    def _resolve(self) -> _Ends | SkillResult:
        roles = [("시작", self.args.start, self.args.start_kind)]
        if self.args.end is not None:
            roles.append(("끝", self.args.end, self.args.end_kind))
        nodes: list[Node] = []
        ambiguous: list[tuple[str, str, list[Candidate]]] = []
        missing: list[str] = []
        for role, text, kind in roles:
            term = " ".join(text.split())
            found = find_candidates(self.view, self.graph, term, kind)
            if not found:
                missing.append(f"{role} 용어 '{term}'")
            elif len(found) > 1:
                ambiguous.append((role, term, found))
            else:
                nodes.append(found[0].node)
        if ambiguous:
            return self._ambiguous(ambiguous, missing)
        if missing:
            return self.draft.finish("empty", f"버전 {self.view.version}에서 {', '.join(missing)}에 해당하는 클래스·속성·개념·체계·규칙을 찾지 못했어요. "
                                              "다른 표기(한글·영문·약어)로 다시 물어보거나 '스테인리스가 뭐야'처럼 용어를 먼저 찾아 보세요.")
        return _Ends(nodes[0], nodes[1] if len(nodes) > 1 else None)

    def _ambiguous(self, groups: Sequence[tuple[str, str, list[Candidate]]], missing: Sequence[str]) -> SkillResult:
        for role, term, found in groups:
            names = [item_text(self.graph, c.node) for c in found]
            self.draft.fact(f"{role} 후보", joined(names, self.limit))
            rows = [[kind_text(c.node), c.node.code, self.graph.label(c.node), f"{MATCH_LABELS[c.rank]}({c.via}: {c.matched})"] for c in found]
            self.draft.table(f"{role} 후보 항목({term})", ["종류", "코드", "이름", "일치 방식"], rows)
        terms = ", ".join(f"{role} '{term}'" for role, term, _ in groups)
        tail = f" 찾지 못한 용어도 있어요({', '.join(missing)})." if missing else ""
        return self.draft.finish("ambiguous", f"{terms}에 해당하는 항목이 여러 개예요. 종류(start_kind·end_kind)나 코드로 하나를 정해 다시 물어보세요.{tail}")

    # ---- 이웃 모드
    def _neighbors(self, start: Node) -> SkillResult:
        graph, draft = self.graph, self.draft
        found = expand(graph, start, self.relations, self.args.direction, self.depth, self.max_nodes)
        name = short_name(graph, start)
        if not found.levels:
            return draft.finish("empty", f"{name}에서 {self.depth}단계 안에 이어진 항목을 찾지 못했어요{self._echo()}. "
                                         "연결이 없다는 뜻은 아니라서 관계 종류나 방향을 바꿔 다시 물어볼 수 있어요.")
        draft.fact("시작 항목", item_text(graph, start))
        grouped = self._level_facts(found)
        steps = [s for level in found.levels for s in level]
        relation_count = len({s.edge.rel for s in steps})
        draft.fact("탐색 깊이", self._depth_text(len(found.levels)))
        draft.fact("연결된 항목 수", len(found.nodes))
        draft.fact("관계 종류 수", relation_count)
        draft.fact("스키마 버전", self.view.version)
        self._limit_facts(found.truncated)
        self._instances([start])
        self._neighbor_table(found)
        scope = f"{len(found.levels)}단계 안에서 " if len(found.levels) > 1 else ""
        detail = self._neighbor_detail(start, found, relation_count, grouped)
        return draft.finish(headline=f"{topic(name)} {scope}관계 {relation_count}종류로 {len(found.nodes)}개 항목과 연결돼요.", detail=detail)

    def _level_facts(self, found: Expansion) -> list[list[tuple[str, str]]]:
        """단계마다 (관계 이름, 항목들) 묶음을 사실로 싣고 같은 값을 돌려준다(양식이 쓴다)."""
        out: list[list[tuple[str, str]]] = []
        for number, level in enumerate(found.levels, 1):
            groups: dict[tuple[str, bool], list[Step]] = {}
            for step in level:
                groups.setdefault((step.edge.rel, step.reverse), []).append(step)
            rows: list[tuple[str, str]] = []
            for steps in groups.values():
                items = joined([self._item(step, number) for step in steps], self.limit)
                self.draft.fact(f"{number}단계 {self.graph.step_label(steps[0])}", items)
                rows.append((self.graph.step_label(steps[0]), items))
            out.append(rows)
        return out

    def _neighbor_detail(self, start: Node, found: Expansion, relation_count: int, grouped: Sequence[Sequence[tuple[str, str]]]) -> list[str]:
        """이웃 양식(KAN-130 S14): 연결 요약 -> 단계마다 관계 이름 줄 + 항목 줄. 항목 줄은 사실 `N단계 관계`의 값 그대로다."""
        summary = [f"시작: {item_text(self.graph, start)}", f"연결된 항목 {len(found.nodes)}개 · 관계 {relation_count}종류",
                   f"탐색 깊이: {self._depth_text(len(found.levels))}", self.limit_note or ""]
        levels = [form.section(f"{number}단계", [form.item(label, items) for label, items in rows]) for number, rows in enumerate(grouped, 1)]
        return compact([form.section("연결 요약", form.bullets(summary)), *levels])

    def _item(self, step: Step, level: int) -> str:
        text = node_text(self.graph, step.to)
        detail = attr_text(step.edge.attrs)
        if detail:
            text += f" [{detail}]"
        if level > 1:
            text += f" ({short_name(self.graph, step.origin)} 경유)"
        return text

    def _neighbor_table(self, found: Expansion) -> None:
        rows: list[list[ChatScalar]] = []
        for number, level in enumerate(found.levels, 1):
            for step in level:
                rows.append([number, self.graph.step_label(step), kind_text(step.to), step.to.code, self.graph.label(step.to),
                             short_name(self.graph, step.origin) if number > 1 else NONE_TEXT, attr_text(step.edge.attrs) or NONE_TEXT])
        self.draft.table("연결된 항목", ["단계", "관계", "종류", "코드", "이름", "경유 항목", "세부"], rows)

    # ---- 경로 모드
    def _path(self, start: Node, end: Node) -> SkillResult:
        graph, draft = self.graph, self.draft
        ctx = self.ctx
        shown = ctx.preview_rows or ctx.max_rows
        direction = self.args.direction
        search = shortest_paths(graph, start, end, self.relations, direction, self.depth, shown, self.max_nodes)
        a, b = short_name(graph, start), short_name(graph, end)
        if not search.found:
            return draft.finish("empty", self._no_path(a, b, search))
        draft.fact("시작 항목", item_text(graph, start))
        draft.fact("끝 항목", item_text(graph, end))
        for number, path in enumerate(search.paths, 1):
            draft.fact(f"경로 {number}", chain_text(graph, start, path))
        draft.fact("최단 경로 수", search.total)
        draft.fact("경로 길이", f"{search.length}단계")
        draft.fact("스키마 버전", self.view.version)
        if search.more_paths:
            draft.fact("표시한 경로", f"앞 {len(search.paths)}개(전체 {search.total}개)")
        self._limit_facts(search.node_limit_hit, "더 짧은 경로가 있을 수 있어요")
        self._instances([start, end])
        rows: list[list[ChatScalar]] = [[i, len(p), chain_text(graph, start, p)] for i, p in enumerate(search.paths, 1)]
        draft.table("연결 경로", ["경로", "단계 수", "경로 설명"], rows, more=search.more_paths)
        suffix = " 탐색 한도에 닿아 더 짧은 경로가 있을 수 있어요." if search.node_limit_hit else ""
        count = f"{search.total}개 찾았어요." if search.node_limit_hit else f"{search.total}개 있어요."
        info = [f"시작: {item_text(graph, start)}", f"끝: {item_text(graph, end)}", f"최단 경로 {search.total}개 · {search.length}단계",
                f"앞 {len(search.paths)}개만 보여요(전체 {search.total}개)" if search.more_paths else "", self.limit_note or ""]
        detail = compact([form.section(f"관계 경로 ({search.total}개)", [chain_text(graph, start, p) for p in search.paths]), form.section("연결 정보", form.bullets(info))])
        return draft.finish(headline=f"{a}에서 {b}까지 연결 경로가 {count}{suffix}", detail=detail)

    def _no_path(self, a: str, b: str, search: PathSearch) -> str:
        why = f" 탐색할 항목이 상한({self.max_nodes}개)에 닿아 중간에 멈췄어요." if search.node_limit_hit else ""
        cap = f" (설정 상한 {self.ctx.relation_max_depth}단계로 줄였어요)" if self.clamped else ""
        return (f"{a}에서 {b}까지 깊이 {self.depth}단계{cap} 안에서 연결을 찾지 못했어요{self._echo()}.{why} "
                "연결이 없다는 뜻은 아니라서 관계 종류를 바꾸거나 방향을 양쪽으로 두고 다시 물어볼 수 있어요.")

    # ---- 공통 문구
    def _echo(self) -> str:
        """적용한 조건(관계 거르기·방향)을 사유에 되풀이한다."""
        parts: list[str] = []
        if self.args.relations:
            parts.append(f"관계 {', '.join(self.args.relations)}")
        if self.args.direction != BOTH:
            parts.append("나가는 방향만" if self.args.direction == "out" else "들어오는 방향만")
        return f"({', '.join(parts)} 조건)" if parts else ""

    def _depth_text(self, reached: int) -> str:
        text = f"{reached}단계"
        if self.clamped:
            text += f"(설정 상한 {self.depth}단계로 줄였어요)"
        return text

    def _limit_facts(self, hit: bool, note: str = "더 있을 수 있어요") -> None:
        if hit:
            self.limit_note = f"방문 항목이 상한({self.max_nodes}개)에 닿아 {note}"
            self.draft.fact("탐색 한도", self.limit_note)
            self._warn_truncated()

    def _warn_truncated(self) -> None:
        if all(w.code != "TRUNCATED_RESULT" for w in self.draft.warnings):
            self.draft.warnings.append(ChatWarning(code="TRUNCATED_RESULT", message=TRUNCATED_MESSAGE))

    # ---- 인스턴스 연결(등록 부품)
    def _instances(self, nodes: Sequence[Node]) -> None:
        for node in dict.fromkeys(nodes):
            if node.kind == "concept":
                self._concept_parts(node)
            elif node.kind == "class":
                self._class_count(node)

    def _partial(self) -> None:
        if all(w.code != "PARTIAL_FAILURE" for w in self.draft.warnings):
            self.draft.warnings.append(ChatWarning(code="PARTIAL_FAILURE", message=PARTIAL_MESSAGE))

    def _class_count(self, node: Node) -> None:
        if self.class_counts is None:
            try:
                tree = self.ctx.source.classes()
            except ChatSourceError as exc:
                log.warning("관계 추적의 클래스별 부품 수 조회 실패: %s", exc.code)
                self.class_counts = {}
                self._partial()
                return
            self.class_counts = {n.code: n.part_count for n, _, _ in flatten_classes(tree)}
            self.class_sid = self.draft.add_source("part_master", "class_tree", "클래스별 등록 부품 수")
        if node.code in self.class_counts:
            self.draft.fact(f"{node_text(self.graph, node)} 등록 부품 수", self.class_counts[node.code], self.class_sid)

    def _concept_parts(self, node: Node) -> None:
        concept = next((c for c in self.view.concepts if c.code == node.code), None)
        if concept is None:
            return
        for prop in [p for p in self.view.properties if p.scheme == concept.scheme]:
            users = users_of(self.view, prop.key)
            total, examples, complete = 0, [], True
            for cls_code in topmost(users, users):
                page = self._search(cls_code, prop.key, concept.code)
                if page is None:
                    complete = False
                    continue
                total += page.total
                examples += [h.part_no for h in page.items]
            if not complete:
                self._partial()
            elif users:
                self._parts_fact(concept.code, prop.label, total, examples)

    def _search(self, class_code: str, prop_key: str, value: str) -> PartSearchPage | None:
        """같음 조건 검색 한 번. 호출 수는 ctx.max_rows까지이고 실패·거절·상한은 None(부분 실패)이다."""
        if self.search_calls >= self.limit:
            self._warn_truncated()
            return None
        self.search_calls += 1
        size = min(self.ctx.preview_rows or self.limit, SEARCH_SCHEMA_MAX_PAGE_SIZE)
        try:
            body = PartSearchIn(class_code=class_code, criteria=[EqualsCriterionIn(kind="equals", prop_key=prop_key, value=value)], size=size)
            return self.ctx.source.search_parts(body)
        except (ChatSourceError, ValidationError) as exc:
            log.warning("관계 추적의 등록 부품 조회 실패: %s", getattr(exc, "code", "INVALID_QUERY"))
            return None

    def _parts_fact(self, code: str, prop_label: str, total: int, examples: Sequence[str]) -> None:
        if not self.search_sid:
            self.search_sid = self.draft.add_source("part_master", "search_parts", "등록 부품 검색")
        sample = list(dict.fromkeys(examples))[:self.ctx.preview_rows or self.limit]
        text = f"{total}개" + (f" (예: {', '.join(sample)})" if sample else "")
        self.draft.fact(f"{prop_label}{particle(prop_label, '이', '가')} {code}인 등록 부품", text, self.search_sid)
        for part_no in sample:
            self.draft.ref("part", part_no)
        if len(sample) == 1 and total == 1:
            self.draft.link("part", f"{sample[0]} 부품 상세 열기", sample[0])
        elif sample:
            self.draft.link("parts", "등록 부품 목록 화면 열기")


__all__ = ["OntologyRelationsSkill"]
