"""ERP 연동 준비의 outbox 이벤트 값(KAN-supplier-price 7절). 순수 상수와 함수만 두고 I/O는 하지 않는다.

- 이벤트는 등록(또는 협력사 생성)과 같은 저장 트랜잭션에서 쓴다. 두 저장소 구현이 이 모듈의 함수 하나씩으로 같은 키·payload를 만든다.
  전송은 만들지 않는다: 읽기 전용 `registry export events`가 event_id 커서로 읽어 갈 뿐이다
- 키 둘: event_key(저장소 안 중복 방지. 같은 변경을 다시 쓰면 새 이벤트가 생기지 않는다)와 event_id(ULID. ERP의 멱등 키이자 읽기 커서.
  처음 만들 때 한 번만 정한다)
- payload는 JSON 문자열 하나다(Neo4j 속성은 중첩 맵을 못 가진다). 단가는 정규형 십진 문자열(float 금지), 통화는 ISO 4217 코드,
  협력사 코드·품번은 원래 표기다. 업로드 문서 원문·문서에서 읽은 협력사 품번은 담지 않는다(CLAUDE.md 원칙 16)
- 이벤트 종류와 키:
    supplier.created        supplier.created:{협력사}                             협력사를 새로 만들 때(registry supplier add)
    supply.created          supply.created:{협력사}|{품번}                        (협력사, 부품) 단가를 처음 쓸 때
    supply.price_changed    supply.price_changed:{협력사}|{품번}:{review_id}      승인된 단가 변경. 같은 검토 건의 재시도는 같은 이벤트
  seed load가 만드는 협력사·부품은 이벤트를 만들지 않는다(시드 제외)
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from registry.origin import ORIGIN_REVIEW

EVENT_SUPPLIER_CREATED = "supplier.created"
EVENT_SUPPLY_CREATED = "supply.created"
EVENT_SUPPLY_PRICE_CHANGED = "supply.price_changed"
EVENT_TYPES: tuple[str, ...] = (EVENT_SUPPLIER_CREATED, EVENT_SUPPLY_CREATED, EVENT_SUPPLY_PRICE_CHANGED)

# 이벤트의 record_origin. 검토 건이 만든 기록은 review다. 협력사 생성은 사람이 CLI로 하는 관리 작업이라 검토 건도 시드도 들여옴도
# 아니다. origin.ORIGINS(:Part·예약의 출처)에 값을 더하면 그 검사가 느슨해지므로 이벤트만의 닫힌 목록을 따로 둔다
ORIGIN_ADMIN = "admin"
EVENT_ORIGINS: tuple[str, ...] = (ORIGIN_REVIEW, ORIGIN_ADMIN)

# ULID 문자열(Crockford base32 대문자 26자). 같은 길이의 ULID는 사전순이 시간순이라 event_id를 읽기 커서로 쓴다
_EVENT_ID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")


class InvalidOutboxRead(ValueError):
    """이벤트 읽기 조건(since·limit·type)이 틀렸다."""


@dataclass(frozen=True)
class OutboxDraft:
    """저장소가 쓸 이벤트 하나(event_id·occurred_at은 쓰는 쪽이 정한다). payload는 JSON 문자열이다."""

    event_key: str
    type: str
    record_origin: str
    payload: str

    def __post_init__(self) -> None:
        if self.type not in EVENT_TYPES:
            raise ValueError(f"이벤트 종류는 {EVENT_TYPES} 중 하나여야 한다: {self.type!r}")
        if self.record_origin not in EVENT_ORIGINS:
            raise ValueError(f"이벤트 출처는 {EVENT_ORIGINS} 중 하나여야 한다: {self.record_origin!r}")


def _payload(**fields: str | None) -> str:
    """키 순서가 고정된 한 줄 JSON. 값은 문자열이고, 없는 값만 null이다."""
    return json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def supplier_created(code: str, name: str) -> OutboxDraft:
    return OutboxDraft(f"{EVENT_SUPPLIER_CREATED}:{code}", EVENT_SUPPLIER_CREATED, ORIGIN_ADMIN,
                       _payload(supplier_code=code, supplier_name=name))


def supply_created(supplier: str, part_no: str, unit_price: str, currency: str) -> OutboxDraft:
    return OutboxDraft(f"{EVENT_SUPPLY_CREATED}:{supplier}|{part_no}", EVENT_SUPPLY_CREATED, ORIGIN_REVIEW,
                       _payload(supplier_code=supplier, part_no=part_no, unit_price=unit_price, currency=currency))


def supply_price_changed(supplier: str, part_no: str, review_id: str, *, previous_unit_price: str | None,
                         previous_currency: str | None, unit_price: str, currency: str) -> OutboxDraft:
    """이전 값은 갱신 직전에 읽은 값이다. 값이 없는(손상된) 관계면 None이고 JSON null로 나간다."""
    payload = _payload(supplier_code=supplier, part_no=part_no, unit_price=unit_price, currency=currency,
                       previous_unit_price=previous_unit_price, previous_currency=previous_currency)
    return OutboxDraft(f"{EVENT_SUPPLY_PRICE_CHANGED}:{supplier}|{part_no}:{review_id}", EVENT_SUPPLY_PRICE_CHANGED,
                       ORIGIN_REVIEW, payload)


def check_event_id(text: str) -> str:
    """--since 커서. 앞뒤 공백을 떼고 대문자로 바꾼 ULID 문자열을 돌려준다. 아니면 InvalidOutboxRead."""
    value = text.strip().upper() if isinstance(text, str) else ""
    if _EVENT_ID.fullmatch(value) is None:
        raise InvalidOutboxRead(f"event_id는 ULID(26자)여야 한다: {text!r}")
    return value


def check_outbox_read(since: str | None, limit: int, event_type: str | None) -> None:
    """list_outbox_events의 조건 검사(두 저장소 구현이 같이 쓴다). since는 check_event_id를 거친 정규형이어야 한다."""
    if since is not None and check_event_id(since) != since:
        raise InvalidOutboxRead(f"since는 대문자 ULID여야 한다: {since!r}")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise InvalidOutboxRead(f"limit는 1 이상의 정수여야 한다: {limit!r}")
    if event_type is not None and event_type not in EVENT_TYPES:
        raise InvalidOutboxRead(f"이벤트 종류는 {EVENT_TYPES} 중 하나여야 한다: {event_type!r}")


def event_row(event_key: str, event_id: str, type_: str, occurred_at: str, payload: str, record_origin: str) -> dict[str, Any]:
    """저장된 이벤트 → list_outbox_events의 행. payload는 JSON 문자열을 풀어 dict로 돌려준다(두 저장소 구현이 같이 쓴다)."""
    return {"event_id": event_id, "event_key": event_key, "type": type_, "occurred_at": occurred_at,
            "record_origin": record_origin, "payload": json.loads(payload)}
