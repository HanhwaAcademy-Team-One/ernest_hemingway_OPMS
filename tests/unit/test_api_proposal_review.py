"""A-33~A-35 온톨로지 제안 목록·관계 그래프·웹 판단(CR-010 C10-2). 그래프 빌더는 가짜(tests/fakes.FakeGraphBuilder)다.

체크포인터·실행기를 쓰면 실패하는 대역(NoRunner)으로 '쓰지 않음'을 고정한다. 경합은 저장소 대역이 순서를 정한다(sleep 없음).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from neo4j.exceptions import ServiceUnavailable
from pydantic import ValidationError
from sqlalchemy import func, select

from registry.api.app import create_app
from registry.context import proposal_graph_builder
from registry.contracts import (
    GraphNodeView, OntologyProposalPage, OntologyProposalView, ProposalDecisionResult, ProposalGraphView,
)
from registry.ids import new_ulid
from registry.ontology.catalog import SnapshotBusy, SnapshotUnreadable, VersionMeta
from registry.ontology.source import FileOntologyHistory, OntologyVersionNotFound
from registry.proposals.digest import content_digest
from registry.proposals.draft import ProposalDraft
from registry.proposals.graph_service import ProposalGraphService
from registry.proposals.graph_types import GraphBusy
from registry.proposals.records import ProposalStatus, proposal_key
from registry.stores.ops_repo import OntologyProposalDecisionRow, OntologyProposalRow, SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import ONTOLOGY, Api, ApiFactory, api_factory
from tests.api_util import settings as api_settings
from tests.fakes import FakeGraphBuilder
from tests.proposal_util import nut_draft, stage_review

CHECK: dict[str, Any] = {"errors": [], "warnings": [{"code": "tolerance_missing", "target": "Class:Nut", "message": "없음"}],
                         "impacts": []}
BASE = "/api/v1/ontology-proposals"


@cache
def nut_body() -> dict[str, Any]:
    """너트 픽스처의 정규형 제안(서비스가 만드는 것과 같은 모양: Nut·HexNut, nutHeight)."""
    return nut_draft(api_settings(), ONTOLOGY.compiled).model_dump(mode="json")


class NoRunner:
    """A-33~A-35는 실행기(체크포인터 포함)를 쓰지 않는다. 건드리면 실패한다."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"제안 목록·그래프·판단이 실행기를 썼다: {name}")


@dataclasses.dataclass
class Env:
    api: Api
    graphs: FakeGraphBuilder

    @property
    def store(self) -> SqlProposalStore:
        store = self.api.services.proposals.store
        store = store.inner if isinstance(store, ChangingStore) else store
        assert isinstance(store, SqlProposalStore)
        return store

    @property
    def ops(self) -> SqlOpsRepo:
        return self.api.ops

    @property
    def client(self) -> TestClient:
        return self.api.client

    def with_services(self, **changes: Any) -> Env:
        svc = dataclasses.replace(self.api.services, **changes)
        graphs = changes.get("proposal_graphs", self.graphs)
        return Env(Api(client=TestClient(create_app(svc)), services=svc), graphs)

    def with_review(self, **changes: Any) -> Env:
        conf = self.api.services.settings
        settings = conf.model_copy(update={"proposal_review": conf.proposal_review.model_copy(update=changes)})
        return self.with_services(settings=settings)

    def stage(self, status: ProposalStatus = "draft", *, requested_at: str | None = None,
              check: dict[str, Any] | None = None, body: dict[str, Any] | None = None) -> str:
        """검토 건(문서 포함)과 제안 행 하나. status를 주면 그 상태로 맞춘다(전이 경로는 저장소 테스트가 본다).
        body를 주면 너트 본문 대신 그 본문을 저장한다."""
        review_id, doc_id = stage_review(self.ops)
        pid = new_ulid()
        self.store.request(proposal_id=pid, proposal_key=proposal_key(review_id, 1, "0.3.0", "1"), review_id=review_id,
                           doc_id=doc_id, review_round=1, base_version="0.3.0", prompt_version="1", requested_by="kim")
        if status not in ("queued",):
            assert self.store.transition(pid, from_={"queued"}, to="running")
        if status not in ("queued", "running", "failed"):
            assert self.store.transition(pid, from_={"running"}, to="draft", draft=body or nut_body(), check_result=check or CHECK,
                                         new_codes=["Class:HexNut", "Class:Nut", "Property:nutHeight"],
                                         target_class="HexNut")
        if status != "draft" or requested_at is not None:
            self.force(pid, **({"status": status} if status != "draft" else {}),
                       **({"requested_at": requested_at} if requested_at else {}))
        return pid

    def force(self, pid: str, **values: Any) -> None:
        with self.ops.write_session() as s:
            row = s.get(OntologyProposalRow, pid)
            assert row is not None
            for key, value in values.items():
                setattr(row, key, value)

    def digest(self, pid: str) -> str:
        record = self.store.get(pid)
        assert record is not None
        return content_digest(record)

    def decide(self, pid: str, decision: str = "accept", expected: str = "draft", *, reviewer: str = "김검토",
               comment: str = "", digest: str | None = None) -> Any:
        return self.client.post(f"{BASE}/{pid}/decision", json={
            "reviewer": reviewer, "decision": decision, "expected_status": expected,
            "expected_digest": digest or self.digest(pid), "comment": comment})

    def rows(self) -> int:
        with self.ops.read_session() as s:
            return int(s.scalar(select(func.count()).select_from(OntologyProposalDecisionRow)) or 0)


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def env(make: ApiFactory) -> Env:
    api = make()
    graphs = FakeGraphBuilder()
    return Env(api, graphs).with_services(runner=NoRunner(), proposal_graphs=graphs)


# ---------------------------------------------------------------- A-33 목록


def test_list_defaults_to_states_to_judge_latest_first(env: Env) -> None:
    ids = {status: env.stage(status, requested_at=f"2026-11-02T00:00:0{n}+00:00")
           for n, status in enumerate(("draft", "invalid", "accepted", "declined", "approved", "rejected", "failed"))}
    res = env.client.get(BASE)
    assert res.status_code == 200, res.text
    page = OntologyProposalPage.model_validate(res.json())
    assert [i.status for i in page.items] == ["declined", "accepted", "invalid", "draft"]  # requested_at DESC
    assert (page.total, page.page, page.size) == (4, 1, env.api.services.settings.proposal_review.default_page_size)
    first = page.items[-1]
    assert first.proposal_id == ids["draft"] and first.review_no and first.review_no.startswith("rv-")
    assert (first.target_class, first.target_label) == ("HexNut", "육각너트")
    assert first.counts.model_dump() == {"classes": 2, "properties": 1, "concepts": 0, "terms": 1, "check_errors": 0,
                                         "check_warnings": 1}
    assert first.last_decision is None


def test_list_filters_pages_and_shows_last_decision(env: Env) -> None:
    pids = [env.stage(requested_at=f"2026-11-02T00:00:0{n}+00:00") for n in range(3)]
    assert env.decide(pids[0]).status_code == 200
    accepted = env.client.get(BASE, params={"status": "accepted"}).json()
    assert [i["proposal_id"] for i in accepted["items"]] == [pids[0]]
    last = accepted["items"][0]["last_decision"]
    assert (last["decision"], last["reviewer"], last["seq"], last["current"]) == ("accept", "김검토", 1, True)
    both = env.client.get(BASE, params=[("status", "draft"), ("status", "accepted"), ("size", "1"), ("page", "2")]).json()
    assert (both["total"], both["page"], both["size"], [i["proposal_id"] for i in both["items"]]) == (3, 2, 1, [pids[1]])


def test_list_last_decision_is_not_current_after_the_content_changed(env: Env) -> None:
    pid = env.stage()
    assert env.decide(pid).status_code == 200
    env.force(pid, edited={**nut_body(), "reason": "판단 뒤 수정"})
    item = env.client.get(BASE, params={"status": "accepted"}).json()["items"][0]
    assert item["last_decision"]["current"] is False  # J15: 지문이 달라 '이전 판단'


@pytest.mark.parametrize("params", [{"status": "unknown"}, {"page": "0"}, {"size": "0"}, {"size": "101"},
                                    {"page": "100001"}])
def test_list_rejects_bad_queries(env: Env, params: dict[str, str]) -> None:
    res = env.client.get(BASE, params=params)
    assert res.status_code == 422 and res.json()["error"]["code"] == "INVALID_REQUEST"


def test_list_size_limit_comes_from_settings(env: Env) -> None:
    narrow = env.with_review(max_page_size=2, default_page_size=1)
    assert narrow.client.get(BASE, params={"size": "3"}).status_code == 422
    assert narrow.client.get(BASE).json()["size"] == 1


# ---------------------------------------------------------------- A-34 그래프


def test_graph_returns_the_built_graph_with_decision_state(env: Env) -> None:
    pid = env.stage()
    res = env.client.get(f"{BASE}/{pid}/graph")
    assert res.status_code == 200, res.text
    view = ProposalGraphView.model_validate(res.json())
    assert view.content_digest == env.digest(pid) and view.proposal.proposal_id == pid
    assert view.review_no and view.nodes[0].id == "Class:HexNut" and view.basis.check_ok
    assert view.decision.model_dump() == {"enabled": True, "demo": False, "allowed": ["accept", "decline"],
                                          "blockers": [], "history": []}
    assert env.graphs.builds == [pid]


def test_graph_decision_state_follows_check_status_and_settings(env: Env) -> None:
    failing = env.with_services(proposal_graphs=FakeGraphBuilder(check_ok=False))
    pid = env.stage()
    decision = failing.client.get(f"{BASE}/{pid}/graph").json()["decision"]
    assert (decision["allowed"], decision["blockers"]) == (["decline"], ["basis_check_failed"])
    invalid = env.stage("invalid")
    decision = env.client.get(f"{BASE}/{invalid}/graph").json()["decision"]
    assert (decision["allowed"], decision["blockers"]) == ([], ["invalid_proposal"])
    off = env.with_review(web_decisions=False).client.get(f"{BASE}/{pid}/graph").json()["decision"]
    assert (off["enabled"], off["allowed"], off["blockers"]) == (False, [], ["web_decisions_disabled"])


def test_graph_history_is_latest_first_and_marks_previous_decisions(env: Env) -> None:
    pid = env.stage()
    assert env.decide(pid).status_code == 200
    assert env.decide(pid, "decline", "accepted", comment="보류").status_code == 200
    history = env.client.get(f"{BASE}/{pid}/graph").json()["decision"]["history"]
    assert [(h["seq"], h["decision"], h["current"]) for h in history] == [(2, "decline", True), (1, "accept", False)]
    limited = env.with_review(max_decisions_shown=1).client.get(f"{BASE}/{pid}/graph").json()["decision"]["history"]
    assert [h["seq"] for h in limited] == [2]


def test_graph_unknown_proposal_is_404(env: Env) -> None:
    res = env.client.get(f"{BASE}/{new_ulid()}/graph")
    assert res.status_code == 404 and res.json()["error"]["code"] == "PROPOSAL_NOT_FOUND"


@pytest.mark.parametrize("status", ["queued", "running", "failed"])
def test_graph_without_a_body_is_not_ready(env: Env, status: ProposalStatus) -> None:
    pid = env.stage(status)
    res = env.client.get(f"{BASE}/{pid}/graph")
    assert res.status_code == 409 and res.json()["error"]["code"] == "PROPOSAL_NOT_READY"
    assert res.json()["error"]["details"] == {"proposal_id": pid, "status": status}


META = VersionMeta(version="0.3.0", hash="h", current=True, applied_at=None, applied_by=None, git_commit="abc",
                   git_dirty=False, compiler_version="0", previous_version=None)


@pytest.mark.parametrize(("exc", "status", "code"), [
    (SnapshotUnreadable(META, "compiler_mismatch", "원문"), 409, "SNAPSHOT_UNREADABLE"),
    (OntologyVersionNotFound("현재 버전 없음"), 409, "ONTOLOGY_NOT_SYNCED"),
])
def test_graph_maps_snapshot_errors_to_409(env: Env, exc: Exception, status: int, code: str) -> None:
    broken = env.with_services(proposal_graphs=FakeGraphBuilder(raises=exc))
    res = broken.client.get(f"{BASE}/{broken.stage()}/graph")
    assert res.status_code == status and res.json()["error"]["code"] == code
    assert "원문" not in res.text  # 예외 원문은 로그에만(V7)


def test_graph_with_a_non_canonical_stored_body_is_409(env: Env) -> None:
    """빌더가 저장된 본문을 정규형으로 읽지 못하면 500이 아니라 409(저장된 데이터의 문제). B3-FIX-A R1부터 실제 빌더가 내는
    도메인 예외(ProposalBodyInvalid)로 본다."""
    broken = real_builder(env)
    pid = broken.stage(body={"classes": "x"})
    res = broken.client.get(f"{BASE}/{pid}/graph")
    assert res.status_code == 409 and res.json()["error"]["code"] == "PROPOSAL_BODY_INVALID"
    assert res.json()["error"]["details"]["errors"] >= 1
    assert broken.decide(pid).status_code == 409 and broken.rows() == 0


class _Version:
    def __init__(self, version: str) -> None:
        self.version = version

    def current_version(self) -> str:
        return self.version


def test_current_version_without_catalog_meta_is_not_synced(env: Env) -> None:
    """B3-FIX-A S4: 현재 버전은 있는데 카탈로그 메타·스냅샷이 없으면(sync가 끝나지 않은 상태) A-34·A-35 accept는 404
    ONTOLOGY_VERSION_NOT_FOUND가 아니라 409 ONTOLOGY_NOT_SYNCED다. A-34의 404는 PROPOSAL_NOT_FOUND뿐이다(4.2절)."""
    svc = env.api.services
    graphs = ProposalGraphService(source=_Version("9.9.9"), catalog=svc.ontology_versions.catalog,
                                  history=FileOntologyHistory(ONTOLOGY), settings=svc.settings)
    broken = env.with_services(proposal_graphs=graphs)
    pid = broken.stage()
    for res in (broken.client.get(f"{BASE}/{pid}/graph"), broken.decide(pid)):
        assert res.status_code == 409 and res.json()["error"]["code"] == "ONTOLOGY_NOT_SYNCED", res.text
    assert broken.rows() == 0


def test_contract_model_error_inside_the_builder_is_500_not_409(env: Env) -> None:
    """B3-FIX-A R1: 빌더 안에서 계약 모델을 만들다 난 ValidationError는 코드·계약 결함이다. 409 PROPOSAL_BODY_INVALID로
    가리지 않고 500으로 드러낸다(A-34·A-35 accept 모두)."""
    with pytest.raises(ValidationError) as caught:
        GraphNodeView.model_validate({"id": "Class:X"})
    broken = env.with_services(proposal_graphs=FakeGraphBuilder(raises=caught.value))
    pid = broken.stage()
    client = TestClient(broken.client.app, raise_server_exceptions=False)
    assert client.get(f"{BASE}/{pid}/graph").status_code == 500
    res = client.post(f"{BASE}/{pid}/decision", json={"reviewer": "김검토", "decision": "accept", "expected_status": "draft",
                                                      "expected_digest": broken.digest(pid), "comment": ""})
    assert res.status_code == 500 and broken.rows() == 0


def real_builder(env: Env) -> Env:
    """데모·운영과 같은 조립(context.proposal_graph_builder)의 실제 빌더. 기준은 ONTOLOGY 한 버전이다."""
    svc = env.api.services
    return env.with_services(proposal_graphs=proposal_graph_builder(svc.settings, svc.ontology_versions, svc.ctx,
                                                                    FileOntologyHistory(ONTOLOGY)))


@pytest.mark.parametrize("parents", [{"CycA": "CycB", "CycB": "CycA"}, {"SelfP": "SelfP"}], ids=["two", "self"])
def test_graph_of_an_invalid_parent_cycle_proposal_is_200(env: Env, parents: dict[str, str]) -> None:
    """B3-FIX-A D1: 클래스 부모 순환은 컴파일 오류(invalid)로 저장된다. 그 행의 A-34는 덮어 그리기 모드로 200이다(500 아님)."""
    nut = nut_body()
    klass = {k: v for k, v in nut["classes"][0].items() if k not in ("code", "parent")}
    body = {**nut, "classes": [{**klass, "code": c, "parent": p, "key_properties": []} for c, p in parents.items()],
            "constraints": [], "target_class": next(iter(parents))}
    real = real_builder(env)
    pid = real.stage("invalid", body=ProposalDraft.model_validate(body).model_dump(mode="json"))
    res = real.client.get(f"{BASE}/{pid}/graph")
    assert res.status_code == 200, res.text
    view = ProposalGraphView.model_validate(res.json())
    assert not view.basis.virtual_compiled and not view.basis.check_ok
    assert {f"Class:{c}" for c in parents} <= {n.id for n in view.nodes}
    assert (view.decision.allowed, view.decision.blockers) == ([], ["invalid_proposal"])


@pytest.mark.parametrize(("exc", "retry_after"), [
    (GraphBusy(2.5), "3"), (SnapshotBusy(4), "4"), (ServiceUnavailable("연결 끊김"), None),
])
def test_graph_busy_and_neo4j_outage_are_503_with_retry_after(env: Env, exc: Exception, retry_after: str | None) -> None:
    broken = env.with_services(proposal_graphs=FakeGraphBuilder(raises=exc))
    res = broken.client.get(f"{BASE}/{broken.stage()}/graph")
    expected = retry_after or str(int(-(-env.api.services.settings.ontology_versions.snapshot_wait_seconds // 1)))
    assert res.status_code == 503 and res.json()["error"]["code"] == "ONTOLOGY_BUSY"
    assert res.headers["Retry-After"] == expected


# ---------------------------------------------------------------- A-35 판단


def test_accept_then_decline_records_each_decision(env: Env) -> None:
    pid = env.stage()
    res = env.decide(pid, comment="좋음")
    assert res.status_code == 200, res.text
    result = ProposalDecisionResult.model_validate(res.json())
    assert (result.proposal.status, result.replayed, result.content_digest) == ("accepted", False, env.digest(pid))
    d = result.decision
    assert (d.seq, d.decision, d.from_status, d.to_status, d.reviewer, d.comment, d.basis_version, d.current) == (
        1, "accept", "draft", "accepted", "김검토", "좋음", "0.3.0", True)
    assert result.proposal.last_decision == d and env.graphs.builds == [pid]  # accept는 현재 기준으로 다시 판정한다
    res = env.decide(pid, "decline", "accepted", reviewer="이검토", comment="다시 보자")
    assert res.status_code == 200 and res.json()["proposal"]["status"] == "declined"
    assert res.json()["decision"]["seq"] == 2 and env.rows() == 2
    record = env.store.get(pid)
    assert record is not None and (record.decided_by, record.decision_reason) == (None, None)  # CLI 전용 열(J4)


def test_same_decision_twice_is_replayed_without_a_second_row(env: Env) -> None:
    pid = env.stage()
    digest = env.digest(pid)
    first = env.decide(pid, digest=digest)
    again = env.decide(pid, digest=digest)  # 화면이 아직 draft로 알고 다시 누름
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert again.json()["decision"] == first.json()["decision"] and env.rows() == 1


def test_expected_status_mismatch_is_409_with_current_values(env: Env) -> None:
    pid = env.stage()
    res = env.decide(pid, "decline", "accepted", comment="x")
    assert res.status_code == 409 and res.json()["error"]["code"] == "PROPOSAL_STATE_CHANGED"
    assert res.json()["error"]["details"] == {"status": "draft", "content_digest": env.digest(pid)}
    assert env.rows() == 0


def test_expected_digest_mismatch_after_revert_is_409(env: Env) -> None:
    """revert로 본문이 수정본인 draft가 된 뒤 옛 화면에서 accept(db R5)."""
    pid = env.stage()
    old = env.digest(pid)
    env.force(pid, edited={**nut_body(), "reason": "관리자 수정본"})
    res = env.decide(pid, digest=old)
    assert res.status_code == 409 and res.json()["error"]["details"]["content_digest"] == env.digest(pid)
    assert env.rows() == 0 and env.graphs.builds == []


def test_accept_refused_by_the_basis_check_is_409_with_blockers(env: Env) -> None:
    failing = env.with_services(proposal_graphs=FakeGraphBuilder(check_ok=False))
    pid = failing.stage()
    res = failing.decide(pid)
    assert res.status_code == 409 and res.json()["error"]["code"] == "DECISION_NOT_ALLOWED"
    assert res.json()["error"]["details"]["blockers"] == ["basis_check_failed"] and failing.rows() == 0
    assert failing.decide(pid, "decline", comment="검사 오류").status_code == 200  # decline은 기준과 무관


def test_accept_again_from_accepted_is_not_allowed(env: Env) -> None:
    pid = env.stage()
    assert env.decide(pid, reviewer="김검토").status_code == 200
    res = env.decide(pid, "accept", "accepted", reviewer="이검토")  # 다른 사람의 같은 판단은 반복이 아니다
    assert res.status_code == 409 and res.json()["error"]["details"]["blockers"] == ["status_not_decidable"]
    assert env.graphs.builds == [pid]  # 출발 상태가 아닌 accept는 그래프를 계산하지 않는다


def test_web_decisions_off_is_403(env: Env) -> None:
    off = env.with_review(web_decisions=False)
    pid = off.stage()
    res = off.decide(pid)
    assert res.status_code == 403 and res.json()["error"]["code"] == "WEB_DECISION_DISABLED" and off.rows() == 0


@pytest.mark.parametrize("change", [
    {"decision": "decline", "comment": "   "}, {"expected_digest": "0" * 64}, {"expected_digest": "v1:" + "0" * 63},
    {"expected_digest": "v1:" + "G" * 64}, {"expected_status": "invalid"}, {"reviewer": " "}, {"decision": "approve"},
])
def test_bad_decision_requests_are_422(env: Env, change: dict[str, str]) -> None:
    pid = env.stage()
    body = {"reviewer": "김검토", "decision": "accept", "expected_status": "draft", "expected_digest": env.digest(pid),
            "comment": "", **change}
    res = env.client.post(f"{BASE}/{pid}/decision", json=body)
    assert res.status_code == 422 and res.json()["error"]["code"] == "INVALID_REQUEST" and env.rows() == 0


def test_decision_needs_json_body(env: Env) -> None:
    pid = env.stage()
    res = env.client.post(f"{BASE}/{pid}/decision", content=b"reviewer=x", headers={"Content-Type": "text/plain"})
    assert res.status_code == 415 and env.rows() == 0


def test_unknown_proposal_decision_is_404(env: Env) -> None:
    res = env.client.post(f"{BASE}/{new_ulid()}/decision", json={
        "reviewer": "김", "decision": "accept", "expected_status": "draft", "expected_digest": "v1:" + "0" * 64})
    assert res.status_code == 404 and res.json()["error"]["code"] == "PROPOSAL_NOT_FOUND"


def test_decline_works_while_neo4j_is_down_and_does_not_build(env: Env) -> None:
    """decline은 기준 없이 판정하고 Neo4j를 부르지 않는다. basis_version은 이 프로세스의 마지막 그래프 기준, 없으면 null."""
    down = env.with_services(proposal_graphs=FakeGraphBuilder(raises=ServiceUnavailable("재시작 중")))
    pid = down.stage()
    res = down.decide(pid, "decline", comment="보류")
    assert res.status_code == 200 and res.json()["decision"]["basis_version"] is None
    assert down.graphs.builds == []
    accept = down.decide(down.stage())
    assert accept.status_code == 503 and accept.json()["error"]["code"] == "ONTOLOGY_BUSY" and down.rows() == 1


def test_decline_records_the_last_graph_basis(env: Env) -> None:
    pid = env.stage()
    assert env.client.get(f"{BASE}/{pid}/graph").status_code == 200
    res = env.decide(pid, "decline", comment="보류")
    assert res.json()["decision"]["basis_version"] == "0.3.0" and env.graphs.builds == [pid]


class ChangingStore:
    """decide 직전에 다른 쪽이 본문(revert)이나 상태(CLI reject·다른 판단)를 바꾸는 저장소 대역. 순서는 테스트가 정한다."""

    def __init__(self, inner: SqlProposalStore, before_decide: Any) -> None:
        self.inner = inner
        self._before = before_decide

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def decide(self, proposal_id: str, **kwargs: Any) -> Any:
        self._before(proposal_id)
        return self.inner.decide(proposal_id, **kwargs)


def _with_store(env: Env, before_decide: Any) -> Env:
    deps = dataclasses.replace(env.api.services.proposals, store=ChangingStore(env.store, before_decide))
    return env.with_services(proposals=deps)


def test_content_changed_between_check_and_write_is_409_and_writes_nothing(env: Env) -> None:
    """1단계 뒤·decide 앞에 본문이 바뀜(apply --edited 뒤 --revert): decide가 트랜잭션 안에서 지문을 다시 보고 롤백(db v2 R1)."""
    racing = _with_store(env, lambda pid: env.force(pid, edited={**nut_body(), "reason": "끼어든 수정"}))
    pid = racing.stage()
    res = racing.decide(pid)
    assert res.status_code == 409 and res.json()["error"]["code"] == "PROPOSAL_STATE_CHANGED"
    assert res.json()["error"]["details"]["content_digest"] == env.digest(pid)
    record = env.store.get(pid)
    assert record is not None and record.status == "draft" and env.rows() == 0


def test_cli_reject_first_makes_the_web_decision_409(env: Env) -> None:
    def reject(pid: str) -> None:
        assert env.store.transition(pid, from_={"draft"}, to="rejected", decided_by="admin", decision_reason="중복")

    racing = _with_store(env, reject)
    pid = racing.stage()
    res = racing.decide(pid)
    assert res.status_code == 409 and res.json()["error"]["details"]["status"] == "rejected" and env.rows() == 0


def test_losing_to_the_same_decision_is_replayed(env: Env) -> None:
    """같은 판단 둘이 동시에: 진 쪽은 다시 읽어 같은 판단이면 200 replayed, 행은 1."""
    def same_first(pid: str) -> None:
        assert env.store.decide(pid, decision="accept", expected="draft", reviewer="김검토", comment="",
                                expected_digest=env.digest(pid), basis_version="0.3.0") is not None

    racing = _with_store(env, same_first)
    pid = racing.stage()
    res = racing.decide(pid)
    assert res.status_code == 200 and res.json()["replayed"] is True and env.rows() == 1


def test_losing_to_the_opposite_decision_is_409(env: Env) -> None:
    def other_first(pid: str) -> None:
        assert env.store.decide(pid, decision="decline", expected="draft", reviewer="이검토", comment="아님",
                                expected_digest=env.digest(pid), basis_version=None) is not None

    racing = _with_store(env, other_first)
    pid = racing.stage()
    res = racing.decide(pid)
    assert res.status_code == 409 and res.json()["error"]["details"]["status"] == "declined" and env.rows() == 1


# ---------------------------------------------------------------- A-18·A-04의 마지막 판단


def test_proposal_view_carries_the_last_decision(env: Env) -> None:
    pid = env.stage()
    assert env.client.get(f"{BASE}/{pid}").json()["last_decision"] is None
    assert env.decide(pid, comment="좋음").status_code == 200
    view = OntologyProposalView.model_validate(env.client.get(f"{BASE}/{pid}").json())
    assert view.last_decision is not None and (view.last_decision.decision, view.last_decision.current) == ("accept", True)
    env.force(pid, status="draft")  # revert처럼 상태가 돌아가면 이전 판단이다(J15)
    view = OntologyProposalView.model_validate(env.client.get(f"{BASE}/{pid}").json())
    assert view.last_decision is not None and view.last_decision.current is False
