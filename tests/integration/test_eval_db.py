"""평가 DB 준비·검사(PRD 12절 '평가 격리', Step 9 1번). testcontainers Neo4j를 평가 DB로 쓴다."""

from __future__ import annotations

from pathlib import Path

import pytest

from registry import eval_db
from registry.config import PROJECT_ROOT, Settings, load_settings
from registry.ontology import loader
from registry.stores.neo4j_client import Neo4jClient
from tests.conftest import TEST_ENV
from tests.ontology_util import BASE, compile_dir, copy_fixture, replace_text, set_version

pytestmark = pytest.mark.neo4j

SEED_DIR = PROJECT_ROOT / "data" / "seed"
CLEAN = loader.GitState(commit="0" * 40, dirty=False)


def eval_settings(client: Neo4jClient) -> Settings:
    return load_settings(environ={**TEST_ENV, "NEO4J_EVAL_URI": client.uri}, dotenv_path=None)


def prepare(client: Neo4jClient) -> eval_db.PrepareReport:
    return eval_db.prepare(client, eval_settings(client), BASE, SEED_DIR, git=CLEAN, applied_by="test", allow_dirty=False)


def marker_count(client: Neo4jClient) -> int:
    return int(client.read(lambda tx: tx.run("MATCH (m:EvalMarker) RETURN count(m) AS n").single()["n"]))


def test_first_prepare_on_empty_db_marks_and_loads(clean_neo4j: Neo4jClient) -> None:
    report = prepare(clean_neo4j)
    assert report.marker_created and report.seed_parts == 3
    assert marker_count(clean_neo4j) == 1
    assert eval_db.part_count(clean_neo4j) == 3
    assert eval_db.check(clean_neo4j, BASE, SEED_DIR) == []


def test_db_without_marker_is_not_wiped(clean_neo4j: Neo4jClient) -> None:
    clean_neo4j.write(lambda tx: tx.run("CREATE (:Part {part_no: 'X-1'})").consume())
    with pytest.raises(eval_db.EvalRefused, match="EvalMarker"):
        prepare(clean_neo4j)
    assert eval_db.part_count(clean_neo4j) == 1 and marker_count(clean_neo4j) == 0


def test_other_uri_is_refused(clean_neo4j: Neo4jClient) -> None:
    settings = load_settings(environ={**TEST_ENV, "NEO4J_EVAL_URI": "bolt://localhost:1"}, dotenv_path=None)
    with pytest.raises(eval_db.EvalRefused, match="평가 DB가 아니다"):
        eval_db.prepare(clean_neo4j, settings, BASE, SEED_DIR, git=CLEAN, applied_by="test", allow_dirty=False)
    assert marker_count(clean_neo4j) == 0


def test_contamination_is_detected_then_prepare_restores(clean_neo4j: Neo4jClient) -> None:
    prepare(clean_neo4j)
    clean_neo4j.write(lambda tx: tx.run(
        "MATCH (c:Class {code: 'HexBolt'}) CREATE (:Part {part_no: 'P-00000000004', threadSize: 'M6'})-[:INSTANCE_OF]->(c)").consume())
    problems = eval_db.check(clean_neo4j, BASE, SEED_DIR)
    assert any("시드 지문" in p for p in problems)
    report = prepare(clean_neo4j)
    assert not report.marker_created and report.deleted > 0
    assert marker_count(clean_neo4j) == 1 and eval_db.part_count(clean_neo4j) == 3
    assert eval_db.check(clean_neo4j, BASE, SEED_DIR) == []


def test_changed_ontology_source_is_detected(clean_neo4j: Neo4jClient, tmp_path: Path) -> None:
    prepare(clean_neo4j)
    src = copy_fixture(tmp_path / "ontology")
    replace_text(src / "vocab" / "terms.csv", "concept,SUS304,STS304,ko\n", "concept,SUS304,STS304,ko\nconcept,SUS304,SUS-304,ko\n")
    set_version(src, "0.3.1")
    problems = eval_db.check(clean_neo4j, compile_dir(src), SEED_DIR)
    assert any("온톨로지 해시" in p for p in problems)
