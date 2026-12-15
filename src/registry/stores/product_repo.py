"""제품 마스터 저장소(PRD 10.6절). 노드는 ProductRepo Protocol에만 의존한다(원칙 9).

조회(find_by_supplier_part, find_candidates, get_part)는 Step 7, 품번 예약(reserve_part_no, void_active_reservation)과
등록(register_part, 10.7절 등록 순서 2~6)은 Step 8이다. 테스트·gold·데모 백엔드는 같은 의미의 InMemoryProductRepo를 쓴다.

예약 상태 기계(CR-001 3절 #neo4j): (없음) → active(T1) → used(T3) | void(T4·T5·T6). 형식은 PartNoFormat 하나에서 오고
:Sequence(name='part')에 기록해 고정한다. 두 구현 모두 생성자로 형식을 받는다(조립은 context.build_backend·_demo_backend).

register_part는 트랜잭션만 맡는다. 중복 재판정(similarity)과 재검증(CompiledOntology.validate)은 호출하는 쪽(register 노드)이
함수로 넘긴다. 그래서 판단 규칙은 저장소 구현마다 다시 쓰지 않는다.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol

from registry import outbox
from registry.ids import new_ulid
from registry.ontology import queries as ontology_queries
from registry.ontology.compile import RESERVED_KEYS
from registry.origin import ORIGIN_REVIEW, check_origin
from registry.part_no import (
    VOID_LINKED, PartNoExhausted, PartNoFormat, PartNoFormatMismatch, PartNoFormatUnrecorded, check_void_reason,
)
from registry.state import DupCandidate, Issue
from registry.stores import product_queries as q
from registry.stores.neo4j_client import Neo4jClient, ReadTimedOut
from registry.stores.seed import SeedError, supplier_part_key
from registry.supply import (
    InvalidSupplyValue, check_supplier_code, check_supplier_name, normalize_currency, normalize_unit_price,
)

log = logging.getLogger(__name__)

RESERVATION_NOT_ACTIVE = "reservation_not_active"  # D-b: part_no_collision 롤백의 data.reason
# 예약할 때 순번부터 한 번에 살피는 후보 번호 수. 정상 운영에서는 순번 자리가 비어 있어 첫 후보로 끝난다.
# 순번이 이보다 많이 되돌려졌으면(창 안이 모두 예약됨) 조용히 계속 훑지 않고 멈춘다. :Sequence가 크게 손상된 것이라 사람이 확인해야 하고,
# 훑는 동안 순번 잠금을 쥐고 있어 다른 예약·등록이 모두 기다린다. 후보 목록은 쿼리 파라미터 하나로 넘긴다(8자 × 1000개)
RESERVE_SCAN_WINDOW = 1000
Outcome = Literal["committed", "dry_run", "rolled_back", "stale"]


SUPPLY_SOURCES: tuple[str, ...] = ("document", "input")  # SUPPLIES.source: 문서에서 읽은 값 | 사람이 입력·수정한 값


@dataclass(frozen=True)
class SupplyWrite:
    """등록 트랜잭션이 쓸 (협력사, 부품) 단가 하나(KAN-supplier-price 6절). 부품은 RegisterRequest.part_no다.
    unit_price·currency는 supply.py의 정규형이어야 한다(만들 때 검사한다). 만드는 쪽은 SupplyWrite.of를 쓴다."""

    supplier: str
    unit_price: str  # supply.normalize_unit_price의 정규형 문자열
    currency: str  # supply.normalize_currency의 정규형(대문자 코드)
    accept_change: bool = False  # True면 같은 쌍의 다른 값을 갱신한다. False면 price_conflict로 롤백
    source: str = "document"  # SUPPLY_SOURCES. 새로 만들 때만 쓴다(처음 출처 유지)

    def __post_init__(self) -> None:
        check_supplier_code(self.supplier)
        if normalize_unit_price(self.unit_price) != self.unit_price:
            raise InvalidSupplyValue(f"단가가 정규형이 아니다: {self.unit_price!r} (SupplyWrite.of를 쓴다)")
        if normalize_currency(self.currency) != self.currency:
            raise InvalidSupplyValue(f"통화가 정규형이 아니다: {self.currency!r} (SupplyWrite.of를 쓴다)")
        if self.source not in SUPPLY_SOURCES:
            raise InvalidSupplyValue(f"SUPPLIES 출처는 {SUPPLY_SOURCES} 중 하나여야 한다: {self.source!r}")

    @classmethod
    def of(cls, supplier: str, unit_price: Decimal | str | int, currency: str, *, accept_change: bool = False,
           source: str = "document") -> SupplyWrite:
        """단가·통화를 정규형으로 바꿔 만든다. 바꿀 수 없으면 InvalidSupplyValue."""
        return cls(supplier, normalize_unit_price(unit_price), normalize_currency(currency), accept_change, source)


class SupplierNameConflict(RuntimeError):
    """create_supplier: 그 코드의 협력사가 이미 다른 이름으로 있다(덮어쓰지 않는다)."""

    def __init__(self, code: str, existing: str, given: str) -> None:
        super().__init__(f"협력사 {code}은(는) 이미 이름 {existing!r}(으)로 있다(요청 {given!r})")
        self.code, self.existing, self.given = code, existing, given


@dataclass(frozen=True)
class RegisterRequest:
    review_id: str
    doc_id: str
    part_no: str
    class_code: str
    link: bool  # True면 기존 품번(link_to)에 연결, False면 신규 등록
    values: dict[str, Any]  # project()를 거친 값(None 제외). 개념형은 코드
    concepts: list[dict[str, str]]  # [{prop, code}] HAS_VALUE로 다시 잇는 개념형 값
    concept_props: list[str]  # 그 클래스의 개념형 속성 전부(지울 HAS_VALUE)
    blocking_key: str | None
    lock_key: str  # blocking_key, 없으면 "family:<family_root>"
    class_codes: list[str]  # 중복 재확인 후보 클래스(스냅샷의 descendants(family_root))
    supplier_part: dict[str, str] | None  # decision.supplier_part_to_write(state)
    pinned_version: str
    dry_run: bool
    rescore: Callable[[list[dict[str, Any]]], list[DupCandidate]]
    revalidate: Callable[[str, dict[str, Any]], list[Issue]]
    supplies: SupplyWrite | None = None  # 이 부품에 쓸 협력사 단가. None이면 쓰지 않는다(KAN-supplier-price 6절)


@dataclass(frozen=True)
class RegisterResult:
    outcome: Outcome
    code: str | None = None  # rolled_back·stale이면 register 단계 이슈 코드
    data: dict[str, Any] = field(default_factory=dict)
    final_values: dict[str, Any] = field(default_factory=dict)  # 마스터에 남은 값(link면 기존 품번 값)


@dataclass(frozen=True)
class CandidateScope:
    """검색 후보 범위 하나(CR-005 PS10). blocking_keys가 None이면 그 클래스들의 품목 전부, 아니면 그 키 중 하나인 것."""

    class_codes: tuple[str, ...]
    blocking_keys: tuple[str, ...] | None


class SearchTimedOut(RuntimeError):
    """search_candidates의 후보 읽기가 시한(settings part_search.query_timeout_seconds)을 넘었다(B2-FIX-B). 라우트가 503으로 바꾼다."""

    def __init__(self, timeout_seconds: float) -> None:
        super().__init__(f"검색 후보 읽기가 시한 {timeout_seconds}초를 넘었다")
        self.timeout_seconds = timeout_seconds


class Rollback(Exception):
    """트랜잭션을 되돌리고 결과를 돌려주는 신호(Neo4j 관리 트랜잭션은 예외로 롤백한다)."""

    def __init__(self, result: RegisterResult) -> None:
        super().__init__(result.code or result.outcome)
        self.result = result


def rolled_back(code: str, **data: Any) -> Rollback:
    return Rollback(RegisterResult("rolled_back", code, data))


class ProductRepo(Protocol):
    def find_by_supplier_part(self, supplier: str, supplier_part_no: str) -> str | None:
        """비교 키(normalize_part_no)로 찾은 품번."""

    def find_candidates(self, class_codes: list[str], blocking_key: str | None) -> list[dict[str, Any]]:
        """[{part_no, class_code, values}]. class_codes는 스냅샷의 descendants(family_root), blocking_key가 None이면 전체."""

    def get_part(self, part_no: str) -> dict[str, Any] | None:
        """{part_no, class_code, values} | None."""

    def reserve_part_no(self, review_id: str) -> str:
        """같은 review_id면 active 예약 번호(T2)나 used 예약 번호(T7, D-c)를 그대로, 없으면 순번을 올려 새로 예약한다(T1).
        형식이 :Sequence 기록과 다르면 PartNoFormatMismatch, 기록 없이 발급 이력이 있으면 PartNoFormatUnrecorded,
        상한을 넘으면 PartNoExhausted. 새 번호는 예약도 :Part도 없는 번호뿐이다(R2)."""

    def void_active_reservation(self, review_id: str, reason: str) -> str | None:
        """그 검토 건의 active 예약을 폐기하고 그 번호를 돌려준다. 없으면(이미 used·void) 아무것도 하지 않고 None.
        노드·번호는 지우지 않고 voided_at·void_reason을 남긴다. reason은 part_no.VOID_REASONS 중 하나(아니면 ValueError, 쓰지 않음)."""

    def register_part(self, request: RegisterRequest) -> RegisterResult:
        """등록 순서 2~6을 트랜잭션 하나로. 커밋 직전에 신규면 예약을 used로(T3, active가 아니면 part_no_collision 롤백, D-b),
        연결이면 남은 active 예약을 void(linked)로(T4) 바꾼다. dry_run은 그 뒤에 통째로 롤백한다.
        (doc_id, part_no)가 이미 연결돼 있으면 재실행으로 보고 바로 committed다. 단 연결(link)이면 그 검토 건의 남은 active 예약을
        void(linked)로 바꾼 뒤 돌려준다: 같은 문서의 다른 검토 건이 먼저 그 품번을 잇은 경우의 예약 누수를 막는다(CR-012 M15).
        신규 등록(not link)의 재실행은 이미 used라 바꾸지 않는다."""

    def parts_created_by_review(self) -> list[dict[str, str | None]]:
        """[{part_no, review_id}] 품번순. record_origin=review인 품목(검토 건이 신규 등록, reconcile, CR-002 D6).
        review_id는 그 품목의 created_by_review다(P2 위반이면 None일 수 있다. reconcile 검사 7a가 보고한다).
        출처가 없는 품목(이전 전)은 추정하지 않고 빠진다."""

    # ---- 웹 조회(Step 10). 모두 읽기 전용
    def list_parts(self, class_codes: list[str] | None, q: str | None, page: int,
                   size: int) -> tuple[list[dict[str, Any]], int]:
        """([{part_no, class_code, values, created_at}], 전체 수). class_codes가 None이면 전체.
        q는 품번이나 속성값에 부분 일치(대소문자 무시). 최근 등록부터."""

    def get_part_detail(self, part_no: str) -> dict[str, Any] | None:
        """{part_no, class_code, values, created_at, created_by_review, record_origin,
        supplier_parts: [{supplier, supplier_name, supplier_part_no, source}], doc_ids}. 품목이 없으면 None.
        record_origin은 origin.ORIGINS 중 하나이고, 출처 기록이 없는 품목(이전 전)이면 추정하지 않고 None 그대로다(CR-002 D10)."""

    def list_suppliers(self) -> list[dict[str, str]]:
        """[{code, name}] 코드순."""

    def create_supplier(self, code: str, name: str) -> bool:
        """협력사를 만든다(registry supplier add). 새로 만들었으면 True, 같은 코드·같은 이름이 이미 있으면 아무것도 쓰지 않고 False(멱등).
        같은 코드가 다른 이름으로 있으면 SupplierNameConflict(덮어쓰지 않는다). 이름이 없는 기존 협력사(협력사 품번 연결이 만든 노드)에는
        이름을 채우고 False. 코드·이름이 규칙에 맞지 않으면 InvalidSupplyValue(쓰지 않음)."""

    def find_supply(self, supplier: str, part_no: str) -> dict[str, Any] | None:
        """(협력사, 부품) 쌍의 단가 {supplier, part_no, unit_price, currency, source, review_id}. 없으면 None."""

    def list_supplies(self, supplier: str | None, part_no: str | None, page: int,
                      size: int) -> tuple[list[dict[str, Any]], int]:
        """([find_supply와 같은 모양의 행], 전체 수). supplier·part_no가 None이면 그 조건은 걸지 않는다. 협력사 코드·품번순.
        page는 1부터, size는 호출하는 쪽이 상한을 정한다(list_parts와 같다)."""

    def list_outbox_events(self, since: str | None, limit: int, event_type: str | None) -> list[dict[str, Any]]:
        """ERP 연동 준비의 outbox 이벤트(registry export events, KAN-supplier-price 7절). 읽기 전용이다. event_id(ULID) 사전순으로
        event_id > since인 것(since가 None이면 처음부터)을 앞에서 limit개. event_type이 None이 아니면 그 종류만.
        [{event_id, event_key, type, occurred_at, record_origin, payload(JSON을 푼 dict)}]. 조건이 틀리면 outbox.InvalidOutboxRead(since는
        outbox.check_event_id를 거친 값). 쪽 크기 상한은 호출하는 쪽이 정한다(list_supplies의 size와 같다)."""

    def count_by_class(self) -> dict[str, int]:
        """클래스 코드 → 그 클래스에 직접 속한 품목 수(하위 클래스 합은 호출하는 쪽이 낸다)."""

    def search_candidates(self, scopes: Sequence[CandidateScope], limit: int) -> list[dict[str, Any]]:
        """[{part_no, class_code, values, created_at, created_ms}](순서 없음, part_no 중복 없음, CR-005 PS10).
        한 읽기 트랜잭션에서 scopes를 차례로 읽고, 중복을 지운 수가 limit개가 되면 더 읽지 않는다(호출하는 쪽이 limit = 상한 + 1로
        '넘침'을 안다). values는 _view와 같이 메타 필드를 뺀다. created_at은 표시 문자열, created_ms는 정렬용 epoch 밀리초(없으면 None).
        일치·점수 판단은 하지 않는다(part_search가 한다). 시한을 건 구현은 넘으면 SearchTimedOut(B2-FIX-B)."""

    # ---- 챗봇 읽기(KAN-130). 모두 읽기 전용이고 협력사 품번 값은 읽지 않는다(개수만)
    def value_counts(self, class_codes: list[str], prop_key: str) -> list[tuple[Any, int]]:
        """[(값, 부품 수)]. class_codes 안 품목을 속성 하나의 값으로 묶어 센다(Neo4j GROUP BY 한 번). 값이 없는 품목은 값이 None인
        묶음 하나다. 순서는 정하지 않는다(호출하는 쪽이 정렬). prop_key는 호출하는 쪽이 스냅샷의 검색 칸으로 확인한 키다."""

    def get_part_details(self, part_nos: Sequence[str]) -> dict[str, dict[str, Any]]:
        """get_part_detail을 여러 품번에 한 번에. {part_no: 상세 dict}이고 없는 품번은 키가 없다(같은 모양, 한 읽기 트랜잭션)."""

    def part_nos_created_by(self, review_id: str) -> list[str]:
        """그 검토 건이 신규로 만든 품목의 품번(created_by_review 일치, 품번순). 연결(link)만 한 검토 건이면 빈 목록."""

    def supplier_part_counts(self) -> list[dict[str, Any]]:
        """[{supplier, name, supplier_part_count, part_count}] 협력사 코드순. 협력사에 연결된 협력사 품번 수와 그 품번이 가리키는
        서로 다른 우리 품번 수. 협력사 품번 값은 담지 않는다."""


class ReservationWindowFull(RuntimeError):
    """순번부터 RESERVE_SCAN_WINDOW개 번호가 모두 예약돼 있다(:Sequence 손상). 예약하지 않고 트랜잭션을 끝낸다."""

    def __init__(self, start: int) -> None:
        super().__init__(f"품번 순번 {start}부터 {RESERVE_SCAN_WINDOW}개 번호가 모두 예약돼 있다. :Sequence(name='part')의 next가 "
                         "되돌려졌는지 확인한다")
        self.start = start


def reserve_candidates(fmt: PartNoFormat, start: int) -> list[str]:
    """순번부터 차례로 RESERVE_SCAN_WINDOW개 후보 번호. 창은 형식의 상한(max)에서 자른다. 순번이 이미 상한을 넘었으면 PartNoExhausted."""
    if start > fmt.max:
        raise PartNoExhausted(fmt, start)
    return [fmt.format(n) for n in range(start, min(start + RESERVE_SCAN_WINDOW, fmt.max + 1))]


def no_free_number(fmt: PartNoFormat, start: int) -> RuntimeError:
    """후보 창에 빈 번호가 없을 때의 예외. 창이 상한까지 닿았으면 남은 번호가 없는 것이고(PartNoExhausted),
    아니면 순번이 되돌려진 것이다(ReservationWindowFull)."""
    if start + RESERVE_SCAN_WINDOW - 1 >= fmt.max:
        return PartNoExhausted(fmt, fmt.max + 1)
    return ReservationWindowFull(start)


def format_to_record(fmt: PartNoFormat, prefix: str | None, digits: int | None, sequence_next: int,
                     issued: Callable[[], bool]) -> bool:
    """:Sequence에 기록된 형식(prefix, digits)과 설정을 비교한다(CR-001 5절). True면 현재 설정을 기록해야 한다.
    - 둘 다 없음: 순번이 1이고 발급 이력(issued)이 없으면 기록, 아니면 PartNoFormatUnrecorded
    - 하나만 있음(손상)이거나 설정과 다름: PartNoFormatMismatch"""
    if prefix is None and digits is None:
        if sequence_next == 1 and not issued():
            return True
        raise PartNoFormatUnrecorded(fmt)
    if prefix != fmt.prefix or digits != fmt.digits:
        raise PartNoFormatMismatch(fmt, prefix, digits)
    return False


def lock_part_sequence(tx: Any, fmt: PartNoFormat) -> int:
    """:Sequence 잠금 → 형식 판단(필요하면 기록) → 순번. 예약과 seed load 트랜잭션의 첫 쓰기다. 형식이 맞지 않으면 쓰기 전에 예외."""
    seq = tx.run(q.LOCK_PART_SEQUENCE, prefix=fmt.prefix, digits=fmt.digits).single()
    start = int(seq["next"])
    if format_to_record(fmt, seq["prefix"], seq["digits"], start,
                        lambda: bool(tx.run(q.HAS_ISSUED_RESERVATIONS, review_origin=ORIGIN_REVIEW).single()["issued"])):
        tx.run(q.RECORD_PART_NO_FORMAT, prefix=fmt.prefix, digits=fmt.digits).consume()
    return start


def seed_reservation_seqs(fmt: PartNoFormat, part_nos: list[str]) -> dict[str, int]:
    """시드 품번 중 현재 형식인 것의 {품번: 순번}(T0 대상). 현재 접두어로 시작하지 않으면 예약 없이 적재한다(D-a2).
    접두어는 같은데 형식이 틀리면 SeedError(V1). 쓰기 전에 부른다."""
    seqs: dict[str, int] = {}
    errors: list[str] = []
    for part_no in part_nos:
        seq = fmt.seq_of(part_no)
        if seq is not None:
            seqs[part_no] = seq
        elif part_no.startswith(fmt.prefix):
            errors.append(f"{part_no}: 품번 접두어({fmt.prefix})는 같은데 형식이 다르다. 기대 형식 예: {fmt.format(1)}")
    if errors:
        raise SeedError(errors)
    return seqs


def void_active_in(tx: Any, review_id: str, reason: str) -> str | None:
    """열린 트랜잭션에서 그 검토 건의 active 예약을 폐기한다(T4·T5·T6). 폐기한 번호, 없으면 None."""
    check_void_reason(reason)
    voided = [str(r["part_no"]) for r in tx.run(q.VOID_ACTIVE_RESERVATION, review_id=review_id, reason=reason,
                                                     review_origin=ORIGIN_REVIEW)]
    return voided[0] if voided else None


SupplyAction = Literal["create", "keep", "update"]


def decide_supply(existing: dict[str, Any] | None, write: SupplyWrite, part_no: str) -> SupplyAction:
    """같은 (협력사, 부품) 쌍에 단가를 쓸 때 할 일(두 저장소 구현이 같이 쓴다. 비교는 Cypher가 아니라 여기 Python으로 한다).
    - 쌍이 없으면 create, 같은 단가·통화면 keep(멱등. 처음 출처를 그대로 둔다)
    - 다르면 accept_change일 때만 update(값만 바꾸고 source·review_id는 처음 값을 둔다. 이력은 없다). 아니면 price_conflict로 롤백
    existing은 find_supply와 같은 모양이다. 값이 없는(손상된) 관계는 다른 값으로 본다."""
    if existing is None:
        return "create"
    if existing["unit_price"] == write.unit_price and existing["currency"] == write.currency:
        return "keep"
    if write.accept_change:
        return "update"
    raise rolled_back("price_conflict", supplier=write.supplier, part_no=part_no,
                      existing_unit_price=existing["unit_price"], existing_currency=existing["currency"],
                      unit_price=write.unit_price, currency=write.currency)


def supply_lock_key(supplier: str, part_no: str) -> str:
    return f"supplies:{supplier}|{part_no}"


def supply_event(action: SupplyAction, existing: dict[str, Any] | None, w: SupplyWrite, r: RegisterRequest) -> outbox.OutboxDraft:
    """decide_supply가 create·update로 정한 쓰기의 outbox 이벤트(두 저장소 구현이 같이 쓴다). 이전 값은 갱신 직전에 읽은 existing이다."""
    if action == "create":
        return outbox.supply_created(w.supplier, r.part_no, w.unit_price, w.currency)
    assert existing is not None  # update는 existing이 있을 때만 정해진다
    return outbox.supply_price_changed(w.supplier, r.part_no, r.review_id, previous_unit_price=existing["unit_price"],
                                       previous_currency=existing["currency"], unit_price=w.unit_price, currency=w.currency)


def supplier_missing(supplier: str) -> Rollback:
    """SUPPLIES는 :Supplier를 만들지 않는다. 없으면 쓰지 않고 롤백한다(register 노드는 revalidation_failed로 본다)."""
    return rolled_back("revalidation_failed", props=[], reason="supplier_missing", supplier=supplier)


def revalidation_errors(issues: list[Issue]) -> list[str]:
    return sorted({i["prop_key"] or i["code"] for i in issues if i["level"] == "error"})


def _view(record: Any) -> dict[str, Any]:
    """:Part 노드 속성에서 메타 필드(part_no, created_at, blocking_key …)를 빼고 속성값만 남긴다."""
    values = {k: v for k, v in record["values"].items() if k not in RESERVED_KEYS}
    return {"part_no": record["part_no"], "class_code": record["class_code"], "values": values}


def _detail(record: Any) -> dict[str, Any]:
    """GET_PART_DETAIL·GET_PARTS_DETAIL의 한 행 → get_part_detail의 상세 dict."""
    return {**_view(record), "created_at": record["created_at"], "created_by_review": record["created_by_review"],
            "record_origin": record["record_origin"],
            "supplier_parts": sorted(record["supplier_parts"], key=lambda s: (s["supplier"], s["supplier_part_no"])),
            "doc_ids": list(record["doc_ids"])}


def new_event_stamp() -> tuple[str, str]:
    """이벤트 하나의 (event_id, occurred_at). event_id는 ULID(원칙 13: 순번이 아니다), occurred_at은 UTC ISO 문자열."""
    return new_ulid(), datetime.now(UTC).isoformat()


def _supply_row(record: Any) -> dict[str, Any]:
    """FIND_SUPPLY·LIST_SUPPLIES의 한 행 → find_supply의 dict."""
    return {"supplier": record["supplier"], "part_no": record["part_no"], "unit_price": record["unit_price"],
            "currency": record["currency"], "source": record["source"], "review_id": record["review_id"]}


def _search_row(record: Any) -> dict[str, Any]:
    ms = record["created_ms"]
    return {**_view(record), "created_at": record["created_at"], "created_ms": None if ms is None else int(ms)}


def _search_in(tx: Any, scopes: Sequence[CandidateScope], limit: int) -> list[dict[str, Any]]:
    """search_candidates의 트랜잭션 본문. part_no로 중복을 지우며 limit개가 되면 멈춘다(CR-005 PS10)."""
    found: dict[str, dict[str, Any]] = {}
    for scope in scopes:
        if len(found) >= limit:
            break
        _read_scope(tx, scope, limit, found)
    return list(found.values())


def _read_scope(tx: Any, scope: CandidateScope, limit: int, found: dict[str, dict[str, Any]]) -> None:
    """scope 하나를 LIMIT limit으로 읽는다. 앞 scope에서 읽은 품목이 다시 나와도(read committed에서 클래스가 바뀐 품목)
    새 품목 limit - len(found)개를 채울 수 있는 크기다. 받은 행이 LIMIT을 채웠는데 새 품목이 모자라면(같은 품목이 이 scope에서
    두 번 나옴) LIMIT을 두 배로 다시 읽는다. 조용히 덜 읽어 '넘침'을 놓치지 않게 한다."""
    if scope.blocking_keys is None:
        query, params = q.SEARCH_CANDIDATES_SCOPE, {"class_codes": list(scope.class_codes)}
    else:
        query = q.SEARCH_CANDIDATES_BLOCKED
        params = {"class_codes": list(scope.class_codes), "blocking_keys": list(scope.blocking_keys)}
    window = limit
    while len(found) < limit:
        rows = list(tx.run(query, **params, limit=window))
        for record in rows:
            if len(found) >= limit:
                return
            found.setdefault(record["part_no"], _search_row(record))
        if len(rows) < window or len(found) >= limit:
            return
        window *= 2
        # 드문 경로(읽는 사이 클래스가 바뀐 품목이 이 scope에서 겹침). 자주 보이면 동시 등록·이전과 겹친 것이라 남긴다(B2-FIX-B)
        log.info("검색 후보 scope %s에서 같은 품목이 겹쳐 LIMIT을 %d로 늘려 다시 읽는다(새 품목 %d/%d)",
                 scope.class_codes, window, len(found), limit)


class Neo4jProductRepo:
    def __init__(self, client: Neo4jClient, *, fmt: PartNoFormat, search_timeout_seconds: float | None = None) -> None:
        self.client = client
        self.fmt = fmt  # 기본값이 없다. 운영은 settings.part_no.to_format(), 테스트는 tests.conftest.part_no_format()
        # 검색 후보 읽기 시한(B2-FIX-B). 운영은 settings.part_search.query_timeout_seconds(context.build_backend), None이면 서버 기본
        self.search_timeout_seconds = search_timeout_seconds

    def find_by_supplier_part(self, supplier: str, supplier_part_no: str) -> str | None:
        key = supplier_part_key(supplier, supplier_part_no)
        if key is None:  # 비교 키가 빈 협력사 품번은 '없음'이다. 이전에 저장된 빈 키 노드에도 매치하지 않는다
            return None
        record = self.client.read(lambda tx: tx.run(q.FIND_BY_SUPPLIER_PART, key=key).single())
        return None if record is None else record["part_no"]

    def find_candidates(self, class_codes: list[str], blocking_key: str | None) -> list[dict[str, Any]]:
        return self.client.read(lambda tx: self._candidates(tx, class_codes, blocking_key))

    @staticmethod
    def _candidates(tx: Any, class_codes: list[str], blocking_key: str | None) -> list[dict[str, Any]]:
        if blocking_key is None:
            return [_view(r) for r in tx.run(q.FIND_CANDIDATES_FAMILY, class_codes=class_codes)]
        return [_view(r) for r in tx.run(q.FIND_CANDIDATES_BLOCKED, class_codes=class_codes, blocking_key=blocking_key)]

    def get_part(self, part_no: str) -> dict[str, Any] | None:
        return self.client.read(lambda tx: self._part(tx, part_no))

    @staticmethod
    def _part(tx: Any, part_no: str) -> dict[str, Any] | None:
        record = tx.run(q.GET_PART, part_no=part_no).single()
        return None if record is None else _view(record)

    def reserve_part_no(self, review_id: str) -> str:
        return self.client.write(lambda tx: self.reserve_in(tx, review_id))

    def reserve_in(self, tx: Any, review_id: str) -> str:
        """예약 트랜잭션 본문(T1·T2·T7). 잠금 확인 테스트가 열린 트랜잭션에서 직접 부른다."""
        # 잠금을 확인보다 먼저 잡는다. 같은 review_id의 동시 예약이 둘 다 'active 없음'을 보고 번호를 둘 만들지 않게,
        # 두 번째 트랜잭션은 여기서 첫 번째의 커밋을 기다린 뒤 확인한다(product_queries의 예약 순서 주석)
        start = lock_part_sequence(tx, self.fmt)
        existing = tx.run(q.GET_REVIEW_RESERVATION, review_id=review_id, review_origin=ORIGIN_REVIEW).single()
        if existing is not None:
            return str(existing["part_no"])
        # 예약된 번호와 :Part가 있는 번호는 건너뛴다(R2). 후보 창을 쿼리 하나로 살핀다
        free = tx.run(q.FIRST_FREE_PART_NO, part_nos=reserve_candidates(self.fmt, start)).single()
        if free is None:
            raise no_free_number(self.fmt, start)
        part_no = str(free["part_no"])
        check_origin(ORIGIN_REVIEW)
        tx.run(q.SET_PART_SEQUENCE, next=start + int(free["offset"]) + 1).consume()
        tx.run(q.CREATE_RESERVATION, review_id=review_id, part_no=part_no, origin=ORIGIN_REVIEW).consume()
        return part_no

    def void_active_reservation(self, review_id: str, reason: str) -> str | None:
        check_void_reason(reason)
        return self.client.write(lambda tx: void_active_in(tx, review_id, reason))

    def parts_created_by_review(self) -> list[dict[str, str | None]]:
        return self.client.read(lambda tx: [r.data() for r in tx.run(q.PARTS_CREATED_BY_REVIEW,
                                                                      review_origin=ORIGIN_REVIEW)])

    def list_parts(self, class_codes: list[str] | None, q_text: str | None, page: int,
                   size: int) -> tuple[list[dict[str, Any]], int]:
        params = {"class_codes": class_codes, "q": q_text.lower() if q_text else None, "meta": sorted(RESERVED_KEYS)}

        def read(tx: Any) -> tuple[list[dict[str, Any]], int]:
            rows = [{**_view(r), "created_at": r["created_at"]}
                    for r in tx.run(q.LIST_PARTS, **params, skip=(page - 1) * size, limit=size)]
            return rows, int(tx.run(q.COUNT_PARTS, **params).single()["total"])
        return self.client.read(read)

    def get_part_detail(self, part_no: str) -> dict[str, Any] | None:
        def read(tx: Any) -> dict[str, Any] | None:
            r = tx.run(q.GET_PART_DETAIL, part_no=part_no).single()
            return None if r is None else _detail(r)
        return self.client.read(read)

    def list_suppliers(self) -> list[dict[str, str]]:
        return self.client.read(lambda tx: [r.data() for r in tx.run(q.LIST_SUPPLIERS)])

    def create_supplier(self, code: str, name: str) -> bool:
        check_supplier_code(code)
        name = check_supplier_name(name)

        def write(tx: Any) -> bool:
            # 읽고 쓰는 사이에 다른 트랜잭션이 같은 코드를 만들어도 고유 제약(supplier_code) 때문에 MERGE는 하나만 만들고,
            # 이름은 coalesce로 처음 값을 남긴다. 돌려받은 이름을 Python으로 비교해 충돌을 가른다(Cypher <> 금지, CR-002 D4)
            before = tx.run(q.GET_SUPPLIER, code=code).single()
            kept = tx.run(q.CREATE_SUPPLIER, code=code, name=name).single()["name"]
            if kept != name:
                raise SupplierNameConflict(code, kept, name)  # 예외로 트랜잭션을 끝낸다(쓴 것이 없다)
            if before is None:  # 새로 만든 협력사만 이벤트를 낸다(같은 쓰기. 동시에 만들어도 event_key MERGE라 이벤트는 하나다)
                self._emit(tx, outbox.supplier_created(code, name))
            return before is None
        return self.client.write(write)

    @staticmethod
    def _emit(tx: Any, draft: outbox.OutboxDraft) -> None:
        """outbox 이벤트를 쓴다. 열린 트랜잭션 안이라 호출한 쓰기가 롤백되면 함께 사라진다. event_id는 처음 만들 때만 정해진다."""
        event_id, occurred_at = new_event_stamp()
        tx.run(q.MERGE_OUTBOX_EVENT, event_key=draft.event_key, event_id=event_id, type=draft.type, occurred_at=occurred_at,
               payload=draft.payload, origin=draft.record_origin).consume()

    def find_supply(self, supplier: str, part_no: str) -> dict[str, Any] | None:
        def read(tx: Any) -> dict[str, Any] | None:
            record = tx.run(q.FIND_SUPPLY, supplier=supplier, part_no=part_no).single()
            return None if record is None else _supply_row(record)
        return self.client.read(read)

    def list_supplies(self, supplier: str | None, part_no: str | None, page: int,
                      size: int) -> tuple[list[dict[str, Any]], int]:
        params = {"supplier": supplier, "part_no": part_no}

        def read(tx: Any) -> tuple[list[dict[str, Any]], int]:
            rows = [_supply_row(r) for r in tx.run(q.LIST_SUPPLIES, **params, skip=(page - 1) * size, limit=size)]
            return rows, int(tx.run(q.COUNT_SUPPLIES, **params).single()["total"])
        return self.client.read(read)

    def list_outbox_events(self, since: str | None, limit: int, event_type: str | None) -> list[dict[str, Any]]:
        outbox.check_outbox_read(since, limit, event_type)
        return self.client.read(lambda tx: [
            outbox.event_row(r["event_key"], r["event_id"], r["type"], r["occurred_at"], r["payload"], r["record_origin"])
            for r in tx.run(q.LIST_OUTBOX_EVENTS, since=since, type=event_type, limit=limit)])

    def count_by_class(self) -> dict[str, int]:
        return self.client.read(lambda tx: {r["class_code"]: int(r["n"]) for r in tx.run(q.COUNT_BY_CLASS)})

    def value_counts(self, class_codes: list[str], prop_key: str) -> list[tuple[Any, int]]:
        return self.client.read(lambda tx: [(r["value"], int(r["n"])) for r in
                                            tx.run(q.VALUE_COUNTS, class_codes=class_codes, prop_key=prop_key)])

    def get_part_details(self, part_nos: Sequence[str]) -> dict[str, dict[str, Any]]:
        wanted = list(dict.fromkeys(part_nos))
        if not wanted:
            return {}

        def read(tx: Any) -> dict[str, dict[str, Any]]:
            return {r["part_no"]: _detail(r) for r in tx.run(q.GET_PARTS_DETAIL, part_nos=wanted)}
        return self.client.read(read)

    def part_nos_created_by(self, review_id: str) -> list[str]:
        return self.client.read(lambda tx: [str(r["part_no"]) for r in tx.run(q.PARTS_OF_REVIEW, review_id=review_id)])

    def supplier_part_counts(self) -> list[dict[str, Any]]:
        return self.client.read(lambda tx: [{**r.data(), "supplier_part_count": int(r["supplier_part_count"]),
                                             "part_count": int(r["part_count"])} for r in tx.run(q.SUPPLIER_PART_COUNTS)])

    def search_candidates(self, scopes: Sequence[CandidateScope], limit: int) -> list[dict[str, Any]]:
        timeout = self.search_timeout_seconds
        if timeout is None:
            return self.client.read(lambda tx: _search_in(tx, scopes, limit))
        try:
            return self.client.read_timed(lambda tx: _search_in(tx, scopes, limit), timeout)
        except ReadTimedOut as exc:
            raise SearchTimedOut(exc.timeout_seconds) from exc

    def register_part(self, request: RegisterRequest) -> RegisterResult:
        try:
            return self.client.write(lambda tx: self._register(tx, request))
        except Rollback as rollback:
            return rollback.result

    def _register(self, tx: Any, r: RegisterRequest) -> RegisterResult:
        # 2 직전 실행이 커밋까지 끝난 재실행이면 그대로 committed(그 사이 규칙 버전이 바뀌었어도 되돌리지 않는다)
        if tx.run(q.ALREADY_REGISTERED, doc_id=r.doc_id, part_no=r.part_no).single() is not None:
            part = self._part(tx, r.part_no)
            result = RegisterResult("committed", final_values=dict(part["values"]) if part else {})
            if r.supplies is not None:
                # 같은 문서의 다른 검토 건이 이 품번을 먼저 잇었어도 이 건의 단가는 아직 없을 수 있다(협력사가 다른 후보). 쓰기는 멱등이고
                # 관계를 쓰므로 버전 잠금이 먼저다(I4). dry_run이면 아래에서 되돌린다
                tx.run(ontology_queries.LOCK_CURRENT_VERSION).consume()
                self._write_supplies(tx, r)
                if r.dry_run:
                    raise Rollback(RegisterResult("dry_run", final_values=result.final_values, data=result.data))
            if not r.link:
                return result
            # M15(CR-012): 같은 문서의 다른 검토 건이 먼저 이 품번을 잇었을 수 있다. 연결이면 이 검토 건의 남은 예약을 푼다
            # (active가 없으면 아무것도 하지 않으므로 진짜 재실행에도 안전하다). dry_run이면 함께 되돌린다
            void_active_in(tx, r.review_id, VOID_LINKED)
            if r.dry_run:
                raise Rollback(RegisterResult("dry_run", final_values=result.final_values, data=result.data))
            return result
        tx.run(ontology_queries.LOCK_CURRENT_VERSION).consume()  # sync와 직렬화(CR-003 E8). 판정은 다음 줄에서 다시 읽은 버전으로
        current = tx.run(ontology_queries.CURRENT_VERSION_ONLY).single()
        if current is None or current["version"] != r.pinned_version:
            raise rolled_back("ontology_changed", **{"from": r.pinned_version,
                                                     "to": current["version"] if current else None})
        if r.link:
            if self._part(tx, r.part_no) is None:
                raise rolled_back("revalidation_failed", props=[], reason="link_target_missing")
        else:
            self._create(tx, r)
        self._link_supplier_part(tx, r)
        self._write_supplies(tx, r)
        tx.run(q.LINK_SOURCE_DOC, doc_id=r.doc_id, part_no=r.part_no).consume()
        # 5 저장된 값을 다시 읽어 재검증
        part = self._part(tx, r.part_no)
        if part is None:
            raise rolled_back("revalidation_failed", props=[], reason="part_missing")
        errors = revalidation_errors(r.revalidate(part["class_code"], part["values"]))
        if errors and not r.link:
            raise rolled_back("revalidation_failed", props=errors)
        result = RegisterResult("committed", final_values=dict(part["values"]),
                                data={"linked_part_errors": errors} if errors else {})
        # 예약 상태 전환은 커밋과 같은 트랜잭션, dry_run 롤백 지점 앞(Q19). dry_run이면 함께 되돌려진다
        if r.link:
            void_active_in(tx, r.review_id, VOID_LINKED)  # T4. active가 없으면 아무것도 하지 않는다
        elif tx.run(q.MARK_RESERVATION_USED, part_no=r.part_no, review_id=r.review_id,
                    review_origin=ORIGIN_REVIEW).single() is None:
            raise rolled_back("part_no_collision", part_no=r.part_no, reason=RESERVATION_NOT_ACTIVE)  # D-b
        if r.dry_run:
            raise Rollback(RegisterResult("dry_run", final_values=result.final_values, data=result.data))
        return result

    def _create(self, tx: Any, r: RegisterRequest) -> None:
        tx.run(q.TAKE_DEDUPE_LOCK, key=r.lock_key).consume()  # 3-1 첫 쓰기
        appeared = [d for d in r.rescore(self._candidates(tx, r.class_codes, r.blocking_key))
                    if d["verdict"] == "confirmed"]
        if appeared:  # 3-2 검토 중 같은 부품이 먼저 등록됐다
            raise Rollback(RegisterResult("stale", "duplicate_appeared", {"duplicates": appeared}))
        check_origin(ORIGIN_REVIEW)
        created = tx.run(q.UPSERT_PART, class_code=r.class_code, part_no=r.part_no, review_id=r.review_id,
                         origin=ORIGIN_REVIEW, values=r.values, blocking_key=r.blocking_key).single()
        if created is None:
            raise rolled_back("revalidation_failed", props=[], reason="class_missing", class_code=r.class_code)
        # 3-3 다른 검토 건이 만든 품목. Python !=로 비교해 소유자가 없는 품목(시드·들여옴, None)도 막는다(CR-002 D4·D5).
        # SET p += $values는 이 확인보다 앞이지만 같은 트랜잭션이 롤백되므로 남지 않는다. record_origin은 진단용
        if created["created_by_review"] != r.review_id:
            raise rolled_back("part_no_collision", part_no=r.part_no, created_by_review=created["created_by_review"],
                              record_origin=created["record_origin"])
        linked = tx.run(q.RELINK_CONCEPT_VALUES, part_no=r.part_no, concept_props=r.concept_props,
                        concepts=r.concepts).single()
        if (linked["linked"] if linked else 0) < len(r.concepts):
            raise rolled_back("revalidation_failed", props=sorted(c["prop"] for c in r.concepts), reason="concept_missing")

    @staticmethod
    def _write_supplies(tx: Any, r: RegisterRequest) -> None:
        """(협력사, 부품) 단가 SUPPLIES(KAN-supplier-price 6절). :DedupeLock(supplies:{협력사}|{품번})으로 같은 쌍의 쓰기를 직렬화한 뒤
        읽어 Python으로 비교한다(decide_supply). 협력사·부품은 MATCH로만 찾고 만들지 않는다. 처음 만들 때만 source·review_id를 쓴다."""
        w = r.supplies
        if w is None:
            return
        tx.run(q.TAKE_DEDUPE_LOCK, key=supply_lock_key(w.supplier, r.part_no)).consume()
        record = tx.run(q.FIND_SUPPLY, supplier=w.supplier, part_no=r.part_no).single()
        existing = None if record is None else _supply_row(record)
        action = decide_supply(existing, w, r.part_no)
        if action == "keep":
            return
        statement = q.CREATE_SUPPLY if action == "create" else q.UPDATE_SUPPLY
        if tx.run(statement, supplier=w.supplier, part_no=r.part_no, unit_price=w.unit_price, currency=w.currency,
                  source=w.source, review_id=r.review_id).single() is None:
            raise supplier_missing(w.supplier)
        # outbox 이벤트(7절): 같은 트랜잭션이라 dry_run·재검증 실패 롤백과 함께 사라진다. keep과 price_conflict는 이벤트가 없다
        Neo4jProductRepo._emit(tx, supply_event(action, existing, w, r))

    @staticmethod
    def _link_supplier_part(tx: Any, r: RegisterRequest) -> None:
        sp = r.supplier_part
        key = None if sp is None else supplier_part_key(sp["supplier"], sp["supplier_part_no"])
        if sp is None or key is None:  # 비교 키가 빈 협력사 품번은 '없음'이다
            return
        taken = tx.run(q.LINK_SUPPLIER_PART, part_no=r.part_no, supplier=sp["supplier"], key=key,
                       supplier_part_no=sp["supplier_part_no"], source=sp["source"], review_id=r.review_id).single()
        if taken and taken["taken"]:
            raise rolled_back("supplier_part_taken", supplier_part_no=sp["supplier_part_no"], part_no=taken["taken"][0])
