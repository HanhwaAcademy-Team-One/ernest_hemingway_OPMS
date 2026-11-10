"""이동 링크에 싣는 화면 조건(ChatLinkTarget.query)의 허용 목록과 조립 보조(PRD-chatbot 3·6절).

- 화면마다 주소 검색 매개변수로 실을 수 있는 키와 값을 이 파일의 상수 한 곳에만 둔다. 화면이 실제로 읽는 키만 있다
  (검토 대기: web/src/pages/queue/query.ts의 parseQueueParams, 처리 현황: web/src/pages/status/DocsView.tsx의 status).
  모르는 키는 넣지 않는다. 값은 서버 Literal(QueueTab·QueueGroup·QueueOrder)·화면 필터 표와 같아야 하고 시험이 웹 쪽 표와 맞춘다.
- 링크는 적용한 조건이 **전부** 주소 매개변수로 표현될 때만 query를 싣는다. 하나라도 표현하지 못하면 query 없이 목록 링크를 낸다
  (화면이 답보다 넓은 결과를 보여 주는 일을 막는다). 키·값이 허용 목록에 없으면 query를 만들지 않는다(None).
- 웹은 이 값을 믿지 않고 같은 규칙으로 다시 검증한다(web/src/lib/paths.ts chatTargetPath).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import get_args

from registry.chat.skills.common import Draft
from registry.chat.skills.labels import DOC_FILTER_LABELS
from registry.contracts import CHAT_ID_MAX, ChatLink, ChatLinkTarget, ChatScreen, QueueGroup, QueueOrder, QueueTab

CLASS_QUERY_PATTERN = re.compile(rf"^[A-Za-z0-9_]{{1,{CHAT_ID_MAX}}}$")  # 클래스 코드(영숫자·밑줄). 웹의 class 매개변수 검증과 같다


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


__all__ = ["CLASS_QUERY_PATTERN", "QueryValueRule", "SCREEN_QUERY_RULES", "add_filtered_link", "build_query"]
