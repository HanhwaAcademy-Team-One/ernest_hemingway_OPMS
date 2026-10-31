"""웹 API 흐름을 Neo4jProductRepo로 한 번(PRD Step 10 할 일 7). testcontainers Neo4j + 동기 실행기 + GoldLLM."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from registry.config import PROJECT_ROOT
from registry.llm.gold_llm import GoldLLM
from registry.ontology import loader
from registry.ontology.compile import compile_ontology
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo
from tests.api_util import ApiFactory, api_factory
from tests.conftest import part_no_format

pytestmark = pytest.mark.neo4j

GOLD = PROJECT_ROOT / "data" / "gold"
CLEAN = loader.GitState(commit="0" * 40, dirty=False)


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def synced(clean_neo4j: Neo4jClient) -> Neo4jClient:
    compiled = compile_ontology(PROJECT_ROOT / "ontology")  # API의 FileOntologySource와 같은 규칙 버전
    loader.sync(clean_neo4j, compiled, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, compiled, PROJECT_ROOT / "data" / "seed", fmt=part_no_format())
    return clean_neo4j


def one(client: Neo4jClient, query: str) -> int:
    return int(client.read(lambda tx: tx.run(query).single()[0]))


def test_spec03_link_and_spec06_new_part_on_neo4j(make: ApiFactory, synced: Neo4jClient) -> None:
    api = make(GoldLLM.from_file(GOLD / "spec_03_bom_sts.llm.json"), products=Neo4jProductRepo(synced,
                                                                                               fmt=part_no_format()))
    draft = api.start("spec_03_bom_sts.txt")
    rid = draft["review_id"]
    api.client.patch(f"/api/v1/drafts/{rid}", json={"reviewer": "kim", "review_round": 1,
                                                     "edits": {"material": "SUS304", "strengthGrade": "A2-70"}})
    api.post(rid, "apply", reviewer="kim", review_round=1)
    api.run()
    draft = api.draft(rid)
    assert (draft["duplicates"][0]["part_no"], draft["duplicates"][0]["verdict"]) == ("P-00000000001", "confirmed")
    approve = api.post(rid, "approve", reviewer="kim", review_round=2, link_to="P-00000000001")
    approve2 = api.post(rid, "approve", reviewer="kim", review_round=2, link_to="P-00000000001")  # 빠른 두 번째 클릭
    assert (approve.status_code, approve2.status_code) == (202, 200)
    api.run()
    result = api.action(approve.json()["action_id"])["result"]
    assert (result["review_status"], result["part_no"]) == ("registered", "P-00000000001")
    assert len([a for a in api.ops.list_review_actions(rid) if a["action"] == "approve"]) == 1
    assert one(synced, "MATCH (:SourceDoc)-[:DESCRIBES]->(:Part {part_no: 'P-00000000001'}) RETURN count(*)") == 1
    part = api.client.get("/api/v1/parts/P-00000000001").json()
    assert [d["review_id"] for d in part["documents"]] == [rid]
    assert one(synced, "MATCH (p:Part) RETURN count(p)") == 3  # 새 품목 없음

    api6 = make(GoldLLM.from_file(GOLD / "spec_06_bolt_generic.llm.json"),
                products=Neo4jProductRepo(synced, fmt=part_no_format()))
    draft = api6.start("spec_06_bolt_generic.md", supplier="SupplierA")
    rid6 = draft["review_id"]
    api6.post(rid6, "class", reviewer="kim", review_round=1, class_code="HexBolt")
    api6.run()
    draft = api6.draft(rid6)
    assert draft["approve_blockers"] == [] and not [d for d in draft["duplicates"] if d["verdict"] == "confirmed"]
    res = api6.post(rid6, "approve", reviewer="kim", review_round=draft["review_round"])
    api6.run()
    assert api6.action(res.json()["action_id"])["result"]["part_no"] == "P-00000000004"
    assert one(synced, "MATCH (r:PartReservation {status: 'used', origin: 'review'}) RETURN count(r)") == 1  # CR-001 T3: 등록 커밋 때 used
    listed = api6.client.get("/api/v1/parts", params={"class": "HexBolt"}).json()
    assert listed["items"][0]["part_no"] == "P-00000000004"  # 최근 등록부터
    classes = api6.client.get("/api/v1/classes").json()
    assert classes[0]["part_count"] == 4
