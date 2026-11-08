"""한 문서의 여러 후보에 대한 제안 자동 요청 중복 방지(CR-012, 11/09: api/auto_propose.py·proposals/dedupe.py·Runner.subscribe_proposal).

검토 건과 payload는 운영 DB에 직접 놓는다(그래프를 돌리지 않는다). 작업 순서는 동기 실행기(run_pending)와 호출 순서가 정하고
sleep·스레드는 없다. 판단 함수 자체의 표 테스트는 test_proposal_dedupe.py, 후보가 하나인 문서의 기존 흐름은 test_auto_propose.py가 본다.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from registry.api import auto_propose
from registry.api.app import create_app
from registry.api.runner import Job
from registry.api.views import proposal_key_of
from registry.contracts import CONTRACT_VERSION
from registry.ids import new_ulid
from registry.proposals import followup
from registry.proposals.digest import content_digest
from registry.proposals.records import GenerateFailed, GenerateResult, ProposalGenerator, ProposalRecord
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import Api, ApiFactory, api_factory
from tests.unit.test_api import propose, with_proposals

SOCKET = "소켓볼트"
NUT = "육각너트"


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


class KindGenerate:
    """검토 건마다 정해 둔 새 클래스 라벨(kinds)로 draft를 만드는 가짜 생성 함수. failing에 든 검토 건은 실패한다."""

    def __init__(self) -> None:
        self.kinds: dict[str, str] = {}
        self.failing: set[str] = set()
        self.calls: list[ProposalRecord] = []

    def __call__(self, proposal: ProposalRecord) -> GenerateResult:
        self.calls.append(proposal)
        if proposal.review_id in self.failing:
            raise GenerateFailed("llm_error", "x")
        label = self.kinds[proposal.review_id]
        draft = {"target_class": label, "reason": "r", "properties": [], "constraints": [], "concepts": [],
                 "classes": [{"code": label, "parent": "Fastener", "label_ko": label, "label_en": None, "definition": "d",
                              "terms": [], "key_properties": [], "distinguishing": [],
                              "quote": {"block_id": "b", "quote": label}}]}
        return GenerateResult(status="draft", draft=draft, check_result={"errors": [], "warnings": [], "impacts": []},
                              llm_output={}, new_codes=(f"Class:{label}",), target_class=label, trace_id=None)


def stage_doc(api: Api, kinds: Sequence[str], generate: KindGenerate | None = None) -> list[str]:
    """한 문서의 후보 검토 건들(후보 번호순)을 map_class 저신뢰로 검토 대기에 놓는다. kinds[i]는 i번째 후보의 종류 표기이고
    generate가 있으면 그 검토 건이 만들 새 클래스 라벨로 등록한다."""
    ops = api.ops
    doc_id = new_ulid()
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename="parts.csv", path="parts.csv",
                       sha256="0" * 64, size_bytes=1, supplier=None)
    multi = len(kinds) > 1
    review_ids: list[str] = []
    for no, kind in enumerate(kinds, start=1):
        review_id = new_ulid()
        ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id,
                               status="in_review")
        ops.update_review_task(review_id, candidate_no=no if multi else None,
                               candidate_block_ids=[f"b{no}"] if multi else None,
                               common_block_ids=["c0"] if multi else None)
        ops.record_payload(review_id, 1, {
            "contract_version": CONTRACT_VERSION, "review_round": 1, "allowed_actions": ["set_class", "reject"],
            "issues": [{"stage": "map_class", "code": "low_confidence"}],
            "blocks": [{"block_id": "c0", "kind": "paragraph", "text": f"{kind}과 {NUT} 견적서 머리글"},  # 공통 블록은 보지 않는다
                       {"block_id": f"b{no}", "kind": "table_row", "text": f"{kind} M8 x {no}0"}]})
        review_ids.append(review_id)
        if generate is not None:
            generate.kinds[review_id] = kind
    return review_ids


def auto_api(make: ApiFactory, generate: ProposalGenerator, *, enabled: bool = True) -> tuple[Api, SqlProposalStore]:
    api, store = with_proposals(make(), generate)
    conf = api.services.settings
    proposal = conf.ontology_proposal.model_copy(update={"auto_request": enabled})
    svc = dataclasses.replace(api.services, settings=conf.model_copy(update={"ontology_proposal": proposal}))
    auto_propose.install(svc)
    return Api(client=TestClient(create_app(svc)), services=svc), store


def statuses(store: SqlProposalStore, review_ids: Sequence[str]) -> list[list[str]]:
    return [[p.status for p in store.for_review(rid)] for rid in review_ids]


def finished(api: Api, review_id: str) -> None:
    """파이프라인 작업이 검토 대기로 끝난 것처럼 검토 대기 듣는 함수를 부른다(Runner._after가 부르는 것과 같다)."""
    for listener in api.services.runner._review_listeners:
        listener(review_id)


def first_try_left(api: Api, review_id: str) -> bool:
    """이 검토 건의 자동 요청이 처음 한 번을 쓰지 않았는가(제안이 없고 followup.auto_request_allowed가 참)."""
    task, payload = api.ops.get_review_task(review_id), api.ops.current_payload(review_id)
    assert task is not None and payload is not None
    *_, key = proposal_key_of(api.services.ctx, review_id, 1, api.services.proposal_prompt_version)
    return followup.auto_request_allowed(task, payload, api.services.proposals.store.for_review(review_id), key)


# ---------------------------------------------------------------- R1 미룸·R2 덮임


def test_candidates_wait_while_a_sibling_proposal_is_in_flight_and_do_not_use_up_their_first_try(make: ApiFactory) -> None:
    """① 같은 종류 둘 + 다른 종류 하나. 첫 후보의 제안이 queued인 동안 나머지는 요청하지 않고, 행도 만들지 않아 처음 한 번이 남는다."""
    api, store = auto_api(make, generate := KindGenerate())
    r1, r2, r3 = ids = stage_doc(api, [SOCKET, SOCKET, NUT], generate)
    finished(api, r1)
    assert statuses(store, ids) == [["queued"], [], []]  # 첫 후보만 요청했다 → 나머지는 미룸
    finished(api, r2)
    finished(api, r3)
    assert statuses(store, ids) == [["queued"], [], []]  # 진행 중(queued)인 동안 계속 미룬다
    assert first_try_left(api, r2) and first_try_left(api, r3)
    assert generate.calls == []


def test_deferral_is_retried_when_the_proposal_ends_and_a_covered_candidate_is_skipped(make: ApiFactory) -> None:
    """② 첫 제안이 draft로 끝난 뒤 같은 종류 후보는 덮여서 요청되지 않고, 다른 종류 후보는 요청된다."""
    api, store = auto_api(make, generate := KindGenerate())
    r1, r2, r3 = ids = stage_doc(api, [SOCKET, SOCKET, NUT], generate)
    for rid in ids:  # 파이프라인 작업 셋이 차례로 검토 대기로 끝났다
        finished(api, rid)
    assert api.run() == 2  # r1의 propose → (끝남 알림) → r3 요청 → r3의 propose
    assert statuses(store, ids) == [["draft"], [], ["draft"]]
    assert [c.review_id for c in generate.calls] == [r1, r3]  # LLM 호출은 종류 수만큼이다
    assert api.run() == 0
    assert first_try_left(api, r2)  # 덮여서 건너뛴 후보도 처음 한 번은 그대로다(덮는 제안이 거절되면 다시 시도할 수 있다)


def test_a_failed_first_proposal_does_not_cover_or_strand_the_others(make: ApiFactory) -> None:
    """실패한 제안은 덮지 않는다: 다음 후보가 이어서 요청된다(실패 한 번이 문서 전체를 막지 않는다)."""
    api, store = auto_api(make, generate := KindGenerate())
    r1, r2, r3 = ids = stage_doc(api, [SOCKET, SOCKET, NUT], generate)
    generate.failing = {r1}
    for rid in ids:
        finished(api, rid)
    api.run()
    # r2는 r1의 실패에 덮이지 않아 요청됐고, r3는 r2가 끝난 뒤 요청됐다(r2의 draft는 너트를 다루지 않는다)
    assert statuses(store, ids) == [["failed"], ["draft"], ["draft"]]
    assert [c.review_id for c in generate.calls] == [r1, r2, r3]


def test_a_declined_proposal_does_not_cover(make: ApiFactory) -> None:
    """거절된 제안은 덮지 않는다: 같은 종류 후보도 다시 요청된다."""
    api, store = auto_api(make, generate := KindGenerate())
    r1, r2 = ids = stage_doc(api, [SOCKET, SOCKET], generate)
    finished(api, r1)
    api.run()
    [first] = store.for_review(r1)
    found = store.state(first.proposal_id)
    assert found is not None and first.status == "draft"
    store.decide(first.proposal_id, decision="decline", expected="draft", reviewer="kim", comment="",
                 expected_digest=content_digest(found[0]), basis_version=None)
    finished(api, r2)
    api.run()
    assert statuses(store, ids) == [["declined"], ["draft"]]


# ---------------------------------------------------------------- 같은 동작이어야 하는 것


def test_single_candidate_document_is_requested_as_before(make: ApiFactory, caplog: pytest.LogCaptureFixture) -> None:
    """④ 후보가 하나인 문서는 판단이 아무 일도 하지 않는다: 바로 요청하고 미룸·건너뜀 로그도 없다."""
    api, store = auto_api(make, generate := KindGenerate())
    [rid] = stage_doc(api, [SOCKET], generate)
    with caplog.at_level(logging.DEBUG, logger="registry.api.auto_propose"):
        finished(api, rid)
    assert statuses(store, [rid]) == [["queued"]] and store.for_review(rid)[0].requested_by == followup.AUTO_REQUESTER
    assert api.run() == 1 and statuses(store, [rid]) == [["draft"]]
    assert not any("미룬다" in r.message or "건너뛴다" in r.message for r in caplog.records)


def test_manual_request_is_not_blocked_by_a_covering_or_running_sibling(make: ApiFactory) -> None:
    """⑤ 수동 요청(A-17)은 사람의 선택이다: 같은 문서의 제안이 진행 중이어도, 덮는 제안이 있어도 요청이 만들어진다."""
    api, store = auto_api(make, generate := KindGenerate())
    r1, r2, r3 = stage_doc(api, [SOCKET, SOCKET, SOCKET], generate)
    finished(api, r1)  # r1 queued
    assert propose(api, r2).status_code == 202  # 진행 중인 r1의 제안이 있어도
    api.run()
    assert statuses(store, [r1, r2]) == [["draft"], ["draft"]]
    assert [p.requested_by for p in store.for_review(r2)] == ["kim"]
    assert propose(api, r3).status_code == 202  # 덮는 제안이 있어도
    assert [p.requested_by for p in store.for_review(r3)] == ["kim"]


def test_auto_request_off_does_nothing(make: ApiFactory) -> None:
    """⑥ auto_request: false면 듣는 함수도 걸지 않고 어느 후보에도 제안이 없다."""
    api, store = auto_api(make, generate := KindGenerate(), enabled=False)
    ids = stage_doc(api, [SOCKET, SOCKET, NUT], generate)
    assert api.services.runner._review_listeners == [] and api.services.runner._proposal_listeners == []
    for rid in ids:
        assert auto_propose.request_auto_proposal(api.services, rid) is None
    assert api.run() == 0 and statuses(store, ids) == [[], [], []] and generate.calls == []


# ---------------------------------------------------------------- 로그와 실행기 알림


def test_skip_is_logged_without_proposal_text(make: ApiFactory, caplog: pytest.LogCaptureFixture) -> None:
    """건너뜀은 로그로 남기되 제안 문장(라벨)은 남기지 않는다(원칙 16). 검토 건 id와 제안 id만 있다."""
    api, store = auto_api(make, generate := KindGenerate())
    r1, r2 = ids = stage_doc(api, [SOCKET, SOCKET], generate)
    finished(api, r1)
    with caplog.at_level(logging.INFO, logger="registry.api.auto_propose"):
        api.run()  # r1의 제안이 끝나면 제안 알림이 r2를 다시 보고 덮였다고 건너뛴다
    [skip] = [r for r in caplog.records if "건너뛴다" in r.getMessage()]
    [first] = store.for_review(r1)
    assert r2 in skip.getMessage() and first.proposal_id in skip.getMessage() and SOCKET not in skip.getMessage()
    assert statuses(store, ids) == [["draft"], []]


def test_runner_calls_proposal_listener_for_propose_jobs_only(make: ApiFactory, caplog: pytest.LogCaptureFixture) -> None:
    """제안 작업이 끝나면(결과와 무관하게) 부르고, 듣는 함수의 예외는 로그만 남기고 실행을 멈추지 않는다."""
    api, store = auto_api(make, KindGenerate(), enabled=False)
    [rid] = stage_doc(api, [SOCKET])
    seen: list[str] = []

    def boom(review_id: str) -> None:
        seen.append(review_id)
        raise RuntimeError("듣는 함수 실패")

    api.services.runner.subscribe_proposal(boom)
    api.services.runner.subscribe_review(lambda review_id: seen.append(f"review:{review_id}"))
    with api.services.runner.slot() as submit:
        record, created = store.request(proposal_id=new_ulid(), proposal_key="k", review_id=rid, doc_id="d",
                                        review_round=1, base_version="0.3.0", prompt_version="1", requested_by="kim")
        assert created
        submit(Job(rid, "propose", proposal_id=record.proposal_id))
    with caplog.at_level(logging.ERROR, logger="registry.api.runner"):
        assert api.run() == 1
    assert seen == [rid]  # 검토 대기 듣는 함수는 부르지 않는다
    assert any("제안 작업 끝 알림 처리 실패" in r.getMessage() for r in caplog.records)
