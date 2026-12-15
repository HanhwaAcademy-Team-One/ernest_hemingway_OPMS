"""화면 컨텍스트(KAN-130, PRD-chatbot 3·6절): 사용자가 지금 보고 있는 화면의 대상을 질문과 함께 받아 계획에 쓴다.

- 웹이 현재 경로에서 뽑은 컨텍스트(ChatContextIn: 화면 종류 + id)는 사용자 입력과 같은 신뢰 수준의 데이터다. 서버는 id를 믿지 않고
  읽기 통로(resolve_review·resolve_document·part·ontology_version·ontology_proposals)로 존재를 확인한 값만 쓴다(resolve_context).
  확인되지 않으면 컨텍스트가 없는 것으로 다룬다(없는 대상을 가리키는 지시어는 되묻는다).
- 계획 프롬프트에는 <context> JSON 블록으로만 싣는다(지시가 아니라 데이터). 어떤 스킬의 어떤 인자가 이 대상을 받는지는
  CONTEXT_BINDINGS 표(데이터) 한 곳에만 있고, 프롬프트는 그 표에서 만든 use_as 목록을 보여 준다(등록부에 있는 스킬만).
- 계획 검증(ungrounded_args): 대상 id를 받는 스킬 인자의 값은 질문·최근 대화·확인한 컨텍스트 어디엔가 나온 값이어야 한다.
  LLM이 지시어("이 건")를 엉뚱한 id로 풀거나, 컨텍스트 없이 지시어만 있는데 id를 지어내면 그 계획은 거절된다
  (재시도 뒤에도 같으면 서비스가 되묻는다, planning.plan_question).
- 이 모듈은 저장소·웹 층을 모른다(읽기 통로 Protocol만 쓴다).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, get_args

from pydantic import BaseModel

from registry.chat.errors import ChatSourceError
from registry.chat.source import ChatReadSource
from registry.contracts import ChatAskIn, ChatContextIn, ChatContextScreen, ProposalStatus

log = logging.getLogger(__name__)

PROPOSAL_PAGE_SIZE = 200  # 제안 목록 한 쪽의 크기(A-33 size 상한과 같다). 존재 확인에서 쪽을 넘기며 찾는다

# 화면 종류 → 그 화면의 대상을 인자로 받는 (스킬 id, 인자 이름). 스킬이 늘면 이 표에 한 줄을 더한다(스킬 본체는 바뀌지 않는다).
# 시험이 스킬 id·인자 이름이 등록부의 입력 스키마에 실제로 있는지 맞춰 본다.
CONTEXT_BINDINGS: Mapping[str, tuple[tuple[str, str], ...]] = {
    "review": (("review_outcome", "review_ref"), ("review_detail", "review_ref")),
    "document": (("document_status", "doc_ref"),),
    "document_split": (("document_status", "doc_ref"),),
    "part": (("part_detail", "part_no"), ("part_origin", "part_no"), ("supplier_prices", "part_no")),
    "ontology_version": (("ontology_versions", "version"), ("ontology_schema", "version"), ("ontology_rules", "version"),
                         ("ontology_search", "version"), ("ontology_relations", "version")),
    "ontology_proposal": (),  # 제안 한 건을 인자로 받는 스킬은 없다(목록 스킬 ontology_proposals만 있다). 확인한 컨텍스트는 안내 용도다
}
# 화면 종류의 사용자 이름(프롬프트 설명용)
SCREEN_NAMES: Mapping[str, str] = {
    "review": "검토 건 상세", "document": "문서", "document_split": "문서 분할 확인", "part": "부품 상세",
    "ontology_version": "온톨로지 스키마 버전 상세", "ontology_proposal": "온톨로지 제안 상세",
}
GROUNDING_HINT = ("{skill_id} {arg} 값은 질문·최근 대화·<context> 어디에도 없는 값입니다. 지시어(이 건·여기)는 <context>의 id를 한 글자도 바꾸지 않고 "
                  "쓰고, <context>가 비어 있으면 대상을 지어내지 말고 clarify로 합니다")


@dataclass(frozen=True)
class ResolvedContext:
    """서버가 존재를 확인한 컨텍스트. id는 정규 식별자다(review_id·doc_id ULID, 품번, 버전, proposal_id). raw는 웹이 보낸 값이다."""

    screen: ChatContextScreen
    id: str
    raw: str


# ---------------------------------------------------------------------------- 존재 확인

def _proposal_exists(source: ChatReadSource, proposal_id: str, scan_rows: int) -> bool:
    """제안 목록(모든 상태)을 쪽으로 넘기며 id를 찾는다. 읽는 행 수는 scan_rows까지다(제안 한 건을 읽는 통로가 없다)."""
    statuses = list(get_args(ProposalStatus))
    scanned, page_no = 0, 1
    while scanned < scan_rows:
        page = source.ontology_proposals(statuses=statuses, page=page_no, size=PROPOSAL_PAGE_SIZE)
        if any(item.proposal_id == proposal_id for item in page.items):
            return True
        scanned += len(page.items)
        if not page.items or scanned >= page.total:
            return False
        page_no += 1
    return False


def resolve_context(source: ChatReadSource, context: ChatContextIn | None, *, scan_rows: int) -> ResolvedContext | None:
    """컨텍스트의 id를 읽기 통로로 확인한다. 없으면(또는 저장소 장애면) None. 로그에는 화면 종류만 남긴다."""
    if context is None:
        return None
    try:
        canonical = _canonical_id(source, context, scan_rows)
    except ChatSourceError as exc:
        log.warning("화면 컨텍스트(%s) 확인 실패: %s", context.screen, exc.code)
        return None
    if canonical is None:
        log.info("화면 컨텍스트(%s)의 대상을 찾지 못해 쓰지 않는다", context.screen)
        return None
    return ResolvedContext(screen=context.screen, id=canonical, raw=context.id)


def _canonical_id(source: ChatReadSource, context: ChatContextIn, scan_rows: int) -> str | None:
    screen, ident = context.screen, context.id
    if screen == "review":
        return source.resolve_review(ident)
    if screen in ("document", "document_split"):
        return source.resolve_document(ident)
    if screen == "part":
        part = source.part(ident)
        return None if part is None else part.part_no
    if screen == "ontology_version":
        return ident if source.ontology_version(ident) is not None else None
    return ident if _proposal_exists(source, ident, scan_rows) else None  # ontology_proposal


# ---------------------------------------------------------------------------- 프롬프트 입력

def context_items(context: ResolvedContext | None, skill_ids: Iterable[str]) -> list[dict[str, Any]]:
    """<context> 블록의 원소. 없으면 빈 목록. use_as는 이 대상을 인자로 받는 스킬(등록부에 있는 것만)과 인자 이름이다."""
    if context is None:
        return []
    registered = set(skill_ids)
    use_as = [{"skill_id": skill, "arg": arg} for skill, arg in CONTEXT_BINDINGS[context.screen] if skill in registered]
    return [{"screen": context.screen, "screen_name": SCREEN_NAMES[context.screen], "id": context.id, "use_as": use_as}]


# ---------------------------------------------------------------------------- 계획 검증

def _norm(text: str) -> str:
    return text.strip().casefold()


def grounded_texts(body: ChatAskIn, context: ResolvedContext | None) -> list[str]:
    """인자 값이 나와도 되는 곳: 질문, 최근 대화의 질문과 참조값, 확인한 컨텍스트의 id(정규·원본)."""
    texts = [body.question]
    for turn in body.history:
        texts.append(turn.question)
        texts.extend(ref.value for ref in turn.references)
    if context is not None:
        texts.extend((context.id, context.raw))
    return [_norm(t) for t in texts]


def bound_values(skill_id: str, args: BaseModel) -> list[tuple[str, str]]:
    """스킬 인자 중 화면 대상을 받는 칸의 (인자 이름, 값). 값이 없는(None) 칸은 뺀다."""
    names = {arg for screen in CONTEXT_BINDINGS.values() for skill, arg in screen if skill == skill_id}
    found: list[tuple[str, str]] = []
    for name in sorted(names):
        value = getattr(args, name, None)
        values = value if isinstance(value, list) else [value]
        found.extend((name, v) for v in values if isinstance(v, str) and v.strip())
    return found


def ungrounded_args(calls: Sequence[tuple[str, BaseModel]], body: ChatAskIn, context: ResolvedContext | None) -> list[str]:
    """(skill_id, 검증된 인자) 목록에서 근거 없는 대상 id를 가진 호출의 오류 문장. 값 원문은 싣지 않는다(위치와 인자 이름만)."""
    texts = grounded_texts(body, context)
    errors: list[str] = []
    for index, (skill_id, args) in enumerate(calls):
        for name, value in bound_values(skill_id, args):
            if not any(_norm(value) in text for text in texts):
                errors.append(f"calls[{index}] " + GROUNDING_HINT.format(skill_id=skill_id, arg=name))
    return errors


__all__ = ["CONTEXT_BINDINGS", "ResolvedContext", "context_items", "resolve_context", "ungrounded_args"]
