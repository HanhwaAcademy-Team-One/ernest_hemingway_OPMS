"""open_screen 스킬(PRD-chatbot 5절): 화면 하나로 이동하는 링크를 정확히 하나 만든다. 읽기 전용이고 아무것도 바꾸지 않는다.

- 메인 페이지·검토 대기 화면처럼 "화면을 열어 달라"는 요청을 맡는다. 서비스는 이동 요청(wants_navigation)이 있고 이 스킬의 결과가 있으면
  이 스킬이 만든 링크 하나를 바로 이동 대상(navigate)으로 삼는다(같은 질문의 다른 스킬 링크보다 우선).
- 목록 화면(upload 포함)은 ref 없이 바로 링크를 만든다. 상세 화면은 읽기 통로로 대상의 존재를 확인한 경우에만 링크를 만든다.
  없으면 empty + 이유, ref가 없으면 ambiguous(되묻기)다. 표시 번호(rv-0003·doc-0009)는 resolve로 ULID로 바꿔서만 링크에 쓴다(원칙 13).
- 결과 값은 "이동 대상: <화면 이름>" 사실 하나와 링크 하나, 출처 하나다.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import get_args

from pydantic import BaseModel, ConfigDict, Field

from registry.chat.korean import with_object
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, page_size, resolve_ref
from registry.chat.skills.labels import SCREEN_TITLES
from registry.contracts import CHAT_ID_MAX, PAGE_MAX, ChatScreen, ChatSourceKind, ProposalStatus

SKILL_ID = "open_screen"
SOURCE_REFERENCE = "open_screen"
SOURCE_LABEL = "화면 이동"
LIST_SCREENS: frozenset[str] = frozenset({"upload", "review_queue", "documents", "parts", "ontology_versions", "ontology_proposals"})
# 상세 화면이 요구하는 식별자의 이름(되묻는 문장에 쓴다)
REF_NAMES: dict[str, str] = {
    "review": "검토 건 번호(예 rv-0003)", "document_split": "문서 번호(예 doc-0009)", "part": "품번",
    "ontology_version": "온톨로지 버전", "ontology_proposal": "온톨로지 제안 식별자",
}
# 상세 화면의 존재를 확인하는 데이터 종류(출처 종류)
DETAIL_KINDS: dict[str, ChatSourceKind] = {
    "review": "registry_state", "document_split": "registry_state", "part": "part_master",
    "ontology_version": "ontology", "ontology_proposal": "ontology",
}
OPEN_SUFFIX = " 열기"  # 링크 라벨의 끝말(헤드라인이 대상 이름만 쓰려고 뗀다)
ALL_PROPOSAL_STATUSES: list[str] = list(get_args(ProposalStatus))


class OpenScreenArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    screen: ChatScreen = Field(
        description="열 화면. upload=메인(처음·홈·업로드) 화면, review_queue=검토 대기, documents=처리 현황(문서 목록), parts=등록 부품 목록, "
                    "ontology_versions=스키마 버전 목록, ontology_proposals=온톨로지 제안 목록. 상세 화면은 ref가 필요하다: "
                    "review=검토 건, document_split=문서의 분할 확인, part=부품 상세, ontology_version=스키마 버전 상세, ontology_proposal=제안 상세.")
    ref: str | None = Field(
        default=None, min_length=1, max_length=CHAT_ID_MAX,
        description="상세 화면의 대상. review는 검토 건 번호(예 rv-0003) 또는 식별자, document_split은 문서 번호(예 doc-0009) 또는 식별자, "
                    "part는 품번, ontology_version은 버전(없으면 현재), ontology_proposal은 제안 식별자. 목록 화면에서는 쓰지 않는다.")


class OpenScreenSkill(ReadSkill[OpenScreenArgs]):
    what = "화면 이동 대상"
    spec = SkillSpec(
        skill_id=SKILL_ID,
        description="화면 하나를 열어 달라는 요청(메인 페이지·처음 화면·업로드 화면·처리 현황·검토 대기 화면·부품 목록·스키마 버전·온톨로지 제안 화면 열기/이동)에 쓴다. "
                    "메인·홈·업로드는 screen=upload이다. 검토 건·문서 분할 확인·부품·버전·제안 상세 화면은 ref에 번호나 품번을 넣는다. "
                    "화면에서 무엇을 할 수 있는지, 어떻게 쓰는지 묻는 말은 site_guide를 쓴다.",
        suggestion="검토 대기 화면 열어줘", input_schema=OpenScreenArgs,
        data_kinds=("system_policy", "registry_state", "part_master", "ontology"))

    def read(self, args: OpenScreenArgs, ctx: SkillContext) -> SkillResult:
        screen = args.screen
        if screen in LIST_SCREENS:
            draft = Draft(ctx, "system_policy", SOURCE_REFERENCE, SOURCE_LABEL)
            return _open(draft, screen, f"{SCREEN_TITLES[screen]} 화면 열기", None)
        draft = Draft(ctx, DETAIL_KINDS[screen], SOURCE_REFERENCE, SOURCE_LABEL)
        if args.ref is None and screen == "ontology_version":
            return _open_current_version(draft, ctx)  # 버전을 말하지 않은 "스키마 구조 화면"은 현재 버전(서버 값)이다
        if args.ref is None:
            return draft.finish("ambiguous", f"{SCREEN_TITLES[screen]} 화면을 열려면 {REF_NAMES[screen]}을(를) 알려 주세요.")
        return _DETAIL_OPENERS[screen](draft, ctx, args.ref)


def _open(draft: Draft, screen: ChatScreen, label: str, target_id: str | None) -> SkillResult:
    """이동 대상 사실 하나와 링크 하나를 낸다."""
    draft.fact("이동 대상", SCREEN_TITLES[screen])
    draft.link(screen, label, target_id)
    return draft.finish(headline=f"{with_object(label.removesuffix(OPEN_SUFFIX))} 열 수 있어요.")


def _not_found(draft: Draft, screen: ChatScreen, ref: str, hint: str) -> SkillResult:
    return draft.finish("empty", f"{SCREEN_TITLES[screen]} 대상 '{ref}'을(를) 찾지 못했어요. {hint}")


def _open_review(draft: Draft, ctx: SkillContext, ref: str) -> SkillResult:
    hint = "'검토 대기 알려줘'로 검토 대기 목록을 확인할 수 있어요."
    review_id = resolve_ref(draft, ctx.source.resolve_review, ref, "검토 건", hint)
    if isinstance(review_id, SkillResult):
        return review_id
    view = ctx.source.review_detail(review_id)
    if view is None:
        return _not_found(draft, "review", ref, hint)
    draft.ref("review", review_id)
    return _open(draft, "review", f"{view.review_no} 검토 화면 열기", review_id)


def _open_split(draft: Draft, ctx: SkillContext, ref: str) -> SkillResult:
    hint = "'문서 목록 알려줘'로 문서 목록을 확인할 수 있어요."
    doc_id = resolve_ref(draft, ctx.source.resolve_document, ref, "문서", hint)
    if isinstance(doc_id, SkillResult):
        return doc_id
    split = ctx.source.split(doc_id)
    if split is None:
        return draft.finish("empty", f"문서 '{ref}'에는 분할 확인 화면이 없어요. 처리 현황에서 문서를 확인해 보세요.")
    draft.ref("document", doc_id)
    return _open(draft, "document_split", f"{split.doc_no} 분할 확인 화면 열기", doc_id)


def _open_part(draft: Draft, ctx: SkillContext, ref: str) -> SkillResult:
    part = ctx.source.part(ref)
    if part is None:
        return _not_found(draft, "part", ref, "품번을 확인하거나 '등록된 부품 목록 보여줘'로 찾아볼 수 있어요.")
    draft.ref("part", part.part_no)
    return _open(draft, "part", f"{part.part_no} 부품 상세 열기", part.part_no)


def _open_version(draft: Draft, ctx: SkillContext, ref: str) -> SkillResult:
    view = ctx.source.ontology_version(ref)
    if view is None:
        return _not_found(draft, "ontology_version", ref, "'현재 온톨로지 버전 알려줘'로 버전을 확인할 수 있어요.")
    version = view.summary.version
    draft.ref("ontology_version", version)
    return _open(draft, "ontology_version", f"스키마 {version} 화면 열기", version)


def _open_current_version(draft: Draft, ctx: SkillContext) -> SkillResult:
    """현재 버전의 상세 화면. 현재 버전은 읽기 통로의 스키마(버전을 주지 않은 요청)가 알려 주는 서버 값이다."""
    view = ctx.source.ontology_schema(None)
    if view is None:
        return draft.finish("empty", "현재 온톨로지 버전을 찾지 못했어요. '온톨로지 버전 목록 알려줘'로 기록된 버전을 확인할 수 있어요.")
    return _open_version(draft, ctx, view.version)


def _open_proposal(draft: Draft, ctx: SkillContext, ref: str) -> SkillResult:
    if not _proposal_exists(ctx, ref):
        return _not_found(draft, "ontology_proposal", ref, "'온톨로지 제안 목록 알려줘'로 제안을 확인할 수 있어요.")
    draft.ref("proposal", ref)
    return _open(draft, "ontology_proposal", "온톨로지 제안 화면 열기", ref)


def _proposal_exists(ctx: SkillContext, proposal_id: str) -> bool:
    """제안 목록(모든 상태)을 쪽 단위로 훑어 식별자가 있는지 본다(읽기 통로에 단건 조회가 없다). 쪽 수는 계약의 쪽 번호 상한이 막는다."""
    size = page_size(ctx)
    for page_no in range(1, PAGE_MAX + 1):
        page = ctx.source.ontology_proposals(statuses=ALL_PROPOSAL_STATUSES, page=page_no, size=size)
        if any(item.proposal_id == proposal_id for item in page.items):
            return True
        if not page.items or page_no * page.size >= page.total:
            return False
    return False


_DETAIL_OPENERS: dict[str, Callable[[Draft, SkillContext, str], SkillResult]] = {
    "review": _open_review, "document_split": _open_split, "part": _open_part,
    "ontology_version": _open_version, "ontology_proposal": _open_proposal,
}

__all__ = ["OpenScreenSkill", "SKILL_ID"]
