"""저장된 검토 payload의 계약 버전 이전(registry migrate review-payloads). 운영 DB review_payload만 다룬다.

계약 버전을 올리면 저장된 payload는 이 명령으로 올린다. A-04·A-05는 읽을 때 몰래 바꾸지 않고 409 PAYLOAD_OUTDATED로 알린다.
- 대상: contract_version이 현재(CONTRACT_VERSION)보다 낮은 행
- 버전 값만 바꾼 결과가 현재 ReviewPayload로 검증될 때만 올린다. 다른 필드는 고치지 않는다(추정해 채우지 않는다)
- 검증에 실패한 행과 버전을 읽을 수 없거나 현재보다 높은 행은 쓰지 않고 보고만 한다(사람이 판단한다)
기본은 dry run이고 아무것도 쓰지 않는다. apply면 한 트랜잭션에서, 읽은 값이 그대로인 행만 바꾼다. 다시 돌리면 0건이다(멱등).
DraftView는 ReviewPayload에 운영 DB의 다른 표(문서, 저장된 수정)를 더한 응답이라 저장된 payload의 검증 기준은 ReviewPayload다.
버전별 규칙: 1 → 2(CR-002)·2 → 3(CR-003)·3 → 4(2차 묶음 CR-004~CR-007) 모두 저장되는 ReviewPayload의 모양이 그대로라 버전 값만 바꾼다.
옛 버전 사본은 tests/fixtures/contracts_v2·contracts_v3에 있고 tests/unit/test_contracts.py가 버전 값만으로 통과함을 고정한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError

from registry.contracts import CONTRACT_VERSION, ReviewPayload
from registry.stores.ops_repo import SqlOpsRepo

PayloadClass = Literal["current", "upgrade", "invalid", "skipped"]
MAX_ERRORS = 3  # 보고에 보일 검증 오류 수(나머지는 개수만)


def version_number(value: object) -> int | None:
    """contract_version 값('1', '2' …)의 번호. 읽을 수 없으면 None."""
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return None


def validation_summary(exc: ValidationError) -> str:
    errors = exc.errors()
    shown = [f"{'.'.join(str(p) for p in e['loc']) or '(payload)'}: {e['msg']}" for e in errors[:MAX_ERRORS]]
    more = f" 외 {len(errors) - MAX_ERRORS}건" if len(errors) > MAX_ERRORS else ""
    return "; ".join(shown) + more


def classify_payload(payload: dict[str, Any]) -> tuple[PayloadClass, dict[str, Any] | None, str | None]:
    """(분류, 올린 payload, 검증 오류). 순수 함수. 버전 값만 바꾸고 다른 필드는 그대로 둔다."""
    stored = payload.get("contract_version")
    if stored == CONTRACT_VERSION:
        return "current", None, None
    number, current = version_number(stored), version_number(CONTRACT_VERSION)
    if number is None or current is None or number > current:
        return "skipped", None, None
    upgraded = {**payload, "contract_version": CONTRACT_VERSION}
    try:
        ReviewPayload.model_validate(upgraded)
    except ValidationError as exc:
        return "invalid", None, validation_summary(exc)
    return "upgrade", upgraded, None


@dataclass(frozen=True)
class PayloadPlan:
    current: int = 0  # 이미 현재 버전인 행 수
    upgrade: list[dict[str, Any]] = field(default_factory=list)  # [{review_id, review_round, from_version, before, after}]
    invalid: list[dict[str, Any]] = field(default_factory=list)  # [{review_id, review_round, from_version, error}]
    skipped: list[dict[str, Any]] = field(default_factory=list)  # [{review_id, review_round, stored_version}]


def plan_payloads(rows: list[dict[str, Any]]) -> PayloadPlan:
    """list_payloads 행을 나눈다(순수 함수)."""
    current = 0
    upgrade: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for row in rows:
        payload = row["payload"]
        kind, after, error = classify_payload(payload)
        key = {"review_id": row["review_id"], "review_round": row["review_round"]}
        stored = payload.get("contract_version")
        if kind == "current":
            current += 1
        elif kind == "upgrade":
            upgrade.append({**key, "from_version": stored, "before": payload, "after": after})
        elif kind == "invalid":
            invalid.append({**key, "from_version": stored, "error": error})
        else:
            skipped.append({**key, "stored_version": stored})
    return PayloadPlan(current=current, upgrade=upgrade, invalid=invalid, skipped=skipped)


@dataclass(frozen=True)
class PayloadMigration:
    applied: bool
    current: int = 0
    upgraded: list[dict[str, Any]] = field(default_factory=list)  # 올릴(올린) [{review_id, review_round, from_version}]
    invalid: list[dict[str, Any]] = field(default_factory=list)  # 검증 실패라 쓰지 않음
    skipped: list[dict[str, Any]] = field(default_factory=list)  # 버전을 읽을 수 없거나 현재보다 높아 쓰지 않음

    @property
    def changes(self) -> int:
        """바뀌는(바뀐) 행 수. 다시 돌리면 0이다(검증 실패·건너뜀은 쓰지 않으므로 세지 않는다)."""
        return len(self.upgraded)

    def lines(self) -> list[str]:
        head = "적용" if self.applied else "dry run(쓰지 않음)"
        out = [f"{head}: 계약 버전 {CONTRACT_VERSION}으로 올릴 검토 payload {len(self.upgraded)}건, "
               f"이미 현재 버전 {self.current}건, 검증 실패 {len(self.invalid)}건, 건너뜀 {len(self.skipped)}건"]
        out += [f"  contract_version {row['from_version']} → {CONTRACT_VERSION} {row['review_id']} 라운드 {row['review_round']}"
                for row in self.upgraded]
        out += [f"  ? 검증 실패(쓰지 않음, 사람이 판단) {row['review_id']} 라운드 {row['review_round']} "
                f"contract_version={row['from_version']!r}: {row['error']}" for row in self.invalid]
        out += [f"  ? 건너뜀(버전을 읽을 수 없거나 현재보다 높음) {row['review_id']} 라운드 {row['review_round']} "
                f"contract_version={row['stored_version']!r}" for row in self.skipped]
        return out


def _summary(row: dict[str, Any]) -> dict[str, Any]:
    return {"review_id": row["review_id"], "review_round": row["review_round"], "from_version": row["from_version"]}


def migrate_review_payloads(ops: SqlOpsRepo, *, apply: bool) -> PayloadMigration:
    """기본은 dry run(읽기만). apply면 읽은 값이 그대로인 행만 한 트랜잭션에서 올린다. 멱등하다."""
    plan = plan_payloads(ops.list_payloads())
    upgraded = [_summary(row) for row in plan.upgrade]
    if apply:
        done = set(ops.replace_payloads([{k: row[k] for k in ("review_id", "review_round", "before", "after")}
                                         for row in plan.upgrade]))
        upgraded = [row for row in upgraded if (row["review_id"], row["review_round"]) in done]
    return PayloadMigration(applied=apply, current=plan.current, upgraded=upgraded, invalid=plan.invalid,
                            skipped=plan.skipped)
