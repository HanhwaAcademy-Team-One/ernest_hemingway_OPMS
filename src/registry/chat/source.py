"""챗봇이 읽는 유일한 통로(PRD-chatbot 5절). 쓰기 함수가 없다.

구현은 registry/api/chat_source.py의 ApiChatReadSource다. 스킬과 서비스는 이 Protocol에만 의존한다.
못 찾으면 None, 저장소 장애는 ChatSourceError다("없음"과 "실패"를 섞지 않는다).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from dataclasses import dataclass
from typing import Protocol

from registry.chat.activity_types import ReviewActionPage
from registry.contracts import (
    ClassNode, DocumentPage, DocumentView, DraftView, OntologyProposalPage, OntologySchemaView, OntologyVersionPage,
    OntologyVersionView, PartPage, PartSearchCriterionIn, PartSearchIn, PartSearchPage, PartView, ReviewHistoryView,
    ReviewQueuePage, ReviewQueueQuery, Scalar, SearchPropertyView, SplitProposalView,
)


@dataclass(frozen=True)
class ValueCount:
    """속성 값 하나와 그 값을 가진 부품 수. value가 None이면 그 속성에 값이 없는 부품이다. 값은 서버가 저장한 정규형이다
    (개념은 코드, 수치는 정규 단위의 수, 문자열은 그대로)."""

    value: Scalar
    count: int


@dataclass(frozen=True)
class PartValueCounts:
    """part_value_counts의 결과. counts는 개수 내림차순이고(같으면 값 순, 값 없음은 같은 개수 안에서 뒤), total은 그 합이다."""

    class_code: str
    prop_key: str
    counts: tuple[ValueCount, ...]
    total: int


@dataclass(frozen=True)
class SupplierPartCount:
    """협력사 한 곳의 연결 부품 수. 개수만이고 협력사 품번 값은 담지 않는다(원칙 16)."""

    supplier: str  # 협력사 코드
    name: str
    supplier_part_count: int  # 이 협력사에 연결된 협력사 품번 수
    part_count: int  # 그 협력사 품번이 가리키는 서로 다른 우리 품번 수


@dataclass(frozen=True)
class SupplyRow:
    """(협력사, 부품) 쌍의 단가 한 건(KAN-supplier-price). 단가는 저장소가 준 정규형 십진 문자열 그대로다(float으로 바꾸지 않는다).
    통화는 ISO 4217 코드. 문서 출처·검토 건·협력사 품번 값은 담지 않는다(원칙 16)."""

    supplier: str  # 협력사 코드
    part_no: str  # 우리 회사 품번
    unit_price: str
    currency: str


@dataclass(frozen=True)
class SupplyPage:
    """supplies의 결과. items는 협력사 코드·품번순이고 total은 조건에 맞는 전체 건수다."""

    items: tuple[SupplyRow, ...]
    total: int
    page: int
    size: int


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

    # ---- 부품 읽기 통로 확장(KAN-130). 아래는 모두 읽기 전용이고 협력사 품번 값을 싣지 않는다

    def part_value_counts(self, class_code: str, prop_key: str, criteria: Sequence[PartSearchCriterionIn]) -> PartValueCounts:
        """클래스(하위 포함)의 부품을 속성 하나의 값으로 묶은 정확한 개수(훑기 상한 없음). 조건이 없으면 저장소가 한 번에 세고,
        있으면 search_parts와 같은 일치 판단으로 센다(후보가 너무 많으면 SEARCH_TOO_BROAD). 클래스·속성·조건을 해석하지 못하면 ChatSourceError."""

    def parts_batch(self, part_nos: Sequence[str]) -> dict[str, PartView]:
        """여러 품번의 PartView를 한 번에. 없는 품번은 키가 없다(None이 아니라 빠진다). 같은 품번은 한 번만 읽는다."""

    def review_created_parts(self, review_id: str) -> list[str] | None:
        """그 검토 건이 신규로 만든 부품의 품번(품번순). 검토 건이 없으면 None, 있는데 만든 부품이 없으면(연결·반려·미등록) 빈 목록."""

    def supplier_part_counts(self) -> list[SupplierPartCount]:
        """협력사별 연결 부품 수(협력사 코드순). 협력사 품번 값은 싣지 않는다."""

    def supplies(self, *, supplier: str | None, part_no: str | None, page: int, size: int) -> SupplyPage:
        """(협력사, 부품) 단가(KAN-supplier-price). supplier는 협력사 코드, part_no는 우리 회사 품번이고 None이면 그 조건은 걸지 않는다.
        협력사 코드·품번순이고 page는 1부터다. 해당하는 단가가 없으면 빈 쪽(total 0)이다. 협력사 품번 값은 싣지 않는다."""
