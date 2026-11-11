"""dedupe를 Neo4jProductRepo로(PRD Step 7). sync + seed load 후 gold 1순위, 메모리 저장소와의 일치, 고정 버전, 인덱스."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest
from langgraph.runtime import Runtime

from registry.config import PROJECT_ROOT
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.nodes.dedupe import dedupe
from registry.ontology import loader
from registry.origin import ORIGIN_REVIEW
from registry.service import start_run
from registry.stores import product_queries as q
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo
from tests.conftest import part_no_format
from tests.fakes import FakeLLM
from tests.ontology_util import BASE, FakeOntologySource, compile_dir, copy_fixture, edit_yaml, replace_text, set_version

pytestmark = pytest.mark.neo4j

SEED_DIR = PROJECT_ROOT / "data" / "seed"
SPEC_DIR = PROJECT_ROOT / "data" / "specs"
GOLD_DIR = PROJECT_ROOT / "data" / "gold"
CLEAN = loader.GitState(commit="0" * 40, dirty=False)
WITH_DEDUPE = ["spec_01_hexbolt_clean", "spec_02_hexbolt_variant", "spec_03_bom_sts", "spec_04_flange_inch",
               "spec_05_supplier_known", "spec_08_rule_violations"]


@pytest.fixture
def seeded(clean_neo4j: Neo4jClient) -> Neo4jClient:
    loader.sync(clean_neo4j, BASE, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, BASE, SEED_DIR, fmt=part_no_format())
    return clean_neo4j


def first_review(ctx: RegistryContext, stem: str) -> dict[str, Any]:
    from langgraph.checkpoint.memory import InMemorySaver

    gold = json.loads((GOLD_DIR / f"{stem}.json").read_text(encoding="utf-8"))
    run_ctx = dataclasses.replace(ctx, llm=FakeLLM.from_gold(stem))
    graph = build_graph().compile(checkpointer=InMemorySaver())
    result = start_run(graph, run_ctx, SPEC_DIR / gold["source"], supplier=gold["inputs"]["supplier"],
                       supplier_part_no=gold["inputs"]["supplier_part_no"])
    return result.state


@pytest.mark.parametrize("stem", WITH_DEDUPE)
def test_gold_first_rank_with_neo4j_and_same_as_memory(seeded: Neo4jClient, ctx: RegistryContext, stem: str) -> None:
    gold = json.loads((GOLD_DIR / f"{stem}.json").read_text(encoding="utf-8"))
    neo = first_review(dataclasses.replace(ctx, products=Neo4jProductRepo(seeded,
                                                                          fmt=part_no_format())), stem)["duplicates"]
    memory = first_review(ctx, stem)["duplicates"]
    top = (neo[0]["part_no"], neo[0]["verdict"]) if neo else (None, None)
    assert top == (gold["duplicate_of"], gold["duplicate_verdict"])
    assert neo == memory


@pytest.mark.parametrize(("class_codes", "blocking_key"), [(["Bolt", "HexBolt", "HexFlangeBolt"], "Bolt|threadSize=M8"),
                                                           (["Bolt", "HexBolt", "HexFlangeBolt"], None),
                                                           (["HexBolt"], "Bolt|threadSize=M10"),
                                                           (["HexFlangeBolt"], "Bolt|threadSize=M12")])
def test_find_candidates_matches_memory_repo(seeded: Neo4jClient, class_codes: list[str],
                                             blocking_key: str | None) -> None:
    memory = InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format())
    assert Neo4jProductRepo(seeded, fmt=part_no_format()).find_candidates(class_codes, blocking_key) == \
        memory.find_candidates(class_codes, blocking_key)
    assert Neo4jProductRepo(seeded, fmt=part_no_format()).get_part("P-00000000003") == memory.get_part("P-00000000003")
    assert Neo4jProductRepo(seeded, fmt=part_no_format()).find_by_supplier_part("SupplierB", "hb 0830") == "P-00000000001"


def test_pinned_version_ignores_a_newer_class_hierarchy(seeded: Neo4jClient, ctx: RegistryContext,
                                                        tmp_path: Path) -> None:
    """버전 B에서 Bolt 아래에 클래스를 더하고 그 클래스의 품목을 넣어도, A에 고정된 State의 후보는 그대로다."""
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    neo_ctx = dataclasses.replace(ctx, products=repo)
    state = {"ontology_version": BASE.version, "class_code": "HexBolt", "supplier": None, "supplier_part_no": None,
             "doc_supplier_part_no": None, "issues_by_stage": {},
             "normalized": {k: {"prop_key": k, "value": v, "candidates": None, "raw_value": str(v)}
                            for k, v in {"threadSize": "M8", "length": 30.0, "material": "SUS304",
                                         "surfaceTreatment": "ZincPlated"}.items()}}
    before = [d["part_no"] for d in dedupe(state, Runtime(context=neo_ctx))["duplicates"]]

    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "classes.yaml", lambda d: d["classes"].__setitem__(
        "CarriageBolt", {"parent": "Bolt", "label": {"ko": "캐리지볼트", "en": "Carriage bolt"}, "definition": "둥근 머리 볼트"}))
    replace_text(src / "constraints.yaml", "  HexFlangeBolt:", "  CarriageBolt:\n    strengthGrade: {required: true}\n"
                                                              "    headType: {fixed: Hex}\n"  # HexBolt와 같은 머리 모양이라 같은 후보 범위다(0.20.0)
                                                              "  HexFlangeBolt:")
    set_version(src, "0.4.0")
    newer = compile_dir(src)
    loader.sync(seeded, newer, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    seeded.write(lambda tx: tx.run(q.UPSERT_PART, class_code="CarriageBolt", part_no="C-1", review_id=new_ulid(),
                                   origin=ORIGIN_REVIEW,
                                   values={"threadSize": "M8", "length": 30.0, "material": "SUS304",
                                           "surfaceTreatment": "ZincPlated"},
                                   blocking_key="Bolt|threadSize=M8").consume())

    source = FakeOntologySource(current="0.4.0", versions={"0.4.0": newer})
    pinned = dedupe(state, Runtime(context=dataclasses.replace(neo_ctx, ontology=source)))
    assert [d["part_no"] for d in pinned["duplicates"]] == before
    repinned = dedupe({**state, "ontology_version": "0.4.0"},
                      Runtime(context=dataclasses.replace(neo_ctx, ontology=source)))
    assert "C-1" in [d["part_no"] for d in repinned["duplicates"]]


def operators(plan: dict[str, Any]) -> list[tuple[str, str]]:
    own = [(plan["operatorType"], str(plan.get("args", {}).get("Details", "")))]
    return own + [op for child in plan.get("children", []) for op in operators(child)]


def test_blocked_query_uses_the_blocking_key_index(seeded: Neo4jClient) -> None:
    indexes = seeded.read(lambda tx: [dict(r) for r in tx.run(
        "SHOW INDEXES YIELD name, type, state, labelsOrTypes, properties WHERE name = 'part_blocking_key' "
        "RETURN type, state, labelsOrTypes, properties")])
    assert indexes == [{"type": "RANGE", "state": "ONLINE", "labelsOrTypes": ["Part"], "properties": ["blocking_key"]}]

    plan = seeded.read(lambda tx: tx.run("EXPLAIN " + q.FIND_CANDIDATES_BLOCKED, class_codes=["HexBolt"],
                                         blocking_key="Bolt|threadSize=M8").consume().plan)
    ops = operators(plan)
    assert any(op.startswith("NodeIndexSeek") and "p:Part(blocking_key)" in details for op, details in ops), ops


def test_find_by_supplier_part_reads_unicode_hyphens_and_ignores_blank_keys(seeded: Neo4jClient) -> None:
    """유니코드 하이픈은 하이픈이다. 비교 키가 빈 협력사 품번('-'·'/')은 이전에 저장된 빈 키 노드가 있어도 찾지 않는다."""
    seeded.write(lambda tx: tx.run(
        "MATCH (p:Part {part_no: $p}) CREATE (:SupplierPart {key: $key, supplier_part_no: '-'})"
        "-[:REFERS_TO {source: 'input'}]->(p)", p="P-00000000002", key="SupplierA|").consume())
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    assert repo.find_by_supplier_part("SupplierB", "HB\u20130830") == "P-00000000001"
    for text in ("-", "/", "."):
        assert repo.find_by_supplier_part("SupplierA", text) is None


HEAD_DIMS = {"threadSize": "M8", "length": 30.0, "material": "SUS304", "surfaceTreatment": "ZincPlated", "pitch": 1.25}


def put_part(client: Neo4jClient, class_code: str, part_no: str, values: dict[str, Any] | None = None) -> None:
    vals = values or HEAD_DIMS
    client.write(lambda tx: tx.run(q.UPSERT_PART, class_code=class_code, part_no=part_no, review_id=new_ulid(),
                                   origin=ORIGIN_REVIEW, values=vals, blocking_key="Bolt|threadSize=M8").consume())


def test_find_candidates_returns_only_the_same_head(clean_neo4j: Neo4jClient, ctx: RegistryContext) -> None:
    """같은 blocking_key에 두 머리의 :Part가 있어도 dedupe_class_codes로 좁힌 조회는 한쪽만 돌려준다(CR-NEXT H8). 메모리 저장소와 같다."""
    from tests.ontology_util import head_snapshot
    from tests.unit.test_dedupe_head_scope import found, head_ctx, run

    head = head_snapshot()
    loader.sync(clean_neo4j, head, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    for class_code, part_no in (("SocketHeadBolt", "S-1"), ("HexBolt", "H-1"), ("HexFlangeBolt", "F-1")):
        put_part(clean_neo4j, class_code, part_no)
    repo = Neo4jProductRepo(clean_neo4j, fmt=part_no_format())
    for class_code, expected in (("HexBolt", ["H-1"]), ("SocketHeadBolt", ["S-1"]), ("HexFlangeBolt", ["F-1"])):
        codes = head.dedupe_class_codes(class_code)
        assert [p["part_no"] for p in repo.find_candidates(codes, "Bolt|threadSize=M8")] == expected
        assert [p["part_no"] for p in repo.find_candidates(codes, None)] == expected
    # 범위를 좁히기 전(계열 전체)에는 셋 모두 보인다
    assert len(repo.find_candidates(head.descendants("Bolt"), "Bolt|threadSize=M8")) == 3
    out = run(head_ctx(ctx, repo), "HexBolt")  # dedupe 노드 끝까지: Hex 품번만 confirmed
    assert found(out) == [("H-1", "confirmed", False)]
