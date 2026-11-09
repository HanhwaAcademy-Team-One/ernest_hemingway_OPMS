"""제안 종단 연결(CR-003 U5, Neo4j 없이): 실제 ProposalService + GoldLLM(너트 픽스처)으로 A-17 → run_pending → A-18·A-04.

U4가 가정한 dict 키와 U3b·U3c가 실제로 저장하는 draft·check_result 모양이 맞는지(KeyError 없이 그려지는지) 본다.
U3c의 잘림(문장 상한에서 자르고 text_rejected)과 크기 상한(빈 제안 + limit)도 화면 값으로 그린다.
"""

from __future__ import annotations

import copy
import dataclasses
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from registry.api.app import create_app
from registry.api.runner import Runner
from registry.contracts import DraftView, OntologyProposalView
from registry.llm.gold_llm import GoldLLM
from registry.ontology.source import FileOntologyHistory
from registry.proposals.records import ProposalDeps
from registry.proposals.service import ProposalService
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import ONTOLOGY, Api, ApiFactory, api_factory
from tests.proposal_util import BASE_SOURCE, NUT_GOLD, NUT_SPEC


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def nut_responses(change: Any = None) -> dict[str, list[dict[str, Any]]]:
    data = json.loads(NUT_GOLD.read_text(encoding="utf-8"))
    proposal = copy.deepcopy(data["ontology_proposal"][0])
    if change is not None:
        change(proposal)
    return {"class_mapping": [data["class_mapping"]], "extract": list(data["extract"]), "ontology_proposal": [proposal]}


def nut_api(make: ApiFactory, responses: dict[str, list[dict[str, Any]]], **cfg: int) -> tuple[Api, GoldLLM]:
    """조립(context._proposal_deps)과 같은 짝: 같은 운영 DB·온톨로지·LLM으로 만든 실제 생성 서비스."""
    gold = GoldLLM(responses, name="nut_spec")
    api = make(gold, ontology=BASE_SOURCE)  # 너트 계열이 없는 기준(제안 대상)
    ctx = api.services.ctx
    assert ctx.ops is not None and ctx.ontology is not None and ctx.settings is not None
    settings = ctx.settings
    if cfg:
        settings = settings.model_copy(update={"ontology_proposal": settings.ontology_proposal.model_copy(update=cfg)})
    history = FileOntologyHistory(BASE_SOURCE)
    deps = ProposalDeps(store=SqlProposalStore(api.ops), history=history,
                        generate=ProposalService(ops=ctx.ops, ontology=ctx.ontology, history=history, llm=gold,
                                                 settings=settings))
    runner = Runner(ctx, api.services.runner.open_graph, max_queue=20, sync=True, proposals=deps)
    svc = dataclasses.replace(api.services, runner=runner, proposals=deps)
    return Api(client=TestClient(create_app(svc)), services=svc), gold


def low_confidence_nut(api: Api) -> dict[str, Any]:
    doc = api.upload("nut_spec.md", data=NUT_SPEC.read_bytes())
    assert doc.status_code == 201, doc.text
    assert api.process(doc.json()["doc_id"]).status_code == 202
    api.run()
    draft = api.draft(doc.json()["review_id"])
    assert draft["allowed_actions"] == ["set_class", "reject"] and draft["can_request_proposal"] is True
    return draft


def propose_and_run(api: Api, review_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    res = api.client.post(f"/api/v1/drafts/{review_id}/ontology-proposals", json={"reviewer": "김검토", "review_round": 1})
    assert res.status_code == 202, res.text
    assert api.run() == 1
    got = api.client.get(f"/api/v1/ontology-proposals/{res.json()['proposal_id']}")
    assert got.status_code == 200, got.text
    return got.json(), api.draft(review_id)


def test_nut_proposal_end_to_end_without_neo4j(make: ApiFactory) -> None:
    api, gold = nut_api(make, nut_responses())
    draft = low_confidence_nut(api)
    view, after = propose_and_run(api, draft["review_id"])
    proposal = OntologyProposalView.model_validate(view)
    assert (proposal.status, proposal.target_class, proposal.base_version) == ("draft", "HexNut",
                                                                              BASE_SOURCE.current_version())
    assert [c.code for c in proposal.classes] == ["Nut", "HexNut"]  # 부모 먼저
    nut = proposal.classes[0]
    assert [(k.prop, k.blocking, k.weight, k.tolerance) for k in nut.key_properties][:2] == [
        ("threadSize", True, None, None), ("nutHeight", False, None, None)]
    assert proposal.classes[1].terms == ["6각너트"] and proposal.classes[1].quote.block_id == "b3"
    assert [p.key for p in proposal.properties] == ["nutHeight"]
    assert {(c.prop, c.required, c.suggested_required) for c in proposal.constraints} >= {
        ("threadSize", True, True), ("nutHeight", False, True)}  # required는 코드가 정한다(E32)
    assert proposal.check is not None and proposal.check.errors == []
    assert [w.code for w in proposal.check.warnings] == ["tolerance_missing"]
    assert proposal.reason and proposal.error is None and gold.remaining("ontology_proposal") == 0

    shown = DraftView.model_validate(after)
    assert shown.ontology_proposal is not None and shown.ontology_proposal.proposal_id == proposal.proposal_id
    assert shown.ontology_proposal.check == proposal.check
    assert shown.can_request_proposal is False and shown.class_suggestion is None  # draft는 기본 선택을 바꾸지 못한다
    assert shown.document.proposal_state == "ready"
    row = api.services.proposals.store.get(proposal.proposal_id)
    assert row is not None and row.new_codes == ("Class:HexNut", "Class:Nut", "Property:nutHeight")
    assert row.llm_output is not None and "classes" in row.llm_output and "llm_output" not in view


def test_truncated_text_is_drawn_as_invalid(make: ApiFactory) -> None:
    """U3c: 상한을 넘는 라벨은 잘려 저장되고 text_rejected 오류라 invalid다. 화면은 잘린 값과 검사 결과를 그린다."""
    def long_label(p: dict[str, Any]) -> None:
        p["classes"][1]["label_ko"] = "육각" * 40

    api, _ = nut_api(make, nut_responses(long_label))
    view, after = propose_and_run(api, low_confidence_nut(api)["review_id"])
    proposal = OntologyProposalView.model_validate(view)
    limit = api.services.settings.ontology_proposal.max_label_length
    assert proposal.status == "invalid" and len(proposal.classes[1].label_ko) == limit
    assert proposal.check is not None and "text_rejected" in {e.code for e in proposal.check.errors}
    shown = DraftView.model_validate(after)
    assert shown.ontology_proposal is not None and shown.ontology_proposal.status == "invalid"
    assert shown.document.proposal_state == "invalid"


def test_size_capped_proposal_is_drawn_empty(make: ApiFactory) -> None:
    """U3c: 정규형이 바이트 상한을 넘으면 빈 제안(classes [], reason "")과 limit 오류로 저장되고, 원본은 크기 표시만 남는다."""
    api, _ = nut_api(make, nut_responses(), max_llm_output_bytes=400)
    view, after = propose_and_run(api, low_confidence_nut(api)["review_id"])
    proposal = OntologyProposalView.model_validate(view)
    assert proposal.status == "invalid" and proposal.classes == [] and proposal.target_class is None
    assert proposal.check is not None and {"limit", "empty"} <= {e.code for e in proposal.check.errors}
    assert DraftView.model_validate(after).ontology_proposal is not None
    row = api.services.proposals.store.get(proposal.proposal_id)
    assert row is not None and row.llm_output is not None and row.llm_output["truncated"] is True
