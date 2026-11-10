"""챗봇이 읽는 유일한 통로(PRD-chatbot 5절). 쓰기 함수가 없다.

구현은 registry/api/chat_source.py의 ApiChatReadSource다. 스킬과 서비스는 이 Protocol에만 의존한다.
못 찾으면 None, 저장소 장애는 ChatSourceError다("없음"과 "실패"를 섞지 않는다).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from registry.chat.activity_types import ReviewActionPage
from registry.contracts import (
    ClassNode, DocumentPage, DocumentView, DraftView, OntologyProposalPage, OntologySchemaView, OntologyVersionPage,
    OntologyVersionView, PartPage, PartSearchIn, PartSearchPage, PartView, ReviewHistoryView,
    ReviewQueuePage, ReviewQueueQuery, SearchPropertyView, SplitProposalView,
)


class ChatReadSource(Protocol):
    """챗봇이 읽는 유일한 통로. 쓰기 함수가 없다. 못 찾으면 None, 저장소 장애는 ChatSourceError."""

    def resolve_review(self, ref: str) -> str | None: ...  # review_id(ULID) 또는 표시 번호(rv-0003) → review_id

    def resolve_document(self, ref: str) -> str | None: ...  # doc_id 또는 표시 번호 → doc_id

    def review_queue(self, query: ReviewQueueQuery) -> ReviewQueuePage: ...

    def review_detail(self, review_id: str) -> DraftView | None: ...

    def documents(self, *, status: str | None, plan_state: str | None, page: int, size: int) -> DocumentPage: ...

    def document(self, doc_id: str) -> DocumentView | None: ...

    def review_history(self, review_id: str) -> ReviewHistoryView | None: ...  # 검토 건 하나의 결정 이력(A-20)

    def review_actions(self, *, since: datetime | None, until: datetime | None, reviewers: Sequence[str] | None,
                       action: str | None, outcome: str | None, page: int, size: int, scan_limit: int) -> ReviewActionPage: ...
    # KAN-130 S2. 검토 건 전체의 결정 이력을 기간(since 포함·until 미포함, 시간대 있는 시각)·검토자(정확히 같은 이름들)·행동·결과로 최신순으로 읽는다.
    # outcome 조건이 있으면 최신 결정부터 scan_limit건까지 따져 보고 넘으면 complete=False다

    def review_action_reviewers(self, *, limit: int) -> list[str]: ...  # 결정을 남긴 검토자 이름(중복 없이 이름순, 앞 limit개). 이름 해석용

    def document_status_counts(self, *, class_code: str | None, unclassified: bool = False) -> dict[str, int]: ...
    # KAN-130 S2(K17). 검토 건을 상태별로 센다(상태 → 건수). class_code는 그 클래스와 하위 클래스(None이면 클래스로 거르지 않음).
    # unclassified면 클래스가 아직 기록되지 않은 건만(class_code 무시). 모르는 클래스면 ChatSourceError

    def split(self, doc_id: str) -> SplitProposalView | None: ...

    def parts(self, *, q: str | None, class_code: str | None, page: int, size: int) -> PartPage: ...

    def part(self, part_no: str) -> PartView | None: ...

    def search_parts(self, body: PartSearchIn) -> PartSearchPage: ...

    def search_properties(self, class_code: str) -> list[SearchPropertyView] | None: ...

    def classes(self) -> list[ClassNode]: ...

    def ontology_versions(self, *, page: int, size: int) -> OntologyVersionPage: ...

    def ontology_version(self, version: str) -> OntologyVersionView | None: ...

    def ontology_schema(self, version: str | None) -> OntologySchemaView | None: ...

    def ontology_proposals(self, *, statuses: list[str] | None, page: int, size: int) -> OntologyProposalPage: ...
