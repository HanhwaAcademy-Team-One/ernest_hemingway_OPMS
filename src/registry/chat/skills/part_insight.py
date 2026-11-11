"""부품 마스터 활용 스킬 2개(PRD-chatbot 5절): part_compare(부품 비교), part_origin(부품 출처·이력).

읽기 전용이고 ChatReadSource.part()·review_detail()만 쓴다. 속성·클래스 이름으로 분기하지 않는다(원칙 1):
비교는 서버가 정규화한 값(PartValueView.value·unit)을 속성 코드 키로 맞춰 볼 뿐이고 새 판단·추천을 하지 않는다.
협력사 품번 값(문서에서 읽은 값 포함)은 결과 어디에도 넣지 않고 개수만 낸다(원칙 16, PRD-chatbot 5절 마지막 규칙).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill
from registry.chat.skills.labels import label_of
from registry.contracts import CHAT_ID_MAX, PartValueView, PartView

COMPARE_MIN_PARTS = 2  # 비교할 부품 수의 범위(PRD-chatbot 5절)
COMPARE_MAX_PARTS = 3
COUNT_WORDS = {2: "두", 3: "세"}  # 헤드라인의 부품 수 표현(범위 안의 수만)
MISSING = "없음"  # 한 부품에 값이 없을 때 비교 칸에 적는 말
JOINER = " ↔ "
DIFFERENT, SAME = "다름", "같음"

# 등록 방식(PartOrigin) -> 헤드라인 문구. 키가 계약 Literal과 같음은 시험이 고정한다. 표에 없는 값은 코드 그대로 낸다
ORIGIN_LABELS = {"review": "검토 건 승인으로 등록", "seed": "시드 데이터 적재", "import": "기존 품목 가져오기"}
ORIGIN_SENTENCES = {"review": "검토 건을 거쳐 등록됐어요", "seed": "시드 데이터로 적재됐어요", "import": "기존 품목을 가져와 등록됐어요"}
# 협력사 품번 연결 방식(SupplierPartSource) -> 이름. 개수만 말한다
SUPPLIER_SOURCE_LABELS = {"input": "사람이 입력", "document": "문서에서 읽음", "seed": "시드 적재"}

PartNo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=CHAT_ID_MAX)]


def preview_limit(ctx: SkillContext) -> int:
    """사실 한 줄로 미리 보여 주는 항목 수. 설정이 없으면 표 행 상한."""
    return ctx.preview_facts or ctx.max_rows


# ---------------------------------------------------------------- part_compare


class PartCompareArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_nos: list[PartNo] = Field(
        min_length=COMPARE_MIN_PARTS, max_length=COMPARE_MAX_PARTS,
        description="비교할 우리 회사 품번 2~3개(예 B-10234, P-00000000001). 협력사 품번이 아니다. 같은 품번은 한 번만 센다.")


@dataclass(frozen=True)
class PropRow:
    """속성 하나의 비교 한 줄. cells는 부품 순서이고 값이 없는 부품은 None이다."""

    prop_key: str
    label: str
    cells: list[PartValueView | None]
    same: bool


def compare_rows(views: Sequence[PartView]) -> list[PropRow]:
    """속성 코드 키로 부품들의 값을 맞춰 본다. 서버가 정규화한 값(value·unit)이 모두 같고 모든 부품에 있으면 같음이다."""
    by_part = [{v.prop_key: v for v in view.values} for view in views]
    keys = list(dict.fromkeys(key for values in by_part for key in values))
    rows: list[PropRow] = []
    for key in keys:
        cells = [values.get(key) for values in by_part]
        label = next(c.label for c in cells if c is not None)
        rows.append(PropRow(key, label, cells, same=_all_same(cells)))
    return rows


def _all_same(cells: Sequence[PartValueView | None]) -> bool:
    present = [c for c in cells if c is not None]
    if len(present) != len(cells):
        return False
    return all((c.value, c.unit) == (present[0].value, present[0].unit) for c in present)


def _shown(cell: PartValueView | None) -> str:
    return MISSING if cell is None else cell.display


class PartCompareSkill(ReadSkill[PartCompareArgs]):
    what = "부품 비교"
    spec = SkillSpec(
        skill_id="part_compare",
        description="우리 회사 품번 2~3개의 등록 속성을 나란히 비교해 같은 속성과 다른 속성을 알려 준다. "
                    "'두 부품이 뭐가 달라?', 'A와 B 차이' 같은 질문에 쓴다. 값은 서버가 정규화한 값 그대로 비교하고 추천은 하지 않는다. 품번을 모르면 쓰지 않는다.",
        suggestion="두 부품이 뭐가 달라?", input_schema=PartCompareArgs, data_kinds=("part_master",))

    def read(self, args: PartCompareArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "part_master", "part_compare", "부품 비교")
        part_nos = list(dict.fromkeys(args.part_nos))
        if len(part_nos) < COMPARE_MIN_PARTS:
            return draft.finish("empty", f"서로 다른 품번이 {COMPARE_MIN_PARTS}개 이상 있어야 비교할 수 있어요. 비교할 품번을 하나 더 알려 주세요.")
        views = [ctx.source.part(no) for no in part_nos]
        missing = [no for no, view in zip(part_nos, views, strict=True) if view is None]
        if missing:
            return draft.finish("empty", f"품번 {', '.join(missing)}에 해당하는 등록 부품이 없어요. 품번을 확인하거나 '등록 부품 목록 알려줘'로 찾아볼 수 있어요.")
        found = [v for v in views if v is not None]
        rows = compare_rows(found)
        sids = [draft.add_source("part_master", view.part_no, f"{view.part_no} 부품") for view in found]
        different = [r for r in rows if not r.same]
        same_count = len(rows) - len(different)
        class_codes = list(dict.fromkeys(v.class_code for v in found))
        draft.fact("비교한 부품", JOINER.join(part_nos), sids)
        draft.fact("비교한 속성 수", len(rows), sids)
        draft.fact("같은 속성 수", same_count, sids)
        draft.fact("다른 속성 수", len(different), sids)
        if len(class_codes) > 1:
            draft.fact("클래스", JOINER.join(f"{v.class_label} ({v.class_code})" for v in found), sids)
        self._differences(draft, different, sids, preview_limit(ctx))
        ordered = [*different, *(r for r in rows if r.same)]
        if ordered:
            draft.table("속성 비교", ["속성 코드", "속성", *part_nos, "비교"],
                        [[r.prop_key, r.label, *(_shown(c) for c in r.cells), SAME if r.same else DIFFERENT] for r in ordered], sid=sids)
        for view in found:
            draft.ref("part", view.part_no)
            draft.link("part", f"{view.part_no} 부품 상세 열기", view.part_no)  # 방금 읽은 부품이라 존재를 확인한 것이다
        return draft.finish(headline=self._headline(len(found), len(rows), len(different), len(class_codes) > 1))

    @staticmethod
    def _differences(draft: Draft, different: Sequence[PropRow], sids: list[str], limit: int) -> None:
        """다른 속성을 '속성: 값 ↔ 값' 사실로(한도까지), 나머지는 '외 N개'로 줄인다."""
        for row in different[:limit]:
            draft.fact(row.label, JOINER.join(_shown(c) for c in row.cells), sids)
        if len(different) > limit:
            draft.fact("그 밖의 다른 속성", f"외 {len(different) - limit}개", sids)

    @staticmethod
    def _headline(count: int, total: int, diff: int, classes_differ: bool) -> str:
        word = COUNT_WORDS.get(count, str(count))
        note = " 클래스가 달라 속성 체계가 다를 수 있어요." if classes_differ else ""
        if total == 0:
            return f"{word} 부품에 비교할 속성 값이 없어요.{note}"
        if diff == 0:
            return f"{word} 부품은 속성 {total}개가 모두 같아요.{note}"
        return f"{word} 부품은 속성 {total}개 중 {diff}개가 달라요.{note}"


# ---------------------------------------------------------------- part_origin


class PartOriginArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_no: PartNo = Field(description="우리 회사 품번(예 P-00000000001, B-10234). 협력사 품번이 아니다.")


class PartOriginSkill(ReadSkill[PartOriginArgs]):
    what = "부품 출처"
    spec = SkillSpec(
        skill_id="part_origin",
        description="품번 하나가 어떻게 등록됐는지(등록 방식, 어느 검토 건에서 만들어졌는지, 연결된 문서와 협력사 품번 연결 수)를 알려 준다. "
                    "'이 부품은 어느 검토 건에서 등록됐어?', '출처가 뭐야?' 같은 질문에 쓴다. 협력사 품번 값은 말하지 않고 개수만 알려 준다.",
        suggestion="부품 등록 출처 알려줘", input_schema=PartOriginArgs, data_kinds=("part_master", "registry_state"))

    def read(self, args: PartOriginArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "part_master", "part_origin", "부품 출처·이력")
        part = ctx.source.part(args.part_no)
        if part is None:
            return draft.finish("empty", f"품번 '{args.part_no}'에 해당하는 등록 부품이 없어요. 품번을 확인하거나 '등록 부품 목록 알려줘'로 찾아볼 수 있어요.")
        draft.fact("품번", part.part_no)
        draft.fact("클래스", f"{part.class_label} ({part.class_code})")
        draft.fact("등록 시각", part.created_at)
        draft.fact("등록 방식", label_of(ORIGIN_LABELS, part.origin))
        review_no = self._review(draft, ctx, part)
        self._suppliers(draft, part)
        draft.fact("연결 문서 수", len(part.documents))
        if part.documents:
            draft.table("연결 문서", ["문서 번호", "검토 번호", "연결 시각"], [[d.doc_no, d.review_no, d.linked_at] for d in part.documents])
        draft.ref("part", part.part_no)
        draft.link("part", f"{part.part_no} 부품 상세 열기", part.part_no)
        return draft.finish(headline=self._headline(part, review_no))

    @staticmethod
    def _review(draft: Draft, ctx: SkillContext, part: PartView) -> str | None:
        """생성 검토 건. 존재를 확인한 경우에만 링크(review_id ULID)와 표시 번호를 낸다. 번호는 값으로만 나가고 키로 쓰지 않는다."""
        if part.created_by_review is None:
            draft.fact("생성 검토 건", "없음")
            return None
        detail = ctx.source.review_detail(part.created_by_review)
        if detail is None:
            draft.fact("생성 검토 건", "기록은 있지만 지금은 찾을 수 없어요")
            return None
        sid = draft.add_source("registry_state", "review_detail", "검토 건 상세")
        draft.fact("생성 검토 건", detail.review_no, sid)
        draft.ref("review", detail.review_id)
        draft.link("review", f"{detail.review_no} 검토 화면 열기", detail.review_id)
        return detail.review_no

    @staticmethod
    def _suppliers(draft: Draft, part: PartView) -> None:
        """협력사 품번 연결은 개수만 낸다(값·협력사 이름은 싣지 않는다)."""
        draft.fact("협력사 품번 연결 수", len(part.supplier_parts))
        by_source = Counter(s.source for s in part.supplier_parts)
        if by_source:
            draft.fact("연결 방식별 수", " · ".join(f"{label_of(SUPPLIER_SOURCE_LABELS, k)} {n}개" for k, n in sorted(by_source.items())))

    @staticmethod
    def _headline(part: PartView, review_no: str | None) -> str:
        if part.origin == "review" and review_no is not None:
            return f"{part.part_no} 부품은 검토 건 {review_no}에서 등록됐어요."
        sentence = ORIGIN_SENTENCES.get(part.origin)
        return f"{part.part_no} 부품은 {sentence}." if sentence else f"{part.part_no} 부품의 등록 방식은 {part.origin}이에요."


__all__ = ["PartCompareSkill", "PartOriginSkill"]
