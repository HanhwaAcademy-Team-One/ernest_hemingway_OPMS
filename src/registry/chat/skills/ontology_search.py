"""온톨로지 용어 검색 스킬 ontology_search(PRD-chatbot 5절): 용어 하나로 클래스·속성·개념(값 코드)을 한꺼번에 찾는다.

- 데이터는 읽기 통로의 ontology_schema(버전)와 classes()(등록 부품 수)뿐이다. YAML·CSV를 읽지 않고 스키마 뷰에 없는 필드를 지어내지 않는다.
- 입력 용어는 클래스·속성·개념의 코드·이름·영문 이름·별칭(스키마의 표기 표)과 맞춰 볼 뿐이다. 특정 클래스·속성·개념 이름으로 분기하지 않는다(원칙 1).
- 정확 일치(대소문자·공백·구두점 무시)가 먼저, 그다음 부분 일치다. 여럿이어도 ambiguous가 아니라 종류별로 묶어 모두 보여 준다(검색이므로).
- 온톨로지 제안의 문장은 다루지 않는다(원칙 16). 제안이 아니라 반영된 현재 스키마만 본다.
- 이 모듈의 색인 도우미(Probe·alias_index·best_match 등)는 ontology_rules.py도 쓴다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from registry.chat import form
from registry.chat.korean import particle, with_object
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, flatten_classes
from registry.chat.skills.formtools import compact, cut_facts, list_limit
from registry.chat.skills.labels import DATATYPE_LABELS, label_of, yes_no
from registry.chat.skills.links import button_only
from registry.contracts import (
    CHAT_ID_MAX, PAGE_MAX, ChatScalar, OntologySchemaView, SchemaClassView, SchemaConceptView, SchemaPropertyView,
)
from registry.ontology.terms import normalize_term

SearchKind = Literal["class", "property", "concept"]
KIND_ORDER: tuple[SearchKind, ...] = ("class", "property", "concept")  # 같은 순위일 때 종류의 앞뒤
KIND_LABELS: Mapping[SearchKind, str] = {"class": "클래스", "property": "속성", "concept": "개념"}
TERM_MAX_CHARS = CHAT_ID_MAX  # 검색어 길이 상한(1~64자. 다른 스킬의 코드·이름 입력과 같은 경계)
KINDS_MAX = len(KIND_ORDER)

EXACT, PARTIAL = 0, 1  # 일치 순위(작을수록 먼저)
MATCH_LABELS = {EXACT: "정확 일치", PARTIAL: "부분 일치"}
VIA_CODE, VIA_NAME, VIA_EN, VIA_ALIAS, VIA_TERM = "코드", "이름", "영문 이름", "별칭", "표기"
NONE_TEXT = "-"


# ---------------------------------------------------------------- 공용 색인 도우미(ontology_rules도 쓴다)


@dataclass(frozen=True)
class Probe:
    """검색어. raw는 대소문자만 맞춘 형태, norm은 표기 정규화(NFKC·소문자·공백·구두점 제거) 형태다."""

    raw: str
    norm: str


def make_probe(text: str) -> Probe:
    """공백을 하나로 모은 검색어에서 Probe를 만든다. 정규화하면 비는 입력(구두점뿐)은 raw로 맞춘다."""
    cleaned = " ".join(text.split())
    return Probe(raw=cleaned.casefold(), norm=normalize_term(cleaned) or cleaned.casefold())


def key_rank(probe: Probe, key: str) -> int | None:
    """표기 하나가 검색어와 맞는 정도: 정확 일치 0, 부분 일치 1, 안 맞으면 None."""
    folded, normed = key.casefold(), normalize_term(key)
    if folded == probe.raw or (normed and normed == probe.norm):
        return EXACT
    if probe.raw in folded or (normed and probe.norm in normed):
        return PARTIAL
    return None


def best_match(probe: Probe, keys: Sequence[tuple[str, str]]) -> tuple[int, str, str] | None:
    """(맞는 방식, 표기) 목록에서 가장 잘 맞는 것: (순위, 방식, 표기). 순위가 같으면 앞의 것."""
    best: tuple[int, str, str] | None = None
    for via, text in keys:
        rank = key_rank(probe, text)
        if rank is not None and (best is None or rank < best[0]):
            best = (rank, via, text)
    return best


def alias_index(view: OntologySchemaView) -> dict[tuple[str, str], list[str]]:
    """(대상 종류, 코드) -> 스키마 표기 표의 원문 표기들(표기 표 순서, 중복 없이). 별칭·동의어의 정본이다."""
    out: dict[tuple[str, str], list[str]] = {}
    for term in view.terms:
        for target in term.targets:
            bucket = out.setdefault((target.type, target.code), [])
            if term.text not in bucket:
                bucket.append(term.text)
    return out


def extra_aliases(aliases: Sequence[str], *known: str | None) -> list[str]:
    """이름·코드와 같은 표기를 뺀 별칭(정규화 비교)."""
    skip = {normalize_term(k) for k in known if k}
    return [a for a in aliases if normalize_term(a) not in skip]


def name_code(name: str, code: str) -> str:
    """'이름 (코드)'. 이름이 코드와 같으면 코드만."""
    return code if name == code else f"{name} ({code})"


def joined(items: Sequence[str], limit: int) -> str:
    """앞에서 limit개를 ', '로 잇고 나머지는 '외 N개'. 비면 '-'."""
    if not items:
        return NONE_TEXT
    more = f" 외 {len(items) - limit}개" if len(items) > limit else ""
    return ", ".join(items[:limit]) + more


def prop_label(props: Mapping[str, SchemaPropertyView], key: str) -> str:
    """속성 코드의 '이름 (코드)'. 스키마에 없는 코드는 코드 그대로."""
    prop = props.get(key)
    return name_code(prop.label, key) if prop else key


def users_of(view: OntologySchemaView, key: str) -> list[SchemaClassView]:
    """속성을 유효 속성으로 가진 클래스(스키마 순서)."""
    return [c for c in view.classes if any(e.prop_key == key for e in c.properties)]


def topmost(classes: Sequence[SchemaClassView], pool: Sequence[SchemaClassView]) -> list[str]:
    """classes 중 상위 클래스가 pool(같은 조건의 클래스 집합)에 없는 것의 코드. 하위로 퍼진 조건을 가장 위 클래스로 줄여 말하기 위함이다."""
    members = {c.code for c in pool}
    return [c.code for c in classes if c.parent is None or c.parent not in members]


# ---------------------------------------------------------------- ontology_search


class OntologySearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    term: str = Field(min_length=1, max_length=TERM_MAX_CHARS,
                      description="찾을 용어 하나. 한국어 이름·영문 코드·별칭(동의어)·개념 코드 모두 가능(예 스테인리스, SUS304, 6각볼트, 나사 규격). 문장 전체가 아니라 핵심 용어만.")
    kinds: list[SearchKind] | None = Field(
        default=None, min_length=1, max_length=KINDS_MAX,
        description="찾을 종류: class(클래스)·property(속성)·concept(개념=값 코드). 생략하면 전부.")
    version: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX, description="온톨로지 버전(예 0.4.0). 생략하면 현재 버전.")
    page: int = Field(default=1, ge=1, le=PAGE_MAX, description="결과 쪽 번호(1부터). 종류별 표를 같은 쪽 번호로 자른다.")


@dataclass(frozen=True)
class Hit:
    """일치한 항목 하나. position은 스키마 안의 순서(같은 순위에서 앞뒤를 가른다)."""

    kind: SearchKind
    position: int
    rank: int
    via: str
    matched: str
    code: str
    name: str

    @property
    def sort_key(self) -> tuple[int, int, int]:
        return (self.rank, KIND_ORDER.index(self.kind), self.position)


def match_keys(code: str, label: str, label_en: str | None, aliases: Sequence[str], terms: Sequence[str]) -> list[tuple[str, str]]:
    keys = [(VIA_CODE, code), (VIA_NAME, label)]
    if label_en:
        keys.append((VIA_EN, label_en))
    keys.extend((VIA_ALIAS, a) for a in aliases)
    keys.extend((VIA_TERM, t) for t in terms)  # 정규화된 표기(별칭 표에 원문이 없을 때도 맞춘다)
    return keys


def find_hits(view: OntologySchemaView, probe: Probe, kinds: Sequence[SearchKind]) -> list[Hit]:
    """스키마에서 검색어와 맞는 항목을 순위순으로(정확 일치 -> 부분 일치, 같으면 종류·스키마 순서)."""
    aliases = alias_index(view)
    hits: list[Hit] = []
    if "class" in kinds:
        for i, c in enumerate(view.classes):
            m = best_match(probe, match_keys(c.code, c.label, c.label_en, aliases.get(("class", c.code), []), c.terms))
            if m:
                hits.append(Hit("class", i, *m, c.code, c.label))
    if "property" in kinds:
        for i, p in enumerate(view.properties):
            m = best_match(probe, match_keys(p.key, p.label, p.label_en, aliases.get(("property", p.key), []), p.terms))
            if m:
                hits.append(Hit("property", i, *m, p.key, p.label))
    if "concept" in kinds:
        for i, k in enumerate(view.concepts):
            m = best_match(probe, match_keys(k.code, k.pref_label, None, aliases.get(("concept", k.code), []), k.terms))
            if m:
                hits.append(Hit("concept", i, *m, k.code, k.pref_label))
    return sorted(hits, key=lambda h: h.sort_key)


class OntologySearchSkill(ReadSkill[OntologySearchArgs]):
    what = "온톨로지 용어 검색"
    spec = SkillSpec(
        skill_id="ontology_search",
        description="용어 하나(한국어 이름·영문 코드·동의어·개념 코드)로 온톨로지의 클래스·속성·개념(값 코드)을 찾아 종류·코드·이름과 관계를 알려 준다. "
                    "'스테인리스가 뭐야', 'SUS304는 어떤 개념이야', '나사 규격은 어떤 속성이야'처럼 용어의 뜻·소속을 묻는 질문에 쓴다. "
                    "한 클래스의 속성 목록은 ontology_schema, 필수·허용 값 규칙은 ontology_rules를 쓴다.",
        suggestion="스테인리스가 뭐야?", input_schema=OntologySearchArgs, data_kinds=("ontology", "part_master"))

    def read(self, args: OntologySearchArgs, ctx: SkillContext) -> SkillResult:
        return button_only(self._read(args, ctx))  # 규칙·용어·관계 한 건은 스키마 화면이 그대로 보이지 못한다: 버튼만(KAN-130 S11)

    def _read(self, args: OntologySearchArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "ontology", "ontology_search", "온톨로지 용어 검색")
        view = ctx.source.ontology_schema(args.version)
        if view is None:
            which = f"버전 '{args.version}'" if args.version else "현재 버전"
            return draft.finish("empty", f"온톨로지 {which}의 스키마를 찾지 못했어요. '온톨로지 버전 목록 알려줘'로 기록된 버전을 확인할 수 있어요.")
        draft.ref("ontology_version", view.version)
        draft.link("ontology_version", f"스키마 {view.version} 화면 열기", view.version)
        term = " ".join(args.term.split())
        kinds = [k for k in KIND_ORDER if args.kinds is None or k in args.kinds]
        hits = find_hits(view, make_probe(term), kinds)
        names = "·".join(KIND_LABELS[k] for k in kinds)
        if not hits:
            return draft.finish("empty", f"버전 {view.version}에서 '{term}'에 해당하는 {with_object(names)} 찾지 못했어요. "
                                         "다른 표기(한글·영문·약어)로 다시 물어보거나 '클래스 계층 알려줘'로 클래스를 확인해 보세요.")
        limit = ctx.max_rows
        if args.page > 1 and not any(len(_slice(_by_kind(hits, k), args.page, limit)) for k in kinds):
            return draft.finish("empty", f"{args.page}쪽에는 검색 결과가 없어요(전체 {len(hits)}건). 앞쪽 번호로 다시 물어보세요.")
        writer = _Writer(draft, view, term, kinds, hits)
        writer.write(args.page)
        return draft.finish(headline=_headline(term, kinds, hits), detail=writer.detail(args.page))


def _extra_name(label_en: str | None, code: str) -> str:
    """영문 이름. 코드와 같은 표기(대소문자만 다름)면 줄에 두 번 나오지 않게 뺀다."""
    return "" if not label_en or label_en.casefold() == code.casefold() else label_en


def _by_kind(hits: Sequence[Hit], kind: SearchKind) -> list[Hit]:
    return [h for h in hits if h.kind == kind]


def _slice(items: Sequence[Hit], page: int, size: int) -> list[Hit]:
    return list(items[(page - 1) * size:page * size])


def _headline(term: str, kinds: Sequence[SearchKind], hits: Sequence[Hit]) -> str:
    """found 첫 줄: 용어와 맞는 종류별 개수(서버가 센 값). 종류를 하나만 찾았으면 그 종류만 말한다."""
    parts = [f"{KIND_LABELS[k]} {n}개" for k in kinds if (n := len(_by_kind(hits, k)))]
    return f"'{term}'{particle(term, '과', '와')} 관련된 항목은 {', '.join(parts)}예요."


class _Writer:
    """검색 결과를 facts·tables로 옮긴다. 값은 모두 스키마 뷰(와 classes()의 등록 부품 수)에서 읽는다."""

    def __init__(self, draft: Draft, view: OntologySchemaView, term: str, kinds: Sequence[SearchKind], hits: Sequence[Hit]) -> None:
        self.draft, self.view, self.term, self.kinds, self.hits = draft, view, term, kinds, hits
        self.aliases = alias_index(view)
        self.props = {p.key: p for p in view.properties}
        self.classes = {c.code: c for c in view.classes}
        self.concepts = {c.code: c for c in view.concepts}
        self.part_counts: dict[str, int] = {}
        self.part_sid = draft.sid

    def write(self, page: int) -> None:
        if any(h.kind == "class" for h in self.hits):
            self.part_sid = self.draft.add_source("part_master", "class_tree", "클래스별 등록 부품 수")
            self.part_counts = {n.code: n.part_count for n, _, _ in flatten_classes(self.draft.ctx.source.classes())}
        if page == 1:
            self._facts()
        for kind in self.kinds:
            self._table(kind, page)
        for kind in self.kinds:
            self.draft.fact(f"일치한 {KIND_LABELS[kind]} 수", len(_by_kind(self.hits, kind)))
        self.draft.fact("검색어", self.term)
        self.draft.fact("스키마 버전", self.view.version)

    # ---- 상세 양식(KAN-130 S14): 찾은 항목마다 코드 줄 + 설명 줄(종류·이름·상위·정의 …). 1쪽만이고 표(첫 max_rows행) 안의 항목만 보인다
    def detail(self, page: int) -> list[str]:
        if page != 1:
            return []
        shown = self.hits[:list_limit(self.draft.ctx)]
        self.draft.fact("일치한 항목 수", len(self.hits))
        cut_facts(self.draft, "항목", len(self.hits), len(shown), total_label="일치한 항목 수")
        quote = self.draft.ctx.quote_max_chars
        top = self.hits[0]
        lines = [form.item(hit.code, self._description(hit, quote, with_definition=hit is top and (top.rank == EXACT or len(self.hits) == 1))) for hit in shown]
        if len(self.hits) > len(shown):
            lines.append(form.more(len(self.hits) - len(shown)))
        return compact([form.section(f"찾은 항목 ({len(self.hits)}개)", lines)])

    def _description(self, hit: Hit, quote: int | None, *, with_definition: bool) -> list[str]:
        """설명 줄의 값들: 종류 · 이름 · (영문 이름) · 상위 · 종류별 값. 정의는 사실에 실린 1순위 항목만이다. 값이 없는 칸은 뺀다."""
        kind = KIND_LABELS[hit.kind]
        if hit.kind == "class":
            c = self.classes[hit.code]
            parent = self._class_name(c.parent)
            count = self.part_counts.get(c.code)
            definition = form.one_line(c.definition or "", quote) if with_definition else ""
            return [kind, c.label, _extra_name(c.label_en, c.code), "" if c.parent is None else f"상위 {parent}", "" if count is None else f"등록 부품 {count}개",
                    f"정의: {definition}" if definition else ""]
        if hit.kind == "property":
            p = self.props[hit.code]
            users = users_of(self.view, p.key)
            return [kind, p.label, _extra_name(p.label_en, p.key), label_of(DATATYPE_LABELS, p.datatype), p.canonical_unit or "", f"개념 체계 {p.scheme}" if p.scheme else "",
                    _required_text(self.view, p.key, users)]
        k = self.concepts[hit.code]
        return [kind, k.pref_label, f"개념 체계 {k.scheme}", "" if k.broader is None else f"상위 {self._concept_name(k.broader)}", "" if k.selectable else "선택할 수 없는 상위 개념"]

    # ---- 사실: 1순위 항목(자세히) -> 나머지 항목(한 줄씩). 채팅은 표를 그리지 않으므로 답에 쓸 값은 여기에 둔다
    def _facts(self) -> None:
        ctx = self.draft.ctx
        lines = ctx.preview_facts if ctx.preview_facts is not None else ctx.max_rows
        top = self.hits[0]
        self._line(top)
        if top.rank == EXACT or len(self.hits) == 1:  # 정확 일치이거나 후보가 하나뿐이면 그 항목을 자세히 말한다
            self._details(top)
        for hit in self.hits[1:lines]:
            self._line(hit)

    def _line(self, hit: Hit) -> None:
        self.draft.fact(KIND_LABELS[hit.kind], name_code(hit.name, hit.code))

    def _details(self, hit: Hit) -> None:
        if hit.kind == "class":
            self._class_details(self.classes[hit.code])
        elif hit.kind == "property":
            self._property_details(self.props[hit.code])
        else:
            self._concept_details(self.concepts[hit.code])

    def _class_details(self, cls: SchemaClassView) -> None:
        fact, limit = self.draft.fact, self.draft.ctx.max_rows
        fact(f"{cls.code} 상위 클래스", self._class_name(cls.parent))
        fact(f"{cls.code} 하위 클래스", joined([self._class_name(c.code) for c in self._children(cls.code)], limit))
        if cls.code in self.part_counts:
            fact(f"{cls.code} 등록 부품 수", self.part_counts[cls.code], self.part_sid)
        if cls.definition:
            fact(f"{cls.code} 정의", cls.definition)

    def _property_details(self, prop: SchemaPropertyView) -> None:
        fact, limit = self.draft.fact, self.draft.ctx.max_rows
        users = users_of(self.view, prop.key)
        fact(f"{prop.key} 자료형", label_of(DATATYPE_LABELS, prop.datatype))
        fact(f"{prop.key} 기준 단위", prop.canonical_unit or NONE_TEXT)
        if prop.scheme:
            fact(f"{prop.key} 개념 체계", prop.scheme)
        fact(f"{prop.key} 쓰는 클래스", joined([self._class_name(c) for c in topmost(users, users)], limit))
        fact(f"{prop.key} 필수 여부", _required_text(self.view, prop.key, users))

    def _concept_details(self, concept: SchemaConceptView) -> None:
        fact, limit = self.draft.fact, self.draft.ctx.max_rows
        fact(f"{concept.code} 개념 체계", concept.scheme)
        fact(f"{concept.code} 쓰는 속성", joined(self._scheme_users(concept.scheme), limit))
        fact(f"{concept.code} 상위 개념", self._concept_name(concept.broader))
        fact(f"{concept.code} 하위 개념", joined([self._concept_name(c.code) for c in self.view.concepts if c.broader == concept.code], limit))
        fact(f"{concept.code} 선택 가능 여부", yes_no(concept.selectable))

    # ---- 표: 종류별로 묶어 모두 보여 준다(ctx.max_rows로 자르고 more이면 truncated)
    def _table(self, kind: SearchKind, page: int) -> None:
        hits = _by_kind(self.hits, kind)
        if not hits:
            return
        limit = self.draft.ctx.max_rows
        shown = _slice(hits, page, limit)
        more = len(hits) > page * limit
        title = f"일치한 {KIND_LABELS[kind]}"
        if kind == "class":
            self.draft.table(title, CLASS_COLUMNS, [self._class_row(h) for h in shown], more=more, sid=[self.draft.sid, self.part_sid])
        elif kind == "property":
            self.draft.table(title, PROPERTY_COLUMNS, [self._property_row(h) for h in shown], more=more)
        else:
            self.draft.table(title, CONCEPT_COLUMNS, [self._concept_row(h) for h in shown], more=more)

    def _match_cells(self, hit: Hit) -> list[ChatScalar]:
        return [f"{MATCH_LABELS[hit.rank]}({hit.via}: {hit.matched})"]

    def _class_row(self, hit: Hit) -> list[ChatScalar]:
        c = self.classes[hit.code]
        alias = extra_aliases(self.aliases.get(("class", c.code), []), c.code, c.label, c.label_en)
        limit = self.draft.ctx.max_rows
        return [c.code, c.label, c.label_en or NONE_TEXT, *self._match_cells(hit), self._class_name(c.parent),
                joined([self._class_name(k.code) for k in self._children(c.code)], limit), yes_no(c.leaf),
                self.part_counts.get(c.code), joined(alias, limit)]

    def _property_row(self, hit: Hit) -> list[ChatScalar]:
        p = self.props[hit.code]
        alias = extra_aliases(self.aliases.get(("property", p.key), []), p.key, p.label, p.label_en)
        users = users_of(self.view, p.key)
        limit = self.draft.ctx.max_rows
        return [p.key, p.label, p.label_en or NONE_TEXT, *self._match_cells(hit), label_of(DATATYPE_LABELS, p.datatype),
                p.canonical_unit or NONE_TEXT, p.scheme or NONE_TEXT, joined([self._class_name(c) for c in topmost(users, users)], limit),
                len(users), _required_text(self.view, p.key, users), joined(alias, limit)]

    def _concept_row(self, hit: Hit) -> list[ChatScalar]:
        k = self.concepts[hit.code]
        alias = extra_aliases(self.aliases.get(("concept", k.code), []), k.code, k.pref_label)
        limit = self.draft.ctx.max_rows
        return [k.code, k.pref_label, *self._match_cells(hit), k.scheme, joined(self._scheme_users(k.scheme), limit),
                self._concept_name(k.broader), joined([self._concept_name(c.code) for c in self.view.concepts if c.broader == k.code], limit),
                yes_no(k.selectable), joined(alias, limit)]

    # ---- 이름 붙이기
    def _children(self, code: str) -> list[SchemaClassView]:
        return [c for c in self.view.classes if c.parent == code]

    def _class_name(self, code: str | None) -> str:
        if code is None:
            return NONE_TEXT
        cls = self.classes.get(code)
        return name_code(cls.label, code) if cls else code

    def _concept_name(self, code: str | None) -> str:
        if code is None:
            return NONE_TEXT
        concept = self.concepts.get(code)
        return name_code(concept.pref_label, code) if concept else code

    def _scheme_users(self, scheme: str) -> list[str]:
        """이 개념 체계를 값 범위로 쓰는 속성."""
        return [prop_label(self.props, p.key) for p in self.view.properties if p.scheme == scheme]


CLASS_COLUMNS = ["클래스 코드", "이름", "영문 이름", "일치 방식", "상위 클래스", "하위 클래스", "리프 여부", "등록 부품 수", "별칭"]
PROPERTY_COLUMNS = ["속성 코드", "이름", "영문 이름", "일치 방식", "자료형", "기준 단위", "개념 체계", "쓰는 클래스(가장 상위)", "쓰는 클래스 수",
                    "필수 여부", "별칭"]
CONCEPT_COLUMNS = ["개념 코드", "이름", "일치 방식", "개념 체계", "쓰는 속성", "상위 개념", "하위 개념", "선택 가능", "별칭"]


def _required_text(view: OntologySchemaView, key: str, users: Sequence[SchemaClassView]) -> str:
    """속성이 쓰는 클래스에서 필수인지: 모두 / 일부 / 필수 아님 / 쓰는 클래스 없음(스키마 값만 센다)."""
    if not users:
        return "쓰는 클래스 없음"
    required = [c for c in users if any(e.prop_key == key and e.required for e in c.properties)]
    if not required:
        return "필수 아님"
    if len(required) == len(users):
        return "쓰는 모든 클래스에서 필수"
    names = {c.code: c.label for c in view.classes}
    return "일부 클래스에서 필수(" + ", ".join(name_code(names[code], code) for code in topmost(required, required)) + ")"


__all__ = ["OntologySearchSkill"]
