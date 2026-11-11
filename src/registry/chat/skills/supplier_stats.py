"""협력사별 연결 부품 수 스킬 supplier_stats(KAN-130): 협력사마다 연결된 부품이 몇 개인지 개수만 알려 준다.

읽기 전용이고 ChatReadSource.supplier_part_counts()만 쓴다. 협력사 품번 값(문서에서 읽은 값 포함)은 읽지도 싣지도 않는다(원칙 16).
싣는 것은 협력사 코드·이름과 두 개수(연결된 협력사 품번 수, 그 품번이 가리키는 서로 다른 우리 품번 수)다.
협력사 이름은 설정(skills.supplier_names)이 켜져 있을 때만 싣는다(기본 꺼짐: 협력사 코드만). 협력사·클래스 이름으로 분기하지 않고 입력 문자열을 읽은 목록과 맞춰 볼 뿐이다(원칙 1).
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

from registry.chat import form
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, match_text
from registry.chat.skills.formtools import cut_facts, list_limit
from registry.chat.source import SupplierPartCount
from registry.contracts import CHAT_ID_MAX

SEPARATOR = " · "


class SupplierStatsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier: str | None = Field(
        default=None, min_length=1, max_length=CHAT_ID_MAX,
        description="이 협력사(코드나 이름)만 센다. 협력사 품번이 아니다. 생략하면 모든 협력사를 협력사별로 센다.")


class SupplierStatsSkill(ReadSkill[SupplierStatsArgs]):
    what = "협력사별 부품 수"
    spec = SkillSpec(
        skill_id="supplier_stats",
        description="협력사별로 연결된 우리 부품이 몇 개인지 센다. '협력사별로 연결된 부품이 몇 개야?', '협력사 A 부품 몇 개?' 같은 질문에 쓴다. "
                    "개수만 알려 주고 협력사 품번 값은 말하지 않는다. 부품 목록·속성 분포는 parts_list·part_stats를 쓴다.",
        suggestion="협력사별 부품 수 알려줘", input_schema=SupplierStatsArgs, data_kinds=("part_master",))

    def read(self, args: SupplierStatsArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "part_master", "supplier_part_counts", "협력사별 연결 부품 수")
        rows = ctx.source.supplier_part_counts()
        if not rows:
            return draft.finish("empty", "등록된 협력사가 없어요.")
        chosen = rows
        if args.supplier is not None:
            chosen = match_text(rows, args.supplier, lambda r: r.supplier, (lambda r: r.name) if ctx.supplier_names else (lambda r: r.supplier))
            if not chosen:
                self._table(draft, rows, ctx)
                return draft.finish("empty", f"협력사 '{args.supplier}'을(를) 찾지 못했어요. 아래 협력사 {'코드나 이름' if ctx.supplier_names else '코드'}로 다시 물어보세요.")
            if len(chosen) > 1:
                self._table(draft, chosen, ctx)
                return draft.finish("ambiguous", f"'{args.supplier}'에 해당하는 협력사가 여러 곳이에요. 협력사 코드 중 하나로 다시 지정해 주세요.")
        ordered = sorted(chosen, key=lambda r: (-r.part_count, r.supplier))
        linked = [r for r in ordered if r.part_count]
        draft.fact("협력사 수", len(ordered))
        draft.fact("연결된 부품이 있는 협력사 수", len(linked))
        draft.fact("연결 부품 수 합계", sum(r.part_count for r in ordered))  # 한 품번이 여러 협력사에 걸리면 겹쳐 센다(협력사별 수의 합)
        shown = ctx.preview_rows or ctx.max_rows
        draft.fact("협력사별 연결 부품 수", _join(ordered, shown, ctx.supplier_names))
        self._table(draft, ordered, ctx)
        draft.link("parts", "등록 부품 목록 화면 열기")
        shown_rows = ordered[:list_limit(ctx)]  # 상세 양식은 표에 있는 행만 보인다(표 행 상한 안, 두 줄 항목 상한)
        cut_facts(draft, "협력사", len(ordered), len(shown_rows))
        detail = _detail(ordered, shown_rows, args.supplier is not None, ctx.supplier_names)
        return draft.finish(headline=self._headline(ordered, args.supplier is not None, ctx.supplier_names), exact_link=False,  # 협력사별 집계는 부품 화면이 보이지 못한다(KAN-130 S11)
                            detail=detail)

    @staticmethod
    def _table(draft: Draft, rows: Sequence[SupplierPartCount], ctx: SkillContext) -> None:
        ordered = sorted(rows, key=lambda r: (-r.part_count, r.supplier))
        if ctx.supplier_names:
            draft.table("협력사별 연결 부품 수", ["협력사 코드", "협력사", "연결된 협력사 품번 수", "연결 부품 수"],
                        [[r.supplier, r.name, r.supplier_part_count, r.part_count] for r in ordered])
            return
        draft.table("협력사별 연결 부품 수", ["협력사 코드", "연결된 협력사 품번 수", "연결 부품 수"],
                    [[r.supplier, r.supplier_part_count, r.part_count] for r in ordered])

    @staticmethod
    def _headline(rows: Sequence[SupplierPartCount], single: bool, names: bool) -> str:
        if single:
            row = rows[0]
            who = f"{row.name}({row.supplier})" if names else row.supplier
            return f"{who}에 연결된 부품은 {row.part_count}개예요."
        total = sum(r.part_count for r in rows)
        return f"협력사 {len(rows)}곳에 연결된 부품은 협력사별 합계로 {total}개예요."


def _detail(rows: Sequence[SupplierPartCount], shown: Sequence[SupplierPartCount], single: bool, names: bool) -> list[str]:
    """상세 양식(KAN-130 S14): 협력사마다 코드 줄 + 개수 줄, 그 뒤에 알아 둘 점. 이름은 설정이 켜졌을 때만, 협력사 품번 값은 싣지 않는다(개수만)."""
    lines = [form.item(r.supplier, [*([r.name] if names else []), f"연결 부품 {r.part_count}개", f"협력사 품번 {r.supplier_part_count}건"]) for r in shown]
    if len(rows) > len(shown):
        lines.append(form.more(len(rows) - len(shown)))
    notes = [f"연결된 부품이 있는 협력사는 {sum(1 for r in rows if r.part_count)}곳이에요."]
    if not single:
        notes.append("한 부품이 여러 협력사에 연결되면 협력사마다 겹쳐 세요.")
    return [form.section(f"협력사별 연결 부품 수 ({len(rows)}곳)", lines), form.section("알아 둘 점", form.bullets(notes))]


def _join(rows: Sequence[SupplierPartCount], limit: int, names: bool) -> str:
    """'협력사A: 5개 · 협력사B: 2개 · 외 N곳'(이름을 숨기면 협력사 코드). limit곳까지 보이고 나머지는 '외 N곳'으로 줄인다."""
    parts = [f"{r.name if names else r.supplier}: {r.part_count}개" for r in rows[:limit]]
    if len(rows) > limit:
        parts.append(f"외 {len(rows) - limit}곳")
    return SEPARATOR.join(parts)


__all__ = ["SupplierStatsSkill"]
