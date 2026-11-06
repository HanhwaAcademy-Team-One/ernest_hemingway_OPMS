"""온톨로지 제안 종단(CR-003 7절 U5): sync(0.3.0) → 저신뢰 너트 검토 건 → 제안(가짜 LLM) → apply → 임시 git 저장소에서 커밋
→ sync(0.4.0) → applied → class_suggestion → set_class → 추출·승인 → 신규 품번. testcontainers Neo4j.

원본은 테스트가 만든 임시 git 저장소의 tests/fixtures/ontology 사본뿐이다(실제 ontology/와 개발 DB는 건드리지 않는다).
웹 API는 운영 조립과 같은 짝(Neo4jOntologySource·Neo4jProductRepo·Neo4jOntologyHistory·ProposalService)으로 만든다.
"""

from __future__ import annotations

import json
import subprocess
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from registry.api.app import create_app
from registry.api.deps import ApiServices
from registry.api.gates import ConcurrencyGate
from registry.api.runner import Runner
from registry.config import PROJECT_ROOT, Settings
from registry.context import RegistryContext, neo4j_ontology_versions, proposal_graph_builder
from registry.graph import build_graph
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.ontology import loader
from registry.ontology.compile import compile_ontology
from registry.ontology.source import Neo4jOntologyHistory, Neo4jOntologySource
from registry.parsing.base import build_parsers
from registry.sources.local import LocalSourceStore
from registry.proposals.apply import LOCK_NAME, ApplyEnv, apply_proposal, git_changes
from registry.proposals.records import ProposalDeps
from registry.proposals.service import ProposalService
from registry.proposals.synced import mark_synced
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.product_repo import Neo4jProductRepo
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import Api
from tests.conftest import part_no_format
from tests.proposal_util import NUT_GOLD, NUT_SPEC, copy_source

pytestmark = pytest.mark.neo4j


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false",
                           *args], cwd=repo, capture_output=True, text=True, check=True).stdout


def prop(key: str, value: str | None, raw: str | None, unit: str | None = None) -> dict[str, Any]:
    return {"prop_key": key, "presence": "stated" if value else "not_found", "value": value, "unit": unit,
            "raw_text": raw, "block_id": "b3" if raw else None, "confidence": 0.9 if value else 0.0, "ambiguous": False,
            "note": None}


# set_class(HexNut) 뒤 추출 응답(이 테스트의 데이터. 원문 b3의 표 행에서 읽는다)
NUT_EXTRACT = {"props": [prop("threadSize", "M10", "나사 규격=M10"), prop("nutHeight", "8", "너트 높이=8 mm", "mm"),
                         prop("material", "SUS304", "재질=SUS304"), prop("surfaceTreatment", "아연도금", "표면처리=아연도금")],
               "supplier_part_no": None}


def nut_llm() -> GoldLLM:
    data = json.loads(NUT_GOLD.read_text(encoding="utf-8"))
    return GoldLLM({"class_mapping": [data["class_mapping"]], "extract": [NUT_EXTRACT],
                    "ontology_proposal": data["ontology_proposal"]}, name="nut_spec")


def sync(client: Neo4jClient, src: Path, repo: Path, settings: Settings) -> loader.Report:
    compiled = compile_ontology(src, issue_levels=settings.issue_levels)
    git_state = loader.git_state([src], repo)
    assert not git_state.dirty, "커밋한 원본으로만 sync한다(E12)"
    return loader.sync(client, compiled, git=git_state, applied_by="test", allow_dirty=False, app_env="test")


def web(client: Neo4jClient, tmp_path: Path, settings: Settings, llm: GoldLLM) -> Api:
    """운영 조립(context._main_context·_proposal_deps)과 같은 짝. 실행기는 동기 모드."""
    ontology = Neo4jOntologySource(client)
    ops = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    ctx = RegistryContext(settings=settings, ontology=ontology, ops=ops, parsers=build_parsers(settings.upload, settings.split),
                          products=Neo4jProductRepo(client, fmt=part_no_format()), llm=llm,
                          llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
                          sources=LocalSourceStore(tmp_path / "sources"))
    history = Neo4jOntologyHistory(client)
    deps = ProposalDeps(store=SqlProposalStore(ops), history=history,
                        generate=ProposalService(ops=ops, ontology=ontology, history=history, llm=llm, settings=settings))
    graph = build_graph().compile(checkpointer=InMemorySaver())
    runner = Runner(ctx, lambda: nullcontext(graph), max_queue=20, sync=True, proposals=deps)
    versions = neo4j_ontology_versions(settings, client)
    svc = ApiServices(ctx=ctx, runner=runner, settings=settings, proposals=deps,
                      ontology_versions=versions,
                      download_gate=ConcurrencyGate(settings.api.max_concurrent_downloads),
                      batch_gate=ConcurrencyGate(settings.upload.batch.max_concurrent),
                      search_gate=ConcurrencyGate(settings.part_search.max_concurrent),
                      proposal_graphs=proposal_graph_builder(settings, versions, ctx, history))  # 운영 조립(CR-010)
    return Api(client=TestClient(create_app(svc)), services=svc)


def test_proposal_flow_from_low_confidence_to_new_part(clean_neo4j: Neo4jClient, tmp_path: Path,
                                                       settings: Settings) -> None:
    repo = tmp_path / "repo"
    src = copy_source(repo / "ontology")
    (repo / ".gitignore").write_text(f"ontology/{LOCK_NAME}\n", encoding="utf-8")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "온톨로지 0.3.0")
    assert sync(clean_neo4j, src, repo, settings).new_version == "0.3.0"
    loader.seed_load(clean_neo4j, compile_ontology(src, issue_levels=settings.issue_levels),
                     PROJECT_ROOT / "data" / "seed", fmt=part_no_format())

    # 저신뢰 너트 검토 건 → 제안(가짜 LLM)
    api = web(clean_neo4j, tmp_path, settings, nut_llm())
    doc = api.upload("nut_spec.md", data=NUT_SPEC.read_bytes())
    assert api.process(doc.json()["doc_id"]).status_code == 202
    api.run()
    rid = doc.json()["review_id"]
    draft = api.draft(rid)
    assert draft["allowed_actions"] == ["set_class", "reject"] and draft["can_request_proposal"] is True
    res = api.client.post(f"/api/v1/drafts/{rid}/ontology-proposals", json={"reviewer": "김검토", "review_round": 1})
    assert res.status_code == 202, res.text
    api.run()
    pid = res.json()["proposal_id"]
    assert api.client.get(f"/api/v1/ontology-proposals/{pid}").json()["status"] == "draft"

    # 그래프(Neo4j 현재 0.3.0 기준) → 웹 등록 승인(CR-010 A-34·A-35)
    view = api.client.get(f"/api/v1/ontology-proposals/{pid}/graph").json()
    nodes = {n["id"]: n for n in view["nodes"]}
    assert (nodes["Class:HexNut"]["status"], view["basis"]["basis_version"], view["basis"]["check_ok"]) == (
        "new", "0.3.0", True)
    accepted = api.client.post(f"/api/v1/ontology-proposals/{pid}/decision", json={
        "reviewer": "웹검토", "decision": "accept", "expected_status": "draft", "expected_digest": view["content_digest"]})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["decision"]["basis_version"] == "0.3.0" and accepted.json()["proposal"]["status"] == "accepted"

    # apply(accepted에서) → 사람이 커밋 → sync(0.4.0) → applied
    store, ontology = api.services.proposals.store, api.services.ctx.ontology
    assert isinstance(ontology, Neo4jOntologySource)
    env = ApplyEnv(src_dir=src, store=store, history=Neo4jOntologyHistory(clean_neo4j),
                   current=ontology.load(ontology.current_version()), current_version=ontology.current_version,
                   settings=settings, changed_files=lambda: git_changes(src))
    result = apply_proposal(env, pid, decided_by="admin")
    assert (result.mode, result.target_version) == ("applied", "0.4.0") and git_changes(src) == set(result.files)
    assert result.web_decision is not None and result.web_warnings == []
    assert api.draft(rid)["class_suggestion"] is None  # 승인했지만 아직 sync 전이라 현재 스냅샷에 HexNut이 없다
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", result.commit_message)
    assert git_changes(src) == set()
    report = sync(clean_neo4j, src, repo, settings)
    assert (report.current_version, report.new_version, report.problems) == ("0.3.0", "0.4.0", [])
    marked = mark_synced(store, ontology.load(ontology.current_version()))
    assert marked.applied == [pid]
    row = store.get(pid)
    assert row is not None and (row.status, row.applied_version, row.decided_by) == ("applied", "0.4.0", "admin")
    assert {r["version"] for r in clean_neo4j.read(lambda tx: list(tx.run(
        "MATCH (v:OntologyVersion) RETURN v.version AS version")))} == {"0.3.0", "0.4.0"}
    after = api.client.get(f"/api/v1/ontology-proposals/{pid}/graph").json()  # sync 뒤: 이미 있는 코드(G7)
    hexnut = next(n for n in after["nodes"] if n["id"] == "Class:HexNut")
    assert (after["basis"]["basis_version"], after["basis"]["stale"], hexnut["status"]) == ("0.4.0", True, "existing")
    assert "already_present" in hexnut["flags"]

    # class_suggestion → set_class → 추출·승인 → 신규 품번
    draft = api.draft(rid)
    suggestion = draft["class_suggestion"]
    assert suggestion == {"class_code": "HexNut", "label": "육각너트", "ontology_version": "0.4.0", "proposal_id": pid}
    assert draft["document"]["proposal_state"] == "applied"
    res = api.post(rid, "class", reviewer="김검토", review_round=1, class_code=suggestion["class_code"])
    api.run()
    assert api.action(res.json()["action_id"])["result"]["review_status"] == "in_review"
    draft = api.draft(rid)
    assert (draft["class"]["code"], draft["ontology_version"]) == ("HexNut", "0.4.0")  # set_class는 현재 버전으로(E5)
    assert draft["class_assignment"]["class_code"] == "HexNut" and draft["class_suggestion"] is None  # 추출 뒤
    values = {p["prop_key"]: p["value"] for p in draft["properties"]}
    assert (values["threadSize"], values["nutHeight"], values["material"]) == ("M10", 8.0, "SUS304")
    assert draft["approve_blockers"] == [], draft["issues"]
    approve = api.post(rid, "approve", reviewer="김검토", review_round=draft["review_round"])
    api.run()
    outcome = api.action(approve.json()["action_id"])["result"]
    assert outcome["review_status"] == "registered" and outcome["part_no"] == "P-00000000004"
    part = clean_neo4j.read(lambda tx: tx.run(
        "MATCH (p:Part {part_no: $no})-[:INSTANCE_OF]->(c:Class) RETURN c.code AS code, p.threadSize AS thread",
        no=outcome["part_no"]).single().data())
    assert part == {"code": "HexNut", "thread": "M10"}
