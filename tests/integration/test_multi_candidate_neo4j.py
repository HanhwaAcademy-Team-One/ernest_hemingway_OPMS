"""spec_09 등록 시나리오(CR-012 7.2절, M15)를 Neo4j 상품 저장소로 돈다. 메모리 저장소판은 tests/gold/test_multi_register.py.

실제 ontology/ 원본을 sync·시드 적재한 testcontainers Neo4j + 파일 SQLite 운영 DB + 체크포인터, LLM은 후보별 gold 출력이다.
분할 확인(이대로 나누기) → 후보별 첫 검토 → c1 신규 등록 → c3 stale → c1의 품번에 연결 → 예약 검사 1~5 어긋남 0건."""

from __future__ import annotations

from pathlib import Path

import pytest

from registry.ontology import loader
from registry.ontology.source import FileOntologySource, Neo4jOntologySource
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo
from registry.stores.registry_audit import Neo4jRegistryAudit
from tests.conftest import part_no_format
from tests.gold.conftest import ONTOLOGY_DIR, SEED_DIR, run_gold_multi
from tests.multi_register_util import NEW_C1, REPEAT_C3, run_register_scenario, state_of

pytestmark = pytest.mark.neo4j

CLEAN = loader.GitState(commit="0" * 40, dirty=False)


def test_spec09_new_c1_then_stale_c3_links_without_leaking_a_reservation(clean_neo4j: Neo4jClient, tmp_path: Path) -> None:
    compiled = FileOntologySource(ONTOLOGY_DIR).compiled
    loader.sync(clean_neo4j, compiled, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, compiled, SEED_DIR, fmt=part_no_format())
    run = run_gold_multi("spec_09_mixed_table", tmp_path, ontology=Neo4jOntologySource(clean_neo4j),
                         products=Neo4jProductRepo(clean_neo4j, fmt=part_no_format()))
    run_register_scenario(run, Neo4jRegistryAudit(clean_neo4j))
    assert state_of(run, REPEAT_C3)["part_no"] == state_of(run, NEW_C1)["part_no"]  # 새 품목은 c1 하나만 만들었다
