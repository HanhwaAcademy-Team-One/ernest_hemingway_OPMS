"""챗봇이 읽는 유일한 통로(PRD-chatbot 5절). 쓰기 함수가 없다.

구현은 registry/api/chat_source.py의 ApiChatReadSource다. 스킬과 서비스는 이 Protocol에만 의존한다.
못 찾으면 None, 저장소 장애는 ChatSourceError다("없음"과 "실패"를 섞지 않는다).
"""

from __future__ import annotations

from typing import Protocol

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

    def review_history(self, review_id: str) -> ReviewHistoryView | None: ...  # 검토 건 하나의 결정 이력(A-20). 전체 이력을 날짜·검토자로 조회하는 통로는 없다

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
