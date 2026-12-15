"""협력사 단가 스킬 supplier_prices(KAN-supplier-price 8절): (협력사, 부품) 쌍의 단가와 통화를 읽어 알려 준다.

읽기 전용이고 ChatReadSource.supplies()·part()·supplier_part_counts()만 쓴다. 질문 유형은 셋이다.
- 한 부품의 협력사별 단가(part_no)
- 한 협력사가 단가를 등록한 부품(supplier). 둘 다 주면 그 쌍의 단가 하나
- 한 부품의 통화별 최저·최고 단가 비교(part_no + compare)

단가는 저장소가 준 정규형 십진 문자열 그대로 싣고(float으로 바꾸지 않는다), 통화가 다르면 합산·환산·평균을 하지 않고 통화별로 따로 보인다.
최저·최고도 같은 통화 안에서만 견주고, 단가 크기 비교는 Decimal로 한다. 값은 모두 코드가 가져온 사실이고 이 스킬은 상세 양식(detail)으로 답하므로
답 문장에 LLM이 끼지 않는다. 협력사 품번 값·문서 출처는 읽지도 싣지도 않는다(원칙 16). 협력사·통화 이름으로 분기하지 않는다(원칙 1).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from registry.chat import form
from registry.chat.errors import ChatSourceError
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, match_text, page_size
from registry.chat.skills.formtools import cut_facts, list_limit
from registry.chat.source import SupplierPartCount, SupplyRow
from registry.contracts import CHAT_ID_MAX

SEPARATOR = " · "
LOWEST, HIGHEST = "최저", "최고"
PRICE_UNREADABLE = "SUPPLY_PRICE_UNREADABLE"  # 저장된 단가를 숫자로 읽지 못할 때의 오류 코드(저장 형식 위반이라 장애로 본다)

PartNo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=CHAT_ID_MAX)]


class SupplierPricesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_no: PartNo | None = Field(default=None, description="우리 회사 품번(예 P-00000000001). 협력사 품번이 아니다.")
    supplier: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX, description="협력사 코드나 이름. part_no와 함께 주면 그 쌍의 단가.")
    compare: bool = Field(default=False, description="true면 한 부품의 통화별 최저·최고 단가(part_no만 줄 때).")

    @model_validator(mode="after")
    def _has_a_target(self) -> SupplierPricesArgs:
        if self.part_no is None and self.supplier is None:
            raise ValueError("part_no나 supplier 중 하나는 있어야 한다")
        if self.compare and (self.part_no is None or self.supplier is not None):
            raise ValueError("compare는 part_no만 있을 때 쓴다")
        return self


@dataclass(frozen=True)
class _Fetched:
    """읽은 단가 행(조회 순서 그대로)과 조건에 맞는 전체 건수. complete가 아니면 앞쪽 일부만 읽은 것이다."""

    rows: tuple[SupplyRow, ...]
    total: int

    @property
    def complete(self) -> bool:
        return len(self.rows) >= self.total


class SupplierPricesSkill(ReadSkill[SupplierPricesArgs]):
    what = "협력사 단가"
    spec = SkillSpec(
        skill_id="supplier_prices",
        description="부품의 협력사별 단가와 통화를 알려 준다. '이 부품 협력사별 단가', '협력사 A가 파는 부품 단가', '통화별 최저가·최고가'에 쓴다. "
                    "통화가 다르면 환산·합산 없이 통화별로 말한다.",
        suggestion="부품 협력사별 단가 알려줘", input_schema=SupplierPricesArgs, data_kinds=("part_master",))

    def read(self, args: SupplierPricesArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "part_master", "supplies", "협력사 단가")
        suppliers = ctx.source.supplier_part_counts() if args.supplier is not None or ctx.supplier_names else []
        names = {s.supplier: s.name for s in suppliers} if ctx.supplier_names else {}
        code: str | None = None
        if args.supplier is not None:
            picked = _pick_supplier(draft, ctx, suppliers, args.supplier)
            if isinstance(picked, SkillResult):
                return picked
            code = picked
        part_no: str | None = None
        if args.part_no is not None:
            part = ctx.source.part(args.part_no)
            if part is None:
                return draft.finish("empty", f"품번 '{args.part_no}'에 해당하는 등록 부품이 없어요. 품번을 확인하거나 '등록 부품 목록 알려줘'로 찾아볼 수 있어요.")
            part_no = part.part_no
        fetched = _fetch(ctx, code, part_no, everything=args.compare)
        if not fetched.rows:
            return draft.finish("empty", _empty_reason(code, part_no, names))
        if args.compare and not fetched.complete:
            return SkillResult(outcome="error", reason=f"{self.what}을(를) 모두 읽지 못해 최저·최고를 가릴 수 없어요. 협력사가 너무 많아요(단가 {fetched.total}건 중 {len(fetched.rows)}건만 읽었어요).")
        groups = _by_currency(fetched.rows)
        if part_no is not None:
            draft.ref("part", part_no)
            draft.link("part", f"{part_no} 부품 상세 열기", part_no)
        view = _View(draft, ctx, names, code, part_no, fetched, groups)
        return view.compare() if args.compare else view.listing()


class _View:
    """읽은 단가를 사실·표·상세 양식으로 옮긴다. 통화마다 따로 그리고 통화를 가로지르는 값은 만들지 않는다."""

    def __init__(self, draft: Draft, ctx: SkillContext, names: dict[str, str], supplier: str | None, part_no: str | None,
                 fetched: _Fetched, groups: dict[str, list[SupplyRow]]) -> None:
        self.draft, self.ctx, self.names = draft, ctx, names
        self.supplier, self.part_no, self.fetched, self.groups = supplier, part_no, fetched, groups

    # ---------------------------------------------------------------- 목록(협력사별 단가 · 협력사가 파는 부품 · 한 쌍)

    def listing(self) -> SkillResult:
        draft, ctx, fetched = self.draft, self.ctx, self.fetched
        by_part = self.part_no is None  # 협력사만 줬으면 행의 구분 값이 품번이다
        if self.part_no is not None:
            draft.fact("품번", self.part_no)
        if self.supplier is not None:
            draft.fact("협력사", self._who(self.supplier))
        draft.fact("단가가 등록된 부품 수" if by_part else "단가가 등록된 협력사 수", fetched.total)
        if not fetched.complete:
            draft.fact("조회한 단가 수", len(fetched.rows))
        draft.fact("통화 종류", SEPARATOR.join(self.groups))
        shown = ctx.preview_rows or ctx.max_rows
        ordered = [row for rows in self.groups.values() for row in rows]
        draft.fact("부품별 단가" if by_part else "협력사별 단가", self._join(ordered, shown, by_part))
        blocks: list[str] = []
        for currency, rows in self.groups.items():
            self._table(currency, rows, by_part)
            blocks.append(self._block(currency, rows, by_part))
        pair = self.part_no is not None and self.supplier is not None
        if pair:
            draft.fact("단가", price_text(ordered[0]))
        notes = self._notes()  # 일부만 읽었으면 표가 more=True라 Draft가 TRUNCATED_RESULT 경고를 붙인다
        blocks.append(form.section("알아 둘 점", form.bullets(notes)))
        return draft.finish(headline=self._headline(ordered[0], by_part, pair), exact_link=False, detail=[b for b in blocks if b])  # 부품 상세 화면은 단가 목록을 보이지 못한다

    def _headline(self, first: SupplyRow, by_part: bool, pair: bool) -> str:
        if pair:
            return f"{self._who(first.supplier)}의 {first.part_no} 단가는 {price_text(first)}예요."
        if by_part:
            return f"{self._who(self.supplier or '')}에 단가가 등록된 부품은 {self.fetched.total}개예요."
        return f"{self.part_no}의 단가가 등록된 협력사는 {self.fetched.total}곳이에요."

    def _table(self, currency: str, rows: Sequence[SupplyRow], by_part: bool) -> None:
        title = f"{currency} 단가"
        if by_part:
            self.draft.table(title, ["품번", "단가", "통화"], [[r.part_no, r.unit_price, r.currency] for r in rows], more=not self.fetched.complete)
        elif self.ctx.supplier_names:
            self.draft.table(title, ["협력사 코드", "협력사", "단가", "통화"],
                             [[r.supplier, self.names.get(r.supplier, ""), r.unit_price, r.currency] for r in rows], more=not self.fetched.complete)
        else:
            self.draft.table(title, ["협력사 코드", "단가", "통화"], [[r.supplier, r.unit_price, r.currency] for r in rows], more=not self.fetched.complete)

    def _block(self, currency: str, rows: Sequence[SupplyRow], by_part: bool) -> str:
        """통화 하나의 상세 줄들. 표에 있는 행만 보이고(표 행 상한 안, 두 줄 항목 상한) 나머지는 `외 N건`이다."""
        draft = self.draft
        label = f"조회한 {currency} 단가 수" if not self.fetched.complete else f"{currency} 단가 수"
        draft.fact(label, len(rows))
        shown = rows[:list_limit(self.ctx)]
        cut_facts(draft, f"{currency} 단가", len(rows), len(shown), total_label=label)
        lines = [form.item(r.part_no if by_part else r.supplier,
                           [*([] if by_part or not self.names.get(r.supplier) else [self.names[r.supplier]]), f"단가 {price_text(r)}"]) for r in shown]
        if len(rows) > len(shown):
            lines.append(form.more_at_least(len(rows) - len(shown)) if not self.fetched.complete else form.more(len(rows) - len(shown)))
        return form.section(f"{currency} 단가", lines)

    def _notes(self) -> list[str]:
        notes: list[str] = []
        if len(self.groups) > 1:
            notes.append("통화가 다른 단가는 합산·환산하지 않고 통화별로 따로 보여 드려요.")
        if not self.fetched.complete:
            notes.append(f"단가 {self.fetched.total}건 중 앞쪽 {len(self.fetched.rows)}건만 조회했어요.")
        return notes

    def _join(self, rows: Sequence[SupplyRow], limit: int, by_part: bool) -> str:
        """'협력사A: 120 통화 · 협력사B: 0.9 통화 · 외 N건'(통화는 통화 코드). limit건까지 보이고 나머지는 '외 N건'이다(전체 건수는 사실 `단가가 등록된 …`)."""
        parts = [f"{r.part_no if by_part else self._who_short(r.supplier)}: {price_text(r)}" for r in rows[:limit]]
        if len(rows) > limit:
            parts.append(f"외 {len(rows) - limit}건")
        return SEPARATOR.join(parts)

    # ---------------------------------------------------------------- 통화별 최저·최고 비교

    def compare(self) -> SkillResult:
        draft, ctx = self.draft, self.ctx
        draft.fact("품번", self.part_no or "")
        draft.fact("단가가 등록된 협력사 수", self.fetched.total)
        draft.fact("통화 종류", SEPARATOR.join(self.groups))
        rows_out: list[list[str]] = []
        lines: list[str] = []
        single: list[str] = []
        limit = ctx.preview_rows or ctx.max_rows
        for currency, rows in self.groups.items():
            low, high = rows[0], rows[-1]  # 같은 통화 안에서 단가 오름차순으로 정렬돼 있다
            draft.fact(f"{currency} 협력사 수", len(rows))
            description = [f"협력사 {len(rows)}곳"]
            for kind, edge in ((LOWEST, low), (HIGHEST, high)):
                holders = self._holders(rows, edge.unit_price, limit)
                draft.fact(f"{currency} {kind} 단가", edge.unit_price)
                draft.fact(f"{currency} {kind} 단가 협력사", holders)
                rows_out.append([currency, kind, edge.unit_price, holders])
                description.append(f"{kind} {price_text(edge)} ({holders})")
            if len(rows) == 1:
                single.append(currency)
            lines.append(form.item(currency, description))
        draft.table("통화별 최저·최고 단가", ["통화", "구분", "단가", "협력사"], rows_out)
        notes = ["같은 통화끼리만 견줬고, 통화가 다른 단가는 환산하지 않아요."] if len(self.groups) > 1 else ["단가는 환산하지 않고 등록된 통화 그대로예요."]
        if single:
            notes.append(f"협력사가 한 곳뿐인 통화({SEPARATOR.join(single)})는 최저와 최고가 같아요.")
        detail = [form.section("통화별 최저·최고 단가", lines), form.section("알아 둘 점", form.bullets(notes))]
        return draft.finish(headline=f"{self.part_no}의 통화별 최저·최고 단가를 같은 통화끼리만 견줬어요.", exact_link=False, detail=[b for b in detail if b])

    def _holders(self, rows: Sequence[SupplyRow], price: str, limit: int) -> str:
        """그 단가를 가진 협력사(같은 값이 여럿이면 모두). 이름 설정이 꺼져 있으면 코드."""
        edge = Decimal(price)
        owners = [self._who_short(r.supplier) for r in rows if _decimal(r) == edge]
        shown = SEPARATOR.join(owners[:limit])
        return f"{shown} 외 {len(owners) - limit}곳" if len(owners) > limit else shown

    # ---------------------------------------------------------------- 협력사 표기

    def _who(self, code: str) -> str:
        name = self.names.get(code)
        return f"{name}({code})" if name else code

    def _who_short(self, code: str) -> str:
        return self.names.get(code) or code


def price_text(row: SupplyRow) -> str:
    """'단가 통화코드'(예 `120 XXX`). 단가는 저장 문자열 그대로이고 통화 코드를 바로 뒤에 붙인다(숫자만 떼어 쓰이지 않게)."""
    return f"{row.unit_price} {row.currency}"


def _decimal(row: SupplyRow) -> Decimal:
    try:
        return Decimal(row.unit_price)
    except InvalidOperation as exc:
        raise ChatSourceError(PRICE_UNREADABLE, "저장된 단가를 숫자로 읽지 못했습니다") from exc


def _by_currency(rows: Sequence[SupplyRow]) -> dict[str, list[SupplyRow]]:
    """통화 코드순으로 묶고 통화 안에서는 단가 오름차순(같으면 협력사 코드·품번순). 통화를 가로지르는 정렬·집계는 하지 않는다."""
    groups: dict[str, list[SupplyRow]] = {}
    for row in rows:
        groups.setdefault(row.currency, []).append(row)
    return {cur: sorted(groups[cur], key=lambda r: (_decimal(r), r.supplier, r.part_no)) for cur in sorted(groups)}


def _fetch(ctx: SkillContext, supplier: str | None, part_no: str | None, *, everything: bool) -> _Fetched:
    """단가 행 읽기. 목록은 한 쪽(표 행 상한)만, 비교(everything)는 훑기 상한(filter_scan_rows)까지 쪽을 넘겨 가며 읽는다."""
    size = page_size(ctx)
    cap = (ctx.filter_scan_rows or ctx.max_rows) if everything else size
    rows: list[SupplyRow] = []
    total, number = 0, 1
    while True:
        page = ctx.source.supplies(supplier=supplier, part_no=part_no, page=number, size=size)
        rows.extend(page.items)
        total = page.total
        if not page.items or len(rows) >= total or len(rows) >= cap or not everything:
            break
        number += 1
    return _Fetched(rows=tuple(rows[:cap]), total=total)


def _pick_supplier(draft: Draft, ctx: SkillContext, suppliers: Sequence[SupplierPartCount], text: str) -> str | SkillResult:
    """입력(코드나 이름)을 협력사 코드로. 이름은 설정(skills.supplier_names)이 켜졌을 때만 맞춘다. 없으면 empty, 여럿이면 ambiguous(후보 표)."""
    if not suppliers:
        return draft.finish("empty", "등록된 협력사가 없어요.")
    found = match_text(suppliers, text, lambda s: s.supplier, (lambda s: s.name) if ctx.supplier_names else (lambda s: s.supplier))
    if len(found) == 1:
        return found[0].supplier
    _supplier_table(draft, found or suppliers, ctx)
    if not found:
        return draft.finish("empty", f"협력사 '{text}'을(를) 찾지 못했어요. 아래 협력사 {'코드나 이름' if ctx.supplier_names else '코드'}로 다시 물어보세요.")
    return draft.finish("ambiguous", f"'{text}'에 해당하는 협력사가 여러 곳이에요. 협력사 코드 중 하나로 다시 지정해 주세요.")


def _supplier_table(draft: Draft, rows: Sequence[SupplierPartCount], ctx: SkillContext) -> None:
    ordered = sorted(rows, key=lambda s: s.supplier)
    if ctx.supplier_names:
        draft.table("협력사", ["협력사 코드", "협력사"], [[s.supplier, s.name] for s in ordered])
    else:
        draft.table("협력사", ["협력사 코드"], [[s.supplier] for s in ordered])


def _empty_reason(supplier: str | None, part_no: str | None, names: dict[str, str]) -> str:
    who = f"{names[supplier]}({supplier})" if supplier in names else supplier
    if part_no is not None and supplier is not None:
        return f"{who}는 {part_no}에 단가를 등록하지 않았어요."
    if part_no is not None:
        return f"{part_no}에는 단가가 등록된 협력사가 아직 없어요."
    return f"{who}에는 단가가 등록된 부품이 아직 없어요."


__all__ = ["SupplierPricesSkill"]
