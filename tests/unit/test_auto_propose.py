"""온톨로지 제안 자동 요청(KAN-88, api/auto_propose.py·Runner.subscribe_review·followup.auto_request_allowed).

생성까지만 자동이다. 검토 건마다 처음 한 번, A-17과 같은 조건(검토 대기·추출 전·map_class 저신뢰)일 때만 넣는다.
테스트는 앱 수명 주기를 거치지 않으므로(서비스를 넣은 create_app) auto_propose.install을 직접 부른다.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from registry.api import auto_propose
from registry.api.app import create_app
from registry.api.deps import ApiServices
from registry.api.runner import Job
from registry.llm.gold_llm import GoldLLM
from registry.proposals import followup
from registry.proposals.records import GenerateFailed, proposal_key
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import ONTOLOGY, Api, ApiFactory, api_factory, settings
from tests.unit.test_api import GOLD, PROMPT_VERSION, Generate, propose, with_proposals

LOW_CONF = "spec_06_bolt_generic"  # 품명이 '볼트'뿐 → map_class 저신뢰, 추출 전에 검토 대기
CLEAN = "spec_01_hexbolt_clean"  # 저신뢰 없이 추출까지 간다


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def _auto_off(svc: ApiServices) -> ApiServices:
    conf = svc.settings
    proposal = conf.ontology_proposal.model_copy(update={"auto_request": False})
    return dataclasses.replace(svc, settings=conf.model_copy(update={"ontology_proposal": proposal}))


def auto_api(make: ApiFactory, stem: str, generate: Generate, *, enabled: bool = True,
             max_queue: int = 20) -> tuple[Api, SqlProposalStore]:
    api, store = with_proposals(make(GoldLLM.from_file(GOLD / f"{stem}.llm.json")), generate, max_queue=max_queue)
    svc = api.services if enabled else _auto_off(api.services)
    auto_propose.install(svc)
    return Api(client=TestClient(create_app(svc)), services=svc), store


def test_settings_turn_auto_request_on() -> None:
    assert settings().ontology_proposal.auto_request is True


def test_low_confidence_review_gets_a_proposal_without_the_button(make: ApiFactory) -> None:
    """처리 → 검토 대기 → 같은 run_pending 안에서 propose까지 돈다. 요청자는 AUTO_REQUESTER, 버튼은 꺼진다."""
    generate = Generate()
    api, store = auto_api(make, LOW_CONF, generate)
    draft = api.start(f"{LOW_CONF}.md")
    rid = draft["review_id"]
    assert draft["allowed_actions"] == ["set_class", "reject"]
    [row] = store.for_review(rid)
    assert (row.status, row.requested_by, row.request_count, row.review_round) == ("draft", followup.AUTO_REQUESTER, 1, 1)
    assert row.proposal_key == proposal_key(rid, 1, ONTOLOGY.current_version(), PROMPT_VERSION)  # A-17과 같은 키
    assert len(generate.calls) == 1
    assert draft["ontology_proposal"]["requested_by"] == followup.AUTO_REQUESTER
    assert draft["can_request_proposal"] is False and draft["document"]["proposal_state"] == "ready"
    assert api.ops.get_review_task(rid)["status"] == "in_review"  # type: ignore[index]  # 제안은 검토 건 상태를 바꾸지 않는다
    assert propose(api, rid).status_code == 200  # 버튼을 눌러도 같은 키의 기존 행(새 작업 없음)
    assert len(generate.calls) == 1


def test_review_that_was_extracted_gets_no_proposal(make: ApiFactory) -> None:
    generate = Generate()
    api, store = auto_api(make, CLEAN, generate)
    draft = api.start(f"{CLEAN}.md")
    assert store.for_review(draft["review_id"]) == [] and generate.calls == []
    assert draft["ontology_proposal"] is None


def test_auto_request_off_keeps_the_button_flow(make: ApiFactory) -> None:
    generate = Generate()
    api, store = auto_api(make, LOW_CONF, generate, enabled=False)
    draft = api.start(f"{LOW_CONF}.md")
    rid = draft["review_id"]
    assert store.for_review(rid) == [] and generate.calls == []
    assert draft["can_request_proposal"] is True
    assert auto_propose.request_auto_proposal(api.services, rid) is None  # 직접 불러도 설정이 막는다
    assert propose(api, rid).status_code == 202


def test_failed_auto_proposal_is_not_retried_automatically(make: ApiFactory) -> None:
    """검토 건마다 처음 한 번이다. 실패하면 버튼(A-17)만 다시 요청한다."""
    generate = Generate(GenerateFailed("llm_error", "x"))
    api, store = auto_api(make, LOW_CONF, generate)
    draft = api.start(f"{LOW_CONF}.md")
    rid = draft["review_id"]
    assert [r.status for r in store.for_review(rid)] == ["failed"]
    assert draft["can_request_proposal"] is True  # 실패한 키는 버튼으로 다시 요청할 수 있다
    assert auto_propose.request_auto_proposal(api.services, rid) is None
    assert api.run() == 0 and len(generate.calls) == 1


def test_queue_full_writes_nothing_and_leaves_the_button(make: ApiFactory) -> None:
    generate = Generate()
    api, store = auto_api(make, LOW_CONF, generate, enabled=False, max_queue=1)
    draft = api.start(f"{LOW_CONF}.md")
    rid = draft["review_id"]
    on = dataclasses.replace(api.services, settings=settings())  # 같은 실행기·저장소에 설정만 켠다(auto_request true)
    with api.services.runner.slot() as submit:  # 자리 하나를 다른 작업이 쥔다
        submit(Job("OTHER", "propose", proposal_id="P-OTHER"))
    assert auto_propose.request_auto_proposal(on, rid) is None
    assert store.for_review(rid) == []
    assert api.draft(rid)["can_request_proposal"] is True


def test_runner_calls_review_listener_only_for_pipeline_jobs_ending_in_review(make: ApiFactory,
                                                                              caplog: pytest.LogCaptureFixture) -> None:
    """듣는 함수의 예외는 로그만 남기고 실행을 멈추지 않는다. propose 작업 끝에는 부르지 않는다."""
    generate = Generate()
    api, _ = auto_api(make, LOW_CONF, generate)
    seen: list[str] = []

    def boom(review_id: str) -> None:
        seen.append(review_id)
        raise RuntimeError("듣는 함수 실패")

    api.services.runner.subscribe_review(boom)
    with caplog.at_level(logging.ERROR, logger="registry.api.runner"):
        draft = api.start(f"{LOW_CONF}.md")
    assert seen == [draft["review_id"]]  # start 한 번(뒤따른 propose 끝에는 부르지 않는다)
    assert any("검토 대기 알림 처리 실패" in r.message for r in caplog.records)
    assert len(generate.calls) == 1  # 앞서 건 자동 요청은 그대로 돌았다
