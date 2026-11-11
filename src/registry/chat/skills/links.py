"""이동 링크에 싣는 화면 조건(ChatLinkTarget.query)의 허용 목록과 조립 보조(PRD-chatbot 3·6절).

- 화면마다 주소 검색 매개변수로 실을 수 있는 키와 값을 이 파일의 상수 한 곳에만 둔다. 화면이 실제로 읽는 키만 있다
  (검토 대기: web/src/pages/queue/query.ts의 parseQueueParams, 처리 현황: web/src/pages/status/DocsView.tsx의 status,
  등록 부품: PartsPage.tsx의 class·q, 온톨로지 제안: ProposalsPage.tsx의 status. KAN-130).
  모르는 키는 넣지 않는다. 값은 서버 Literal(QueueTab·QueueGroup·QueueOrder)·화면 필터 표와 같아야 하고 시험이 웹 쪽 표와 맞춘다.
- 링크는 적용한 조건이 **전부** 주소 매개변수로 표현될 때만 query를 싣는다. 하나라도 표현하지 못하면 query 없이 목록 링크를 낸다
  (화면이 답보다 넓은 결과를 보여 주는 일을 막는다). 키·값이 허용 목록에 없으면 query를 만들지 않는다(None).
- 웹은 이 값을 믿지 않고 같은 규칙으로 다시 검증한다(web/src/lib/paths.ts chatTargetPath).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import get_args

from registry.chat.skills.base import SkillResult
from registry.chat.skills.common import Draft
from registry.chat.skills.labels import DOC_FILTER_LABELS
from registry.contracts import (
    CHAT_ID_MAX, CHAT_QUERY_VALUE_MAX, ChatLink, ChatLinkTarget, ChatScreen, ProposalStatus, QueueGroup, QueueOrder, QueueTab,
)

CLASS_QUERY_PATTERN = re.compile(rf"^[A-Za-z0-9_]{{1,{CHAT_ID_MAX}}}$")  # 클래스 코드(영숫자·밑줄). 웹의 class 매개변수 검증과 같다
# 부품 검색어(품번·규격). 계약의 query 값 규칙(CHAT_QUERY_VALUE_PATTERN, 64자)과 같은 글자만이다. 한글·공백이 든 검색어는 싣지 못한다
SEARCH_QUERY_PATTERN = re.compile(rf"^[A-Za-z0-9_.-]{{1,{CHAT_QUERY_VALUE_MAX}}}$")
# 제안 목록 화면의 상태 칩 값(전체 칩은 상태 없음). ProposalStatus 중 화면이 거를 수 있는 것만이다
PROPOSAL_FILTER_STATUSES: tuple[ProposalStatus, ...] = ("draft", "invalid", "accepted", "declined")
# 스키마 버전 상세 화면의 탭(web/src/pages/ontology/common.tsx VERSION_TAB_LABELS). 화면이 주소의 tab에서 읽는 값만이다(KAN-130 S14)
VERSION_TABS: tuple[str, ...] = ("summary", "schema")
SCHEMA_TAB = "schema"


@dataclass(frozen=True)
class QueryValueRule:
    """키 하나의 허용 값. values가 있으면 그 중 하나, 없으면 pattern과 맞아야 한다."""

    values: frozenset[str] | None = None
    pattern: re.Pattern[str] | None = None

    def allows(self, value: str) -> bool:
        if self.values is not None:
            return value in self.values
        return self.pattern is not None and self.pattern.fullmatch(value) is not None


def _enum(*values: str) -> QueryValueRule:
    return QueryValueRule(values=frozenset(values))


# 화면별 허용 키(선언 순서 = query의 키 순서). 같은 대상이 항상 같은 JSON이 되게 한다(서비스가 직렬화 문자열로 중복을 거른다)
SCREEN_QUERY_RULES: Mapping[ChatScreen, Mapping[str, QueryValueRule]] = {
    "review_queue": {
        "tab": _enum(*get_args(QueueTab)),
        "group": _enum(*get_args(QueueGroup)),
        "class": QueryValueRule(pattern=CLASS_QUERY_PATTERN),
        "order": _enum(*get_args(QueueOrder)),
    },
    "documents": {"status": _enum(*DOC_FILTER_LABELS)},
    # 등록 부품 목록(KAN-130): 화면의 분류 필터(class)와 품번·규격 검색어(q). 속성 조건(c.*)은 키 규칙(소문자·밑줄)에 맞지 않아 싣지 못한다
    "parts": {"class": QueryValueRule(pattern=CLASS_QUERY_PATTERN), "q": QueryValueRule(pattern=SEARCH_QUERY_PATTERN)},
    # 온톨로지 제안 목록(KAN-130): 화면의 상태 칩(pages/ontology/proposals/proposalText.ts STATUS_FILTERS)과 같은 값만
    "ontology_proposals": {"status": _enum(*PROPOSAL_FILTER_STATUSES)},
    # 스키마 버전 상세(KAN-130 S14): 화면이 처음 여는 탭(tab). 상세 화면이라 링크는 id와 query를 함께 싣는다
    "ontology_version": {"tab": _enum(*VERSION_TABS)},
}


def build_query(screen: ChatScreen, pairs: Mapping[str, str | None]) -> dict[str, str] | None:
    """화면 조건 -> query. 값이 None인 키는 건너뛴다. 걸 조건이 없거나, 허용 목록에 없는 키·값이 하나라도 있으면 None
    (일부만 싣지 않는다: 일부만 실으면 화면이 답보다 넓은 결과를 보여 준다)."""
    rules = SCREEN_QUERY_RULES.get(screen)
    given = {key: value for key, value in pairs.items() if value is not None}
    if rules is None or not given:
        return None
    if any(key not in rules or not rules[key].allows(value) for key, value in given.items()):
        return None
    return {key: given[key] for key in rules if key in given}


def add_filtered_link(draft: Draft, screen: ChatScreen, label: str, query: dict[str, str]) -> None:
    """조건이 걸린 목록 화면 링크. 같은 대상(query 포함)은 한 번만."""
    item = ChatLink(label=label, target=ChatLinkTarget(screen=screen, query=query))
    if all(existing.target != item.target for existing in draft.links):
        draft.links.append(item)


def screen_link(draft: Draft, screen: ChatScreen, plain_label: str, filtered_label: str,
                pairs: Mapping[str, str | None], *, expressible: bool = True) -> bool:
    """목록 화면 링크 하나를 더하고, 그 링크가 적용한 조건을 **전부** 담았는지(바로 이동해도 되는지) 돌려준다.

    - 걸 조건이 없으면 query 없는 목록 링크이고 정확하다(True).
    - 조건이 전부 허용 목록에 맞으면 필터 링크이고 정확하다(True).
    - expressible이 False(코드가 따로 거른 조건·쪽 번호가 있다)이거나 허용 목록 밖 값이 있으면 query 없는 목록 링크이고 부정확하다(False).
    """
    given = any(value is not None for value in pairs.values())
    query = build_query(screen, pairs) if expressible else None
    if query is not None:
        add_filtered_link(draft, screen, filtered_label, query)
        return True
    draft.link(screen, plain_label)
    return expressible and not given


def detail_link(draft: Draft, screen: ChatScreen, label: str, target_id: str, pairs: Mapping[str, str | None]) -> None:
    """상세 화면 링크(id)에 화면이 처음 읽는 조건(query)을 함께 싣는다(스키마 버전 상세의 스키마 탭). 허용 목록에 없는 조건이면 query 없이 id만이다. 같은 대상은 한 번만."""
    item = ChatLink(label=label, target=ChatLinkTarget(screen=screen, id=target_id, query=build_query(screen, pairs)))
    if all(existing.target != item.target for existing in draft.links):
        draft.links.append(item)


def button_only(result: SkillResult) -> SkillResult:
    """링크를 버튼으로만 두는 결과로 바꾼다(KAN-130 S11). 이 스킬이 답한 내역(두 부품 비교·속성별 분포·한 클래스의 규칙 …)은 링크가 가리키는
    화면이 그대로 보이지 못해, "보여줘"여도 바로 이동하지 않고 답과 버튼만 둔다."""
    return replace(result, exact_link=False)


def class_filter_link(draft: Draft, class_code: str | None, *, label: str = "등록 부품 목록 화면 열기") -> bool:
    """등록 부품 목록 링크. 클래스를 정했으면 화면의 분류 필터(class)가 걸린 목록이다. 링크가 물은 범위를 전부 담았는지를 돌려준다."""
    return screen_link(draft, "parts", label, f"클래스 '{class_code}' 부품 보기", {"class": class_code})


__all__ = ["CLASS_QUERY_PATTERN", "button_only", "class_filter_link", "PROPOSAL_FILTER_STATUSES", "QueryValueRule", "SCHEMA_TAB", "SCREEN_QUERY_RULES",
           "SEARCH_QUERY_PATTERN", "VERSION_TABS", "add_filtered_link", "build_query", "detail_link", "screen_link"]
