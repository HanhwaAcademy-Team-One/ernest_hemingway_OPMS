"""registry seed load와 Neo4jOntologySource(PRD 10.4절 7번, 10.5절). testcontainers Neo4j."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from registry.ontology import loader
from registry.ontology.source import Neo4jOntologySource, OntologyVersionNotFound
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.seed import SeedError
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml, set_version

pytestmark = pytest.mark.neo4j

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
CLEAN = loader.GitState(commit="0" * 40, dirty=False)


def _sync(client: Neo4jClient, compiled: Any) -> None:
    loader.sync(client, compiled, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")


def _counts(client: Neo4jClient) -> tuple[int, int]:
    return (client.read(lambda tx: tx.run("MATCH (n) RETURN count(n)").single()[0]),
            client.read(lambda tx: tx.run("MATCH ()-[r]->() RETURN count(r)").single()[0]))


def _one(client: Neo4jClient, query: str) -> dict[str, Any]:
    return client.read(lambda tx: tx.run(query).single().data())


@pytest.fixture
def synced(clean_neo4j: Neo4jClient) -> Neo4jClient:
    _sync(clean_neo4j, BASE)
    return clean_neo4j


def test_seed_load_writes_parts_and_is_idempotent(synced: Neo4jClient) -> None:
    loader.seed_load(synced, BASE, SEED_DIR)
    first = _counts(synced)
    loader.seed_load(synced, BASE, SEED_DIR)
    assert _counts(synced) == first

    part = _one(synced, "MATCH (p:Part {part_no: 'B-10234'})-[:INSTANCE_OF]->(c:Class) "
                        "RETURN c.code AS cls, p.blocking_key AS bk, p.length AS length, p.created_by_review AS by")
    assert part == {"cls": "HexBolt", "bk": "Bolt|threadSize=M8", "length": 30.0, "by": "seed"}
    link = _one(synced, "MATCH (s:Supplier {code: 'SupplierB'})<-[:OF_SUPPLIER]-(sp:SupplierPart)-[r:REFERS_TO]->"
                        "(p:Part) RETURN sp.key AS key, sp.supplier_part_no AS no, r.source AS source, p.part_no AS part")
    assert link == {"key": "SupplierB|HB0830", "no": "HB-0830", "source": "seed", "part": "B-10234"}
    values = synced.read(lambda tx: [r.data() for r in tx.run(
        "MATCH (:Part {part_no: 'F-2001'})-[h:HAS_VALUE]->(x:Concept) RETURN h.prop AS prop, x.code AS code ORDER BY prop")])
    assert values == [{"prop": "material", "code": "SUS304"}, {"prop": "surfaceTreatment", "code": "ZincPlated"}]
    assert _one(synced, "MATCH (s:Sequence {name: 'part'}) RETURN s.next AS next") == {"next": 1}
    assert _one(synced, "MATCH (p:Part) RETURN count(p) AS n") == {"n": 3}


def test_changed_concept_value_relinks_has_value(synced: Neo4jClient, tmp_path: Path) -> None:
    loader.seed_load(synced, BASE, SEED_DIR)
    seed = Path(shutil.copytree(SEED_DIR, tmp_path / "seed"))
    edit_yaml(seed / "parts.yaml", lambda d: d["parts"][0]["props"].__setitem__("material", "SUS316"))
    loader.seed_load(synced, BASE, seed)
    rows = synced.read(lambda tx: [r["code"] for r in tx.run(
        "MATCH (:Part {part_no: 'B-10234'})-[:HAS_VALUE {prop: 'material'}]->(x:Concept) RETURN x.code AS code")])
    assert rows == ["SUS316"]


def test_invalid_seed_writes_nothing(synced: Neo4jClient, tmp_path: Path) -> None:
    seed = Path(shutil.copytree(SEED_DIR, tmp_path / "seed"))
    edit_yaml(seed / "parts.yaml", lambda d: d["parts"][2]["props"].pop("flangeDiameter"))
    before = _counts(synced)
    with pytest.raises(SeedError, match="missing_required"):
        loader.seed_load(synced, BASE, seed)
    assert _counts(synced) == before


def test_neo4j_ontology_source_reads_current_and_caches(synced: Neo4jClient, tmp_path: Path) -> None:
    source = Neo4jOntologySource(synced)
    assert source.current_version() == "0.3.0"
    snapshot = source.load("0.3.0")
    assert snapshot == BASE and source.load("0.3.0") is snapshot

    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 200))
    set_version(src, "0.4.0")
    _sync(synced, compile_dir(src))
    assert source.current_version() == "0.4.0"  # 검토 중 sync를 알아챈다
    assert source.load("0.3.0") is snapshot  # 고정한 옛 버전은 그대로
    assert source.load("0.4.0").classes["HexBolt"].properties["length"].max == 200
    with pytest.raises(OntologyVersionNotFound):
        source.load("9.9.9")


def test_neo4j_ontology_source_without_sync(clean_neo4j: Neo4jClient) -> None:
    with pytest.raises(OntologyVersionNotFound, match="ontology sync"):
        Neo4jOntologySource(clean_neo4j).current_version()
