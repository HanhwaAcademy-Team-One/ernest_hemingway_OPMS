"""부품 마스터 활용 스킬 2개(PRD-chatbot 5절): part_compare(부품 비교), part_origin(부품 출처·이력).

읽기 전용이고 ChatReadSource.parts_batch()·review_detail()·review_created_parts()만 쓴다. 속성·클래스 이름으로 분기하지 않는다(원칙 1):
비교는 서버가 정규화한 값(PartValueView.value·unit)을 속성 코드 키로 맞춰 볼 뿐이고 새 판단·추천을 하지 않는다.
협력사 품번 값(문서에서 읽은 값 포함)은 결과 어디에도 넣지 않고 개수만 낸다(원칙 16, PRD-chatbot 5절 마지막 규칙).

KAN-130: part_compare는 품번 2개 이상(상한은 chat_settings.yaml skills.compare_max_parts)을 일괄 읽기(parts_batch)로 읽는다.
채팅에는 표를 그리지 않으므로 많은 부품(LISTED_PARTS_MAX 초과)은 다른 속성만 '값 (품번들)' 글머리로 줄이고 표에도 다른 속성만 둔다.
part_origin은 검토 건이 만든 부품(review_created_parts)과 검토 건 상세의 속성별 근거 '종류'(값이 아니라 문서·규칙·사람 수정 ...)를 더한다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from registry.chat.settings import COMPARE_PARTS_SCHEMA_MAX
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill
from registry.chat.skills.labels import label_of
from registry.contracts import CHAT_ID_MAX, DraftView, PartValueView, PartView, PropertyView

COMPARE_MIN_PARTS = 2  # 비교할 부품 수의 하한(PRD-chatbot 5절). 상한은 설정(ctx.compare_max_parts), 스키마 상한은 COMPARE_PARTS_SCHEMA_MAX
LISTED_PARTS_MAX = 3  # 이 수 이하면 다른 속성을 부품 순서대로 '값 ↔ 값'으로 나열하고, 넘으면 같은 값끼리 묶는다(채팅 글머리가 길어지지 않게)
COUNT_WORDS = {2: "두", 3: "세"}  # 헤드라인의 부품 수 표현(그 밖은 'N개의')
MISSING = "없음"  # 한 부품에 값이 없을 때 비교 칸에 적는 말
JOINER = " ↔ "
DIFFERENT, SAME = "다름", "같음"

# 등록 방식(PartOrigin) -> 헤드라인 문구. 키가 계약 Literal과 같음은 시험이 고정한다. 표에 없는 값은 코드 그대로 낸다
ORIGIN_LABELS = {"review": "검토 건 승인으로 등록", "seed": "시드 데이터 적재", "import": "기존 품목 가져오기"}
ORIGIN_SENTENCES = {"review": "검토 건을 거쳐 등록됐어요", "seed": "시드 데이터로 적재됐어요", "import": "기존 품목을 가져와 등록됐어요"}
# 협력사 품번 연결 방식(SupplierPartSource) -> 이름. 개수만 말한다
SUPPLIER_SOURCE_LABELS = {"input": "사람이 입력", "document": "문서에서 읽음", "seed": "시드 적재"}
# 속성 값의 근거 종류(evidence_kind의 결과) -> 이름. 값이 아니라 출처 종류만 말한다. 보여 주는 순서이기도 하다
EVIDENCE_LABELS = {"document": "문서에서 읽음", "rule": "규칙으로 채움", "human": "사람 수정", "empty": "값 없음", "other": "근거 종류 미상"}
# 처리 방법(Method) -> 이름
METHOD_LABELS = {"llm": "문서 읽기(LLM)", "code": "규칙(코드)", "human": "사람 수정"}

PartNo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=CHAT_ID_MAX)]


def evidence_kind(prop: PropertyView) -> str:
    """속성 하나의 근거 종류(EVIDENCE_LABELS의 키). 서버가 남긴 값만 본다: 사람 수정(source=override 또는 methods에 human) →
    값 없음 → 문서에서 읽음(methods에 llm) → 규칙으로 채움(methods에 code) → 그 밖."""
    if prop.source == "override" or "human" in prop.methods:
        return "human"
    if prop.value is None:
        return "empty"
    if "llm" in prop.methods:
        return "document"
    if "code" in prop.methods:
        return "rule"
    return "other"


def preview_limit(ctx: SkillContext) -> int:
    """사실 한 줄로 미리 보여 주는 항목 수. 설정이 없으면 표 행 상한."""
    return ctx.preview_facts or ctx.max_rows


# ---------------------------------------------------------------- part_compare


class PartCompareArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_nos: list[PartNo] = Field(
        min_length=COMPARE_MIN_PARTS, max_length=COMPARE_PARTS_SCHEMA_MAX,
        description="비교할 우리 회사 품번 2개 이상(예 B-10234, P-00000000001). 협력사 품번이 아니다. 같은 품번은 한 번만 센다.")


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


def read_parts(ctx: SkillContext, part_nos: Sequence[str]) -> dict[str, PartView]:
    """품번들의 PartView를 일괄 읽기(parts_batch)로 읽는다. 한 번에 ctx.batch_max_parts개까지(없으면 max_rows) 나눠 부른다.
    없는 품번은 키가 없다. 건별 part() 호출이 아니다."""
    unique = list(dict.fromkeys(part_nos))
    size = max(ctx.batch_max_parts or ctx.max_rows, 1)
    found: dict[str, PartView] = {}
    for start in range(0, len(unique), size):
        found.update(ctx.source.parts_batch(unique[start:start + size]))
    return found


class PartCompareSkill(ReadSkill[PartCompareArgs]):
    what = "부품 비교"
    spec = SkillSpec(
        skill_id="part_compare",
        description="우리 회사 품번 2개 이상의 등록 속성을 비교해 같은 속성과 다른 속성을 알려 준다(한 번에 비교하는 수는 서버 설정이 정한다). "
                    "'두 부품이 뭐가 달라?', 'A와 B 차이', '이 품번들 비교' 같은 질문에 쓴다. "
                    "값은 서버가 정규화한 값 그대로 비교하고 추천은 하지 않는다. 품번을 모르면 쓰지 않는다.",
        suggestion="두 부품이 뭐가 달라?", input_schema=PartCompareArgs, data_kinds=("part_master",))

    def read(self, args: PartCompareArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "part_master", "part_compare", "부품 비교")
        part_nos = list(dict.fromkeys(args.part_nos))
        if len(part_nos) < COMPARE_MIN_PARTS:
            return draft.finish("empty", f"서로 다른 품번이 {COMPARE_MIN_PARTS}개 이상 있어야 비교할 수 있어요. 비교할 품번을 하나 더 알려 주세요.")
        cap = ctx.compare_max_parts or ctx.max_rows
        if len(part_nos) > cap:
            return draft.finish("ambiguous", f"한 번에 품번 {cap}개까지 비교할 수 있어요. 지금은 {len(part_nos)}개라서 {cap}개 이하로 좁혀 다시 알려 주세요.")
        read = read_parts(ctx, part_nos)
        missing = [no for no in part_nos if no not in read]
        if missing:
            return draft.finish("empty", f"품번 {', '.join(missing)}에 해당하는 등록 부품이 없어요. 품번을 확인하거나 '등록 부품 목록 알려줘'로 찾아볼 수 있어요.")
        found = [read[no] for no in part_nos]
        rows = compare_rows(found)
        sids = [draft.add_source("part_master", view.part_no, f"{view.part_no} 부품") for view in found]
        different = [r for r in rows if not r.same]
        same = [r for r in rows if r.same]
        class_codes = list(dict.fromkeys(v.class_code for v in found))
        limit = preview_limit(ctx)
        draft.fact("비교한 부품", JOINER.join(part_nos), sids)
        draft.fact("비교한 속성 수", len(rows), sids)
        draft.fact("같은 속성 수", len(same), sids)
        draft.fact("다른 속성 수", len(different), sids)
        if len(class_codes) > 1:
            draft.fact("클래스", JOINER.join(f"{v.class_label} ({v.class_code})" for v in found), sids)
        grouped = len(found) > LISTED_PARTS_MAX
        self._differences(draft, different, part_nos, sids, limit, grouped)
        if grouped and same:
            rest = f" 외 {len(same) - limit}개" if len(same) > limit else ""
            draft.fact("모두 같은 속성", " · ".join(r.label for r in same[:limit]) + rest, sids)
        ordered = different if grouped else [*different, *same]  # 많은 부품은 다른 속성만(같은 속성은 위 사실에 이름만)
        if ordered:
            draft.table("속성 비교", ["속성 코드", "속성", *part_nos, "비교"],
                        [[r.prop_key, r.label, *(_shown(c) for c in r.cells), SAME if r.same else DIFFERENT] for r in ordered], sid=sids)
        for view in found:
            draft.ref("part", view.part_no)
            draft.link("part", f"{view.part_no} 부품 상세 열기", view.part_no)  # 방금 읽은 부품이라 존재를 확인한 것이다
        return draft.finish(headline=self._headline(len(found), len(rows), len(different), len(class_codes) > 1), exact_link=False)  # 비교는 화면이 없다: 부품마다 상세 버튼만(KAN-130 S11)

    @staticmethod
    def _differences(draft: Draft, different: Sequence[PropRow], part_nos: Sequence[str], sids: list[str], limit: int,
                     grouped: bool) -> None:
        """다른 속성을 사실로(한도까지), 나머지는 '외 N개'로 줄인다. 부품이 적으면 '값 ↔ 값'(부품 순서), 많으면 '값 (품번들) ↔ 값 (품번들)'."""
        for row in different[:limit]:
            draft.fact(row.label, _grouped_text(row, part_nos) if grouped else JOINER.join(_shown(c) for c in row.cells), sids)
        if len(different) > limit:
            draft.fact("그 밖의 다른 속성", f"외 {len(different) - limit}개", sids)

    @staticmethod
    def _headline(count: int, total: int, diff: int, classes_differ: bool) -> str:
        word = COUNT_WORDS.get(count, f"{count}개의")
        note = " 클래스가 달라 속성 체계가 다를 수 있어요." if classes_differ else ""
        if total == 0:
            return f"{word} 부품에 비교할 속성 값이 없어요.{note}"
        if diff == 0:
            return f"{word} 부품은 속성 {total}개가 모두 같아요.{note}"
        return f"{word} 부품은 속성 {total}개 중 {diff}개가 달라요.{note}"


def _grouped_text(row: PropRow, part_nos: Sequence[str]) -> str:
    """같은 값을 가진 부품끼리 묶는다: '값A (P1, P2) ↔ 값B (P3)'. 묶음은 처음 나온 부품 순서다."""
    groups: dict[str, list[str]] = {}
    for part_no, cell in zip(part_nos, row.cells, strict=True):
        groups.setdefault(_shown(cell), []).append(part_no)
    return JOINER.join(f"{value} ({', '.join(nos)})" for value, nos in groups.items())


# ---------------------------------------------------------------- part_origin


class PartOriginArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_no: PartNo = Field(description="우리 회사 품번(예 P-00000000001, B-10234). 협력사 품번이 아니다.")


class PartOriginSkill(ReadSkill[PartOriginArgs]):
    what = "부품 출처"
    spec = SkillSpec(
        skill_id="part_origin",
        description="품번 하나가 어떻게 등록됐는지(등록 방식, 어느 검토 건에서 만들어졌는지, 연결된 문서와 협력사 품번 연결 수, 속성별 근거 종류)를 알려 준다. "
                    "'이 부품은 어느 검토 건에서 등록됐어?', '출처가 뭐야?', '어떤 속성이 어떤 근거로 채워졌어?' 같은 질문에 쓴다. 협력사 품번 값은 말하지 않고 개수만 알려 준다.",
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
        detail = self._review(draft, ctx, part)
        if detail is not None:
            self._evidence(draft, ctx, part, detail)
        review_no = None if detail is None else detail.review_no
        self._suppliers(draft, part)
        draft.fact("연결 문서 수", len(part.documents))
        if part.documents:
            draft.table("연결 문서", ["문서 번호", "검토 번호", "연결 시각"], [[d.doc_no, d.review_no, d.linked_at] for d in part.documents])
        draft.ref("part", part.part_no)
        draft.link("part", f"{part.part_no} 부품 상세 열기", part.part_no)
        return draft.finish(headline=self._headline(part, review_no), exact_link=False)  # 등록 방식·근거 요약은 부품 상세 화면이 그대로 보이지 못한다(KAN-130 S11)

    @staticmethod
    def _review(draft: Draft, ctx: SkillContext, part: PartView) -> DraftView | None:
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
        return detail

    @staticmethod
    def _evidence(draft: Draft, ctx: SkillContext, part: PartView, detail: DraftView) -> None:
        """속성별 근거 요약(KAN-130). 그 검토 건이 만든 부품(review_created_parts)에 이 부품이 있을 때만 검토 건 상세의 속성별 근거 종류를 낸다.
        값·원문(raw_text)·문서 위치는 싣지 않는다. 종류는 서버가 남긴 처리 방법(methods)·출처(source)·값 유무로만 나눈다."""
        created = ctx.source.review_created_parts(detail.review_id)
        sid = draft.add_source("registry_state", "review_detail", "검토 건 상세")
        if created is None:
            return
        draft.fact("검토 건이 만든 부품 수", len(created))
        if part.part_no not in created:
            draft.fact("속성별 근거", "이 검토 건이 새로 만든 부품이 아니어서 속성별 근거는 말하지 못해요", sid)
            return
        kinds = [(prop, evidence_kind(prop)) for prop in detail.properties]
        if not kinds:
            return
        counts = Counter(kind for _, kind in kinds)
        draft.fact("속성별 근거 요약", " · ".join(f"{label} {counts[kind]}개" for kind, label in EVIDENCE_LABELS.items() if counts[kind]), sid)
        for kind in ("human", "rule"):  # 사람이 고친 것과 규칙이 채운 것은 이름도 알려 준다(문서에서 읽은 것이 기본이다)
            names = [prop.label for prop, k in kinds if k == kind]
            if names:
                limit = preview_limit(ctx)
                draft.fact(f"{EVIDENCE_LABELS[kind]} 속성", " · ".join(names[:limit]) + (f" 외 {len(names) - limit}개" if len(names) > limit else ""), sid)
        draft.table("속성별 근거", ["속성 코드", "속성", "근거 종류", "처리 방법"],
                    [[prop.prop_key, prop.label, EVIDENCE_LABELS[kind], " + ".join(label_of(METHOD_LABELS, m) for m in prop.methods) or "-"]
                     for prop, kind in kinds], sid=sid)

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
