"""웹 '처리 중' 진입의 조건부 전이(CR-008 P10·P18, U3)와 CLI resume·retry와의 상호 배제.

동기 실행기라 작업은 api.run()을 부를 때만 돈다. 다른 요청·CLI가 '먼저 이긴' 순간은 운영 DB 메서드를 감싸 검사와 전이 사이에
끼워 넣거나(동시 요청 흉내), CLI 그래프의 노드 안에서 웹 요청을 보내 정한다(sleep·스레드 타이밍 없음).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from registry import cli, service
from registry.config import PROJECT_ROOT
from registry.context import RegistryContext
from registry.graph import NODES, build_graph
from registry.llm.gold_llm import GoldLLM
from tests.api_util import Api, ApiFactory, api_factory

GOLD = PROJECT_ROOT / "data" / "gold"
SPEC = "spec_01_hexbolt_clean"


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    return make(GoldLLM.from_file(GOLD / f"{SPEC}.llm.json"))


def code(res: Any) -> str:
    return res.json()["error"]["code"]


def round_of(draft: dict[str, Any]) -> dict[str, Any]:
    return {"reviewer": "kim", "review_round": draft["review_round"]}


def status_of(api: Api, review_id: str) -> str:
    task = api.ops.get_review_task(review_id)
    assert task is not None
    return task["status"]


def other_side_wins_first(api: Api, monkeypatch: pytest.MonkeyPatch, method: str, review_id: str,
                          from_: str) -> None:
    """운영 DB 메서드 method가 불리기 직전에 다른 요청·프로세스가 from_ → processing 전이를 먼저 이긴 것으로 만든다."""
    real = getattr(api.ops, method)

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        assert api.ops.transition_review_task(review_id, from_={from_}, to="processing")  # type: ignore[arg-type]
        return real(*args, **kwargs)

    monkeypatch.setattr(api.ops, method, wrapped)


# ---------------------------------------------------------------- A-02


def test_process_loser_is_409_with_current_status_and_releases_the_slot(api: Api,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    doc = api.upload(f"{SPEC}.md").json()
    real = api.ops.tasks_of_doc

    def read_then_lose(doc_id: str) -> Any:
        tasks = real(doc_id)  # 이 요청은 uploaded를 읽었다
        api.ops.transition_review_task(doc["review_id"], from_={"uploaded"}, to="processing")  # 다른 요청이 먼저 이김
        return tasks

    monkeypatch.setattr(api.ops, "tasks_of_doc", read_then_lose)
    res = api.process(doc["doc_id"])
    assert res.status_code == 409 and code(res) == "INVALID_STATE"
    assert res.json()["error"]["details"] == {"status": "processing"}  # 다시 읽은 값
    assert api.services.runner.pending == 0 and api.run() == 0  # 자리를 돌려줬고 작업은 없다


def test_process_failed_claims_and_queues_a_retry(make: ApiFactory) -> None:
    calls = {"n": 0}

    def flaky_dedupe(state: dict[str, Any], runtime: Any) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("일부러 실패")
        return NODES["dedupe"](state, runtime)

    api = make(GoldLLM.from_file(GOLD / f"{SPEC}.llm.json"), node_overrides={"dedupe": flaky_dedupe})
    doc = api.upload(f"{SPEC}.md").json()
    assert api.process(doc["doc_id"]).status_code == 202
    api.run()
    assert status_of(api, doc["review_id"]) == "failed"
    res = api.process(doc["doc_id"])
    assert res.status_code == 202 and res.json()["status"] == "processing"
    task = api.ops.get_review_task(doc["review_id"])
    assert task is not None and task["failed_reason"] is None
    assert api.run() == 1 and status_of(api, doc["review_id"]) == "in_review"


def test_process_after_failure_before_the_first_checkpoint_starts_over(make: ApiFactory,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """처리 시작이 그래프의 첫 체크포인트 전에 일시 오류로 실패했다(이을 thread가 없다). 오류가 지나간 뒤의 다시 처리(A-02)는
    처음부터 처리해 검토 대기로 간다."""
    api = make(GoldLLM.from_file(GOLD / f"{SPEC}.llm.json"))
    ontology = api.services.ctx.ontology
    assert ontology is not None
    real = ontology.current_version
    calls = {"n": 0}

    def flaky() -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("온톨로지 원천 일시 장애")
        return real()

    monkeypatch.setattr(ontology, "current_version", flaky)
    doc = api.upload(f"{SPEC}.md").json()
    assert api.process(doc["doc_id"]).status_code == 202
    api.run()
    assert status_of(api, doc["review_id"]) == "failed"
    assert api.process(doc["doc_id"]).status_code == 202
    assert api.run() == 1 and status_of(api, doc["review_id"]) == "in_review"
    assert api.draft(doc["review_id"])["review_round"] == 1


# ---------------------------------------------------------------- 재개(A-06·A-07·A-12·A-13)


def test_resume_loser_when_cli_entered_first_is_409_without_action(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    other_side_wins_first(api, monkeypatch, "create_action", rid, "in_review")
    res = api.post(rid, "approve", **round_of(draft))
    assert res.status_code == 409 and code(res) == "INVALID_STATE"
    assert res.json()["error"]["details"] == {"status": "processing"}
    assert api.ops.get_action(f"{rid}-r{draft['review_round']}") is None  # api_action 행 없음
    assert api.services.runner.pending == 0


def test_resume_wins_and_moves_to_processing_with_the_action(api: Api) -> None:
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    res = api.post(rid, "reject", **round_of(draft), reject_reason="OTHER")
    assert res.status_code == 202 and status_of(api, rid) == "processing"
    assert api.services.runner.pending == 1
    api.run()
    assert status_of(api, rid) == "rejected"


def test_resume_after_concurrent_other_kind_is_409(api: Api,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """검사(같은 action_id 없음)와 쓰기 사이에 같은 라운드의 작업이 먼저 생겼다(다른 요청)."""
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    action_id = f"{rid}-r{draft['review_round']}"
    real = api.ops.create_action

    def other_request_first(kind: str) -> Any:
        def wrapped(**kwargs: Any) -> Any:
            real(**{**kwargs, "kind": kind})
            return real(**kwargs)
        return wrapped

    monkeypatch.setattr(api.ops, "create_action", other_request_first("reject"))
    other = api.post(rid, "approve", **round_of(draft))
    assert other.status_code == 409 and code(other) == "ACTION_EXISTS"
    assert other.json()["error"]["details"] == {"action_id": action_id, "kind": "reject"}
    assert api.services.runner.pending == 0


def test_resume_lost_claim_but_same_action_exists_is_200(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """전이에 졌는데(ReviewBusy) 그 사이 같은 action_id·같은 종류의 작업이 생겼으면 그 작업을 200으로(P18)."""
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    real = api.ops.create_action
    first: list[Any] = []

    def winner_then_us(**kwargs: Any) -> Any:
        if not first:
            first.append(real(**kwargs))  # 다른 요청이 이겨 작업과 processing을 함께 썼다
            raise service.ReviewBusy(rid, "processing")  # 우리 쪽 트랜잭션은 그보다 먼저 확인해 전이에 졌다
        return real(**kwargs)

    monkeypatch.setattr(api.ops, "create_action", winner_then_us)
    res = api.post(rid, "approve", **round_of(draft))
    assert res.status_code == 200 and res.json()["action_id"] == first[0][0]["action_id"]
    assert api.services.runner.pending == 0  # 우리 요청은 작업을 넣지 않는다


def test_apply_without_drafts_keeps_in_review(api: Api) -> None:
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    res = api.post(rid, "apply", **round_of(draft))
    assert res.status_code == 409 and code(res) == "NO_PENDING_EDITS"
    assert status_of(api, rid) == "in_review"  # 전이는 작업 행과 한 트랜잭션이라 함께 롤백됐다
    assert api.ops.get_action(f"{rid}-r{draft['review_round']}") is None and api.services.runner.pending == 0


def test_apply_loser_keeps_the_drafts(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    saved = api.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": {"material": "SUS316"}})
    assert saved.status_code == 200, saved.text
    other_side_wins_first(api, monkeypatch, "take_draft_edits_into_action", rid, "in_review")
    res = api.post(rid, "apply", **round_of(draft))
    assert res.status_code == 409 and code(res) == "INVALID_STATE"
    assert set(api.ops.list_draft_edits(rid)) == {"material"}


# ---------------------------------------------------------------- CLI resume과 웹 재개의 순서


def use_cli(api: Api, monkeypatch: pytest.MonkeyPatch, overrides: dict[str, Any] | None = None) -> CliRunner:
    """CLI의 _pipeline을 웹과 같은 운영 DB·체크포인터를 쓰는 그래프로 바꾼다(다른 프로세스의 CLI 흉내)."""
    with api.services.runner.open_graph() as shared:
        checkpointer = shared.checkpointer
    graph = build_graph(overrides).compile(checkpointer=checkpointer)

    @contextmanager
    def pipeline() -> Iterator[tuple[service.Graph, RegistryContext]]:
        yield graph, api.services.ctx

    monkeypatch.setattr(cli, "_pipeline", pipeline)
    return CliRunner()


def test_cli_resume_first_then_web_approve_is_409(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    web: list[Any] = []

    def reserve_while_web_asks(state: dict[str, Any], runtime: Any) -> dict[str, Any]:
        web.append(api.post(rid, "approve", **round_of(draft)))  # CLI가 전이를 이겨 그래프를 도는 중
        return NODES["reserve_part_no"](state, runtime)

    runner = use_cli(api, monkeypatch, {"reserve_part_no": reserve_while_web_asks})
    result = runner.invoke(cli.app, ["resume", rid, "--action", "approve"])
    assert result.exit_code == 0, result.output
    assert len(web) == 1 and web[0].status_code == 409 and code(web[0]) == "INVALID_STATE"
    assert web[0].json()["error"]["details"] == {"status": "processing"}
    assert api.ops.get_action(f"{rid}-r{draft['review_round']}") is None and api.services.runner.pending == 0
    assert status_of(api, rid) == "registered"


def test_web_approve_first_then_cli_resume_exits_1(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    queued = api.post(rid, "approve", **round_of(draft))
    assert queued.status_code == 202 and status_of(api, rid) == "processing"  # 작업은 대기열에(아직 돌지 않음)
    runner = use_cli(api, monkeypatch)
    result = runner.invoke(cli.app, ["resume", rid, "--action", "reject", "--reject-reason", "OTHER"])
    assert result.exit_code == 1 and "processing" in result.output
    assert status_of(api, rid) == "processing" and api.ops.list_review_actions(rid) == []
    api.run()
    assert api.action(queued.json()["action_id"])["result"]["review_status"] == "registered"


def test_web_resume_while_the_cli_graph_has_not_paused_yet_is_409(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI resume이 직전 라운드를 결정했고(웹 api_action 없음) 그 그래프가 다음 라운드의 stage_review로 in_review를 쓴 뒤
    아직 interrupt에서 멈추지 않았다(이번 라운드 payload 기록 전). 화면이 본 직전 라운드로 온 웹 재개는 진입하지 못한다(CR-008 I1):
    409 INVALID_STATE, 작업 없음. CLI 그래프는 다음 라운드에서 멈춘다."""
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    web: list[Any] = []
    calls = {"n": 0}

    def review_while_web_asks(state: dict[str, Any], runtime: Any) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 2:  # 다음 라운드의 review 노드, interrupt 앞
            web.append(api.post(rid, "approve", **round_of(draft)))
        return NODES["review"](state, runtime)

    runner = use_cli(api, monkeypatch, {"review": review_while_web_asks})
    result = runner.invoke(cli.app, ["resume", rid, "--action", "recheck"])
    assert result.exit_code == 0, result.output
    assert len(web) == 1 and web[0].status_code == 409 and code(web[0]) == "INVALID_STATE"
    assert api.services.runner.pending == 0 and api.run() == 0
    assert status_of(api, rid) == "in_review" and api.draft(rid)["review_round"] == draft["review_round"] + 1


def test_web_resume_that_wins_the_claim_after_another_side_decided_the_round_backs_out(
        api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """검사(그래프가 이 라운드에서 멈춤)와 진입 사이에 다른 쪽(CLI)이 이 라운드를 재개해 결정을 남기고 다음 라운드의 in_review까지
    썼다. 진입을 이겨도 작업을 넣지 않고 되돌린다(409 INVALID_STATE, 검토 건 in_review, 진행 중 작업 없음)."""
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    rnd = draft["review_round"]
    real = api.ops.create_action

    def other_side_decides_first(**kwargs: Any) -> Any:
        api.ops.record_review_action(action_id=f"{rid}-r{rnd}", review_id=rid, review_round=rnd, reviewer="cli",
                                     action="recheck", payload={"action": "recheck", "reviewer": "cli"})
        return real(**kwargs)

    monkeypatch.setattr(api.ops, "create_action", other_side_decides_first)
    res = api.post(rid, "approve", **round_of(draft))
    assert res.status_code == 409 and code(res) == "INVALID_STATE"
    assert status_of(api, rid) == "in_review"
    assert api.services.runner.pending == 0 and api.run() == 0
    action = api.ops.get_action(f"{rid}-r{rnd}")
    assert action is None or action["status"] not in ("queued", "running")


# ---------------------------------------------------------------- 진입 뒤 넣기 실패(B2-FIX R2, CR-008 U3 위험)


class _BrokenPut:
    """자리는 잡히지만 넣기(put)가 실패하는 대기열(실행기 Runner._queue 자리에 끼운다)."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner

    @contextmanager
    def slot(self) -> Iterator[Any]:
        with self.inner.slot():
            def put(job: Any) -> None:
                raise OSError("대기열 넣기 실패")
            yield put

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def break_put(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api.services.runner, "_queue", _BrokenPut(api.services.runner._queue))


def test_process_put_failure_reverts_the_claim(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    doc = api.upload(f"{SPEC}.md").json()
    break_put(api, monkeypatch)
    with pytest.raises(OSError, match="대기열 넣기 실패"):
        api.process(doc["doc_id"])
    assert status_of(api, doc["review_id"]) == "uploaded"  # 작업 없는 processing을 남기지 않는다
    monkeypatch.undo()
    assert api.services.runner.pending == 0 and api.run() == 0


def test_retry_put_failure_restores_failed_with_its_reason(make: ApiFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    api = make(GoldLLM.from_file(GOLD / f"{SPEC}.llm.json"))
    doc = api.upload(f"{SPEC}.md").json()
    api.ops.update_review_task(doc["review_id"], status="failed", failed_reason="ValueError: 이전 실패")
    break_put(api, monkeypatch)
    with pytest.raises(OSError):
        api.process(doc["doc_id"])
    task = api.ops.get_review_task(doc["review_id"])
    assert task is not None and (task["status"], task["failed_reason"]) == ("failed", "ValueError: 이전 실패")


def test_resume_put_failure_reverts_the_claim_and_fails_the_action(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    break_put(api, monkeypatch)
    with pytest.raises(OSError):
        api.post(rid, "approve", **round_of(draft))
    assert status_of(api, rid) == "in_review"
    action = api.ops.get_action(f"{rid}-r{draft['review_round']}")
    assert action is not None and action["status"] == "failed" and "대기열 넣기 실패" in (action["error"] or "")
    monkeypatch.undo()
    assert api.services.runner.pending == 0


# ---------------------------------------------------------------- 저장분 확인과 작업 행 사이의 저장(B2-FIX)


@pytest.mark.parametrize("kind", ["approve", "recheck"])
def test_edits_saved_between_check_and_create_are_409_pending_edits(api: Api, monkeypatch: pytest.MonkeyPatch,
                                                                    kind: str) -> None:
    """바깥 검사(list_draft_edits)는 저장분 없음을 봤고, 작업 행을 만들기 직전에 다른 요청의 저장(A-05)이 커밋됐다."""
    draft = api.start(f"{SPEC}.md")
    rid = draft["review_id"]
    real = api.ops.create_action

    def save_first(**kwargs: Any) -> Any:
        api.ops.save_draft_edits(rid, draft["review_round"], {"material": "SUS316"}, "lee")
        return real(**kwargs)

    monkeypatch.setattr(api.ops, "create_action", save_first)
    res = api.post(rid, kind, **round_of(draft))
    assert res.status_code == 409 and code(res) == "PENDING_EDITS"
    assert res.json()["error"]["details"] == {"prop_keys": ["material"]}
    assert status_of(api, rid) == "in_review"  # 전이도 함께 롤백됐다
    assert api.ops.get_action(f"{rid}-r{draft['review_round']}") is None and api.services.runner.pending == 0
    assert set(api.ops.list_draft_edits(rid)) == {"material"}
