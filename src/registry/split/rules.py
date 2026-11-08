"""분할 규칙(CR-012 3.3절 규칙 1·2). 규칙은 SplitRule 전략이고 DEFAULT_RULES의 순서가 우선순위다.

표기 판정은 ontology.terms.term_in_text, 표기는 스냅샷(class_terms·property_terms·property_seen)에서만 읽는다.
클래스·속성 이름을 코드에 쓰지 않는다(원칙 1). 품명 칸 단어는 파서가 layout의 item_col로 이미 판정해 넘긴다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from registry.config import SplitSettings
from registry.ontology.compiled import CompiledOntology
from registry.ontology.terms import term_in_text
from registry.parsing.base import DocLayout, HeadingLayout, ParseError, TableLayout
from registry.split.model import CandidatePlan, OptionMethod, SplitOption, SplitReason, unowned_block_ids
from registry.text_safety import strip_category_c

ATTRIBUTE_FIRST_COLUMN_RATIO = 0.5
"""첫 열 값이 property_terms에 맞는 행의 비율이 이 값 이상이면 '항목 | 값' 속성표라 부품 목록이 아니다(CR-012 3.3절 '절반 미만')."""
MIN_TABLE_ROWS = 2
"""표를 '여러 행'으로 보는 데이터 행 수. 이 수 미만(한 행뿐인 표)은 부품 하나의 사양 표라 나눌지 묻지 않는다."""


@dataclass(frozen=True)
class RuleContext:
    layout: DocLayout
    snapshot: CompiledOntology
    cfg: SplitSettings
    class_terms: list[str]
    property_terms: list[str]
    position: dict[str, int]  # block_id -> 원문 순서

    @classmethod
    def build(cls, layout: DocLayout, snapshot: CompiledOntology, cfg: SplitSettings) -> RuleContext:
        return cls(layout=layout, snapshot=snapshot, cfg=cfg, class_terms=snapshot.class_terms(),
                   property_terms=snapshot.property_terms(),
                   position={b["block_id"]: i for i, b in enumerate(layout.blocks)})

    def text_of(self, block_id: str) -> str:
        return self.layout.blocks[self.position[block_id]]["text"]


@dataclass(frozen=True)
class RuleOutcome:
    """규칙이 낸 판단. split이 있으면 그 규칙이 문서를 나눈다. 없으면 '나누지 않되 애매하다'(reasons가 이유, alternative가 물러난 안)."""

    split: SplitOption | None = None
    alternative: SplitOption | None = None
    reasons: tuple[SplitReason, ...] = ()


class SplitRule(Protocol):
    """처음 맞는 규칙 하나만 쓴다. 해당 없음이면 None. LLM 분할 보조나 다른 문서 구조 규칙도 같은 모양으로 끼운다."""

    def __call__(self, ctx: RuleContext) -> RuleOutcome | None: ...


def hits(terms: Sequence[str], text: str) -> bool:
    return any(term_in_text(term, text) for term in terms)


def candidate_label(text: str, max_chars: int) -> str:
    """표시 이름: 줄바꿈을 공백으로, 유니코드 범주 C(제어·서식·양방향) 문자를 지우고(policy.display_name과 같은 기준) 자른다."""
    one_line = " ".join(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
    return strip_category_c(one_line).strip()[:max_chars]


def build_option(ctx: RuleContext, method: OptionMethod, owned: list[list[str]], labels: list[str]) -> SplitOption:
    """자기 블록 목록으로 분할안을 만든다. 자기 블록이 아닌 블록은 모든 후보의 공통 블록이다(상한은 보지 않는다)."""
    common = unowned_block_ids((b["block_id"] for b in ctx.layout.blocks), owned)
    candidates = [CandidatePlan(candidate_no=no, block_ids=list(ids), common_block_ids=list(common),
                                label=candidate_label(label, ctx.cfg.label_max_chars))
                  for no, (ids, label) in enumerate(zip(owned, labels, strict=True), start=1)]
    return SplitOption(method=method, candidates=candidates)


def primary_option(ctx: RuleContext, option: SplitOption) -> SplitOption:
    """문서를 실제로 나누는 안. 후보 수가 상한을 넘으면 ParseError(일부만 처리하지 않는다)."""
    maximum = ctx.cfg.max_candidates
    if len(option.candidates) > maximum:
        raise ParseError(f"후보 {len(option.candidates)}개가 상한 {maximum}개를 넘습니다. 파일을 나눠 올려 주세요")
    return option


def fallback_option(ctx: RuleContext, option: SplitOption) -> SplitOption | None:
    """규칙이 물러난 안. 상한을 넘으면 버린다(문서는 나누지 않고 진행할 수 있으므로 실패시키지 않는다)."""
    return option if len(option.candidates) <= ctx.cfg.max_candidates else None


# ---------------------------------------------------------------- 규칙 1: 표 행


def _is_attribute_table(ctx: RuleContext, table: TableLayout) -> bool:
    """첫 열이 속성 이름인 '항목 | 값' 표(부품 목록이 아니다)."""
    attribute_rows = sum(hits(ctx.property_terms, cell) for cell in table.first_cells)
    return attribute_rows >= ATTRIBUTE_FIRST_COLUMN_RATIO * len(table.first_cells)


def _list_rows(ctx: RuleContext, table: TableLayout) -> list[str] | None:
    """부품 목록형 표면 후보 행의 블록 id, 아니면 None(데이터 행 2개 미만, 속성표, 후보 행 2개 미만 포함)."""
    if len(table.block_ids) < 2:
        return None
    named = table.item_col is not None and len(table.item_cells) == len(table.block_ids)
    by_properties = sum(hits(ctx.property_terms, cell) for cell in table.header) >= ctx.cfg.min_header_property_terms
    if not (named or by_properties):
        return None
    if _is_attribute_table(ctx, table):
        return None
    rows = ([bid for bid, cell in zip(table.block_ids, table.item_cells, strict=True) if cell.strip()]
            if named else list(table.block_ids))
    return rows if len(rows) >= 2 else None


def _rows_option(ctx: RuleContext, rows: list[str]) -> SplitOption:
    return build_option(ctx, "table_rows", [[bid] for bid in rows], [ctx.text_of(bid) for bid in rows])


def table_rows_rule(ctx: RuleContext) -> RuleOutcome | None:
    listed = [rows for table in ctx.layout.tables if (rows := _list_rows(ctx, table)) is not None]
    if len(listed) == 1:
        return RuleOutcome(split=primary_option(ctx, _rows_option(ctx, listed[0])))
    if len(listed) > 1:
        return RuleOutcome(reasons=("multiple_part_tables",))
    for table in ctx.layout.tables:  # 부품 목록형이 아닌 표에 클래스 표기가 든 행이 여럿이면 신호만 남긴다
        rows = [bid for bid in table.block_ids if hits(ctx.class_terms, ctx.text_of(bid))]
        if len(rows) >= 2:
            return RuleOutcome(alternative=fallback_option(ctx, _rows_option(ctx, rows)),
                               reasons=("class_rows_without_item_column",))
    return None


# ---------------------------------------------------------------- 규칙 2: 제목 섹션


def _sections_option(ctx: RuleContext, starts: list[int], labels: list[str]) -> SplitOption:
    """제목 블록 위치마다 다음 제목 블록 바로 앞까지(마지막은 문서 끝까지)가 후보의 블록이다."""
    ids = [b["block_id"] for b in ctx.layout.blocks]
    ends = [*starts[1:], len(ids)]
    return build_option(ctx, "sections", [ids[s:e] for s, e in zip(starts, ends, strict=True)], labels)


def _share_a_property(ctx: RuleContext, option: SplitOption) -> bool:
    """어떤 속성이 후보 2개 이상에 함께 나오는가. 부품 하나짜리 사양서의 섹션은 서로 다른 속성을 다룬다."""
    found = [{key for key in ctx.snapshot.properties
              if ctx.snapshot.property_seen(key, [ctx.layout.blocks[ctx.position[bid]] for bid in c.block_ids])}
             for c in option.candidates]
    return any(sum(key in seen for seen in found) >= 2 for key in set().union(*found))


def _candidate_headings(ctx: RuleContext) -> list[HeadingLayout] | None:
    """후보가 될 제목들(원문 순서). 얕은 수준부터 내려가며 '같은 수준 제목이 2개 이상이고 그중 클래스 표기 제목이 2개 이상'인
    첫 수준을 고른다. 문서 제목·'1. 개요' 같은 얕은 수준 제목이 반복돼도 그 수준에 클래스 표기가 없으면 더 깊은 수준을 본다."""
    for level, n in sorted(Counter(h.level for h in ctx.layout.headings).items()):
        if n < 2:
            continue
        same = sorted((h for h in ctx.layout.headings if h.level == level), key=lambda h: ctx.position[h.block_id])
        if sum(hits(ctx.class_terms, h.text) for h in same) >= 2:
            return same
    return None


def sections_rule(ctx: RuleContext) -> RuleOutcome | None:
    layout = ctx.layout
    same = _candidate_headings(ctx)
    if same is None:
        return None
    level = same[0].level
    starts = [ctx.position[h.block_id] for h in same]
    # 숨은 제목은 경계가 될 수 없고, 얕은 수준 제목이 후보 제목 뒤에 다시 나오면 구조가 예상 밖이다: 나누지 않는다
    if layout.hidden_headings or any(h.level < level and ctx.position[h.block_id] > starts[0] for h in layout.headings):
        return RuleOutcome(reasons=("hidden_headings",))
    option = _sections_option(ctx, starts, [h.text for h in same])
    if not _share_a_property(ctx, option):
        return RuleOutcome(alternative=fallback_option(ctx, option), reasons=("no_shared_property",))
    return RuleOutcome(split=primary_option(ctx, option))


# ---------------------------------------------------------------- 규칙 3: 이름 칸을 못 찾은 표


def _unclassified_rows(ctx: RuleContext, table: TableLayout) -> list[str] | None:
    """품명 칸이 없고 부품 목록형도 속성표도 아닌 표의 데이터 행(여러 부품일 수 있는 구조), 아니면 None.
    품명 칸이 있는 표(행이 하나뿐이거나 이름이 빈 행뿐인 경우 포함)는 규칙 1이 판정한 것이라 여기서 다시 묻지 않는다."""
    if table.item_col is not None or len(table.block_ids) < MIN_TABLE_ROWS or _is_attribute_table(ctx, table):
        return None
    return list(table.block_ids)


def unclassified_table_rule(ctx: RuleContext) -> RuleOutcome | None:
    """모르면 사람에게 묻는다: 이름 칸을 찾지 못한 표에 데이터 행이 여럿이면 나누지 않되 확인을 받는다.
    제목 섹션 규칙이 이미 나누거나 확인을 받는 문서는 그 규칙이 정한다. 표가 둘 이상이면 어느 표인지 몰라 안을 남기지 않는다."""
    found = [rows for table in ctx.layout.tables if (rows := _unclassified_rows(ctx, table)) is not None]
    if not found:
        return None
    alternative = fallback_option(ctx, _rows_option(ctx, found[0])) if len(found) == 1 else None
    return RuleOutcome(alternative=alternative, reasons=("unclassified_table_rows",))


DEFAULT_RULES: tuple[SplitRule, ...] = (table_rows_rule, sections_rule, unclassified_table_rule)
