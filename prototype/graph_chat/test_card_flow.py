"""확인 카드 흐름(card_flow, LangGraph interrupt) 테스트. 사이트 없이 가짜로 바꿔 확인한다.

예전 CardStore 테스트(한 번만 꺼냄·없는 카드 거절)를 옮기고, 멈춤 전 쓰기 없음·시간 제한·실패 뒤 재사용 금지를 더했다.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import card_flow
import graph_chat_server as srv
import site_actions
import site_tools
from card_flow import CardFlow
from site_actions import Card
from test_chat_flow import Fakes, make_plan, result


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_card(card_id: str = "c1", action: str = "approve", created: float = 1000.0, **kw: Any) -> Card:
    return Card(card_id=card_id, action=action, review_id="01REVIEW", review_no="rv-0001", review_round=1, body={},
                needs=[], created=created, **kw)


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    """사이트 쓰기 호출을 적는다."""
    calls: list[tuple[str, Any]] = []
    monkeypatch.setattr(srv, "site_client", lambda: "client")

    def execute(client: Any, card: Card, reviewer: str, reject_reason: str | None) -> dict[str, Any]:
        calls.append(("execute", (card.card_id, reviewer, reject_reason)))
        return {"status": "done"}

    def execute_upload(client: Any, card: Card) -> dict[str, Any]:
        calls.append(("upload", card.file))
        return {"document": {"status": "in_review"}}

    monkeypatch.setattr(site_actions, "execute", execute)
    monkeypatch.setattr(site_actions, "execute_upload", execute_upload)
    monkeypatch.setattr(srv, "execute_out", lambda action, review_no, view: srv.ExecuteOut(ok=True, text=f"{action} 끝"))
    monkeypatch.setattr(srv, "upload_out", lambda action, out: srv.ExecuteOut(ok=True, text=f"{action} 끝"))
    return calls


def test_card_waits_at_interrupt_without_writing(site: list) -> None:
    flow = CardFlow(clock=Clock())
    flow.start(make_card())
    assert flow.waiting("c1") and site == []


def test_card_runs_once_with_button_values(site: list) -> None:
    flow = CardFlow(clock=Clock())
    flow.start(make_card("c1", "reject"))
    out = flow.resume("c1", "김검토", "NOT_PART")
    assert out.ok and out.text == "reject 끝" and not flow.waiting("c1")
    assert site == [("execute", ("c1", "김검토", "NOT_PART"))]
    with pytest.raises(site_tools.SiteToolRejected, match=card_flow.USED_TEXT):
        flow.resume("c1", "김검토", "NOT_PART")
    assert len(site) == 1


def test_unknown_card_is_rejected(site: list) -> None:
    with pytest.raises(site_tools.SiteToolRejected, match=card_flow.EXPIRED_TEXT):
        CardFlow(clock=Clock()).resume("unknown", "김검토", None)
    assert site == []


def test_expired_card_is_rejected_and_purged(site: list) -> None:
    clock = Clock()
    flow = CardFlow(ttl_seconds=60, clock=clock)
    flow.start(make_card("old", created=clock.now))
    clock.now += 60
    with pytest.raises(site_tools.SiteToolRejected, match=card_flow.EXPIRED_TEXT):
        flow.resume("old", "김검토", None)
    flow.start(make_card("new", created=clock.now))  # 새 카드를 만들 때 지난 thread를 지운다
    assert flow.graph.get_state(card_flow.thread("old")).values == {} and flow.waiting("new")
    assert site == []


def test_failed_run_is_an_outcome_and_card_is_not_reused(monkeypatch: pytest.MonkeyPatch, site: list) -> None:
    def conflict(*args: Any) -> dict[str, Any]:
        raise site_tools.SiteConflict("회차가 바뀌었습니다")

    monkeypatch.setattr(site_actions, "execute", conflict)
    flow = CardFlow(clock=Clock())
    flow.start(make_card())
    out = flow.resume("c1", "김검토", None)
    assert not out.ok and out.text == "실행하지 못했습니다: 회차가 바뀌었습니다"
    with pytest.raises(site_tools.SiteToolRejected, match=card_flow.USED_TEXT):
        flow.resume("c1", "김검토", None)


def test_upload_card_sends_kept_file(site: list) -> None:
    flow = CardFlow(clock=Clock())
    flow.start(make_card("u1", "upload", file=("a.md", b"\x00\xff")))
    assert flow.resume("u1", "", None).text == "upload 끝"
    assert site == [("upload", ("a.md", b"\x00\xff"))]


def test_execute_api_resumes_card(monkeypatch: pytest.MonkeyPatch, site: list) -> None:
    flow = CardFlow(clock=Clock())
    monkeypatch.setattr(srv, "card_flow", lambda: flow)
    flow.start(make_card())
    client = TestClient(srv.app)
    first = client.post("/execute", json={"card_id": "c1", "reviewer": "김검토"}).json()
    second = client.post("/execute", json={"card_id": "c1", "reviewer": "김검토"}).json()
    assert first["ok"] and first["text"] == "approve 끝"
    assert second == {**second, "ok": False, "text": f"실행하지 못했습니다: {card_flow.USED_TEXT}"}
    assert len(site) == 1


def test_question_card_starts_after_question_graph(monkeypatch: pytest.MonkeyPatch, site: list) -> None:
    """질문으로 만든 카드는 질문 그래프가 끝난 뒤 카드 흐름에서 멈춘다. 응답에는 카드 번호가 든 view만 간다."""
    flow = CardFlow(clock=Clock())
    monkeypatch.setattr(srv, "card_flow", lambda: flow)
    view = {"card_id": "c9", "review_no": "rv-0001", "file": "a.md", "label": "승인", "needs": [], "reasons": []}
    Fakes(monkeypatch, [make_plan("site_action", site_tool="approve")],
          [lambda: result(action_card=view, card=make_card("c9"), params={"tool": "approve", "args": {}})])
    out = srv.ask("rv-0001 승인해 줘")
    assert out.action_card == view and "card" not in out.model_dump()
    assert flow.waiting("c9") and site == []


def test_site_error_status_during_run_is_reported_as_site_error(monkeypatch: pytest.MonkeyPatch, site: list) -> None:
    import httpx

    def server_error(*args: Any) -> dict[str, Any]:
        request = httpx.Request("POST", "http://127.0.0.1:8002/api/v1/drafts/x/approve")
        raise httpx.HTTPStatusError("500", request=request, response=httpx.Response(500, request=request))

    monkeypatch.setattr(site_actions, "execute", server_error)
    flow = CardFlow(clock=Clock())
    flow.start(make_card())
    out = flow.resume("c1", "김검토", None)
    assert not out.ok and out.text == srv.SITE_ERROR_ANSWER.format(status=500)


def test_upload_card_api_returns_card_and_waits(monkeypatch: pytest.MonkeyPatch, site: list) -> None:
    """/upload-card는 LLM 없이 카드만 만든다. 11/08 사이트 안내 기능 뒤로 응답 조립이 500을 내던 것을 막는다."""
    flow = CardFlow(clock=Clock())
    monkeypatch.setattr(srv, "card_flow", lambda: flow)
    monkeypatch.setattr(srv, "upload_limits", lambda: site_actions.UploadLimits(max_bytes=1000, max_name_chars=100,
                                                                                max_archive_bytes=1000))
    response = TestClient(srv.app).post("/upload-card", files={"file": ("a.md", b"# spec")})
    assert response.status_code == 200
    view = response.json()["action_card"]
    assert view["card_id"] and flow.waiting(view["card_id"]) and site == []
