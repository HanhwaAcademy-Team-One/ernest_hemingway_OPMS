"""데모 백엔드의 온톨로지 제안 흐름(CR-010 X8·4.9절): 풀림방지너트 사양서 업로드 → 처리 → 저신뢰 → 제안 요청 → draft → 그래프 →
웹 등록 승인 → accepted. Neo4j·LLM 없이 실제 규칙과 GoldLibrary(data/demo/proposals 짝)로 돈다.

그래프는 데모 조립 그대로의 실제 빌더(ProposalGraphService: FileOntologySource·MemoryOntologyCatalog·FileOntologyHistory)다.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from registry.api.app import create_app
from registry.api.deps import ApiServices
from registry.api.gates import ConcurrencyGate
from registry.api.runner import Runner
from registry.config import PROJECT_ROOT, load_settings
from registry.context import DEMO_PROPOSALS, Backend, build_backend
from registry.contracts import OntologyProposalView, ProposalDecisionResult, ProposalGraphView
from registry.proposals.graph_service import ProposalGraphService
from tests.api_util import Api
from tests.conftest import TEST_ENV
from tests.gold.conftest import GOLD_DIR, load_gold
from tests.gold.conftest import SPECS as GOLD_SPECS
from tests.proposal_util import FIXTURES

GOLD_ENV = {**TEST_ENV, "REGISTRY_BACKEND": "gold"}
DEMO_FILES = ("lock_nut_spec.md", "lock_nut_spec.llm.json")  # KAN-112: 너트 계열이 생겨 예시를 풀림방지너트로


@pytest.fixture
def demo() -> Iterator[tuple[Api, Backend]]:
    settings = load_settings(environ=GOLD_ENV, dotenv_path=None)
    backend = build_backend(settings)
    runner = Runner(backend.ctx, backend.open_graph, max_queue=20, sync=True, proposals=backend.proposals)
    svc = ApiServices(ctx=backend.ctx, runner=runner, settings=settings, proposals=backend.proposals,
                      ontology_versions=backend.ontology_versions,
                      download_gate=ConcurrencyGate(settings.api.max_concurrent_downloads),
                      batch_gate=ConcurrencyGate(settings.upload.batch.max_concurrent),
                      search_gate=ConcurrencyGate(settings.part_search.max_concurrent),
                      proposal_graphs=backend.proposal_graphs)
    yield Api(client=TestClient(create_app(svc)), services=svc), backend
    runner.close()
    backend.close()


def test_demo_files_are_copies_of_the_fixture() -> None:
    assert DEMO_PROPOSALS == PROJECT_ROOT / "data" / "demo" / "proposals"
    for name in DEMO_FILES:
        assert (DEMO_PROPOSALS / name).read_bytes() == (FIXTURES / name).read_bytes(), name
    assert sorted(p.name for p in DEMO_PROPOSALS.iterdir()) == sorted(DEMO_FILES)


def test_demo_spec_is_not_a_gold_or_eval_input() -> None:
    """gold·평가는 data/gold의 *.json(source = data/specs의 파일)만 읽는다. 풀림방지너트 사양서는 거기 없고 해시도 겹치지 않는다."""
    nut = hashlib.sha256((DEMO_PROPOSALS / "lock_nut_spec.md").read_bytes()).hexdigest()
    sources = {load_gold(stem)["source"] for stem in GOLD_SPECS}
    assert "lock_nut_spec.md" not in sources and not (GOLD_DIR / "lock_nut_spec.llm.json").exists()
    specs = PROJECT_ROOT / "data" / "specs"
    assert nut not in {hashlib.sha256(p.read_bytes()).hexdigest() for p in specs.iterdir() if p.is_file()}


def test_demo_upload_to_proposal_graph_and_web_accept(demo: tuple[Api, Backend]) -> None:
    api, backend = demo
    doc = api.upload("lock_nut_spec.md", data=(DEMO_PROPOSALS / "lock_nut_spec.md").read_bytes())
    assert doc.status_code == 201, doc.text
    assert api.process(doc.json()["doc_id"]).status_code == 202
    api.run()
    review_id = doc.json()["review_id"]
    draft = api.draft(review_id)
    assert draft["allowed_actions"] == ["set_class", "reject"] and draft["can_request_proposal"] is True  # 저신뢰

    requested = api.client.post(f"/api/v1/drafts/{review_id}/ontology-proposals",
                                json={"reviewer": "데모", "review_round": draft["review_round"]})
    assert requested.status_code == 202, requested.text
    assert api.run() == 1
    pid = requested.json()["proposal_id"]
    proposal = OntologyProposalView.model_validate(api.client.get(f"/api/v1/ontology-proposals/{pid}").json())
    assert (proposal.status, proposal.target_class) == ("draft", "LockNut")

    listed = api.client.get("/api/v1/ontology-proposals").json()
    assert [i["proposal_id"] for i in listed["items"]] == [pid]

    graph = api.client.get(f"/api/v1/ontology-proposals/{pid}/graph")
    assert graph.status_code == 200, graph.text
    view = ProposalGraphView.model_validate(graph.json())
    assert view.decision.demo is True and view.decision.allowed == ["accept", "decline"]  # '서버를 끄면 사라진다' 문구
    nodes = {n.id: n for n in view.nodes}
    assert nodes["Class:LockNut"].status == "new" and "target" in nodes["Class:LockNut"].flags
    assert nodes["Class:Nut"].status == "existing"  # 너트 계열은 이미 있고 그 아래에 더한다(KAN-112)
    assert view.basis.check_ok and not view.basis.stale
    assert isinstance(backend.proposal_graphs, ProposalGraphService)

    decided = api.client.post(f"/api/v1/ontology-proposals/{pid}/decision", json={
        "reviewer": "데모", "decision": "accept", "expected_status": view.proposal.status,
        "expected_digest": view.content_digest})
    assert decided.status_code == 200, decided.text
    result = ProposalDecisionResult.model_validate(decided.json())
    assert result.proposal.status == "accepted" and result.decision.current
    assert result.decision.basis_version == view.basis.basis_version
    shown = api.draft(review_id)["ontology_proposal"]
    assert shown["status"] == "accepted" and shown["last_decision"]["decision"] == "accept"
    assert backend.proposals.store.get(pid).status == "accepted"  # type: ignore[union-attr]
