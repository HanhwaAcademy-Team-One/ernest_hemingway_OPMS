"""registry migrate fixed-values(CR-NEXT H19)의 Neo4j판. testcontainers만 쓴다(개발·운영 DB에는 실행하지 않는다).

온톨로지는 tests/fixtures/ontology_head(HexBolt=Hex, HexFlangeBolt=HexFlange, SocketHeadBolt=Socket 고정)를 sync한 컨테이너다.
준비 데이터: 고정 값이 비었거나(fill), 값만 있거나(relink), 이미 채워졌거나(same), 다른 값이 있는(conflict) :Part와 고정이 없는 클래스의 :Part.
"""

from __future__ import annotations

import contextlib
import dataclasses
from types import SimpleNamespace
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from typer.testing import CliRunner

from registry import cli, service
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.ontology import ddl, loader
from registry.stores.fixed_value_migration import FixedValueMigrationError, migrate_fixed_values
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.product_repo import Neo4jProductRepo
from registry.stores.registry_audit import Neo4jRegistryAudit
from tests.conftest import part_no_format
from tests.fakes import proposal_deps
from tests.ontology_util import head_snapshot, legacy_snapshot

pytestmark = pytest.mark.neo4j

CLEAN = loader.GitState(commit="0" * 40, dirty=False)
HEAD = head_snapshot()
REVIEW_ID = new_ulid()


def run(client: Neo4jClient, query: str, **params: Any) -> None:
    client.write(lambda tx: tx.run(query, **params).consume())


def part(client: Neo4jClient, part_no: str, class_code: str, *, linked: str | None = None, **props: Any) -> None:
    """검토 건이 등록한 모양의 :Part. linked면 headType의 :HAS_VALUE도 잇는다. rev는 불변을 보려고 일부러 둔다."""
    run(client, "MATCH (c:Class {code: $class_code}) CREATE (p:Part {part_no: $part_no})-[:INSTANCE_OF]->(c) "
        "SET p += $props, p.record_origin = 'review', p.created_by_review = $review_id, p.rev = 3, p.blocking_key = 'k'",
        class_code=class_code, part_no=part_no, props=props, review_id=REVIEW_ID)
    if linked is not None:
        run(client, "MATCH (p:Part {part_no: $part_no}), (x:Concept {code: $code}) "
            "MERGE (p)-[:HAS_VALUE {prop: 'headType'}]->(x)", part_no=part_no, code=linked)


def graph_state(client: Neo4jClient) -> dict[str, Any]:
    """:Part 속성 전부와 :HAS_VALUE 연결. 쓰기가 없었는지·건드리지 않을 것이 그대로인지 비교한다."""
    return client.read(lambda tx: {
        "parts": {r["part_no"]: dict(r["props"]) for r in tx.run(
            "MATCH (p:Part) RETURN p.part_no AS part_no, properties(p) AS props")},
        "links": sorted((r["part_no"], r["prop"], r["code"]) for r in tx.run(
            "MATCH (p:Part)-[r:HAS_VALUE]->(x:Concept) RETURN p.part_no AS part_no, r.prop AS prop, x.code AS code")),
        "classes": sorted((r["part_no"], r["code"]) for r in tx.run(
            "MATCH (p:Part)-[:INSTANCE_OF]->(c:Class) RETURN p.part_no AS part_no, c.code AS code"))})


@pytest.fixture
def db(clean_neo4j: Neo4jClient) -> Neo4jClient:
    clean_neo4j.schema(ddl.ALL)
    loader.sync(clean_neo4j, HEAD, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    part(clean_neo4j, "B-1", "HexBolt")  # fill
    part(clean_neo4j, "B-2", "HexBolt", headType="Hex")  # relink(값만 있다)
    part(clean_neo4j, "B-3", "HexBolt", headType="Hex", linked="Hex")  # same
    part(clean_neo4j, "B-4", "HexBolt", headType="Socket", linked="Socket")  # conflict(사람이 다른 값으로 올렸다)
    part(clean_neo4j, "B-5", "HexFlangeBolt")  # fill
    part(clean_neo4j, "B-6", "WingBolt")  # 고정이 없는 클래스: 건드리지 않는다
    part(clean_neo4j, "B-7", "SocketHeadBolt")  # fill
    return clean_neo4j


def test_dry_run_reports_the_plan_and_writes_nothing(db: Neo4jClient) -> None:
    before = graph_state(db)
    plan = migrate_fixed_values(db, HEAD, apply=False)
    assert graph_state(db) == before
    assert not plan.applied and plan.written is None and plan.ontology_version == HEAD.version
    assert plan.total == {"fill": 3, "relink": 1, "same": 1, "conflict": 1, "concept_missing": 0}
    assert [w["part_no"] for w in plan.writable] == ["B-1", "B-2", "B-5", "B-7"] and plan.changes == 4
    assert plan.conflicts == [{"part_no": "B-4", "class_code": "HexBolt", "prop": "headType", "fixed": "Hex",
                               "current": "Socket", "linked": ["Socket"]}]
    tallies = {t.class_code: t for t in plan.classes}
    assert tallies["HexBolt"].parts == 4 and tallies["HexFlangeBolt"].parts == 1 and tallies["SocketHeadBolt"].parts == 1
    assert "WingBolt" not in tallies and "B-6" not in "\n".join(plan.lines())
    text = "\n".join(plan.lines())
    assert "dry run(쓰지 않음)" in text and "B-4 headType='Socket'" in text and "HexBolt: headType=Hex" in text


def test_apply_fills_values_and_links_and_keeps_everything_else(db: Neo4jClient) -> None:
    before = graph_state(db)
    plan = migrate_fixed_values(db, HEAD, apply=False)
    applied = migrate_fixed_values(db, HEAD, apply=True)
    assert applied.applied and applied.written == plan.changes == 4
    assert (applied.conflicts, applied.writable) == (plan.conflicts, plan.writable)

    after = graph_state(db)
    for part_no, expected in {"B-1": "Hex", "B-2": "Hex", "B-3": "Hex", "B-5": "HexFlange", "B-7": "Socket"}.items():
        assert after["parts"][part_no]["headType"] == expected
        assert (part_no, "headType", expected) in after["links"]
    assert after["parts"]["B-4"]["headType"] == "Socket" and ("B-4", "headType", "Hex") not in after["links"]  # 덮어쓰지 않는다
    assert "headType" not in after["parts"]["B-6"] and not [link for link in after["links"] if link[0] == "B-6"]
    assert after["classes"] == before["classes"]
    for part_no, props in after["parts"].items():  # headType 말고는 그대로: 출처·소유자·rev·blocking_key·updated_at
        assert {k: v for k, v in props.items() if k != "headType"} == {k: v for k, v in before["parts"][part_no].items()
                                                                       if k != "headType"}
        assert props["record_origin"] == "review" and props["created_by_review"] == REVIEW_ID and props["rev"] == 3
        assert "updated_at" not in props and "migrated_at" not in props
    assert after["links"].count(("B-2", "headType", "Hex")) == 1  # 연결은 하나


def test_apply_is_idempotent(db: Neo4jClient) -> None:
    migrate_fixed_values(db, HEAD, apply=True)
    settled = graph_state(db)
    again = migrate_fixed_values(db, HEAD, apply=True)
    assert again.written == 0 and again.changes == 0 and again.writable == []
    assert again.total == {"fill": 0, "relink": 0, "same": 5, "conflict": 1, "concept_missing": 0}  # 충돌만 남는다
    assert graph_state(db) == settled
    assert migrate_fixed_values(db, HEAD, apply=False).changes == 0


def test_small_batches_give_the_same_result(db: Neo4jClient) -> None:
    whole = migrate_fixed_values(db, HEAD, apply=True)
    big = graph_state(db)
    run(db, "MATCH (:Part)-[r:HAS_VALUE]->() DELETE r")
    run(db, "MATCH (p:Part {part_no: 'B-3'}), (x:Concept {code: 'Hex'}) MERGE (p)-[:HAS_VALUE {prop: 'headType'}]->(x)")
    run(db, "MATCH (p:Part {part_no: 'B-4'}), (x:Concept {code: 'Socket'}) MERGE (p)-[:HAS_VALUE {prop: 'headType'}]->(x)")
    run(db, "MATCH (p:Part) WHERE p.part_no IN ['B-1', 'B-2', 'B-5', 'B-7'] REMOVE p.headType")
    small = migrate_fixed_values(db, HEAD, apply=True, batch_size=1)
    assert small.written == whole.written == 4 and graph_state(db) == big
    with pytest.raises(ValueError):
        migrate_fixed_values(db, HEAD, apply=True, batch_size=0)


def test_interrupted_run_resumes(db: Neo4jClient) -> None:
    """부분 적용(앞 묶음만 쓴 상태)도 다음 실행이 이어서 채운다."""
    run(db, "MATCH (p:Part {part_no: 'B-1'}), (x:Concept {code: 'Hex'}) SET p.headType = 'Hex' "
        "MERGE (p)-[:HAS_VALUE {prop: 'headType'}]->(x)")
    resumed = migrate_fixed_values(db, HEAD, apply=True, batch_size=1)
    assert resumed.written == 3 and {w["part_no"] for w in resumed.writable} == {"B-2", "B-5", "B-7"}
    assert migrate_fixed_values(db, HEAD, apply=True).written == 0


def test_value_registered_between_plan_and_apply_is_not_rewritten(db: Neo4jClient) -> None:
    """계획 뒤 등록 경로가 같은 값을 먼저 썼다: 묶음 안에서 다시 읽고 분류하므로 쓰지 않고 값은 같다(결정적, 7.2절)."""
    plan = migrate_fixed_values(db, HEAD, apply=False)
    assert "B-1" in {w["part_no"] for w in plan.writable}
    run(db, "MATCH (p:Part {part_no: 'B-1'}), (x:Concept {code: 'Hex'}) SET p.headType = 'Hex' "
        "MERGE (p)-[:HAS_VALUE {prop: 'headType'}]->(x)")
    after = migrate_fixed_values(db, HEAD, apply=True)
    assert after.written == 3 and graph_state(db)["parts"]["B-1"]["headType"] == "Hex"
    run(db, "MATCH (p:Part {part_no: 'B-5'}) SET p.headType = 'Other'")  # 이제는 다른 값: 덮어쓰지 않는다
    assert migrate_fixed_values(db, HEAD, apply=True).conflicts[-1]["part_no"] == "B-5"
    assert graph_state(db)["parts"]["B-5"]["headType"] == "Other"


def test_no_fixed_values_in_the_ontology_means_no_targets(clean_neo4j: Neo4jClient) -> None:
    clean_neo4j.schema(ddl.ALL)
    legacy = legacy_snapshot()  # 고정 값이 없던 0.19.0 스냅샷. 기준 픽스처는 0.20.0부터 머리 모양을 고정한다
    loader.sync(clean_neo4j, legacy, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    part(clean_neo4j, "B-1", "HexBolt")
    before = graph_state(clean_neo4j)
    for apply in (False, True):
        plan = migrate_fixed_values(clean_neo4j, legacy, apply=apply)
        assert plan.classes == [] and plan.changes == 0 and plan.conflicts == [] and plan.concept_missing == []
    assert graph_state(clean_neo4j) == before


def test_missing_concept_node_is_reported_and_not_written(db: Neo4jClient) -> None:
    """ontology sync 전이라 개념 노드가 없다: 쓰지 않고 보고한다."""
    run(db, "MATCH (x:Concept {code: 'Hex'}) DETACH DELETE x")
    before = graph_state(db)
    plan = migrate_fixed_values(db, HEAD, apply=True)
    assert {m["part_no"] for m in plan.concept_missing} == {"B-1", "B-2", "B-3"}  # B-3의 연결은 개념 노드와 함께 지워졌다
    assert plan.written == 2  # B-5(HexFlange)·B-7(Socket)만 쓴다
    after = graph_state(db)
    assert after["parts"]["B-1"] == before["parts"]["B-1"] and "headType" not in after["parts"]["B-1"]
    assert after["parts"]["B-2"] == before["parts"]["B-2"]


def test_version_mismatch_stops_before_writing(db: Neo4jClient) -> None:
    """계획한 버전이 현재(sync된) 버전과 다르면 쓰지 않고 멈춘다(sync와 직렬화한 뒤 다시 읽은 버전으로 판정)."""
    stale = HEAD.model_copy(update={"version": "9.9.9"})
    before = graph_state(db)
    with pytest.raises(FixedValueMigrationError, match="9.9.9"):
        migrate_fixed_values(db, stale, apply=True)
    assert graph_state(db) == before
    assert migrate_fixed_values(db, stale, apply=False).changes == 4  # 읽기만 하는 계획은 버전을 따지지 않는다


def test_class_missing_from_the_snapshot_is_left_alone(db: Neo4jClient) -> None:
    """스냅샷에 없는 클래스의 품목은 대상이 아니다(고정 값을 모른다)."""
    run(db, "CREATE (:Class {code: 'RetiredBolt'})")
    part(db, "B-8", "RetiredBolt")
    plan = migrate_fixed_values(db, HEAD, apply=True)
    assert "B-8" not in "\n".join(plan.lines()) and "headType" not in graph_state(db)["parts"]["B-8"]


@pytest.fixture
def cli_on(db: Neo4jClient, monkeypatch: pytest.MonkeyPatch) -> Neo4jClient:
    """CLI가 테스트 컨테이너를 쓰게 한다(개발 DB에 붙지 않는다)."""
    class Stub:
        @staticmethod
        def from_conn(_conn: Any) -> Any:
            return contextlib.nullcontext(db)
    monkeypatch.setattr(cli, "Neo4jClient", Stub)
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(neo4j_conn=lambda _name: None))
    return db


def test_cli_dry_run_then_apply(cli_on: Neo4jClient) -> None:
    before = graph_state(cli_on)
    dry = CliRunner().invoke(cli.app, ["migrate", "fixed-values"])
    assert dry.exit_code == 0 and graph_state(cli_on) == before
    assert "dry run(쓰지 않음)" in dry.output and "채울 값 3건" in dry.output and "B-4" in dry.output
    assert "쓰려면 --apply" in dry.output
    done = CliRunner().invoke(cli.app, ["migrate", "fixed-values", "--apply", "--batch-size", "2"])
    assert done.exit_code == 0 and "적용" in done.output and "실제로 쓴 값 4건" in done.output
    assert graph_state(cli_on)["parts"]["B-1"]["headType"] == "Hex"
    again = CliRunner().invoke(cli.app, ["migrate", "fixed-values", "--apply"])
    assert again.exit_code == 0 and "실제로 쓴 값 0건" in again.output


def test_reconcile_is_unaffected_before_and_after(db: Neo4jClient, ctx: RegistryContext) -> None:
    """등록 정합(reconcile)은 고정 값을 보지 않는다. 이 이전이 reconcile 결과를 바꾸지 않는다."""
    ops = SqlOpsRepo("sqlite://")
    try:
        base = dataclasses.replace(ctx, products=Neo4jProductRepo(db, fmt=part_no_format()), ops=ops)
        graph = build_graph().compile(checkpointer=InMemorySaver())
        audit = Neo4jRegistryAudit(db)

        def problems() -> int:
            return service.reconcile(graph, base, audit=audit, proposals=proposal_deps(base.ops).store).problems
        before = problems()
        migrate_fixed_values(db, HEAD, apply=True)
        assert problems() == before
    finally:
        ops.close()
