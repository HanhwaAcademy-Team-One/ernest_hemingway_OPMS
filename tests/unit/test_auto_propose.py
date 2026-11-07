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

from registry.api import app as app_module
from registry.api import auto_propose
from registry.api.app import create_app
from registry.api.deps import ApiServices
from registry.api.runner import Job, Runner
from registry.config import load_settings
from registry.context import build_backend
from registry.llm.gold_llm import GoldLLM
from registry.proposals import followup
from registry.proposals.records import GenerateFailed, GenerateResult, proposal_key
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import ONTOLOGY, Api, ApiFactory, api_factory, settings
from tests.conftest import TEST_ENV
from tests.unit.test_api import GOLD, NUT_RESULT, PROMPT_VERSION, Generate, propose, with_proposals

LOW_CONF = "spec_06_bolt_generic"  # 품명이 '볼트'뿐 → map_class 저신뢰, 추출 전에 검토 대기
CLEAN = "spec_01_hexbolt_clean"  # 저신뢰 없이 추출까지 간다


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def _with_auto(svc: ApiServices, enabled: bool) -> ApiServices:
    conf = svc.settings
    proposal = conf.ontology_proposal.model_copy(update={"auto_request": enabled})
    return dataclasses.replace(svc, settings=conf.model_copy(update={"ontology_proposal": proposal}))


def auto_api(make: ApiFactory, stem: str, generate: Generate, *, enabled: bool = True,
             max_queue: int = 20) -> tuple[Api, SqlProposalStore]:
    api, store = with_proposals(make(GoldLLM.from_file(GOLD / f"{stem}.llm.json")), generate, max_queue=max_queue)
    svc = _with_auto(api.services, enabled)  # settings.yaml 기본값(false)과 무관하게 테스트가 정한다
    auto_propose.install(svc)
    return Api(client=TestClient(create_app(svc)), services=svc), store


def test_settings_turn_auto_request_on_by_default() -> None:
    """KAN-88 후속: KAN-103이 제안 품질을 고쳤고 자동 시도 실패는 화면에 보이지 않으므로 기본은 켜짐이다
    (11/05 PR #15 리뷰 뒤에는 꺼짐이었다). 아래 테스트들은 설정과 무관하게 켜고 끄며 흐름을 본다."""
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


# 더할 게 없는 문서에서 LLM이 target_class null로 답한 결과(검사 오류 empty → invalid)
EMPTY_RESULT = GenerateResult(
    status="invalid",
    draft={"target_class": None, "reason": "", "evidence": [], "classes": [], "properties": [], "constraints": [],
           "concepts": []},
    check_result={"errors": [{"code": "empty", "target": None, "message": "target_class가 null이다(제안 없음)"}],
                  "warnings": [], "impacts": []},
    llm_output={"raw": "원본"}, new_codes=(), target_class=None, trace_id=None)


@pytest.mark.parametrize("result", [GenerateFailed("llm_error", "x"), EMPTY_RESULT], ids=["failed", "invalid"])
def test_auto_failure_looks_like_no_proposal_until_the_button(make: ApiFactory, result: GenerateResult | Exception) -> None:
    """KAN-88: 자동 시도가 실패하면 검토 화면·목록 배지·관리자 웹 목록은 제안이 없는 것처럼 보이고 버튼이 켜진다.
    버튼으로 다시 요청한 뒤의 실패는 지금처럼 보이고, 또 다시 요청할 수 있다."""
    generate = Generate(result)
    api, store = auto_api(make, LOW_CONF, generate)
    draft = api.start(f"{LOW_CONF}.md")
    rid = draft["review_id"]
    [row] = store.for_review(rid)
    status = row.status
    assert row.last_requested_by == followup.AUTO_REQUESTER and len(generate.calls) == 1
    assert draft["ontology_proposal"] is None and draft["document"]["proposal_state"] is None
    assert draft["can_request_proposal"] is True
    assert api.client.get("/api/v1/ontology-proposals").json()["total"] == 0  # 관리자 웹 목록(A-33)에도 없다

    assert propose(api, rid).status_code == 202  # 같은 키의 행을 다시 큐에 넣는다
    api.run()
    after = api.draft(rid)
    assert len(generate.calls) == 2 and [r.proposal_id for r in store.for_review(rid)] == [row.proposal_id]
    assert after["ontology_proposal"]["status"] == status and after["document"]["proposal_state"] == status
    assert after["ontology_proposal"]["request_count"] == 2
    assert after["can_request_proposal"] is True  # 또 다시 요청할 수 있다


def test_auto_success_after_the_button_retry_shows_the_proposal(make: ApiFactory) -> None:
    generate = Generate(EMPTY_RESULT)
    api, _ = auto_api(make, LOW_CONF, generate)
    rid = api.start(f"{LOW_CONF}.md")["review_id"]
    generate.result = NUT_RESULT
    assert propose(api, rid).status_code == 202
    api.run()
    after = api.draft(rid)
    assert after["ontology_proposal"]["status"] == "draft" and after["can_request_proposal"] is False


def test_queue_full_writes_nothing_and_leaves_the_button(make: ApiFactory) -> None:
    generate = Generate()
    api, store = auto_api(make, LOW_CONF, generate, enabled=False, max_queue=1)
    draft = api.start(f"{LOW_CONF}.md")
    rid = draft["review_id"]
    on = _with_auto(api.services, True)  # 같은 실행기·저장소에 설정만 켠다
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


def test_lifespan_installs_auto_request_before_the_runner_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    """PR #15 리뷰 1: 수명 주기는 실행기를 시작하기 전에 자동 요청을 건다. 시작하자마자 회수된 작업이 검토 대기로 끝나도
    듣는 함수가 이미 있고(재시작 시나리오, test_runner_durable의 settled 알림), 작업 스레드가 도는 동안 목록이 바뀌지 않는다."""
    base = load_settings(environ={**TEST_ENV, "REGISTRY_BACKEND": "gold"}, dotenv_path=None)
    on = base.ontology_proposal.model_copy(update={"auto_request": True})
    conf = base.model_copy(update={"ontology_proposal": on})
    backend = build_backend(conf)
    events: list[str] = []
    real_install, real_start = auto_propose.install, Runner.start

    def install(svc: ApiServices) -> None:
        events.append("install")
        real_install(svc)

    def start(runner: Runner) -> None:
        events.append(f"start(listeners={len(runner._review_listeners)})")
        real_start(runner)

    monkeypatch.setattr(auto_propose, "install", install)
    monkeypatch.setattr(Runner, "start", start)
    monkeypatch.setattr(app_module, "get_settings", lambda: conf)
    monkeypatch.setattr(app_module, "build_backend", lambda _settings, **_kw: backend)
    with TestClient(app_module.create_app()) as client:
        assert client.get("/api/health").status_code == 200
    assert events == ["install", "start(listeners=1)"]
