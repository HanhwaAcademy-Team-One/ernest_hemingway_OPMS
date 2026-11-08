"""확인 카드의 흐름을 LangGraph로 둔다. 카드 하나가 그래프 실행(thread) 하나이고 thread_id는 card_id다.

    START → confirm(interrupt: 사람이 버튼을 누를 때까지 멈춤) → run(사이트 API 실행) → END

본 파이프라인의 검토 단계(review)처럼 사람의 결정을 interrupt()로 기다린다. 지키는 약속은 예전 CardStore와 같다.
- interrupt 앞에는 부수 효과가 없다. 카드를 만들 때(사이트 읽기)는 그래프 밖에서 하고, 쓰기는 run에서만 한다.
- 한 번만 실행한다. 버튼을 두 번 눌러도 두 번째는 실행하지 않는다(잠금 안에서 카드를 꺼낸다).
- 시간이 지난 카드(CARD_TTL_SECONDS)는 실행하지 않는다. 새 카드를 만들 때 지난 thread를 지운다.
- 실행이 실패해도 결과(ok=False)를 상태에 남기고 끝낸다. 실패하면 카드를 다시 쓰지 않고 새로 만들게 한다.
- 체크포인터는 메모리(InMemorySaver)다. 예전처럼 서버를 다시 띄우면 카드가 사라진다. 새 DB 파일을 만들지 않는다.

질문 그래프(chat_graph)의 노드 안에서 이 그래프를 시작하지 않는다. 노드 안에서 부른 그래프는 하위 그래프로 저장돼
버튼(/execute)에서 이어 갈 수 없다. 카드는 질문 그래프가 끝난 뒤(chat_graph.ask)와 업로드 카드 API에서 시작한다.
"""

from __future__ import annotations

import dataclasses
import logging
import threading
import time
from typing import Any, Callable, TypedDict

import httpx
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

import graph_chat_server as srv
import site_actions
import site_tools
from site_actions import Card

log = logging.getLogger("graph_chat")

# 체크포인트에서 되살려도 되는 타입. 이 밖의 사용자 정의 타입은 상태에 넣지 않는다
ALLOWED_TYPES = [("site_actions", "Card"), ("graph_chat_server", "ExecuteOut")]
EXPIRED_TEXT = "카드가 없거나 시간이 지났습니다. 다시 요청해 주세요"
USED_TEXT = "이미 실행한 카드입니다"


class CardState(TypedDict, total=False):
    card: Card
    decision: dict[str, Any]  # 버튼을 누를 때 화면이 보낸 검토자·반려 사유. 카드 내용은 서버에 둔 것만 쓴다
    outcome: Any  # graph_chat_server.ExecuteOut. 그 모듈이 이 모듈을 늦게 가져오므로 타입은 적지 않는다


def confirm_node(state: CardState) -> dict[str, Any]:
    """사람이 버튼을 누를 때까지 멈춘다. 화면에 보일 카드 내용은 /ask 응답(action_card)으로 이미 보냈다."""
    card = state["card"]
    decision = interrupt({"card_id": card.card_id, "action": card.action, "review_no": card.review_no})
    return {"decision": decision}


def run_node(state: CardState) -> dict[str, Any]:
    """사이트 API를 부른다. 오류는 결과로 남긴다(예외로 멈춘 thread는 다시 이어 실행될 수 있다)."""
    card, decision = state["card"], state["decision"]
    if card.file is not None:  # 체크포인트를 거치면 튜플이 리스트로 돌아온다. Card 선언대로 (이름, 내용)으로 되돌린다
        card = dataclasses.replace(card, file=tuple(card.file))
    try:
        client = srv.site_client()
        if card.action in site_actions.UPLOADS:
            return {"outcome": srv.upload_out(card.action, site_actions.execute_upload(client, card))}
        view = site_actions.execute(client, card, decision["reviewer"], decision["reject_reason"])
        return {"outcome": srv.execute_out(card.action, card.review_no, view)}
    except (site_tools.SiteToolRejected, site_tools.SiteConflict, site_tools.SiteNotFound) as exc:
        return {"outcome": srv.ExecuteOut(ok=False, text=f"실행하지 못했습니다: {exc}")}
    except httpx.HTTPError as exc:
        log.warning("실행 실패: %s", exc)
        return {"outcome": srv.ExecuteOut(ok=False, text=srv.SITE_DOWN_ANSWER.format(url=site_tools.SITE_API_URL))}


def build_graph(checkpointer: InMemorySaver) -> CompiledStateGraph:
    graph = StateGraph(CardState)
    graph.add_node("confirm", confirm_node)
    graph.add_node("run", run_node)
    graph.add_edge(START, "confirm")
    graph.add_edge("confirm", "run")
    graph.add_edge("run", END)
    return graph.compile(checkpointer=checkpointer)


def thread(card_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": card_id}, "run_name": "graph_chat_card", "tags": ["graph-chat", "card"]}


class CardFlow:
    """카드 thread를 시작하고, 버튼이 오면 한 번만 이어 실행한다. 이 프로세스 메모리에만 있다(실험)."""

    def __init__(self, ttl_seconds: float = site_actions.CARD_TTL_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.saver = InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_TYPES))
        self.graph = build_graph(self.saver)
        self._ttl, self._clock = ttl_seconds, clock
        self._lock = threading.Lock()
        self._created: dict[str, float] = {}  # 지우지 않은 thread(기다리는 카드와 실행한 카드)
        self._waiting: set[str] = set()  # 버튼을 기다리는 카드

    def start(self, card: Card) -> None:
        """카드를 confirm에서 멈춰 둔다. 쓰기는 하지 않는다."""
        self._purge()
        self.graph.invoke({"card": card}, thread(card.card_id))
        with self._lock:
            self._created[card.card_id] = card.created
            self._waiting.add(card.card_id)

    def resume(self, card_id: str, reviewer: str, reject_reason: str | None) -> Any:
        """버튼을 누르면 온다. 카드를 꺼내는 것은 잠금 안에서 해 같은 카드를 두 번 실행하지 않는다."""
        with self._lock:
            created = self._created.get(card_id)
            if created is None or self._clock() - created >= self._ttl:
                raise site_tools.SiteToolRejected(EXPIRED_TEXT)
            if card_id not in self._waiting:
                raise site_tools.SiteToolRejected(USED_TEXT)
            self._waiting.discard(card_id)
        final = self.graph.invoke(Command(resume={"reviewer": reviewer, "reject_reason": reject_reason}), thread(card_id))
        return final["outcome"]

    def waiting(self, card_id: str) -> bool:
        """버튼을 기다리는 카드인지. 그래프 상태로 본다(테스트와 확인용)."""
        return bool(self.graph.get_state(thread(card_id)).interrupts)

    def _purge(self) -> None:
        with self._lock:
            now = self._clock()
            expired = [k for k, created in self._created.items() if now - created >= self._ttl]
            for k in expired:
                self._created.pop(k)
                self._waiting.discard(k)
        for k in expired:
            self.saver.delete_thread(k)
