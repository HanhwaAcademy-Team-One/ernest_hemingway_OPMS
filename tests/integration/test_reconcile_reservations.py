"""reconcile 예약 검사 1~5와 --apply(T8), migrate reservations 확장(T9·T10)의 Neo4j판(CR-001 7절), 출처 검사 6·7·8(CR-002 D15).
testcontainers만 쓴다. 손으로 만드는 :Part에는 출처(record_origin)를 넣는다(없으면 검사 6에 걸린다)."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.config import PROJECT_ROOT
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.ontology import ddl, loader
from registry.sources.store import doc_key
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.ops_repo import SqlOpsRepo, TaskStatus
from registry.stores.part_migration import LEGACY_SEED_REVIEW_ID
from registry.stores.product_repo import Neo4jProductRepo, RegisterRequest
from registry.stores.registry_audit import Neo4jRegistryAudit
from tests.fakes import proposal_deps
from registry.stores.reservation_migration import migrate_reservations
from tests.conftest import part_no_format
from tests.ontology_util import BASE

pytestmark = pytest.mark.neo4j

SEED_DIR = PROJECT_ROOT / "data" / "seed"
SEED_NO = "P-00000000001"  # 협력사 품번 SupplierB HB-0830(source=seed)이 연결된 시드 품목
CLEAN = loader.GitState(commit="0" * 40, dirty=False)


def one(client: Neo4jClient, query: str, **params: Any) -> Any:
    record = client.read(lambda tx: tx.run(query, **params).single())
    return None if record is None else record[0]


def run(client: Neo4jClient, query: str, **params: Any) -> None:
    client.write(lambda tx: tx.run(query, **params).consume())


def reservations(client: Neo4jClient) -> list[dict[str, Any]]:
    return client.read(lambda tx: [r.data() for r in tx.run(
        "MATCH (r:PartReservation) RETURN r.part_no AS part_no, r.review_id AS review_id, r.origin AS origin, "
        "r.status AS status, r.void_reason AS void_reason, r.used_at AS used_at, r.migrated_at IS NOT NULL AS migrated, "
        "r.voided AS voided ORDER BY part_no")])


class Env:
    def __init__(self, client: Neo4jClient, ctx: RegistryContext) -> None:
        self.client = client
        self.ops = SqlOpsRepo("sqlite://")
        self.products = Neo4jProductRepo(client, fmt=part_no_format())
        self.audit = Neo4jRegistryAudit(client)  # 조립(context.build_backend)처럼 제품 저장소와 같은 드라이버를 읽는다
        self.ctx = dataclasses.replace(ctx, products=self.products, ops=self.ops)
        self.graph = build_graph().compile(checkpointer=InMemorySaver())

    def task(self, status: TaskStatus, *, part_no: str | None = None) -> str:
        """원본은 업로드처럼 보관소에 둔다(reconcile 검사 10이 깨끗하게, CR-006)."""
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
        part_no = self.products.reserve_part_no(review_id)
        if copy:
            self.ops.set_reserved_part_no(review_id, part_no)
        return part_no

    def reconcile(self, *, apply: bool = False) -> service.ReconcileReport:
        return service.reconcile(self.graph, self.ctx, audit=self.audit, proposals=proposal_deps(self.ctx.ops).store,
                                 apply=apply)

    def status(self, part_no: str) -> tuple[str, str | None]:
        r = self.client.read(lambda tx: tx.run("MATCH (r:PartReservation {part_no: $p}) RETURN r.status AS s, "
                                               "r.void_reason AS v", p=part_no).single())
        return r["s"], r["v"]


@pytest.fixture
def env(clean_neo4j: Neo4jClient, ctx: RegistryContext) -> Iterator[Env]:
    clean_neo4j.schema(ddl.ALL)
    loader.sync(clean_neo4j, BASE, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, BASE, SEED_DIR, fmt=part_no_format())
    e = Env(clean_neo4j, ctx)
    yield e
    e.ops.close()


def test_seeded_db_reports_nothing(env: Env) -> None:
    env.reserve(env.task("in_review"))
    report = env.reconcile(apply=True)
    assert report.problems == 0 and report.voided == [] and report.unknown == []


def test_checks_1_to_5_and_apply(env: Env) -> None:
    fmt = part_no_format()
    rejected = env.task("in_review")
    rejected_no = env.reserve(rejected)
    env.ops.update_review_task(rejected, status="rejected")  # 1 반려
    linked = env.task("in_review")
    linked_no = env.reserve(linked)
    env.ops.update_review_task(linked, status="registered", part_no="P-00000000001")  # 1 다른 품번에 연결
    stale = env.task("needs_review")
    stale_no = env.reserve(stale)
    run(env.client, "MATCH (r:PartReservation {part_no: $p}) SET r.created_at = datetime() - duration({days: $d})",
        p=stale_no, d=31)  # 2 settings 30일보다 오래됨
    stray = fmt.format(500)
    run(env.client, "CREATE (:Part {part_no: $p, record_origin: 'seed'})",
        p=stray)  # 3 예약 없는 현재 형식 :Part
    copy = env.task("in_review")
    copy_no = env.reserve(copy, copy=False)  # 4 운영 DB 사본 없음
    voided = env.task("in_review")
    voided_no = env.reserve(voided)
    env.products.void_active_reservation(voided, "rejected")  # 5 T6 뒤 record_resume 전에 멈춤
    run(env.client, "CREATE (:PartReservation {part_no: $p, origin: 'seed', status: 'used', created_at: datetime()}) "
        "CREATE (:Part {part_no: $p, record_origin: 'seed'})",
        p=fmt.format(900))  # 시드: 조인하지 않고 3도 통과

    report = env.reconcile()
    found = report.reservations
    assert sorted((r["review_id"], r["part_no"], r["reason"]) for r in found.ended_active) == sorted(
        [(rejected, rejected_no, "rejected"), (linked, linked_no, "linked")])
    assert [(r["review_id"], r["part_no"]) for r in found.stale_active] == [(stale, stale_no)]
    assert found.parts_without_used == [stray]
    assert [(r["review_id"], r["ops_reserved_part_no"], r["last_reserved_part_no"])
            for r in found.reserved_copy_mismatch] == [(copy, None, copy_no)]
    assert [(r["review_id"], r["part_no"]) for r in found.rejected_not_recorded] == [(voided, voided_no)]
    assert report.voided == [] and env.status(rejected_no) == ("active", None)  # apply 없이는 쓰지 않는다
    assert report.provenance.count == 0  # stray는 예약이 없어 검사 8 대상이 아니고(3의 몫), 900은 시드 예약과 출처가 같다

    applied = env.reconcile(apply=True)
    assert sorted((v["review_id"], v["part_no"], v["reason"]) for v in applied.voided) == sorted(
        [(rejected, rejected_no, "rejected"), (linked, linked_no, "linked")])
    assert env.status(rejected_no) == ("void", "rejected") and env.status(linked_no) == ("void", "linked")
    assert env.status(stale_no) == ("active", None) and env.status(copy_no) == ("active", None)  # 2·4는 보고만

    again = env.reconcile(apply=True)  # T8은 다시 돌리면 0건
    assert again.reservations.ended_active == [] and again.voided == []
    assert again.reservations.count == 4  # 2·3·4·5는 보고만이라 그대로 남는다


def test_migrate_t9_t10_then_reconcile(env: Env) -> None:
    fmt = part_no_format()
    committed, other, legacy_void, no_part, old_shape = (fmt.format(n) for n in (101, 102, 103, 104, 105))
    run(env.client, """
        CREATE (:PartReservation {part_no: $committed, review_id: 'R1', status: 'active', created_at: datetime()})
        CREATE (:Part {part_no: $committed, created_by_review: 'R1', record_origin: 'review',
                       created_at: datetime('2026-01-02T03:04:05Z')})
        CREATE (:PartReservation {part_no: $other, review_id: 'R2', status: 'active', created_at: datetime()})
        CREATE (:Part {part_no: $other, created_by_review: 'SOMEONE', record_origin: 'review', created_at: datetime()})
        CREATE (:PartReservation {part_no: $legacy_void, review_id: 'R3', status: 'void', created_at: datetime()})
        CREATE (:PartReservation {part_no: $no_part, review_id: 'R4', origin: 'review', status: 'active',
                                  created_at: datetime()})
        CREATE (:PartReservation {part_no: $old_shape, review_id: 'R5', status: 'active', created_at: datetime(),
                                  voided: [$voided_no]})
        """, committed=committed, other=other, legacy_void=legacy_void, no_part=no_part, old_shape=old_shape,
        voided_no=fmt.format(106))
    before = reservations(env.client)
    assert env.reconcile().reservations.parts_without_used == [committed, other]  # 이전 전: 3이 둘

    dry = migrate_reservations(env.client, apply=False)
    assert reservations(env.client) == before  # dry run은 쓰지 않는다
    assert dry.origin_filled == sorted([committed, other, legacy_void, old_shape, fmt.format(106)])
    assert dry.marked_used == [("R1", committed)]

    applied = migrate_reservations(env.client, apply=True)
    assert applied.origin_filled == dry.origin_filled and applied.marked_used == dry.marked_used
    assert applied.new_void_nodes == [("R5", fmt.format(106))]
    after = {r["part_no"]: r for r in reservations(env.client)}
    assert {p: r["origin"] for p, r in after.items() if r["review_id"] is not None} == {
        p: "review" for p in (committed, other, legacy_void, no_part, old_shape, fmt.format(106))}
    assert (after[committed]["status"], after[committed]["migrated"]) == ("used", True)
    assert after[committed]["used_at"] == one(env.client, "MATCH (p:Part {part_no: $p}) RETURN p.created_at", p=committed)
    assert after[other]["status"] == "active" and after[no_part]["status"] == "active"  # 다른 검토 건의 :Part, :Part 없음
    assert after[legacy_void]["status"] == "void" and after[old_shape]["voided"] is None

    again = migrate_reservations(env.client, apply=True)  # 다시 돌려도 같다
    assert again.total_changes == 0
    assert {r["part_no"]: r for r in reservations(env.client)} == after
    after_migrate = env.reconcile()
    assert after_migrate.reservations.parts_without_used == [other]  # T9가 고친 것은 빠진다
    # 검사 8: committed는 used 예약 R1이 created_by_review R1과 같다. other(SOMEONE)의 예약 R2는 T9 대상이 아니라 active로
    # 남으므로 used 예약이 없는 품목(검사 3의 몫)이고 검사 8에 들지 않는다. 둘 다 created_by_review가 있어 7a도 아니다
    assert after_migrate.provenance.count == 0


# ---------------------------------------------------------------------------- 출처 검사 6·7·8(CR-002 D15)


def request(review_id: str, part_no: str, *, link: bool = False,
            supplier_part: dict[str, str] | None = None) -> RegisterRequest:
    """검사를 모두 통과하는 최소 등록 요청(중복 재판정·재검증은 빈 결과)."""
    return RegisterRequest(
        review_id=review_id, doc_id=new_ulid(), part_no=part_no, class_code="HexBolt", link=link,
        values={"threadSize": "M12", "length": 50.0}, concepts=[], concept_props=[], blocking_key="Bolt|threadSize=M12",
        lock_key="Bolt|threadSize=M12", class_codes=["HexBolt"], supplier_part=supplier_part,
        pinned_version=BASE.version, dry_run=False, rescore=lambda _candidates: [], revalidate=lambda _cls, _values: [])


def register_and_link(env: Env) -> tuple[str, str]:
    """정상 흐름: 신규 등록(협력사 품번 input) 뒤 운영 DB 기록, 다른 검토 건이 시드 협력사 품번을 시드 품목에 다시 연결."""
    review_id = env.task("in_review")
    part_no = env.reserve(review_id)
    new = env.products.register_part(request(review_id, part_no, supplier_part={
        "supplier": "SupplierA", "supplier_part_no": "X-1", "source": "input"}))
    assert new.outcome == "committed", new
    env.ops.update_review_task(review_id, status="registered", part_no=part_no)
    linked = env.products.register_part(request(new_ulid(), SEED_NO, link=True, supplier_part={
        "supplier": "SupplierB", "supplier_part_no": "HB-0830", "source": "document"}))
    assert linked.outcome == "committed", linked
    return review_id, part_no


def test_provenance_checks_pass_after_seed_registration_and_link(env: Env) -> None:
    """정상 흐름(seed load, 신규 등록, 연결) 뒤에는 6·7·8 모두 0건이다. 시드 품목은 시드 예약과, 새 품목은 자기 예약과 출처가 같다."""
    _, part_no = register_and_link(env)
    rows = {r.part_no: r for r in env.audit.part_provenance()}
    assert sorted(rows) == ["P-00000000001", "P-00000000002", "P-00000000003", part_no]
    assert all((r.has_used, r.used_origin) == (True, r.record_origin) for r in rows.values())
    report = env.reconcile()
    assert report.provenance.count == 0 and report.problems == 0


def test_provenance_checks_report_hand_made_violations(env: Env) -> None:
    fmt = part_no_format()
    review_id, part_no = register_and_link(env)
    legacy, ownerless = fmt.format(700), fmt.format(701)
    run(env.client, "CREATE (:Part {part_no: $p, created_by_review: $legacy})", p=legacy,
        legacy=LEGACY_SEED_REVIEW_ID)  # 6 이전 전(출처 없음)
    run(env.client, "CREATE (:Part {part_no: $p, record_origin: 'review'})", p=ownerless)  # 7a P2 위반
    run(env.client, "MATCH (r:PartReservation {part_no: 'P-00000000002'}) SET r.origin = 'review'")  # 8 시드 품목, 예약 review
    run(env.client, "MATCH (r:PartReservation {part_no: 'P-00000000003'}) REMOVE r.origin")  # 8 이전 예약(origin 없음)은 review
    run(env.client, "MATCH (r:PartReservation {part_no: $p}) SET r.review_id = $other", p=part_no,
        other=new_ulid())  # 8 검토 건 품목인데 예약 review_id가 다르다

    report = env.reconcile()
    found = report.provenance
    assert found.missing_origin == [{"part_no": legacy, "created_by_review": LEGACY_SEED_REVIEW_ID}]
    assert found.review_without_creator == [ownerless]
    assert [(m["part_no"], m["record_origin"], m["used_origin"]) for m in found.reservation_mismatch] == [
        ("P-00000000002", "seed", "review"), ("P-00000000003", "seed", "review"), (part_no, "review", "review")]
    assert found.reservation_mismatch[2]["created_by_review"] == review_id
    # created_by_review가 없는 review 품목은 운영 DB와 조인하지 않는다(검사 7a에만 있고 unknown에 없다, 3절 표 15행)
    assert ownerless not in [u["part_no"] for u in report.unknown]
    # 검사 3: 예약이 없는 legacy·ownerless만. 출처 검사와 따로 센다
    assert report.reservations.parts_without_used == [legacy, ownerless]
    assert report.problems == found.count + report.reservations.count == 5 + 2

    applied = env.reconcile(apply=True)  # 출처 검사는 보고만 한다
    assert applied.provenance == found
