"""챗봇 읽기 통로의 구현(PRD-chatbot 5·9절). ChatReadSource(registry.chat.source)를 ApiServices 위에 얹는다.

읽기만 한다: api/requests.py·views.py·ontology_views.py·part_search의 기존 읽기 경로에 위임하고 규칙은 새로 만들지 않는다
(화면이 보는 정보 이상을 새로 만들지 않는다). 쓰기 함수가 없고, 체크포인터를 읽지 않는다(검토 건은 운영 DB review_payload).
- 못 찾으면 None. 404 ApiException(문서·검토 건·부품·분류·버전·제안 없음)을 None으로 바꾼다
- 그 밖의 실패는 ChatSourceError(code, message): ApiException의 코드·고정 문장, ProvenanceMissing·PayloadOutdated·
  AmbiguousDisplayNo, 검색 오류, 저장소 장애. message는 서버가 정한 짧은 문장이다(스택 트레이스·내부 값·예외 원문을 싣지 않는다.
  원문은 로그에만 남긴다). "없음"(None)과 "실패"(ChatSourceError)를 섞지 않는다
- 이 파일은 라우트가 아니지만 저장소 드라이버(neo4j·sqlalchemy)를 직접 import하지 않는다. 장애는 마지막 방어선에서 Exception으로 받는다
이 파일의 위치가 api/인 이유: registry.api.requests·views를 쓰는 곳은 여기뿐이어야 하고, chat/은 api를 모른다(import 경계 시험).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any, get_args

from registry import part_search, review_activity, review_history
from registry.api import requests
from registry.api.deps import ApiServices
from registry.api.errors import ApiException
from registry.api.gates import GateBusy
from registry.api.ontology_errors import ontology_errors
from registry.api.ontology_views import schema_view, version_page, version_view
from registry.api.views import (
    PayloadOutdated, ProvenanceMissing, class_tree, current_snapshot, part_search_page, part_summary, part_view,
    search_property_views,
)
from registry.chat.activity_types import ReviewActionPage
from registry.chat.errors import ChatError, ChatSourceError
from registry.chat.source import PartValueCounts, SupplierPartCount, SupplyPage, SupplyRow, ValueCount
from registry.context import require
from registry.contracts import (
    PAGE_MAX, ClassNode, DocStatus, DocumentPage, DocumentView, DraftView, HistoryOutcome, OntologyProposalPage, OntologySchemaView,
    OntologyVersionPage, OntologyVersionView, PartPage, PartSearchCriterionIn, PartSearchIn, PartSearchPage, PartView,
    ReviewHistoryView, ReviewQueuePage, ReviewQueueQuery, Scalar, SearchPropertyView, SplitProposalView,
)
from registry.proposals.records import STATUSES as PROPOSAL_STATUSES
from registry.stores.ops_repo import AmbiguousDisplayNo

log = logging.getLogger(__name__)

NOT_FOUND = 404  # 이 상태의 ApiException은 "없음"이다(None)
PLAN_STATES = ("proposed", "confirmed")  # A-11 plan_state 쿼리 값(routes_documents와 같다)
DOC_STATUSES: tuple[str, ...] = get_args(DocStatus)
HISTORY_OUTCOMES: tuple[str, ...] = get_args(HistoryOutcome)

# 도메인 예외 → (코드, 고정 문장). 예외 원문은 싣지 않는다
PROVENANCE_MISSING = "PROVENANCE_MISSING"
PAYLOAD_OUTDATED = "PAYLOAD_OUTDATED"
AMBIGUOUS_DISPLAY_NO = "AMBIGUOUS_DISPLAY_NO"
INVALID_QUERY = "INVALID_QUERY"
SEARCH_BUSY = "SEARCH_BUSY"
SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
SEARCH_ERROR_CODES: dict[type[Exception], tuple[str, str]] = {
    part_search.ClassNotFound: ("CLASS_NOT_FOUND", "분류를 찾을 수 없습니다"),
    part_search.PageTooLarge: ("INVALID_REQUEST", "검색 쪽 크기가 상한을 넘습니다"),
    part_search.CriteriaInvalid: ("INVALID_CRITERIA", "검색 조건을 해석할 수 없습니다"),
    part_search.SearchTooBroad: ("SEARCH_TOO_BROAD", "검색 후보가 너무 많습니다. 조건을 더 넣어 좁히세요"),
    part_search.SearchTimedOut: ("SEARCH_TIMEOUT", "검색이 시간 안에 끝나지 않았습니다. 조건을 더 넣어 좁히세요"),
}


class ApiChatReadSource:
    """ChatReadSource 구현. svc는 웹 API와 같은 ApiServices(같은 운영 DB·제품 저장소·온톨로지)다."""

    def __init__(self, svc: ApiServices) -> None:
        self._svc = svc

    # ---------------------------------------------------------------- 번호 해석(표시 번호 → ULID, 찾기에만 쓴다)

    def resolve_review(self, ref: str) -> str | None:
        return self._read(lambda: self._resolve(require(self._svc.ctx.ops, "ops").resolve_review_id, ref))

    def resolve_document(self, ref: str) -> str | None:
        return self._read(lambda: self._resolve(require(self._svc.ctx.ops, "ops").resolve_doc_id, ref))

    @staticmethod
    def _resolve(resolve: Callable[[str], str | None], ref: str) -> str | None:
        try:
            return resolve(ref)
        except AmbiguousDisplayNo as exc:
            raise ChatSourceError(AMBIGUOUS_DISPLAY_NO, "같은 표시 번호가 여러 건입니다. 전체 식별자로 지정해 주세요") from exc

    # ---------------------------------------------------------------- 진행 현황(운영 DB)

    def review_queue(self, query: ReviewQueueQuery) -> ReviewQueuePage:
        return self._need(lambda: requests.review_queue(self._svc, query))

    def review_detail(self, review_id: str) -> DraftView | None:
        return self._read(lambda: requests.draft(self._svc, review_id))

    def documents(self, *, status: str | None, plan_state: str | None, page: int, size: int) -> DocumentPage:
        self._check_page(page, size)
        if status is not None and status not in DOC_STATUSES:
            raise ChatSourceError(INVALID_QUERY, "알 수 없는 문서 상태입니다")
        if plan_state is not None and plan_state not in PLAN_STATES:
            raise ChatSourceError(INVALID_QUERY, "알 수 없는 분할 계획 상태입니다")

        def read() -> DocumentPage:
            rows, total = require(self._svc.ctx.ops, "ops").list_documents(
                status=status, plan_state=plan_state, page=page, size=size)  # type: ignore[arg-type]  # 위에서 검사한 문자열
            return DocumentPage(items=requests.documents(self._svc, rows), total=total, page=page, size=size)

        return self._need(read)

    def document(self, doc_id: str) -> DocumentView | None:
        return self._read(lambda: requests.document_detail(self._svc, doc_id))

    def review_history(self, review_id: str) -> ReviewHistoryView | None:
        """A-20과 같은 조립(review_history.history_view). 검토 건이 없으면 None."""
        return self._read(lambda: review_history.history_view(require(self._svc.ctx.ops, "ops"), review_id))

    def review_actions(self, *, since: datetime | None, until: datetime | None, reviewers: Sequence[str] | None,
                       action: str | None, outcome: str | None, page: int, size: int, scan_limit: int) -> ReviewActionPage:
        """KAN-130 S2. 검토 건 전체의 결정을 기간·검토자·행동·결과로 읽는다(review_activity.activity_page, 결과 유도는 A-20과 같은 규칙)."""
        self._check_page(page, size)
        if action is not None and action not in review_activity.ACTIONS:
            raise ChatSourceError(INVALID_QUERY, "알 수 없는 행동입니다")
        if outcome is not None and outcome not in HISTORY_OUTCOMES:
            raise ChatSourceError(INVALID_QUERY, "알 수 없는 결과입니다")
        if scan_limit < 1:
            raise ChatSourceError(INVALID_QUERY, "조회 상한이 범위를 벗어났습니다")
        return self._need(lambda: review_activity.activity_page(
            require(self._svc.ctx.ops, "ops"), since=since, until=until, reviewers=reviewers, action=action,
            outcome=outcome, page=page, size=size, scan_limit=scan_limit))

    def review_action_reviewers(self, *, limit: int) -> list[str]:
        if limit < 1:
            raise ChatSourceError(INVALID_QUERY, "조회 상한이 범위를 벗어났습니다")
        return self._need(lambda: require(self._svc.ctx.ops, "ops").review_action_reviewers(
            actions=review_activity.ACTIONS, limit=limit))

    def document_status_counts(self, *, class_code: str | None, unclassified: bool = False) -> dict[str, int]:
        """KAN-130 S2(K17). 검토 건의 상태별 건수. 클래스는 하위 클래스까지 센다(parts와 같은 descendants)."""
        def read() -> dict[str, int]:
            ops = require(self._svc.ctx.ops, "ops")
            if unclassified or class_code is None:
                return ops.document_status_counts(class_codes=None, unclassified=unclassified)
            codes = current_snapshot(self._svc.ctx).descendants(class_code)
            if not codes:
                raise ChatSourceError(INVALID_QUERY, "알 수 없는 클래스입니다")
            return ops.document_status_counts(class_codes=sorted(codes))

        return self._need(read)

    def split(self, doc_id: str) -> SplitProposalView | None:
        return self._read(lambda: requests.split_proposal(self._svc, doc_id))

    # ---------------------------------------------------------------- 등록 부품(제품 저장소)

    def parts(self, *, q: str | None, class_code: str | None, page: int, size: int) -> PartPage:
        self._check_page(page, size)

        def read() -> PartPage:
            snapshot = current_snapshot(self._svc.ctx)
            codes = snapshot.descendants(class_code) if class_code else None
            rows, total = require(self._svc.ctx.products, "products").list_parts(codes, q or None, page, size)
            return PartPage(items=[part_summary(snapshot, r) for r in rows], total=total, page=page, size=size)

        return self._need(read)

    def part(self, part_no: str) -> PartView | None:
        def read() -> PartView | None:
            detail = require(self._svc.ctx.products, "products").get_part_detail(part_no)
            return None if detail is None else part_view(self._svc.ctx, current_snapshot(self._svc.ctx), detail)

        return self._read(read)

    def search_parts(self, body: PartSearchIn) -> PartSearchPage:
        """A-22와 같은 동시 검색 상한(search_gate) 안에서 한다. 자리가 없으면 기다리지 않고 ChatSourceError(SEARCH_BUSY)."""
        def read() -> PartSearchPage:
            snapshot = current_snapshot(self._svc.ctx)
            result = part_search.search(snapshot, require(self._svc.ctx.products, "products"), body, self._svc.settings)
            return part_search_page(snapshot, result)

        return self._searching(read)

    def _searching[T](self, read: Callable[[], T]) -> T:
        """검색 상한(search_gate) 안에서 읽는다(search_parts·part_value_counts가 함께 쓴다)."""
        try:
            release = self._svc.search_gate.try_enter()
        except GateBusy as exc:
            raise ChatSourceError(SEARCH_BUSY, "검색 요청이 몰려 있습니다. 잠시 뒤 다시 시도해 주세요") from exc
        try:
            return self._need(read)
        finally:
            release()

    def part_value_counts(self, class_code: str, prop_key: str, criteria: Sequence[PartSearchCriterionIn]) -> PartValueCounts:
        """속성 하나의 값별 부품 수(KAN-130). 조건이 없으면 Neo4j GROUP BY 한 번, 있으면 search_parts와 같은 일치 판단(part_search.value_counts).
        search_parts와 같은 동시 검색 상한 안에서 한다."""
        def read() -> PartValueCounts:
            counts = part_search.value_counts(current_snapshot(self._svc.ctx), require(self._svc.ctx.products, "products"),
                                              class_code, prop_key, criteria, self._svc.settings)
            return PartValueCounts(class_code=counts.class_code, prop_key=counts.prop_key, total=counts.total,
                                   counts=tuple(ValueCount(value=_scalar(v), count=n) for v, n in counts.counts))

        return self._searching(read)

    def parts_batch(self, part_nos: Sequence[str]) -> dict[str, PartView]:
        """여러 품번의 PartView를 Neo4j 한 번 읽기로(KAN-130). A-09와 같은 조립(part_view)이다. 없는 품번은 빠진다. 요청 순서를 지킨다."""
        def read() -> dict[str, PartView]:
            wanted = list(dict.fromkeys(part_nos))
            details = require(self._svc.ctx.products, "products").get_part_details(wanted)
            snapshot = current_snapshot(self._svc.ctx)
            return {no: part_view(self._svc.ctx, snapshot, details[no]) for no in wanted if no in details}

        return self._need(read)

    def review_created_parts(self, review_id: str) -> list[str] | None:
        """그 검토 건이 신규로 만든 부품의 품번(KAN-130). 검토 건이 없으면 None, 만든 부품이 없으면 빈 목록."""
        def read() -> list[str] | None:
            if require(self._svc.ctx.ops, "ops").get_review_task(review_id) is None:
                return None
            return require(self._svc.ctx.products, "products").part_nos_created_by(review_id)

        return self._read(read)

    def supplier_part_counts(self) -> list[SupplierPartCount]:
        """협력사별 연결 부품 수(KAN-130). 개수만 읽고 협력사 품번 값은 읽지 않는다."""
        def read() -> list[SupplierPartCount]:
            rows = require(self._svc.ctx.products, "products").supplier_part_counts()
            return [SupplierPartCount(supplier=r["supplier"], name=r["name"], supplier_part_count=int(r["supplier_part_count"]),
                                      part_count=int(r["part_count"])) for r in rows]

        return self._need(read)

    def supplies(self, *, supplier: str | None, part_no: str | None, page: int, size: int) -> SupplyPage:
        """(협력사, 부품) 단가(KAN-supplier-price). 제품 저장소의 list_supplies를 그대로 읽는다(새 질의 없음).
        단가·통화는 저장소가 준 문자열 그대로이고, 문자열이 아니면(저장 형식 위반) 장애로 본다."""
        self._check_page(page, size)

        def read() -> SupplyPage:
            rows, total = require(self._svc.ctx.products, "products").list_supplies(supplier, part_no, page, size)
            return SupplyPage(items=tuple(_supply_row(r) for r in rows), total=int(total), page=page, size=size)

        return self._need(read)

    def search_properties(self, class_code: str) -> list[SearchPropertyView] | None:
        def read() -> list[SearchPropertyView] | None:
            try:
                rows = part_search.search_properties(current_snapshot(self._svc.ctx), class_code)
            except part_search.ClassNotFound:
                return None
            return search_property_views(rows)

        return self._read(read)

    def classes(self) -> list[ClassNode]:
        return self._need(lambda: class_tree(current_snapshot(self._svc.ctx),
                                             require(self._svc.ctx.products, "products").count_by_class()))

    # ---------------------------------------------------------------- 온톨로지(버전 열람·제안 목록)

    def ontology_versions(self, *, page: int, size: int) -> OntologyVersionPage:
        self._check_page(page, size)

        def read() -> OntologyVersionPage:
            with ontology_errors(self._svc):
                return version_page(self._svc.ontology_versions, page, size)

        return self._need(read)

    def ontology_version(self, version: str) -> OntologyVersionView | None:
        def read() -> OntologyVersionView | None:
            with ontology_errors(self._svc):
                meta = self._svc.ontology_versions.catalog.get(version)
                if meta is None:
                    return None
                return version_view(self._svc.ontology_versions, meta, self._svc.proposals.store.list({"applied"}),
                                    require(self._svc.ctx.ops, "ops"))

        return self._read(read)

    def ontology_schema(self, version: str | None) -> OntologySchemaView | None:
        """version이 None이면 현재 버전. 버전이 없으면 None."""
        def read() -> OntologySchemaView | None:
            with ontology_errors(self._svc):
                catalog = self._svc.ontology_versions.catalog
                meta = catalog.get(version or require(self._svc.ctx.ontology, "ontology").current_version())
                return None if meta is None else schema_view(catalog.snapshot(meta))

        return self._read(read)

    def ontology_proposals(self, *, statuses: list[str] | None, page: int, size: int) -> OntologyProposalPage:
        self._check_page(page, size)
        if statuses is not None and not set(statuses) <= set(PROPOSAL_STATUSES):
            raise ChatSourceError(INVALID_QUERY, "알 수 없는 제안 상태입니다")
        # 상태를 주지 않으면 A-33과 같은 기본(판단할 것: draft·invalid·accepted·declined)이다
        return self._need(lambda: requests.proposal_page(self._svc, statuses or [], page, size))  # type: ignore[arg-type]

    # ---------------------------------------------------------------- 오류 변환

    @staticmethod
    def _check_page(page: int, size: int) -> None:
        if not 1 <= page <= PAGE_MAX or size < 1:
            raise ChatSourceError(INVALID_QUERY, "쪽 번호나 쪽 크기가 범위를 벗어났습니다")

    def _need[T](self, read: Callable[[], T]) -> T:
        """없을 수 없는 읽기(목록·트리). 404도 장애로 본다."""
        found = self._read(read)
        if found is None:
            raise ChatSourceError(SOURCE_UNAVAILABLE, "조회 대상을 읽지 못했습니다")
        return found

    def _read[T](self, read: Callable[[], T | None]) -> T | None:
        """read를 부르고 예외를 ChatSourceError로 바꾼다. 404는 None. 챗봇 오류(ChatError)는 그대로 올린다."""
        try:
            return read()
        except ChatError:
            raise
        except ApiException as exc:
            if exc.status == NOT_FOUND:
                return None
            error = exc.body.error
            raise ChatSourceError(error.code, error.message) from exc
        except ProvenanceMissing as exc:
            raise ChatSourceError(PROVENANCE_MISSING, "부품 출처 기록이 없어 조회할 수 없습니다. 관리자 이전이 필요합니다") from exc
        except PayloadOutdated as exc:
            raise ChatSourceError(PAYLOAD_OUTDATED, "검토 초안이 옛 계약 버전으로 저장돼 있어 조회할 수 없습니다") from exc
        except tuple(SEARCH_ERROR_CODES) as exc:
            code, message = next(row for kind, row in SEARCH_ERROR_CODES.items() if isinstance(exc, kind))
            raise ChatSourceError(code, message) from exc
        except Exception as exc:  # 저장소 장애(운영 DB·Neo4j). 원문은 로그에만 남기고 응답에는 고정 문장만 낸다
            log.exception("챗봇 읽기 통로에서 저장소를 읽지 못했다: %s", type(exc).__name__)
            raise ChatSourceError(SOURCE_UNAVAILABLE, "저장소를 읽지 못했습니다. 잠시 뒤 다시 시도해 주세요") from exc


def _supply_row(row: dict[str, Any]) -> SupplyRow:
    """저장소의 단가 행 → SupplyRow. 단가·통화는 저장 정규형 문자열이어야 한다(아니면 TypeError, 마지막 방어선이 장애로 바꾼다)."""
    price, currency = row["unit_price"], row["currency"]
    if not isinstance(price, str) or not isinstance(currency, str):
        raise TypeError("단가·통화가 문자열이 아니다")
    return SupplyRow(supplier=row["supplier"], part_no=row["part_no"], unit_price=price, currency=currency)


def _scalar(value: Any) -> Scalar:
    """저장소가 준 속성 값 → 계약 Scalar. 숫자는 float, 문자열·None은 그대로, 그 밖(예상 밖 형)은 문자열로 한다."""
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int | float):
        return float(value)
    return str(value)
