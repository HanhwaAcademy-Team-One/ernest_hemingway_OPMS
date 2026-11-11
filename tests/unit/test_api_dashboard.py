"""A-39 대시보드 상태별 건수(KAN-128). 상태별 수가 목록 API(A-11·A-33)의 상태별 total과 같은 셈인지 본다.

실행기·체크포인터를 쓰면 실패하는 대역(NoRunner)으로 '쓰지 않음'을 고정한다.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient

from registry.api.app import create_app
from registry.contracts import DocStatus, ProposalStatus, StatusCountsView
from registry.ids import new_ulid
from registry.proposals.records import AUTO_REQUESTER, proposal_key
from registry.stores.ops_repo import OntologyProposalRow
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import Api, ApiFactory, api_factory
from tests.proposal_util import stage_review

URL = "/api/v1/stats/status-counts"


class NoRunner:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"대시보드 건수가 실행기를 썼다: {name}")


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    base = make()
    svc = dataclasses.replace(base.services, runner=NoRunner())
    return Api(client=TestClient(create_app(svc)), services=svc)


def store(api: Api) -> SqlProposalStore:
    found = api.services.proposals.store
    assert isinstance(found, SqlProposalStore)
    return found


def stage_proposal(api: Api, status: ProposalStatus, *, requested_by: str = "kim") -> str:
    """검토 건(문서 포함)과 제안 행 하나를 만들고 상태를 바로 맞춘다(전이 경로는 저장소 테스트가 본다)."""
    review_id, doc_id = stage_review(api.ops)
    pid = new_ulid()
    store(api).request(proposal_id=pid, proposal_key=proposal_key(review_id, 1, "0.3.0", "1"), review_id=review_id,
                       doc_id=doc_id, review_round=1, base_version="0.3.0", prompt_version="1", requested_by=requested_by)
    with api.ops.write_session() as s:
        row = s.get(OntologyProposalRow, pid)
        assert row is not None
        row.status = status
    return pid


def counts(api: Api) -> StatusCountsView:
    res = api.client.get(URL)
    assert res.status_code == 200, res.text
    return StatusCountsView.model_validate(res.json())


def test_empty_lists_every_status_in_contract_order(api: Api) -> None:
    view = counts(api)
    assert [i.status for i in view.documents.items] == list(get_args(DocStatus))
    assert [i.status for i in view.proposals.items] == list(get_args(ProposalStatus))
    assert view.documents.total == 0 and view.proposals.total == 0
    assert all(i.count == 0 for i in [*view.documents.items, *view.proposals.items])
    assert view.counted_at


def test_document_counts_match_a11_totals(api: Api) -> None:
    staged = {"uploaded": 2, "in_review": 3, "registered": 1, "failed": 1}
    for status, n in staged.items():
        for _ in range(n):
            stage_review(api.ops, status=status)
    view = counts(api)
    by_status = {i.status: i.count for i in view.documents.items}
    assert by_status == {s: staged.get(s, 0) for s in get_args(DocStatus)}
    assert view.documents.total == sum(staged.values())
    for status in get_args(DocStatus):  # 대시보드 조각을 누르면 가는 목록과 같은 수
        listed = api.client.get("/api/v1/documents", params={"status": status, "size": 1}).json()["total"]
        assert by_status[status] == listed, status


def test_proposal_counts_match_a33_totals_without_auto_failures(api: Api) -> None:
    for status in ("draft", "draft", "invalid", "accepted", "applied", "failed"):
        stage_proposal(api, status)
    stage_proposal(api, "failed", requested_by=AUTO_REQUESTER)  # 자동 시도 실패는 웹 목록에 없다(KAN-88)
    view = counts(api)
    by_status = {i.status: i.count for i in view.proposals.items}
    assert by_status["draft"] == 2 and by_status["failed"] == 1 and by_status["applied"] == 1
    assert view.proposals.total == 6
    for status in get_args(ProposalStatus):
        listed = api.client.get("/api/v1/ontology-proposals", params={"status": status, "size": 1}).json()["total"]
        assert by_status[status] == listed, status


def test_documents_and_proposals_are_counted_separately(api: Api) -> None:
    stage_proposal(api, "draft")  # 제안을 만들면 검토 건(문서)도 하나 생긴다
    view = counts(api)
    assert view.documents.total == 1 and view.proposals.total == 1
