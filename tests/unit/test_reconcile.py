"""reconcile의 품번 예약 검사 1~5와 --apply(T8)(CR-001 7절), 품목 출처 검사 6·7·8(CR-002 D15).
InMemoryProductRepo·메모리 운영 DB·가짜 예약 검사로 본다.

Neo4j판은 tests/integration/test_reconcile_reservations.py. 검사 2의 기간은 settings.reconcile.stale_reservation_days에서 읽는다.
"""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import text
from typer.testing import CliRunner

from registry import cli, service
from registry.config import ReconcileSettings, Settings
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.jobs import Job
from registry.ops_commands import MIGRATE_PARTS, MIGRATE_SOURCES, PROPOSAL_ACCEPTED_QUEUE
from registry.proposals.digest import content_digest
from registry.origin import ORIGIN_IMPORT, ORIGIN_REVIEW, ORIGIN_SEED
from registry.part_no import VOID_REASONS, VOID_REJECTED
from registry.sources.audit import audit_sources
from registry.sources.local import TEMP_SUFFIX, LocalSourceStore
from registry.sources.store import archive_key, doc_key
from registry.stores.job_store import SqlJobAudit
from registry.stores.memory_product_repo import InMemoryProductRepo, _Part, _Reservation
from registry.stores.ops_repo import OpsRepo, ReviewTaskRecord, SqlOpsRepo, TaskStatus
from registry.stores.part_migration import LEGACY_SEED_REVIEW_ID
from registry.stores.registry_audit import (
    InMemoryRegistryAudit, PartProvenanceRow, ReservationRow, audit_provenance, audit_reservations, provenance_row,
)
from tests.conftest import part_no_format
from tests.fakes import proposal_deps
from tests.job_util import Clock, job_settings, jobs_of, make_queue, put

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
        """운영 DB에 검토 건 하나(문서 포함). 원본은 업로드처럼 보관소에 둔다(검사 10이 깨끗하게, CR-006)."""
        review_id, doc_id = new_ulid(), new_ulid()
        assert self.ctx.sources is not None
        stored = self.ctx.sources.put(doc_key(doc_id, "md"), b"x")
        self.ops.add_source_doc(doc_id=doc_id, doc_no=self.ops.next_display_no("doc"), filename="x.md", path="x.md",
                                sha256=stored.sha256, size_bytes=stored.size_bytes, supplier=None,
                                storage_key=stored.key)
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
        """예약 검사는 조립한 쪽처럼 같은 저장소를 읽는 InMemoryRegistryAudit을 넘긴다(테스트가 audit를 바꿀 수 있다)."""
        kwargs.setdefault("audit", InMemoryRegistryAudit(self.repo))
        kwargs.setdefault("proposals", proposal_deps(self.ops).store)  # 검사 9(CR-003): 같은 운영 DB의 제안 저장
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

    class VoidFirst(InMemoryRegistryAudit):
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
    report = service.reconcile(env.graph, ctx, audit=InMemoryRegistryAudit(env.repo),
                               proposals=proposal_deps(env.ops).store, now=created + timedelta(days=2))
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
        env.repo.master.parts[part_no] = _Part(part_no, "HexBolt", {}, None, None, record_origin=ORIGIN_SEED)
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
    env.repo.master.parts[part_no] = _Part(part_no, "HexBolt", {}, None, None, record_origin=ORIGIN_SEED)
    assert [r.part_no for r in InMemoryRegistryAudit(env.repo).review_reservations()] == []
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


# ---------------------------------------------------------------------------- 출처 검사 6·7·8(CR-002 D15)


def prov(part_no: str, record_origin: str | None, created_by_review: str | None, used: tuple[str | None, str | None] | None
         ) -> PartProvenanceRow:
    """used=(예약 origin, 예약 review_id). None이면 같은 번호의 used 예약이 없다."""
    origin, review_id = used if used is not None else (None, None)
    return provenance_row(part_no, record_origin, created_by_review, used is not None, origin, review_id)


def test_provenance_row_reads_legacy_reservation_origin_as_review() -> None:
    assert prov("P-1", ORIGIN_REVIEW, "R1", (None, "R1")).used_origin == ORIGIN_REVIEW  # CR-001 규칙(D15 ②)
    no_used = prov("P-1", ORIGIN_SEED, None, None)
    assert (no_used.has_used, no_used.used_origin, no_used.used_review_id) == (False, None, None)


def test_audit_provenance_one_check_per_row() -> None:
    fmt = part_no_format()
    n = fmt.format
    ulid = new_ulid()
    rows = [
        prov(n(1), ORIGIN_SEED, None, (ORIGIN_SEED, None)),  # 정상 시드(created_by_review 없음)
        prov(n(2), ORIGIN_REVIEW, ulid, (ORIGIN_REVIEW, ulid)),  # 정상 검토 건
        prov(n(3), ORIGIN_REVIEW, "R1", (None, "R1")),  # ULID 꼴이 아니어도 7에 걸리지 않고, 이전 예약은 review로 비교
        prov(n(4), None, LEGACY_SEED_REVIEW_ID, (ORIGIN_SEED, None)),  # 6 출처 없음(예약이 있어도 8에서 다시 세지 않는다)
        prov(n(5), ORIGIN_REVIEW, None, (ORIGIN_REVIEW, ulid)),  # 7a(review_id 비교도 어긋나지만 8에서 다시 세지 않는다)
        prov(n(6), ORIGIN_SEED, None, (ORIGIN_REVIEW, ulid)),  # 8 시드 품목인데 예약은 review
        prov(n(7), ORIGIN_SEED, None, (None, "R9")),  # 8 이전 예약(origin 없음)은 review로 본다
        prov(n(8), ORIGIN_REVIEW, ulid, (ORIGIN_REVIEW, "R-other")),  # 8 예약 review_id가 created_by_review와 다름
        prov(n(9), ORIGIN_REVIEW, ulid, (ORIGIN_SEED, None)),  # 8 검토 건 품목인데 예약은 seed
        prov(n(10), ORIGIN_REVIEW, ulid, None),  # 예약 없음: 검사 3의 몫
        prov("B-10234", ORIGIN_SEED, None, (ORIGIN_REVIEW, ulid)),  # 다른 접두어: 검사 8 대상이 아니다
        prov(n(11), ORIGIN_SEED, LEGACY_SEED_REVIEW_ID, (ORIGIN_SEED, None)),  # 7b U2~U4 코드로 적재한 시드의 표지값
        prov(n(12), ORIGIN_IMPORT, ulid, None),  # 7b 들여온 품목인데 소유 검토 건이 있음
        prov(n(13), ORIGIN_SEED, ulid, (ORIGIN_REVIEW, ulid)),  # 7b(예약도 어긋나지만 8에서 다시 세지 않는다)
    ]
    found = audit_provenance(rows, fmt)
    assert found.missing_origin == [{"part_no": n(4), "created_by_review": LEGACY_SEED_REVIEW_ID}]
    assert found.review_without_creator == [n(5)]
    assert found.creator_without_review == [
        {"part_no": n(11), "record_origin": ORIGIN_SEED, "created_by_review": LEGACY_SEED_REVIEW_ID},
        {"part_no": n(12), "record_origin": ORIGIN_IMPORT, "created_by_review": ulid},
        {"part_no": n(13), "record_origin": ORIGIN_SEED, "created_by_review": ulid}]
    assert [m["part_no"] for m in found.reservation_mismatch] == [n(6), n(7), n(8), n(9)]
    assert found.reservation_mismatch[1] == {"part_no": n(7), "record_origin": ORIGIN_SEED, "created_by_review": None,
                                             "used_origin": ORIGIN_REVIEW, "used_review_id": "R9"}
    assert found.count == 9


def test_audit_provenance_clean_rows_report_nothing() -> None:
    assert audit_provenance([], part_no_format()).count == 0


def test_in_memory_part_provenance_reads_seed_reservations(env: Env) -> None:
    """InMemory 판은 시드 예약(seed_reservations)도 읽는다. 시드 품목 3건이 검사 8을 통과한다."""
    review_id = env.task("in_review")
    part_no = env.reserve(review_id)
    env.repo.master.parts[part_no] = _Part(part_no, "HexBolt", {}, None, review_id, record_origin=ORIGIN_REVIEW)
    env.repo.reservations[review_id][0].status = "used"
    rows = {r.part_no: r for r in InMemoryRegistryAudit(env.repo).part_provenance()}
    seed_nos = ["P-00000000001", "P-00000000002", "P-00000000003"]
    assert sorted(rows) == [*seed_nos, part_no]
    assert all((rows[p].has_used, rows[p].used_origin, rows[p].used_review_id) == (True, ORIGIN_SEED, None)
               for p in seed_nos)
    assert (rows[part_no].used_origin, rows[part_no].used_review_id) == (ORIGIN_REVIEW, review_id)
    assert env.reconcile().provenance.count == 0


def test_reconcile_reports_provenance_and_counts_problems(env: Env) -> None:
    env.repo.seed_reservations["P-00000000002"].origin = ORIGIN_REVIEW  # 8 P5 위반
    report = env.reconcile(apply=True)
    assert [m["part_no"] for m in report.provenance.reservation_mismatch] == ["P-00000000002"]
    assert report.problems == 1 and report.voided == []  # 보고만 한다


def test_review_part_without_creator_is_check7a_not_unknown(env: Env) -> None:
    """record_origin=review인데 created_by_review가 없는 품목(P2 위반)은 운영 DB와 조인하지 않는다(이중 보고 방지, 3절 표 15행)."""
    part_no = part_no_format().format(77)
    env.repo.master.parts[part_no] = _Part(part_no, "HexBolt", {}, None, None, record_origin=ORIGIN_REVIEW)
    report = env.reconcile()
    assert report.unknown == [] and report.mismatched == []
    assert report.provenance.review_without_creator == [part_no]


def test_seed_parts_have_no_creator_and_legacy_marker_is_check7b(env: Env) -> None:
    """시드 품목에는 created_by_review가 없다(D3). U2~U4 코드로 적재해 옛 표지값이 남은 시드는 검사 7b가 보고한다."""
    seed_nos = ["P-00000000001", "P-00000000002", "P-00000000003"]
    assert [env.repo.master.parts[p].created_by_review for p in seed_nos] == [None, None, None]
    assert env.reconcile().provenance.count == 0
    env.repo.master.parts["P-00000000002"].created_by_review = LEGACY_SEED_REVIEW_ID
    report = env.reconcile(apply=True)
    assert report.provenance.creator_without_review == [
        {"part_no": "P-00000000002", "record_origin": ORIGIN_SEED, "created_by_review": LEGACY_SEED_REVIEW_ID}]
    assert report.problems == 1 and report.unknown == []  # 보고만 하고 운영 DB와 조인하지 않는다


def test_audit_module_renamed() -> None:
    """ReservationAudit → RegistryAudit(CR-002 D15). 옛 모듈은 남지 않는다."""
    from registry.stores import registry_audit

    assert {"RegistryAudit", "Neo4jRegistryAudit", "InMemoryRegistryAudit"} <= set(vars(registry_audit))
    assert importlib.util.find_spec("registry.stores.reservation_audit") is None


def test_cli_lines_for_provenance_checks() -> None:
    """reconcile CLI 요약: 출처 검사는 번호 6·7·8로 보고만 하고, 6은 migrate parts를 안내한다."""
    from registry import cli
    from registry.stores.registry_audit import ProvenanceFindings

    found = ProvenanceFindings(missing_origin=[{"part_no": "P-1", "created_by_review": LEGACY_SEED_REVIEW_ID}],
                               review_without_creator=["P-2"],
                               creator_without_review=[{"part_no": "P-5"}, {"part_no": "P-6"}, {"part_no": "P-7"}],
                               reservation_mismatch=[{"part_no": "P-3"}, {"part_no": "P-4"}])
    report = service.ReconcileReport(mismatched=[], unknown=[], applied=[], provenance=found)
    lines = cli._reconcile_lines(report, apply=False)
    assert lines[0] == "어긋난 건 7건"
    assert lines[1].startswith("- 6 ") and "1건" in lines[1] and f"`{MIGRATE_PARTS}`" in lines[1]
    assert lines[2].startswith("- 7 ") and "1건" in lines[2] and "없는" in lines[2]  # 7a
    assert lines[3].startswith("- 7 ") and "3건" in lines[3] and "있는" in lines[3] and f"`{MIGRATE_PARTS}`" in lines[3]
    assert lines[4].startswith("- 8 ") and "2건" in lines[4]
    assert cli._reconcile_lines(service.ReconcileReport(mismatched=[], unknown=[], applied=[]), apply=False) == [
        "어긋난 건 없음"]


# ---------------------------------------------------------------------------- 검사 9(CR-003 제안 상태)


def proposal(env: Env, status: str, new_codes: tuple[str, ...], *, target: str | None = "0.4.0") -> str:
    """검토 건의 제안 행을 원하는 상태로(queued·running·approved)."""
    store = proposal_deps(env.ops).store
    review_id = env.task("in_review")
    task = get_task(env, review_id)
    record, _ = store.request(proposal_id=new_ulid(), proposal_key=f"{review_id}|r1|0.3.0|1", review_id=review_id,
                              doc_id=task["doc_id"], review_round=1, base_version="0.3.0", prompt_version="1",
                              requested_by="kim")
    pid = record.proposal_id
    if status in ("running", "approved"):
        assert store.transition(pid, from_={"queued"}, to="running")
    if status == "approved":
        assert store.transition(pid, from_={"running"}, to="draft", new_codes=list(new_codes))
        assert store.transition(pid, from_={"draft"}, to="approved", decided_by="admin", target_version=target)
    return pid


def test_check9_reports_and_apply_marks_synced_approved(env: Env) -> None:
    """approved인데 새 코드가 이미 현재 스냅샷(0.3.0)에 다 있다 → --apply가 applied로. queued·running과
    목표 버전보다 현재가 높은데 코드가 없는 approved는 보고만, 목표 버전을 기다리는 approved는 어긋남이 아니다."""
    synced = proposal(env, "approved", ("Class:HexBolt",), target="0.3.0")
    queued, running = proposal(env, "queued", ()), proposal(env, "running", ())
    stale = proposal(env, "approved", ("Class:BlindRivet",), target="0.2.0")  # 현재에 없는 코드(KAN-112: HexNut은 이제 있다)
    waiting = proposal(env, "approved", ("Class:FlangeNut",), target="0.4.0")  # stale과 코드가 겹치지 않는다(겹치면 충돌)
    report = env.reconcile()
    found = report.proposals
    assert [r["proposal_id"] for r in found.synced_not_marked] == [synced]
    assert sorted(r["proposal_id"] for r in found.in_flight) == sorted([queued, running])
    assert [r["proposal_id"] for r in found.stale_approved] == [stale]
    assert report.problems == 4 and report.marked_applied == []
    from registry import cli
    from registry.ops_commands import PROPOSAL_MARK_SYNCED, PROPOSAL_RESET, PROPOSAL_REVERT

    lines = cli._reconcile_lines(report, apply=False)
    assert f"- 9 반영됐는데 approved로 남은 제안 1건 (--apply 또는 `{PROPOSAL_MARK_SYNCED}`)" in lines
    assert any(line.startswith("- 9 queued·running인 제안 2건") and PROPOSAL_RESET in line for line in lines)
    assert any(line.startswith("- 9 목표 버전보다") and PROPOSAL_REVERT in line for line in lines)
    store = proposal_deps(env.ops).store
    assert store.get(synced).status == "approved"  # type: ignore[union-attr]  # 보고만

    applied = env.reconcile(apply=True)
    assert applied.marked_applied == [synced]
    row = store.get(synced)
    assert row is not None and (row.status, row.applied_version, row.decided_by) == ("applied", "0.3.0", "admin")
    assert {store.get(p).status for p in (queued, running)} == {"queued", "running"}  # type: ignore[union-attr]
    assert store.get(waiting).status == store.get(stale).status == "approved"  # type: ignore[union-attr]
    again = env.reconcile(apply=True)
    assert again.marked_applied == [] and again.proposals.synced_not_marked == []


def test_check9_overlapping_approved_is_a_conflict_not_marked(env: Env) -> None:
    """새 코드가 서로 겹치는 approved가 둘 이상이면 --apply도 applied로 바꾸지 않고 '충돌'로 보고한다(U7 R2a)."""
    first = proposal(env, "approved", ("Class:HexBolt",), target="0.3.0")
    second = proposal(env, "approved", ("Class:HexBolt", "Property:pitch"), target="0.3.0")
    report = env.reconcile(apply=True)
    found = report.proposals
    assert sorted(r["proposal_id"] for r in found.conflicts) == sorted([first, second])
    assert found.synced_not_marked == [] and report.marked_applied == [] and report.problems == 2
    store = proposal_deps(env.ops).store
    assert {store.get(p).status for p in (first, second)} == {"approved"}  # type: ignore[union-attr]
    from registry import cli

    lines = cli._reconcile_lines(report, apply=True)
    assert any(line.startswith("- 9 충돌: 새 코드가 서로 겹치는 approved 제안 2건") and first in line and second in line
               for line in lines)


# ---------------------------------------------------------------------------- 검사 11: 표시 번호 중복(BUG-004, CR-008 P20)


def _allow_duplicates(ops: OpsRepo) -> None:
    """고치기 전에 생긴 중복을 흉내 낸다(인덱스를 지운다)."""
    assert isinstance(ops, SqlOpsRepo)
    with ops.write_session() as s:
        s.execute(text("DROP INDEX uq_review_task_review_no"))
        s.execute(text("DROP INDEX uq_source_doc_doc_no"))


def test_check11_reports_duplicate_display_numbers_and_apply_does_not_fix(env: Env) -> None:
    _allow_duplicates(env.ops)
    first = env.task("in_review")
    rv = get_task(env, first)["review_no"]
    second = env.task("in_review")
    env.ops.update_review_task(second, review_no=rv)
    for apply in (False, True):
        report = env.reconcile(apply=apply)
        assert report.display_numbers["review_no"] == [{"no": rv, "review_id": r} for r in sorted([first, second])]
        assert report.display_numbers["doc_no"] == []
        assert report.duplicate_numbers == 1 and report.problems == 1
        lines = cli._reconcile_lines(report, apply)
        assert lines[0] == "어긋난 건 1건"
        assert any(line.startswith("- 11 ") and rv in line and first in line and second in line for line in lines)
    assert get_task(env, second)["review_no"] == rv  # --apply도 고치지 않는다(사람이 정리한다)


def test_check11_counts_each_duplicated_number_once(env: Env) -> None:
    _allow_duplicates(env.ops)
    ids = [env.task("in_review") for _ in range(3)]
    rv = get_task(env, ids[0])["review_no"]
    for review_id in ids[1:]:
        env.ops.update_review_task(review_id, review_no=rv)
    report = env.reconcile()
    assert len(report.display_numbers["review_no"]) == 3 and report.duplicate_numbers == 1


def test_check11_is_zero_without_duplicates(env: Env) -> None:
    env.task("in_review")
    report = env.reconcile()
    assert report.display_numbers == {"review_no": [], "doc_no": []}
    assert report.duplicate_numbers == 0 and report.problems == 0


# ---------------------------------------------------------------------------- 원본 보관 검사 10(CR-006 H38)


def _doc_row(env: Env, review_id: str) -> dict[str, Any]:
    task = get_task(env, review_id)
    doc = env.ops.get_source_doc(task["doc_id"])
    assert doc is not None
    return dict(doc)


def _store(env: Env) -> LocalSourceStore:
    assert isinstance(env.ctx.sources, LocalSourceStore)
    return env.ctx.sources


def test_check10_clean_store_reports_nothing(env: Env) -> None:
    env.task("in_review")
    report = env.reconcile(verify_sources=True)
    assert report.sources.count == 0 and report.sources.verified and report.problems == 0


def test_check10a_missing_file_is_not_also_10b(env: Env) -> None:
    doc = _doc_row(env, env.task("in_review"))
    _store(env).local_path(doc["storage_key"]).unlink()
    report = env.reconcile(verify_sources=True)
    assert report.sources.missing == [{"doc_id": doc["doc_id"], "doc_no": doc["doc_no"],
                                       "storage_key": doc["storage_key"]}]
    assert report.sources.size_mismatch == [] and report.sources.hash_mismatch == [] and report.problems == 1


def test_check10b_size_and_10b_prime_hash(env: Env) -> None:
    grown = _doc_row(env, env.task("in_review"))
    _store(env).local_path(grown["storage_key"]).write_bytes(b"xy")  # 크기가 다르다(해시는 보지 않는다)
    swapped = _doc_row(env, env.task("in_review"))
    _store(env).local_path(swapped["storage_key"]).write_bytes(b"y")  # 크기는 같고 내용만 다르다
    plain = env.reconcile()
    assert [r["doc_id"] for r in plain.sources.size_mismatch] == [grown["doc_id"]]
    assert (plain.sources.size_mismatch[0]["size_bytes"], plain.sources.size_mismatch[0]["actual"]) == (1, 2)
    assert plain.sources.hash_mismatch == [] and not plain.sources.verified  # 기본은 stat만
    verified = env.reconcile(verify_sources=True)
    assert [r["doc_id"] for r in verified.sources.size_mismatch] == [grown["doc_id"]]
    assert [r["doc_id"] for r in verified.sources.hash_mismatch] == [swapped["doc_id"]]
    assert verified.problems == 2


def test_check10c_orphans_and_leftover_temp_files(env: Env) -> None:
    env.task("in_review")
    orphan = doc_key(new_ulid(), "txt")
    _store(env).put(orphan, b"no row")
    temp = _store(env).root / f"{orphan}{TEMP_SUFFIX}{new_ulid()}"
    temp.write_bytes(b"half")
    report = env.reconcile()
    assert report.sources.orphans == [orphan]
    assert [row["name"] for row in report.sources.leftovers] == [temp.name]
    assert report.sources.leftovers[0]["size_bytes"] == 4 and report.problems == 2
    lines = cli._reconcile_lines(report, False)
    assert any(line.startswith("- 10 보관소에만 있는 파일 1건") and "다른 운영 DB의 파일일 수 있음" in line for line in lines)
    assert any(line.startswith("- 10 보관소에 남은 임시 파일 1건") for line in lines)


def test_check10d_not_stored_documents_point_to_migrate(env: Env) -> None:
    doc_id = new_ulid()
    env.ops.add_source_doc(doc_id=doc_id, doc_no=env.ops.next_display_no("doc"), filename="old.md", path="old.md",
                           sha256="0" * 64, size_bytes=1, supplier=None)
    report = env.reconcile()
    assert [row["doc_id"] for row in report.sources.not_stored] == [doc_id]
    assert report.sources.not_stored[0]["path"] == "old.md" and report.problems == 1  # 10d도 어긋남 수에 넣는다
    assert any(line.startswith("- 10 원본을 보관하지 않은 문서 1건") and MIGRATE_SOURCES in line
               for line in cli._reconcile_lines(report, False))


def test_check10e_registering_batch_and_archive_checks(env: Env) -> None:
    batch_id, done_id = new_ulid(), new_ulid()
    key = archive_key(batch_id)
    stored = _store(env).put(key, b"PK\x05\x06" + b"\x00" * 18)
    env.ops.add_upload_batch(batch_id=batch_id, kind="archive", filename="꾸러미.zip", storage_key=key,
                             sha256=stored.sha256, size_bytes=stored.size_bytes, supplier=None)
    env.ops.add_upload_batch(batch_id=done_id, kind="archive", filename="b.zip", storage_key=archive_key(done_id),
                             sha256="0" * 64, size_bytes=22, supplier=None)
    env.ops.finish_upload_batch(done_id, member_count=1, skipped=[])
    report = env.reconcile()
    assert [row["batch_id"] for row in report.sources.incomplete_batches] == [batch_id]
    assert report.sources.incomplete_batches[0]["filename"] == "꾸러미.zip"
    assert report.sources.missing == [{"batch_id": done_id, "storage_key": archive_key(done_id)}]  # 압축 원본도 10a
    assert report.sources.orphans == [] and report.problems == 2
    assert any(line.startswith("- 10 등록 도중 멈춘 묶음 업로드 1건") for line in cli._reconcile_lines(report, False))


def test_check10_apply_changes_nothing(env: Env) -> None:
    doc = _doc_row(env, env.task("in_review"))
    path = _store(env).local_path(doc["storage_key"])
    path.unlink()
    orphan = doc_key(new_ulid(), "md")
    _store(env).put(orphan, b"o")
    before = sorted(_store(env).keys())
    applied = env.reconcile(apply=True, verify_sources=True)
    assert len(applied.sources.missing) == 1 and applied.sources.orphans == [orphan]
    assert sorted(_store(env).keys()) == before and not path.exists()  # 지우지도, 다시 만들지도 않는다
    after = env.ops.get_source_doc(doc["doc_id"])
    assert after is not None and dict(after) == doc  # 행도 그대로


def test_check10_requires_a_store(env: Env) -> None:
    with pytest.raises(RuntimeError):
        service.reconcile(env.graph, replace(env.ctx, sources=None), audit=InMemoryRegistryAudit(env.repo),
                          proposals=proposal_deps(env.ops).store, now=NOW)


def test_audit_sources_invalid_key_in_a_row_is_missing(env: Env) -> None:
    doc = _doc_row(env, env.task("in_review"))
    real_key = doc["storage_key"]
    doc["storage_key"] = "../escape.md"
    found = audit_sources([doc], [], _store(env), verify=True)  # type: ignore[list-item]
    assert found.missing == [{"doc_id": doc["doc_id"], "doc_no": doc["doc_no"], "storage_key": "../escape.md"}]
    assert found.orphans == [real_key]  # 보관소의 실제 파일은 어느 행도 가리키지 않는다


def test_cli_reconcile_verify_sources_option_and_json(monkeypatch: pytest.MonkeyPatch, env: Env) -> None:
    seen: dict[str, Any] = {}
    real = service.reconcile

    def fake(graph: Any, ctx: Any, **kwargs: Any) -> service.ReconcileReport:
        seen.update(kwargs)
        return real(graph, ctx, audit=InMemoryRegistryAudit(env.repo), proposals=kwargs["proposals"], now=NOW,
                    verify_sources=kwargs["verify_sources"])

    @contextmanager
    def backend() -> Iterator[tuple[Any, Any]]:
        yield env.graph, SimpleNamespace(ctx=env.ctx, audit=None, proposals=proposal_deps(env.ops), jobs=None)

    monkeypatch.setattr(cli, "_backend", backend)
    monkeypatch.setattr(service, "reconcile", fake)
    env.ops.add_source_doc(doc_id=new_ulid(), doc_no=env.ops.next_display_no("doc"), filename="o.md", path="o.md",
                           sha256="0" * 64, size_bytes=1, supplier=None)
    result = CliRunner().invoke(cli.app, ["reconcile", "--verify-sources"])
    assert result.exit_code == 0, result.output
    assert seen["verify_sources"] is True and seen["apply"] is False
    payload = json.loads(result.stdout[:result.stdout.rindex("}") + 1])
    assert payload["sources"]["verified"] is True and len(payload["sources"]["not_stored"]) == 1
    assert "- 10 원본을 보관하지 않은 문서 1건" in result.stdout


# ---------------------------------------------------------------------------- 검사 12: 작업 없는 processing(B2-FIX)


def test_check12_reports_processing_without_an_in_flight_action(env: Env) -> None:
    idle = env.task("processing")  # 처리 시작·다시 처리이거나 서버 재시작으로 작업이 사라진 건
    resuming = env.task("processing")
    env.ops.create_action(action_id=f"{resuming}-r1", review_id=resuming, review_round=1, kind="approve",
                          request={"action": "approve", "reviewer": "kim"})  # queued 웹 재개 작업이 있다
    done = env.task("processing")
    env.ops.create_action(action_id=f"{done}-r1", review_id=done, review_round=1, kind="approve",
                          request={"action": "approve", "reviewer": "kim"})
    env.ops.update_action(f"{done}-r1", status="done")
    env.task("in_review")
    for apply in (False, True):
        report = env.reconcile(apply=apply)
        assert sorted(r["review_id"] for r in report.idle_processing) == sorted([idle, done])
        assert report.problems == 2
        lines = cli._reconcile_lines(report, apply)
        found = [line for line in lines if line.startswith("- 12 ")]
        assert len(found) == 1 and get_task(env, idle)["review_no"] in found[0]
        assert "--from-processing" in found[0]
    assert get_task(env, idle)["status"] == "processing"  # 보고만 한다(--apply도 바꾸지 않는다)


def test_check12_scans_every_page(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "PROCESSING_SCAN_PAGE", 2)
    ids = [env.task("processing") for _ in range(5)]
    assert sorted(r["review_id"] for r in env.reconcile().idle_processing) == sorted(ids)


def test_check12_is_zero_without_processing(env: Env) -> None:
    env.task("in_review")
    report = env.reconcile()
    assert report.idle_processing == [] and report.problems == 0


# ---------------------------------------------------------------------------- 검사 14: 웹 판단 기록(CR-010 X9)


def judged(env: Env, decision: str = "accept") -> str:
    """draft 제안 하나를 웹 판단으로 accepted·declined까지."""
    store = proposal_deps(env.ops).store
    review_id = env.task("in_review")
    task = get_task(env, review_id)
    record, _ = store.request(proposal_id=new_ulid(), proposal_key=f"{review_id}|r1|0.3.0|1", review_id=review_id,
                              doc_id=task["doc_id"], review_round=1, base_version="0.3.0", prompt_version="1",
                              requested_by="kim")
    pid = record.proposal_id
    assert store.transition(pid, from_={"queued"}, to="running")
    assert store.transition(pid, from_={"running"}, to="draft", draft={"classes": []},
                            check_result={"errors": [], "warnings": [], "impacts": []}, new_codes=["Class:Zed"])
    drafted = store.get(pid)
    assert drafted is not None
    assert store.decide(pid, decision=decision, expected="draft", reviewer="웹검토",  # type: ignore[arg-type]
                        comment="x", expected_digest=content_digest(drafted), basis_version="0.3.0") is not None
    return pid


def _force(env: Env, sql: str, **params: Any) -> None:
    assert isinstance(env.ops, SqlOpsRepo)
    with env.ops.write_session() as s:
        s.execute(text(sql), params)


def test_check14_reports_decision_problems_and_counts_only_them(env: Env) -> None:
    clean, waiting = judged(env), judged(env)
    declined = judged(env, "decline")
    changed = judged(env)
    _force(env, "UPDATE ontology_proposal SET check_result = :c WHERE proposal_id = :p",
           c=json.dumps({"errors": [], "warnings": [], "impacts": ["바뀜"]}), p=changed)  # ③
    mismatch = judged(env, "decline")
    _force(env, "UPDATE ontology_proposal SET status = 'accepted' WHERE proposal_id = :p", p=mismatch)  # ①
    bad = judged(env)
    _force(env, "UPDATE ontology_proposal_decision SET channel = 'mail' WHERE proposal_id = :p", p=bad)  # ②
    _force(env, "INSERT INTO ontology_proposal_decision (decision_id, proposal_id, seq, decision, from_status, "
                "to_status, reviewer, comment, channel, content_digest, basis_version, decided_at) VALUES "
                "('ORPHAN', 'GONE', 1, 'accept', 'draft', 'accepted', 'x', '', 'web', 'v1:0', NULL, '2026')")  # ② 고아
    report = env.reconcile()
    audit = report.proposal_decisions
    assert sorted((p.kind, p.proposal_id) for p in audit.problems) == sorted([
        ("digest_changed", changed), ("status_mismatch", mismatch), ("bad_value", bad), ("orphan", "GONE")])
    assert audit.waiting_total == 5 and set(audit.waiting) == {clean, waiting, changed, mismatch, bad}
    assert declined not in {p.proposal_id for p in audit.problems}
    assert report.problems == 4  # ④ 대기는 어긋남이 아니다
    lines = cli._reconcile_lines(report, apply=False)
    assert any(line.startswith("- 14 ③ 웹 등록 승인 뒤 내용이 바뀐 accepted 제안 1건") for line in lines)
    assert any(line.startswith("- 14 ② 제안 행이 없는 판단 기록 1건") and "GONE" in line for line in lines)
    assert any(line.startswith("정보: 웹 등록 승인 반영 대기 5건") and PROPOSAL_ACCEPTED_QUEUE in line for line in lines)


def test_check14_waiting_list_is_capped_by_settings_and_is_info_only(env: Env) -> None:
    pids = [judged(env) for _ in range(3)]
    settings = env.ctx.settings
    assert settings is not None
    capped = replace(env, ctx=replace(env.ctx, settings=settings.model_copy(update={
        "proposal_review": settings.proposal_review.model_copy(update={"max_waiting_reported": 2})})))
    report = capped.reconcile()
    audit = report.proposal_decisions
    assert (audit.waiting_total, audit.waiting, audit.problems) == (3, tuple(pids[:2]), ())
    assert report.problems == 0
    lines = cli._reconcile_lines(report, apply=False)
    assert lines[0] == "어긋난 건 없음" and "외 1건" in lines[1] and lines[1].startswith("정보: 웹 등록 승인 반영 대기 3건")


# ---------------------------------------------------------------------------- 검사 12·13: 영속 작업 큐(CR-009 G27)


def durable(env: Env) -> tuple[Any, Any, Any]:
    """같은 운영 DB의 영속 큐·감사·시계(메모리 SQLite, 주입 시계)."""
    assert isinstance(env.ops, SqlOpsRepo)
    clock = Clock()
    return make_queue(env.ops, clock), SqlJobAudit(env.ops, job_settings(), wall=clock.wall), clock


def test_check12_with_durable_queue_uses_live_job_rows_only(env: Env) -> None:
    """G27 ①: 영속 큐면 '살아 있는 작업 행 없음' 하나로 판정한다. api_action이 queued여도 작업 행이 없으면 보고한다."""
    queue, audit, _clock = durable(env)
    queued, running, gap, cli_held = (env.task("processing") for _ in range(4))
    env.ops.create_action(action_id=f"{gap}-r1", review_id=gap, review_round=1, kind="approve",
                          request={"action": "approve", "reviewer": "kim"})  # 넣기 틈: queued api_action만 있다
    put(queue, Job(queued, "start"), Job(running, "start"), Job(cli_held, "propose", proposal_id="p"))
    assert queue.take(block=False) is not None and queue.take(block=False) is not None  # queued·running 둘이 꺼내진다
    report = env.reconcile(jobs=audit)
    idle = {r["review_id"] for r in report.idle_processing}
    assert idle == {gap, cli_held}  # propose 작업 행은 파이프라인의 증거가 아니다
    lines = [line for line in cli._reconcile_lines(report, False) if line.startswith("- 12 ")]
    assert len(lines) == 1 and "서버 작업(작업 행)" in lines[0]


def test_check13_reports_and_apply_changes_nothing(env: Env) -> None:
    queue, _audit, clock = durable(env)
    rid = env.task("processing")
    put(queue, Job(rid, "start"), Job(env.task("processing"), "start"))
    taken = queue.take(block=False)
    assert taken is not None
    orphan = env.task("in_review")
    env.ops.create_action(action_id=f"{orphan}-r1", review_id=orphan, review_round=1, kind="approve",
                          request={"action": "approve", "reviewer": "kim"})

    late = SqlJobAudit(env.ops, job_settings(), wall=clock.later(301).wall)  # type: ignore[arg-type]
    before = jobs_of(env.ops)  # type: ignore[arg-type]
    for apply in (False, True):
        report = env.reconcile(apply=apply, jobs=late)
        assert report.jobs is not None
        assert [r["review_id"] for r in report.jobs.expired_running] == [rid]
        assert report.jobs.orphans.action_ids == (f"{orphan}-r1",) and report.jobs.queued == 1
        assert report.problems == report.jobs.count == 2
        lines = [line for line in cli._reconcile_lines(report, apply) if line.startswith("- 13 ")]
        assert len(lines) == 3 and "임대가 끝난 running 작업 1건" in lines[0] and "대기 중인 작업 1건" in lines[-1]
    assert jobs_of(env.ops) == before  # type: ignore[arg-type]  # 보고만(--apply도 고치지 않는다)
    action = env.ops.get_action(f"{orphan}-r1")
    assert action is not None and action["status"] == "queued"


def test_check13_is_absent_with_the_memory_queue(env: Env) -> None:
    report = env.reconcile()
    assert report.jobs is None and cli._jobs_json(report.jobs) is None
    assert not [line for line in cli._reconcile_lines(report, False) if line.startswith("- 13 ")]


def test_cli_reconcile_passes_the_job_audit_and_prints_check13(monkeypatch: pytest.MonkeyPatch, env: Env) -> None:
    queue, audit, _clock = durable(env)
    put(queue, Job("Q", "start"))
    seen: dict[str, Any] = {}
    real = service.reconcile

    def fake(graph: Any, ctx: Any, **kwargs: Any) -> service.ReconcileReport:
        seen.update(kwargs)
        return real(graph, ctx, audit=InMemoryRegistryAudit(env.repo), proposals=kwargs["proposals"], now=NOW,
                    jobs=kwargs["jobs"])

    @contextmanager
    def backend() -> Iterator[tuple[Any, Any]]:
        yield env.graph, SimpleNamespace(ctx=env.ctx, audit=None, proposals=proposal_deps(env.ops), jobs=audit)

    monkeypatch.setattr(cli, "_backend", backend)
    monkeypatch.setattr(service, "reconcile", fake)
    result = CliRunner().invoke(cli.app, ["reconcile"])
    assert result.exit_code == 0, result.output
    assert seen["jobs"] is audit
    payload = json.loads(result.stdout[:result.stdout.rindex("}") + 1])
    assert payload["jobs"]["queued"] == 1 and payload["jobs"]["expired_running"] == []
