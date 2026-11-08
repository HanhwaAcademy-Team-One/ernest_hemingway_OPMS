"""모델 고르기 단위 테스트. LLM·Neo4j 없이 목록·표시 이름·목록 밖 모델 거절을 확인한다."""

from fastapi.testclient import TestClient

import graph_chat_server
from graph_chat_server import CHAT_DEFAULT_MODEL, app, model_choices, model_label


def test_default_model_comes_first_once() -> None:
    choices = model_choices()
    assert choices[0] == CHAT_DEFAULT_MODEL
    assert len(choices) == len(set(choices))


def test_model_label() -> None:
    assert model_label("openai:gpt-6.1-terra") == "Terra"
    assert model_label("openai:gpt-6-luna") == "Luna"


def test_unknown_model_is_rejected_before_llm(monkeypatch) -> None:
    called: list[str] = []
    monkeypatch.setattr(graph_chat_server, "ask", lambda *a: called.append("ask"))
    response = TestClient(app).post("/ask", json={"question": "M8 볼트", "model": "openai:gpt-expensive"})
    assert response.status_code == 422 and not called
