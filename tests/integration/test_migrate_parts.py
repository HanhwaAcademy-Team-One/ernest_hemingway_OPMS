"""registry migrate parts(CR-002 D11·5절)의 Neo4j판. testcontainers만 쓴다(개발 DB에는 실행하지 않는다).

준비 데이터는 이전 모양이다: 시드 :Part(created_by_review='seed', 출처 없음), ULID :Part, rv-0001 :Part, 소유자 없는 :Part,
REFERS_TO.review_id='seed'(source=seed)와 불일치 REFERS_TO(source=document인데 review_id='seed').
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.config import PROJECT_ROOT
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.ontology import ddl, loader
from registry.origin import ORIGIN_REVIEW, ORIGIN_SEED, ORIGINS
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.part_migration import LEGACY_SEED_REVIEW_ID, is_ulid, migrate_parts
from registry.stores.product_repo import Neo4jProductRepo
from registry.stores.registry_audit import Neo4jRegistryAudit
from tests.fakes import proposal_deps
from registry.stores.seed import SEED_SOURCE
from tests.conftest import part_no_format
from tests.ontology_util import BASE

pytestmark = pytest.mark.neo4j

SEED_DIR = PROJECT_ROOT / "data" / "seed"
CLEAN = loader.GitState(commit="0" * 40, dirty=False)
SEED_NOS = ["P-00000000001", "P-00000000002", "P-00000000003"]


def run(client: Neo4jClient, query: str, **params: Any) -> None:
    client.write(lambda tx: tx.run(query, **params).consume())


def parts(client: Neo4jClient) -> dict[str, dict[str, Any]]:
    return dict(client.read(lambda tx: [(r["part_no"], dict(r["props"])) for r in tx.run(
        "MATCH (p:Part) RETURN p.part_no AS part_no, properties(p) AS props ORDER BY part_no")]))


def links(client: Neo4jClient) -> list[dict[str, Any]]:
    return client.read(lambda tx: [r.data() for r in tx.run(
        "MATCH (sp:SupplierPart)-[r:REFERS_TO]->(p:Part) RETURN sp.key AS key, p.part_no AS part_no, "
        "properties(r) AS props ORDER BY part_no, key")])


def legacy_part(client: Neo4jClient, part_no: str, **props: Any) -> None:
    """출처 없는 :Part(이전 전). 속성은 파라미터 맵으로 넣는다."""
    run(client, "MATCH (c:Class {code: 'HexBolt'}) CREATE (p:Part {part_no: $p})-[:INSTANCE_OF]->(c) SET p += $props",
        p=part_no, props=props)


@pytest.fixture
def legacy_seeded(clean_neo4j: Neo4jClient) -> Neo4jClient:
    """seed load 뒤 CR-002 이전 모양으로 되돌린 시드(출처 없음, created_by_review='seed', REFERS_TO.review_id='seed')."""
    clean_neo4j.schema(ddl.ALL)
    loader.sync(clean_neo4j, BASE, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, BASE, SEED_DIR, fmt=part_no_format())
    run(clean_neo4j, "MATCH (p:Part) REMOVE p.record_origin SET p.created_by_review = $legacy",
        legacy=LEGACY_SEED_REVIEW_ID)
    run(clean_neo4j, "MATCH ()-[r:REFERS_TO]->() SET r.review_id = $legacy", legacy=LEGACY_SEED_REVIEW_ID)
    return clean_neo4j


@pytest.fixture
def legacy_db(legacy_seeded: Neo4jClient) -> tuple[Neo4jClient, dict[str, str]]:
    """시드에 더해 ULID·표시 번호·소유자 없는 품목과 불일치 연결을 둔 이전 모양 DB."""
    fmt = part_no_format()
    names = {"ulid": fmt.format(10), "display": fmt.format(11), "ownerless": fmt.format(12),
             "test_key": fmt.format(13), "review_id": new_ulid()}
    legacy_part(legacy_seeded, names["ulid"], created_by_review=names["review_id"])
    legacy_part(legacy_seeded, names["display"], created_by_review="rv-0001")  # C1 이전 표시 번호
    legacy_part(legacy_seeded, names["ownerless"])  # created_by_review 없음
    legacy_part(legacy_seeded, names["test_key"], created_by_review="R-other")
    run(legacy_seeded, "MATCH (p:Part {part_no: $p}) MERGE (sp:SupplierPart {key: 'SupplierA|DOC1'}) "
        "CREATE (sp)-[:REFERS_TO {source: 'document', review_id: $legacy}]->(p)",
        p=names["ulid"], legacy=LEGACY_SEED_REVIEW_ID)  # 불일치: 시드가 아닌데 표지값
    return legacy_seeded, names


def test_dry_run_lists_and_writes_nothing(legacy_db: tuple[Neo4jClient, dict[str, str]]) -> None:
    client, names = legacy_db
    before_parts, before_links = parts(client), links(client)
    dry = migrate_parts(client, apply=False)
    assert parts(client) == before_parts and links(client) == before_links
    assert not dry.applied
    assert dry.seed == SEED_NOS and dry.review == [names["ulid"]]
    assert dry.unknown == [{"part_no": names["display"], "created_by_review": "rv-0001"},
                           {"part_no": names["ownerless"], "created_by_review": None},
                           {"part_no": names["test_key"], "created_by_review": "R-other"}]
    assert dry.links_cleared == [{"key": link["key"], "part_no": link["part_no"]}
                                 for link in before_links if link["props"]["source"] == SEED_SOURCE]
    assert len(dry.links_cleared) >= 1
    assert dry.link_mismatch == [{"key": "SupplierA|DOC1", "part_no": names["ulid"], "source": "document"}]


def test_apply_satisfies_p1_p2_p3_and_is_idempotent(legacy_db: tuple[Neo4jClient, dict[str, str]]) -> None:
    client, names = legacy_db
    dry = migrate_parts(client, apply=False)
    applied = migrate_parts(client, apply=True)
    assert applied.applied
    assert (applied.seed, applied.review, applied.unknown, applied.links_cleared, applied.link_mismatch) == (
        dry.seed, dry.review, dry.unknown, dry.links_cleared, dry.link_mismatch)
    assert applied.seed_creator_cleared == dry.seed_creator_cleared == []  # 출처가 이미 seed인 품목은 없다

    after = parts(client)
    unknown = {row["part_no"] for row in applied.unknown}
    for part_no, props in after.items():
        if part_no in unknown:  # 쓰지 않는다: 출처 없음, created_by_review 그대로
            assert "record_origin" not in props
            continue
        assert props["record_origin"] in ORIGINS  # P1
        if props["record_origin"] == ORIGIN_SEED:  # P2: 시드에는 created_by_review가 없다
            assert "created_by_review" not in props
        else:
            assert props["record_origin"] == ORIGIN_REVIEW and is_ulid(props["created_by_review"])
        assert "migrated_at" not in props  # 메타 필드가 아닌 속성을 :Part에 남기지 않는다(RESERVED_KEYS)
    assert after[names["ulid"]]["created_by_review"] == names["review_id"]  # review는 소유자를 그대로 둔다
    assert after[names["display"]]["created_by_review"] == "rv-0001"
    for link in links(client):  # P3: source=seed면 review_id가 없다. 불일치는 그대로 남긴다(보고만)
        if link["props"]["source"] == SEED_SOURCE:
            assert "review_id" not in link["props"]
        else:
            assert link["props"]["review_id"] == LEGACY_SEED_REVIEW_ID

    before = parts(client), links(client)
    again = migrate_parts(client, apply=True)  # 멱등: 0건, unknown·불일치만 남는다
    assert again.changes == 0 and again.unknown == applied.unknown and again.link_mismatch == applied.link_mismatch
    assert (parts(client), links(client)) == before


def test_detail_returns_origin_after_apply(legacy_seeded: Neo4jClient) -> None:
    """이전 전 품목의 상세는 record_origin None이고(U2), migrate parts --apply 뒤에는 출처를 돌려준다."""
    repo = Neo4jProductRepo(legacy_seeded, fmt=part_no_format())
    detail = repo.get_part_detail(SEED_NOS[0])
    assert detail is not None and detail["record_origin"] is None
    migrate_parts(legacy_seeded, apply=True)
    detail = repo.get_part_detail(SEED_NOS[0])
    assert detail is not None and detail["record_origin"] == ORIGIN_SEED and detail["created_by_review"] is None
    assert "migrated_at" not in detail["values"]


def test_reconcile_check6_until_migrated(legacy_seeded: Neo4jClient, ctx: RegistryContext) -> None:
    """이전 모양 :Part가 있으면 검사 6이 보고하고, migrate parts --apply 뒤 0건이다."""
    ops = SqlOpsRepo("sqlite://")
    try:
        base = dataclasses.replace(ctx, products=Neo4jProductRepo(legacy_seeded, fmt=part_no_format()), ops=ops)
        graph = build_graph().compile(checkpointer=InMemorySaver())
        audit = Neo4jRegistryAudit(legacy_seeded)
        before = service.reconcile(graph, base, audit=audit, proposals=proposal_deps(base.ops).store)
        assert [row["part_no"] for row in before.provenance.missing_origin] == SEED_NOS
        assert before.problems == len(SEED_NOS)
        migrate_parts(legacy_seeded, apply=True)
        after = service.reconcile(graph, base, audit=audit, proposals=proposal_deps(base.ops).store)
        assert after.provenance.count == 0 and after.problems == 0  # 시드 예약(origin=seed)과 출처가 같아 검사 8도 통과
    finally:
        ops.close()


@pytest.fixture
def interim_seeded(clean_neo4j: Neo4jClient) -> Neo4jClient:
    """CR-002 U2~U4 코드로 seed load한 모양: 출처(record_origin=seed)는 있지만 created_by_review·REFERS_TO.review_id에
    옛 표지값이 남았다."""
    clean_neo4j.schema(ddl.ALL)
    loader.sync(clean_neo4j, BASE, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, BASE, SEED_DIR, fmt=part_no_format())
    run(clean_neo4j, "MATCH (p:Part) SET p.created_by_review = $legacy", legacy=LEGACY_SEED_REVIEW_ID)
    run(clean_neo4j, "MATCH ()-[r:REFERS_TO]->() SET r.review_id = $legacy", legacy=LEGACY_SEED_REVIEW_ID)
    return clean_neo4j


def test_apply_clears_interim_seed_markers(interim_seeded: Neo4jClient, ctx: RegistryContext) -> None:
    """출처가 이미 seed인 품목에 남은 표지값을 지운다. 그 전에는 reconcile 검사 7b가 보고하고, 뒤에는 0건이다. 멱등하다."""
    client = interim_seeded
    ops = SqlOpsRepo("sqlite://")
    try:
        base = dataclasses.replace(ctx, products=Neo4jProductRepo(client, fmt=part_no_format()), ops=ops)
        graph = build_graph().compile(checkpointer=InMemorySaver())
        audit = Neo4jRegistryAudit(client)
        before = service.reconcile(graph, base, audit=audit, proposals=proposal_deps(base.ops).store)
        assert [row["part_no"] for row in before.provenance.creator_without_review] == SEED_NOS
        assert before.problems == len(SEED_NOS)

        dry = migrate_parts(client, apply=False)
        assert (dry.seed, dry.review, dry.unknown, dry.seed_creator_cleared) == ([], [], [], SEED_NOS)
        assert len(dry.links_cleared) >= 1 and dry.link_mismatch == []
        applied = migrate_parts(client, apply=True)
        assert (applied.seed_creator_cleared, applied.links_cleared) == (dry.seed_creator_cleared, dry.links_cleared)
        for props in parts(client).values():
            assert props["record_origin"] == ORIGIN_SEED and "created_by_review" not in props
        assert all("review_id" not in link["props"] for link in links(client))

        after = service.reconcile(graph, base, audit=audit, proposals=proposal_deps(base.ops).store)
        assert after.provenance.count == 0 and after.problems == 0
        assert migrate_parts(client, apply=True).changes == 0
    finally:
        ops.close()
