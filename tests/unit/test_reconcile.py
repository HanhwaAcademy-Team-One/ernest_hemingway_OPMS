"""reconcile의 품번 예약 검사 1~5와 --apply(T8)(CR-001 7절). InMemoryProductRepo·메모리 운영 DB·가짜 예약 검사로 본다.

Neo4j판은 tests/integration/test_reconcile_reservations.py. 검사 2의 기간은 settings.reconcile.stale_reservation_days에서 읽는다.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.config import ReconcileSettings, Settings
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.origin import ORIGIN_REVIEW, ORIGIN_SEED
from registry.part_no import VOID_REASONS, VOID_REJECTED
from registry.stores.memory_product_repo import InMemoryProductRepo, _Part, _Reservation
from registry.stores.ops_repo import OpsRepo, ReviewTaskRecord, SqlOpsRepo, TaskStatus
from registry.stores.reservation_audit import InMemoryReservationAudit, ReservationRow, audit_reservations
from tests.conftest import part_no_format

NOW = datetime(2026, 10, 31, tzinfo=UTC)


@dataclass
class Env:
    ctx: RegistryContext
    graph: service.Graph

    @property
    def repo(self) -> InMemoryProductRepo:
        assert isinstance(self.ctx.products, InMemoryProductRepo)
        return self.ctx.products

    @property
    def ops(self) -> OpsRepo:
        assert self.ctx.ops is not None
        return self.ctx.ops

    def task(self, status: TaskStatus, *, part_no: str | None = None) -> str:
        """운영 DB에 검토 건 하나(문서 포함)."""
        review_id, doc_id = new_ulid(), new_ulid()
        self.ops.add_source_doc(doc_id=doc_id, doc_no=self.ops.next_display_no("doc"), filename="x.md", path="x.md",
                                sha256="0" * 64, size_bytes=1, supplier=None)
        self.ops.create_review_task(review_id=review_id, review_no=self.ops.next_display_no("rv"), doc_id=doc_id,
                                    status=status)
        if part_no is not None:
            self.ops.update_review_task(review_id, part_no=part_no)
        return review_id

    def reserve(self, review_id: str, *, copy: bool = True) -> str:
        """reserve_part_no 노드처럼 예약하고 운영 DB에 사본을 남긴다."""
        part_no = self.repo.reserve_part_no(review_id)
        if copy:
            self.ops.set_reserved_part_no(review_id, part_no)
        return part_no

    def status(self, review_id: str, part_no: str) -> tuple[str, str | None]:
        r = next(r for r in self.repo.reservations[review_id] if r.part_no == part_no)
        return r.status, r.void_reason

    def reconcile(self, *, apply: bool = False, now: datetime = NOW, **kwargs: Any) -> service.ReconcileReport:
        """예약 검사는 조립한 쪽처럼 같은 저장소를 읽는 InMemoryReservationAudit을 넘긴다(테스트가 audit를 바꿀 수 있다)."""
        kwargs.setdefault("audit", InMemoryReservationAudit(self.repo))
        return service.reconcile(self.graph, self.ctx, apply=apply, now=now, **kwargs)


@pytest.fixture
def env(ctx: RegistryContext) -> Env:
    return Env(ctx, build_graph().compile(checkpointer=InMemorySaver()))


def get_task(env: Env, review_id: str) -> ReviewTaskRecord:
    task = env.ops.get_review_task(review_id)
    assert task is not None
    return task


# ---------------------------------------------------------------------------- 깨끗한 상태


def test_seed_and_in_progress_reservation_report_nothing(env: Env) -> None:
    env.reserve(env.task("in_review"))
    report = env.reconcile()
    assert report.problems == 0 and report.reservations.count == 0 and report.voided == []


def test_stale_days_come_from_settings(settings: Settings) -> None:
    assert settings.reconcile.stale_reservation_days == 30  # CR-001 D-i


# ---------------------------------------------------------------------------- 검사 1과 --apply(T8)


@pytest.mark.parametrize(("status", "registered_as", "reason"), [
    ("rejected", None, "rejected"),
    ("registered", "P-00000000001", "linked"),  # 다른 품번(시드)에 연결돼 등록됐다
])
def test_check1_ended_review_active_is_voided_by_apply(env: Env, status: TaskStatus, registered_as: str | None,
                                                       reason: str) -> None:
    review_id = env.task("in_review")
    part_no = env.reserve(review_id)
    env.ops.update_review_task(review_id, status=status, part_no=registered_as)

    report = env.reconcile()
    assert [(r["review_id"], r["part_no"], r["reason"]) for r in report.reservations.ended_active] == [
        (review_id, part_no, reason)]
    assert report.voided == [] and env.status(review_id, part_no) == ("active", None)  # 보고만

    applied = env.reconcile(apply=True)
    assert applied.voided == [{"review_id": review_id, "part_no": part_no, "reason": reason}]
    assert env.status(review_id, part_no) == ("void", reason) and reason in VOID_REASONS

    again = env.reconcile(apply=True)  # 멱등: 다시 돌리면 0건
    assert again.problems == 0 and again.voided == []


def test_check1_ignores_in_progress_and_own_registration(env: Env) -> None:
    for status in ("uploaded", "processing", "in_review", "needs_review", "failed"):
        env.reserve(env.task(status))
    report = env.reconcile(apply=True)
    assert report.reservations.ended_active == [] and report.voided == []
    assert all(r.status == "active" for rs in env.repo.reservations.values() for r in rs)


def test_apply_reports_nothing_voided_when_active_disappeared_meanwhile(env: Env) -> None:
    """찾은 뒤 다른 실행(review 노드 T6)이 먼저 폐기했으면 void_active_reservation이 None이라 voided에 넣지 않는다."""
    review_id = env.task("rejected")
    env.reserve(review_id)

    class VoidFirst(InMemoryReservationAudit):
        def review_reservations(self) -> list[ReservationRow]:
            rows = super().review_reservations()
            env.repo.void_active_reservation(review_id, VOID_REJECTED)
            return rows

    report = env.reconcile(apply=True, audit=VoidFirst(env.repo))
    assert len(report.reservations.ended_active) == 1 and report.voided == []


# ---------------------------------------------------------------------------- 검사 2


def test_check2_reports_stale_active_of_in_progress_review(env: Env) -> None:
    review_id = env.task("in_review")
    part_no = env.reserve(review_id)
    created = env.repo.reservations[review_id][0].created_at
    assert env.reconcile(now=created + timedelta(days=29)).reservations.stale_active == []
    report = env.reconcile(apply=True, now=created + timedelta(days=31))
    assert [(r["review_id"], r["part_no"], r["status"]) for r in report.reservations.stale_active] == [
        (review_id, part_no, "in_review")]
    assert report.voided == [] and env.status(review_id, part_no) == ("active", None)  # 자동 만료하지 않는다(Q9)


def test_check2_period_is_read_from_settings(env: Env, settings: Settings) -> None:
    ctx = replace(env.ctx, settings=settings.model_copy(update={"reconcile": ReconcileSettings(stale_reservation_days=1)}))
    review_id = env.task("needs_review")
    env.reserve(review_id)
    created = env.repo.reservations[review_id][0].created_at
    report = service.reconcile(env.graph, ctx, audit=InMemoryReservationAudit(env.repo),
                               now=created + timedelta(days=2))
    assert [r["review_id"] for r in report.reservations.stale_active] == [review_id]


def test_check2_skips_ended_reviews(env: Env) -> None:
    review_id = env.task("rejected")
    env.reserve(review_id)
    report = env.reconcile(now=NOW + timedelta(days=365))
    assert report.reservations.stale_active == [] and len(report.reservations.ended_active) == 1


# ---------------------------------------------------------------------------- 검사 3


def test_check3_reports_current_format_part_without_used_reservation(env: Env) -> None:
    fmt = part_no_format()
    current = fmt.format(50)
    longer = fmt.prefix + "0" + fmt.format(51).removeprefix(fmt.prefix)  # 자릿수 하나 더
    other_prefix = "Q-" + fmt.format(52).removeprefix(fmt.prefix)
    for part_no in (current, longer, other_prefix):  # 현재 형식은 첫째뿐
        env.repo.master.parts[part_no] = _Part(part_no, "HexBolt", {}, None, record_origin=ORIGIN_SEED)
    report = env.reconcile(apply=True)
    assert report.reservations.parts_without_used == [current]  # 시드(used 예약이 있음)와 다른 형식은 보고하지 않는다
    assert current in env.repo.parts  # 보고만


def test_check3_passes_once_the_number_is_used(env: Env) -> None:
    review_id = env.task("in_review")
    part_no = env.reserve(review_id)
    env.repo.master.parts[part_no] = _Part(part_no, "HexBolt", {}, None, review_id, record_origin=ORIGIN_REVIEW)
    assert env.reconcile().reservations.parts_without_used == [part_no]
    env.repo.reservations[review_id][0].status = "used"
    assert env.reconcile().reservations.parts_without_used == []


def test_seed_reservation_is_not_joined_with_ops_db(env: Env) -> None:
    """origin=seed(review_id 없음)인 used 예약은 운영 DB와 조인하지 않고, 그 품목은 검사 3을 통과한다."""
    part_no = part_no_format().format(99)
    env.repo.seed_reservations[part_no] = _Reservation(part_no, "used", origin="seed")
    env.repo.master.parts[part_no] = _Part(part_no, "HexBolt", {}, None, record_origin=ORIGIN_SEED)
    assert [r.part_no for r in InMemoryReservationAudit(env.repo).review_reservations()] == []
    assert env.reconcile().problems == 0


# ---------------------------------------------------------------------------- 검사 4


def test_check4_reports_missing_or_old_copy(env: Env) -> None:
    review_id = env.task("in_review")
    first = env.reserve(review_id, copy=False)  # 예약 뒤 운영 DB 사본 쓰기 전에 멈춤
    report = env.reconcile(apply=True)
    assert [(r["review_id"], r["ops_reserved_part_no"], r["last_reserved_part_no"])
            for r in report.reservations.reserved_copy_mismatch] == [(review_id, None, first)]
    assert get_task(env, review_id)["reserved_part_no"] is None  # 보고만

    env.ops.set_reserved_part_no(review_id, first)
    assert env.reconcile().reservations.reserved_copy_mismatch == []

    env.repo.void_active_reservation(review_id, "part_no_collision")  # 충돌 뒤 새 번호, 사본은 옛 번호 그대로
    env.repo.reservations[review_id][0].created_at -= timedelta(seconds=1)
    second = env.reserve(review_id, copy=False)
    mismatch = env.reconcile().reservations.reserved_copy_mismatch
    assert [(r["ops_reserved_part_no"], r["last_reserved_part_no"]) for r in mismatch] == [(first, second)]


# ---------------------------------------------------------------------------- 검사 5


def test_check5_reports_rejected_void_without_ops_record(env: Env) -> None:
    review_id = env.task("in_review")
    part_no = env.reserve(review_id)
    env.repo.void_active_reservation(review_id, VOID_REJECTED)  # T6 뒤 record_resume 전에 멈춤(R3)
    report = env.reconcile(apply=True)
    assert [(r["review_id"], r["part_no"], r["status"]) for r in report.reservations.rejected_not_recorded] == [
        (review_id, part_no, "in_review")]
    assert report.voided == [] and get_task(env, review_id)["status"] == "in_review"  # 보고만(retry로 이어 간다)

    env.ops.update_review_task(review_id, status="rejected")
    assert env.reconcile().problems == 0


def test_other_void_reasons_are_not_check5(env: Env) -> None:
    review_id = env.task("in_review")
    env.reserve(review_id)
    env.repo.void_active_reservation(review_id, "part_no_collision")
    assert env.reconcile().reservations.rejected_not_recorded == []


# ---------------------------------------------------------------------------- 운영 DB에 없는 검토 건, 예약 검사 선택


def test_reservations_of_unknown_reviews_are_not_judged(env: Env) -> None:
    """다른 운영 DB의 검토 건(이 운영 DB에 없음)의 예약은 1·2·4·5에서 판단하지 않는다. 검사 3은 운영 DB와 무관하다."""
    env.repo.reserve_part_no(new_ulid())
    voided = new_ulid()
    env.repo.reserve_part_no(voided)
    env.repo.void_active_reservation(voided, VOID_REJECTED)
    report = env.reconcile(apply=True, now=NOW + timedelta(days=365))
    assert report.problems == 0 and report.voided == []


def test_reconcile_requires_audit(env: Env) -> None:
    """예약 검사는 저장소를 조립한 쪽이 넘긴다(context.Backend.audit). reconcile이 저장소 타입을 보고 몰래 고르지 않는다."""
    with pytest.raises(TypeError):
        service.reconcile(env.graph, env.ctx)  # type: ignore[call-arg]


class FakeAudit:
    def __init__(self, rows: list[ReservationRow], parts: list[str] | None = None) -> None:
        self.rows, self.parts = rows, parts or []

    def review_reservations(self) -> list[ReservationRow]:
        return self.rows

    def parts_without_used_reservation(self) -> list[str]:
        return self.parts


def test_legacy_rows_without_created_at() -> None:
    """이전 데이터(migrate가 만든 void 노드)는 created_at이 없다. 검사 2에서 빼고, 검사 4의 '마지막 예약'에서 가장 앞이다."""
    fmt = part_no_format()
    task: ReviewTaskRecord = {"review_id": "R1", "review_no": "rv-0001", "kind": "register", "doc_id": "D1",
                              "doc_no": "doc-0001", "status": "in_review", "current_stage": None, "class_code": None,
                              "ontology_version": None, "reserved_part_no": fmt.format(3), "part_no": None,
                              "review_round": 1, "failed_reason": None, "updated_at": ""}
    rows = [ReservationRow("R1", fmt.format(9), "void", None, None),
            ReservationRow("R1", fmt.format(3), "active", NOW - timedelta(days=1), None)]
    found = audit_reservations(FakeAudit(rows, [fmt.format(4), "B-10234"]), {"R1": task}.get, fmt,  # B-: 다른 접두어
                               stale_days=30, now=NOW)
    assert found.reserved_copy_mismatch == [] and found.stale_active == []
    assert found.parts_without_used == [fmt.format(4)]
    stale = audit_reservations(FakeAudit([replace(rows[1], created_at=None)]), {"R1": task}.get,
                               fmt, stale_days=30, now=NOW + timedelta(days=365))
    assert stale.stale_active == []
