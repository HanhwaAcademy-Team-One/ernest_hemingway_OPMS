"""등록 부품 스킬 4개(PRD-chatbot 5절): class_tree, parts_list, part_detail, part_search.

읽기 전용이다. 클래스·속성 이름으로 분기하지 않고(입력을 트리·검색 칸 목록과 맞춰 볼 뿐), 값은 모두 facts/tables로 내보낸다.
품번은 우리 회사 품번만 낸다: 협력사 품번(문서에서 읽은 값 포함)은 결과에 넣지 않는다(PRD-chatbot 5절 마지막 규칙).
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from registry.chat.errors import ChatSourceError
from registry.chat.form import bullets, count_title, describe, item, labelled, more, one_line, section
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, find_classes, flatten_classes, match_property, page_size, pick_class, unit_str
from registry.chat.skills.family_scope import FamilyCounts, add_family_facts, family_counts
from registry.chat.skills.labels import DATATYPE_LABELS, label_of, yes_no
from registry.chat.skills.links import class_filter_link, screen_link
from registry.chat.skills.part_insight import read_parts
from registry.contracts import (
    CHAT_ID_MAX, PAGE_MAX, SEARCH_SCHEMA_MAX_CRITERIA, SEARCH_SCHEMA_MAX_TEXT, ClassNode, EqualsCriterionIn, PartSearchCriterionIn,
    PartSearchIn, PartSearchMatchView, PartSearchPage, PartSummary, PartValueView, PartView, RangeCriterionIn, SearchMode, SearchPropertyView,
)

log = logging.getLogger(__name__)

# 읽기 통로(api/chat_source.py)가 올리는 오류 중 조건을 고쳐 다시 물으면 되는 것: 오류가 아니라 '조건을 해석하지 못함'(empty)으로 낸다
QUERY_REJECTED_CODES = frozenset({"CLASS_NOT_FOUND", "INVALID_CRITERIA", "SEARCH_TOO_BROAD"})
SEARCH_MODE_LABELS = {"all": "모든 조건 일치", "similar": "비슷한 부품(일부 조건만 맞아도)"}
KIND_LABELS = {"equals": "같음", "range": "범위"}

NO_CONDITION = "조건 없음"  # _cond가 입력 조건이 하나도 없을 때 내는 문구(헤드라인이 이 값으로 조건 유무를 가른다)
ClassCode = str  # 클래스 코드 또는 이름(라벨). 스킬이 클래스 트리와 맞춰 코드로 바꾼다


# ---------------------------------------------------------------- 상세 양식 도우미(KAN-130 S12): 부품 설명 줄을 만든다


@dataclass(frozen=True)
class ClassKeys:
    """클래스별 핵심 속성 코드(스키마 뷰의 key_properties 순서)와 필수 속성 코드. 설명 줄에 어느 값을 놓을지·속성을 어떤 순서로 보일지의 근거다."""

    keys: Mapping[str, tuple[str, ...]]
    required: Mapping[str, frozenset[str]]


def read_class_keys(ctx: SkillContext) -> ClassKeys:
    """현재 온톨로지 스키마 뷰에서 클래스별 핵심·필수 속성을 읽는다. 양식의 보조 정보라 읽지 못하면(오류·스키마 없음) 비어 있는 것으로 보고
    설명 줄은 값 없이 부품 이름만 낸다(본 답은 막지 않는다. 로그만 남긴다)."""
    try:
        view = ctx.source.ontology_schema(None)
    except ChatSourceError as exc:
        log.warning("클래스별 핵심 속성을 읽지 못했어요: %s", exc.code)
        return ClassKeys({}, {})
    if view is None:
        return ClassKeys({}, {})
    return ClassKeys({c.code: tuple(k.prop for k in c.key_properties) for c in view.classes},
                     {c.code: frozenset(p.prop_key for p in c.properties if p.required) for c in view.classes})


def read_views_soft(ctx: SkillContext, part_nos: Sequence[str]) -> dict[str, PartView]:
    """보이는 부품들의 값을 일괄 읽기로 읽는다. 양식의 설명 줄용 보조 읽기라 실패하면 빈 결과(설명은 부품 이름으로 대신한다)."""
    try:
        return read_parts(ctx, part_nos)
    except ChatSourceError as exc:
        log.warning("부품 값을 읽지 못해 설명 줄을 줄였어요: %s", exc.code)
        return {}


def value_text(value: PartValueView) -> str:
    """부품 값 하나를 설명 줄에 놓는 말. 수치는 속성 이름을 붙이고('길이 30 mm') 그 밖은 값만('M8', 'SUS304')이다. 단위는 서버 display에 있다."""
    return labelled(value.label, value.display) if value.datatype == "decimal" else value.display


def describe_part(view: PartView | None, keys: ClassKeys, fallback: str) -> str:
    """부품 설명 한 줄: `육각볼트 · M8 · 길이 30 mm · SUS304`(클래스 라벨 + 그 클래스의 핵심 속성 값, 값이 없는 칸은 뺀다).
    값을 읽지 못한 부품은 서버가 만든 부품 이름(fallback)이다."""
    if view is None:
        return fallback
    by_key = {v.prop_key: v for v in view.values}
    chosen = [by_key[k] for k in keys.keys.get(view.class_code, ()) if k in by_key]
    return describe([view.class_label, *(value_text(v) for v in chosen)])


def _cond(*pairs: tuple[str, str | None]) -> str:
    """입력 조건을 그대로 되풀이하는 문구: "검색어 'M10', 클래스 'HexNut'". 값이 없는 조건은 뺀다."""
    shown = [f"{name} '{value}'" for name, value in pairs if value]
    return ", ".join(shown) if shown else NO_CONDITION


# ---------------------------------------------------------------- class_tree


class ClassTreeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_code: ClassCode | None = Field(
        default=None, min_length=1, max_length=CHAT_ID_MAX,
        description="이 클래스와 하위 클래스만 본다. 코드나 이름. 생략하면 전체.")


class ClassTreeSkill(ReadSkill[ClassTreeArgs]):
    what = "클래스 계층"
    spec = SkillSpec(
        skill_id="class_tree",
        description="온톨로지의 클래스 계층(상위·하위 관계)과 클래스별 등록 부품 수를 알려 준다. "
                    "어떤 클래스 코드가 있는지, 한 클래스 아래에 무엇이 있는지, 클래스마다 부품이 몇 개인지 묻는 질문에 쓴다.",
        suggestion="클래스 계층 알려줘", input_schema=ClassTreeArgs, data_kinds=("ontology", "part_master"))

    def read(self, args: ClassTreeArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "ontology", "class_tree", "클래스 계층")
        counts = draft.add_source("part_master", "class_tree", "클래스별 등록 부품 수")
        nodes = ctx.source.classes()
        roots = nodes
        if args.class_code is not None:
            matches = find_classes(nodes, args.class_code)
            if len(matches) != 1:
                return self._unresolved(draft, args.class_code, matches)
            roots = matches
        if not roots:
            return draft.finish("empty", "등록된 클래스가 없어요.")
        info = {node.code: (depth, parent) for node, depth, parent in flatten_classes(nodes)}
        flat = flatten_classes(roots)
        rows = [[n.code, n.label, info[n.code][1] or "-", info[n.code][0], yes_no(n.leaf), n.part_count] for n, _, _ in flat]
        both = [draft.sid, counts]
        draft.fact("클래스 수", len(flat))
        draft.fact("리프 클래스 수", sum(1 for n, _, _ in flat if n.leaf))
        draft.fact("등록 부품 수", sum(n.part_count for n in roots), counts)
        draft.table("클래스 계층", ["클래스 코드", "이름", "상위 클래스 코드", "깊이", "리프 여부", "등록 부품 수"], rows, sid=both)
        # 등록 부품 화면의 분류 필터(클래스 트리)가 이 질문의 화면이다: 클래스를 정했으면 그 분류가 걸린 목록으로 간다(KAN-130 S11)
        exact = class_filter_link(draft, roots[0].code if args.class_code is not None else None)
        return draft.finish(headline=f"클래스는 {len(flat)}개이고 등록 부품은 {sum(n.part_count for n in roots)}개예요.", exact_link=exact)

    @staticmethod
    def _unresolved(draft: Draft, text: str, matches: Sequence[ClassNode]) -> SkillResult:
        if not matches:
            return draft.finish("empty", f"클래스 '{text}'을(를) 찾지 못했어요. class_code 없이 전체 계층을 보세요.")
        draft.table("후보 클래스", ["클래스 코드", "이름", "등록 부품 수"], [[n.code, n.label, n.part_count] for n in matches])
        return draft.finish("ambiguous", f"'{text}'에 해당하는 클래스가 여러 개예요. 클래스 코드 중 하나로 다시 지정해 주세요.")


# ---------------------------------------------------------------- parts_list


class PartsListArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str | None = Field(default=None, min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT,
                          description="품번 또는 규격 검색어(예 P-00000000001, M8).")
    class_code: ClassCode | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX,
                                         description="이 클래스(하위 포함)의 부품만. 코드나 이름.")
    page: int = Field(default=1, ge=1, le=PAGE_MAX, description="쪽 번호")


class PartsListSkill(ReadSkill[PartsListArgs]):
    what = "등록 부품 목록"
    spec = SkillSpec(
        skill_id="parts_list",
        description="등록된 부품의 목록을 품번·규격 검색어와 클래스로 조회한다. 어떤 부품이 있는지 묻는 질문에 쓴다. "
                    "속성 값(재질·길이 등)으로 찾으려면 part_search를 쓴다.",
        suggestion="등록된 부품 목록 보여줘", input_schema=PartsListArgs, data_kinds=("part_master",))

    def read(self, args: PartsListArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "part_master", "parts_list", "등록 부품 목록")
        code: str | None = None
        if args.class_code is not None:
            picked = pick_class(ctx, args.class_code)
            if isinstance(picked, SkillResult):
                return picked
            code = picked
        page = ctx.source.parts(q=args.q, class_code=code, page=args.page, size=page_size(ctx))
        cond = _cond(("검색어", args.q), ("클래스", args.class_code))
        if page.total == 0:
            exact = _link_parts(draft, [], {"class": code, "q": args.q}, expressible=args.page == 1)  # 비어 있어도 (필터된) 목록 화면이 그 내용이다(KAN-130 S11)
            return draft.finish("empty", f"{cond}에 맞는 등록 부품이 없어요. 검색어나 클래스를 바꿔 다시 물어보세요.", exact_link=exact)
        if not page.items:
            return draft.finish("empty", f"{page.page}쪽에는 부품이 없어요(전체 {page.total}건, 쪽당 {page.size}건). 앞쪽 번호로 다시 물어보세요.")
        draft.fact("조건에 맞는 등록 부품 수", page.total)
        draft.fact("현재 쪽", page.page)
        draft.fact("이 쪽에 표시한 부품 수", len(page.items))
        family = None
        if code is not None:  # 계열이 여럿인 상위 분류면 계열별 건수를 더한다
            family = family_counts(ctx, code, lambda family: ctx.source.parts(q=args.q, class_code=family, page=1, size=1).total)
            add_family_facts(draft, family, "등록 부품 수")
        rows = [[p.part_no, p.label, p.class_code, p.class_label, p.created_at] for p in page.items]
        more = page.total > (page.page - 1) * page.size + len(page.items)
        draft.table("등록 부품", ["품번", "이름", "클래스 코드", "클래스 이름", "등록 시각"], rows, more=more)
        for item in page.items:
            draft.ref("part", item.part_no)
        exact = _link_parts(draft, [p.part_no for p in page.items], {"class": code, "q": args.q}, expressible=args.page == 1)
        exact = exact and (len(page.items) != 1 or page.total == 1)  # 한 쪽에 한 건만 보여도 전체가 더 있으면 그 상세는 목록이 아니다
        return draft.finish(headline=_parts_headline(cond, page.total), exact_link=exact, detail=_list_detail(draft, ctx, page.items, page.total, page.page, family))


def _list_detail(draft: Draft, ctx: SkillContext, items: Sequence[PartSummary], total: int, page_no: int, family: FamilyCounts | None) -> list[str]:
    """등록 부품 목록의 상세 양식(KAN-130 S12): 분류별 `■ 육각볼트 (2건)` + 품번 줄·설명 줄 → 계열별 건수 → 나머지 안내.
    분류별 건수는 이 쪽에 보인 부품 수다(전체가 한 쪽이면 그 분류의 전체 수, 아니면 `이 쪽 N건`). 건수는 사실에도 싣는다."""
    keys = read_class_keys(ctx)
    views = read_views_soft(ctx, [p.part_no for p in items])
    groups: dict[str, list[PartSummary]] = {}
    for part in items:
        groups.setdefault(part.class_label, []).append(part)
    blocks: list[str] = []
    for label, parts in groups.items():
        draft.fact(f"{label} 이 쪽 부품 수", len(parts))
        title = count_title(label, len(parts)) if total == len(items) else f"{label} (이 쪽 {len(parts)}건)"
        blocks.append(section(title, [item(p.part_no, describe_part(views.get(p.part_no), keys, p.label)) for p in parts]))
    if family is not None and family.counts:
        blocks.append(section("계열별 건수", bullets(f"{name} {count}건" for name, count in family.counts)))
    if total > len(items):
        blocks.append(section("나머지", bullets([f"전체 {total}건 중 {page_no}쪽의 {len(items)}건을 보여 드렸어요",
                                                  "다음 쪽은 다시 물어보시거나 등록 부품 화면에서 볼 수 있어요"])))
    return blocks


def _parts_headline(cond: str, total: int) -> str:
    """found 첫 줄: 조건에 맞는 등록 부품 수(서버의 total)."""
    if cond == NO_CONDITION:
        return f"등록 부품은 {total}건이에요."
    return f"{cond}에 맞는 등록 부품은 {total}건이에요."


PARTS_LINK_LABEL = "등록 부품 목록 화면 열기"
PARTS_FILTER_SUFFIX = " 부품 보기"


def _link_parts(draft: Draft, part_nos: Sequence[str], pairs: dict[str, str | None] | None = None, *, expressible: bool = True) -> bool:
    """한 부품이면 그 상세, 여럿이면 목록 화면(화면이 읽는 조건 class·q가 있으면 그 조건이 걸린 목록). 부품은 방금 읽은 결과에 있으므로
    존재를 확인한 것이다. 링크가 적용한 조건을 전부 담았는지(바로 이동해도 되는지)를 돌려준다. pairs가 None이면 조건을 화면에 못 싣는 검색이다."""
    if len(part_nos) == 1:
        draft.link("part", f"{part_nos[0]} 부품 상세 열기", part_nos[0])
        return True
    if pairs is None:
        draft.link("parts", PARTS_LINK_LABEL)
        return False
    label = " · ".join(f"{name} '{value}'" for name, value in (("클래스", pairs.get("class")), ("검색어", pairs.get("q"))) if value)
    return screen_link(draft, "parts", PARTS_LINK_LABEL, f"{label}{PARTS_FILTER_SUFFIX}", pairs, expressible=expressible)


# ---------------------------------------------------------------- part_detail


class PartDetailArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_no: str = Field(min_length=1, max_length=CHAT_ID_MAX, description="우리 회사 품번(예 P-00000000001, B-10234). 협력사 품번이 아니다.")


class PartDetailSkill(ReadSkill[PartDetailArgs]):
    what = "부품 상세"
    spec = SkillSpec(
        skill_id="part_detail",
        description="품번 하나의 등록 부품 상세(클래스, 분류 경로, 속성 값, 연결 문서)를 알려 준다. 품번을 알고 사양을 묻는 질문이다.",
        suggestion="P-00000000001 상세 알려줘", input_schema=PartDetailArgs, data_kinds=("part_master",))

    def read(self, args: PartDetailArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "part_master", "part_detail", "등록 부품 상세")
        part = ctx.source.part(args.part_no)
        if part is None:
            return draft.finish("empty", f"품번 '{args.part_no}'에 해당하는 등록 부품이 없어요. 품번을 확인하거나 '등록 부품 목록 알려줘'로 찾아볼 수 있어요.")
        draft.fact("품번", part.part_no)
        draft.fact("이름", part.label)
        draft.fact("클래스", f"{part.class_label} ({part.class_code})")
        draft.fact("분류 경로", " > ".join(part.path_labels))
        draft.fact("등록 시각", part.created_at)
        draft.fact("연결 문서 수", len(part.documents))
        draft.table("속성 값", ["속성 코드", "속성", "값"], [[v.prop_key, v.label, v.display] for v in part.values])
        if part.documents:
            draft.table("연결 문서", ["문서 번호", "파일명", "검토 번호", "연결 시각"],
                        [[d.doc_no, d.filename, d.review_no, d.linked_at] for d in part.documents])
            for doc in part.documents[:ctx.max_rows]:
                draft.ref("document", doc.doc_id)
        draft.ref("part", part.part_no)
        draft.link("part", f"{part.part_no} 부품 상세 열기", part.part_no)
        return draft.finish(headline=f"{part.part_no} 부품은 {part.class_label} ({part.class_code}) 클래스예요.", detail=_detail_form(draft, ctx, part))


def _detail_form(draft: Draft, ctx: SkillContext, part: PartView) -> list[str]:
    """부품 상세의 상세 양식(KAN-130 S12): `■ 품번 이름`(속성을 `라벨 값` 줄로, 필수 속성 먼저) → 분류 → 연결 문서 → 협력사 연결 → 등록 정보.
    협력사는 코드(설정 skills.supplier_names가 켜져 있으면 이름)와 건수만 싣고 협력사 품번 값은 싣지 않는다(원칙 16). 값은 모두 사실·표에도 있다."""
    required = read_class_keys(ctx).required.get(part.class_code, frozenset())
    ordered = [*(v for v in part.values if v.prop_key in required), *(v for v in part.values if v.prop_key not in required)]
    return [b for b in (
        section(f"{part.part_no} {part.label}", [labelled(v.label, v.display) for v in ordered]),
        section("분류", [f"{part.class_label} ({part.class_code})", f"분류 경로 {' > '.join(part.path_labels)}"]),
        _documents_block(draft, ctx, part),
        _suppliers_block(draft, ctx, part),
        section("등록 정보", bullets([f"등록 시각 {part.created_at}"])),
    ) if b]


def _documents_block(draft: Draft, ctx: SkillContext, part: PartView) -> str:
    """`■ 연결 문서 (N건)`: 문서 번호 줄 + 파일명·검토 번호·연결 시각 줄을 앞쪽 몇 건만(나머지는 `외 N건`). 파일명은 사람이 올린 글이라 한 줄로 줄인다."""
    docs = part.documents
    cap = ctx.preview_rows or ctx.max_rows
    shown = docs[:min(cap, ctx.max_rows)]
    lines = [item(d.doc_no, describe([one_line(d.filename, ctx.quote_max_chars), f"검토 {d.review_no}", f"연결 {d.linked_at}"])) for d in shown]
    if len(docs) > len(shown):
        draft.fact("양식에 보인 문서 수", len(shown))  # `외 N건`의 N = 연결 문서 수 − 보인 문서 수
        lines.append(more(len(docs) - len(shown)))
    return section(count_title("연결 문서", len(docs)), lines)


def _suppliers_block(draft: Draft, ctx: SkillContext, part: PartView) -> str:
    """`■ 협력사 연결 (N건)`: 협력사(코드, 설정이 켜져 있으면 이름)마다 연결 건수. 협력사 품번 값은 싣지 않는다."""
    refs = part.supplier_parts
    if not refs:
        return ""
    names = {ref.supplier: ref.supplier_name if ctx.supplier_names else ref.supplier for ref in refs}
    counts = Counter(ref.supplier for ref in refs)
    texts = [f"{names[code]}: {n}건" for code, n in counts.items()]
    draft.fact("협력사 품번 연결 수", len(refs))
    draft.fact("협력사별 연결 수", " · ".join(texts))
    return section(count_title("협력사 연결", len(refs)), bullets(texts))


# ---------------------------------------------------------------- part_search


class CriterionArg(BaseModel):
    """속성 조건 하나. 같음은 value, 수치 범위는 min·max(하나 이상)."""

    model_config = ConfigDict(extra="forbid")

    property: str = Field(min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT, description="속성 코드나 이름(예 재질)")
    value: str | None = Field(default=None, min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT,
                              description="같음 값(예 SUS304, 30 mm).")
    min: str | None = Field(default=None, min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT, description="하한(포함). 수치만.")
    max: str | None = Field(default=None, min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT, description="상한(포함). 수치만.")
    unit: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX,
                             description="값에 붙일 단위(예 mm).")

    @model_validator(mode="after")
    def _equals_or_range(self) -> CriterionArg:
        if self.value is not None and (self.min is not None or self.max is not None):
            raise ValueError("value와 min·max는 함께 쓸 수 없다")
        if self.value is None and self.min is None and self.max is None:
            raise ValueError("value 또는 min·max 중 하나는 있어야 한다")
        return self


class PartSearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_code: ClassCode = Field(min_length=1, max_length=CHAT_ID_MAX, description="찾을 클래스(하위 포함). 코드나 이름.")
    criteria: list[CriterionArg] = Field(min_length=1, max_length=SEARCH_SCHEMA_MAX_CRITERIA, description="속성 조건 목록")
    mode: SearchMode = Field(default="all", description="all=모두 일치, similar=일부만 맞아도(점수순)")
    page: int = Field(default=1, ge=1, le=PAGE_MAX, description="쪽 번호")


class PartSearchSkill(ReadSkill[PartSearchArgs]):
    what = "부품 속성 검색"
    spec = SkillSpec(
        skill_id="part_search",
        description="속성 값 조건(재질, 나사 호칭, 길이 범위 등)으로 등록 부품을 찾는다. 값 정규화·단위 환산·판정은 서버가 한다. "
                    "클래스가 필요하고 속성 이름이 틀리면 쓸 수 있는 속성을 알려 준다. 비슷한 부품은 mode=similar.",
        suggestion="M8 SUS304 볼트 찾아줘", input_schema=PartSearchArgs, data_kinds=("part_master", "ontology"))

    def read(self, args: PartSearchArgs, ctx: SkillContext) -> SkillResult:
        code = pick_class(ctx, args.class_code)
        if isinstance(code, SkillResult):
            return code
        draft = Draft(ctx, "part_master", "part_search", "부품 속성 검색")
        props = ctx.source.search_properties(code)
        if props is None:
            return draft.finish("empty", f"클래스 '{args.class_code}'의 검색 속성을 찾지 못했어요.")
        resolved = _resolve_properties(args.criteria, props)
        if isinstance(resolved, str):
            return _property_help(draft, ctx, resolved, props, args.class_code)
        try:
            body = PartSearchIn(class_code=code, criteria=[_criterion(c, key) for c, key in resolved], mode=args.mode,
                                page=args.page, size=page_size(ctx))
        except ValidationError:
            return draft.finish("empty", "검색 조건의 값이 비었거나 너무 길어요. 값을 줄여 다시 물어보세요.")
        return self._search(draft, ctx, body, args)

    @staticmethod
    def _search(draft: Draft, ctx: SkillContext, body: PartSearchIn, args: PartSearchArgs) -> SkillResult:
        try:
            page = ctx.source.search_parts(body)
        except ChatSourceError as exc:
            if exc.code not in QUERY_REJECTED_CODES:
                raise
            return draft.finish("empty", f"클래스 '{body.class_code}'에서 검색하지 못했어요. {exc.message}")
        family = family_counts(ctx, body.class_code, lambda code: _family_total(ctx, args, code)) if page.total > 0 else None
        return _search_result(draft, ctx, page, family)


def _family_total(ctx: SkillContext, args: PartSearchArgs, family_code: str) -> int | None:
    """계열 하나에서 같은 조건에 맞는 부품 수. 이 계열에서 조건의 속성을 정하지 못하면(없는 속성·모호) None이다(조건을 쓸 수 없는 계열)."""
    props = ctx.source.search_properties(family_code)
    resolved = None if props is None else _resolve_properties(args.criteria, props)
    if resolved is None or isinstance(resolved, str):
        return None
    body = PartSearchIn(class_code=family_code, criteria=[_criterion(c, key) for c, key in resolved], mode=args.mode, page=1, size=1)
    return ctx.source.search_parts(body).total


def _match_properties(props: Sequence[SearchPropertyView], text: str) -> list[SearchPropertyView]:
    return match_property(props, text, lambda p: p.prop_key, lambda p: p.label)


def _resolve_properties(criteria: Sequence[CriterionArg], props: Sequence[SearchPropertyView]) -> list[tuple[CriterionArg, str]] | str:
    """조건마다 속성 코드를 정한다. 못 정하면(없음·모호·범위 불가) 문제를 설명하는 문장을 돌려준다."""
    out: list[tuple[CriterionArg, str]] = []
    for criterion in criteria:
        found = _match_properties(props, criterion.property)
        if len(found) != 1:
            kind = "여러 속성에 해당해요" if found else "이 클래스의 검색 속성에 없어요"
            return f"속성 '{criterion.property}'은(는) {kind}."
        if (criterion.min is not None or criterion.max is not None) and "range" not in found[0].kinds:
            return f"속성 '{found[0].label}'({found[0].prop_key})은(는) 범위 조건을 쓸 수 없어요. 같음 조건으로 지정해 주세요."
        out.append((criterion, found[0].prop_key))
    return out


def _property_help(draft: Draft, ctx: SkillContext, problem: str, props: Sequence[SearchPropertyView], class_text: str) -> SkillResult:
    """속성을 정하지 못했을 때: 쓸 수 있는 속성 목록을 후보 표로 안내한다(ambiguous)."""
    rows = [[p.prop_key, p.label, label_of(DATATYPE_LABELS, p.datatype), p.canonical_unit or "-",
             "·".join(label_of(KIND_LABELS, k) for k in p.kinds), yes_no(p.key)] for p in props]
    draft.table(f"'{class_text}'에서 검색에 쓸 수 있는 속성", ["속성 코드", "속성", "자료형", "기준 단위", "조건 종류", "핵심 속성"], rows)
    return draft.finish("ambiguous", f"{problem} 속성 코드 중에서 골라 다시 지정해 주세요.")


def _criterion(arg: CriterionArg, key: str) -> PartSearchCriterionIn:
    if arg.value is not None:
        return EqualsCriterionIn(kind="equals", prop_key=key, value=unit_str(arg.value, arg.unit))
    return RangeCriterionIn(kind="range", prop_key=key, min=_with_unit(arg.min, arg.unit), max=_with_unit(arg.max, arg.unit))


def _with_unit(value: str | None, unit: str | None) -> str | None:
    return unit_str(value, unit) if value else None


def _search_result(draft: Draft, ctx: SkillContext, page: PartSearchPage, family: FamilyCounts | None = None) -> SkillResult:
    shown = ", ".join(c.display for c in page.criteria)
    if page.total == 0:
        hint = "비슷한 부품(mode=similar)으로 다시 찾아 보세요." if page.mode == "all" else "조건을 줄여 다시 물어보세요."
        return draft.finish("empty", f"클래스 '{page.class_code}'에서 조건({shown})에 맞는 등록 부품이 없어요. {hint}")
    if not page.items:
        return draft.finish("empty", f"{page.page}쪽에는 부품이 없어요(전체 {page.total}건, 쪽당 {page.size}건). 앞쪽 번호로 다시 물어보세요.")
    draft.fact("검색 클래스", page.class_code)
    draft.fact("검색 방식", SEARCH_MODE_LABELS.get(page.mode, page.mode))
    draft.fact("일치한 부품 수", page.total)
    add_family_facts(draft, family, "일치 부품 수")
    draft.fact("현재 쪽", page.page)
    for number, criterion in enumerate(page.criteria, 1):
        notes = f" ({'; '.join(criterion.notes)})" if criterion.notes else ""
        draft.fact(f"해석한 조건 {number}", criterion.display + notes)
    labels = {c.prop_key: c.label for c in page.criteria}
    rows = [[h.part_no, h.label, h.class_code, h.score, _matched(h.matched, labels)] for h in page.items]
    more = page.total > (page.page - 1) * page.size + len(page.items)
    draft.table("검색 결과", ["품번", "이름", "클래스 코드", "일치도", "조건별 일치"], rows, more=more)
    for hit in page.items:
        draft.ref("part", hit.part_no)
    linked_exact = _link_parts(draft, [h.part_no for h in page.items])  # 속성 조건은 화면 주소에 싣지 못해 한 건일 때만 바로 이동한다
    exact = linked_exact and page.total == 1
    kind = "조건에 맞는" if page.mode == "all" else "비슷한"
    return draft.finish(headline=f"{kind} 부품은 {page.total}건이에요.", exact_link=exact, detail=_search_detail(draft, ctx, page, family))


def _search_detail(draft: Draft, ctx: SkillContext, page: PartSearchPage, family: FamilyCounts | None) -> list[str]:
    """속성 검색의 상세 양식(KAN-130 S12): `■ 검색 조건`(서버가 해석한 조건) → `■ 일치 부품 (N건)`(품번 줄·설명 줄) → 계열별 건수 → 제외한 분류.
    조건 문구는 사실 `해석한 조건 N`과 같다. 비슷한 부품(similar) 검색이면 설명 줄에 일치도를 덧붙인다."""
    conditions = [criterion.display + (f" ({'; '.join(criterion.notes)})" if criterion.notes else "") for criterion in page.criteria]
    keys = read_class_keys(ctx)
    views = read_views_soft(ctx, [h.part_no for h in page.items])
    shown = len(page.items)
    draft.fact("이 쪽에 표시한 부품 수", shown)
    lines = [item(h.part_no, [describe_part(views.get(h.part_no), keys, h.label), *([f"일치도 {h.score}"] if page.mode != "all" else [])])
             for h in page.items]
    if page.total > shown:
        lines.append(more(page.total - shown))
    blocks = [section("검색 조건", bullets([*conditions, f"검색 방식 {SEARCH_MODE_LABELS.get(page.mode, page.mode)}"])),
              section(count_title("일치 부품", page.total), lines)]
    if family is not None and family.counts:
        blocks.append(section("계열별 건수", bullets(f"{name} {count}건" for name, count in family.counts)))
    if family is not None and family.skipped:
        blocks.append(section("제외한 분류", bullets([f"{' · '.join(family.skipped)}: 이 조건을 쓸 수 없어 제외했어요"])))
    return blocks


def _matched(matches: Sequence[PartSearchMatchView], labels: dict[str, str]) -> str:
    """조건별 일치 요약: '재질 일치 / 길이 불일치 / 나사 호칭 값 없음'."""
    state = {True: "일치", False: "불일치", None: "값 없음"}
    return " / ".join(f"{labels.get(m.prop_key, m.prop_key)} {state[m.hit]}" for m in matches)


__all__ = ["ClassTreeSkill", "PartDetailSkill", "PartSearchSkill", "PartsListSkill"]
