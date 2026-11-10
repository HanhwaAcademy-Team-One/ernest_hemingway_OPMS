"""A-38 챗봇 질문 API(PRD-chatbot 9절): 정상 200, 503 CHAT_DISABLED, 429 CHAT_BUSY + Retry-After, 제한 시간 200(outcome=error),
422, 413, Host·Origin·Content-Type 검사. 서비스는 duck-typed 가짜(ask, timeout_out)로 꽂는다(LLM·Docker·네트워크 없음).

실행기 순서는 threading.Event로 정한다(sleep 없음). 제한 시간 시험의 일은 풀어 주기 전에는 끝나지 않는다.
"""

from __future__ import annotations

import dataclasses
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from registry import context
from registry.api import app as app_module
from registry.api.app import create_app
from registry.api.body_limit import compile_limits, limit_for
from registry.api.chat_source import ApiChatReadSource
from registry.api.deps import ApiServices
from registry.api.guards import body_routes, route_body_kind
from registry.api.runner import Runner
from registry.chat import factory as factory_module
from registry.chat import llm as chat_llm_module
from registry.chat import skills as skills_module
from registry.chat.demo_llm import DemoChatLLM
from registry.chat.factory import build_chat_service
from registry.chat.executor import THREAD_NAME_PREFIX, ChatExecutor
from registry.chat.service import ChatService
from registry.chat.settings import ChatExecutorSettings, ChatSettings, load_chat_settings
from registry.chat.skills.registry import SkillRegistry
from registry.config import PROJECT_ROOT, Settings, load_settings
from registry.context import build_backend
from registry.contract_examples import chat_out_error, chat_out_found
from registry.contracts import ApiError, ChatAskIn, ChatAskOut
from registry.llm.gold_llm import GoldLLM
from tests.api_util import Api, ApiFactory, api_factory
from tests.conftest import TEST_ENV

ASK = "/api/v1/chat/ask"
WAIT = 10.0
QUESTION = {"question": "검토 대기 중인 건이 몇 건이야?"}


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    return make()


class FakeChat:
    """ChatService의 duck-typed 가짜: ask와 timeout_out만 있다. 받은 요청과 돈 스레드를 기록한다."""

    def __init__(self, out: dict[str, Any] | None = None, *, gate: threading.Event | None = None) -> None:
        self.out = ChatAskOut.model_validate(out or chat_out_found())
        self.timeout = ChatAskOut.model_validate(chat_out_error())
        self.asked: list[ChatAskIn] = []
        self.timeout_asked: list[ChatAskIn] = []
        self.threads: list[str] = []
        self.started = threading.Event()
        self.gate = gate  # 주면 풀어 줄 때까지 ask가 끝나지 않는다

    def ask(self, body: ChatAskIn) -> ChatAskOut:
        self.asked.append(body)
        self.threads.append(threading.current_thread().name)
        self.started.set()
        if self.gate is not None:
            assert self.gate.wait(WAIT)
        return self.out

    def timeout_out(self, body: ChatAskIn) -> ChatAskOut:
        self.timeout_asked.append(body)
        return self.timeout


def executor_of(*, concurrency: int = 2, queue: int = 1, timeout: float = 30.0, inline: bool = False) -> ChatExecutor:
    return ChatExecutor(ChatExecutorSettings(max_concurrency=concurrency, queue_size=queue,
                                             question_timeout_seconds=timeout), inline=inline)


@dataclasses.dataclass
class Wired:
    client: TestClient
    services: ApiServices
    chat: FakeChat | None
    executor: ChatExecutor | None


@pytest.fixture
def wire(api: Api) -> Iterator[Any]:
    """기존 ApiFactory 서비스에 챗봇 두 필드만 더한 앱(기본값이라 나머지는 그대로다)."""
    opened: list[ChatExecutor] = []

    def build(chat: FakeChat | None, executor: ChatExecutor | None) -> Wired:
        if executor is not None:
            opened.append(executor)
        svc = dataclasses.replace(api.services, chat=chat, chat_executor=executor)  # type: ignore[arg-type]
        return Wired(TestClient(create_app(svc)), svc, chat, executor)

    yield build
    for executor in opened:
        executor.close(wait=False)


def code(res: Response) -> str:
    return ApiError.model_validate(res.json()).error.code


# ---------------------------------------------------------------- 정상


def test_ask_returns_the_contract_model_from_a_pool_thread(wire: Any) -> None:
    chat = FakeChat()
    app = wire(chat, executor_of())
    res = app.client.post(ASK, json=QUESTION)
    assert res.status_code == 200, res.text
    assert ChatAskOut.model_validate(res.json()) == chat.out  # 응답은 계약 모델 그대로다
    assert chat.asked == [ChatAskIn.model_validate(QUESTION)]
    assert chat.threads[0].startswith(THREAD_NAME_PREFIX)  # 요청 스레드가 아니라 챗봇 전용 풀에서 돈다
    assert app.services.runner.pending == 0  # 파이프라인 실행기를 쓰지 않는다


def test_ask_passes_the_follow_up_history(wire: Any) -> None:
    from registry.contract_examples import chat_ask_follow_up

    chat = FakeChat()
    res = wire(chat, executor_of(inline=True)).client.post(ASK, json=chat_ask_follow_up())
    assert res.status_code == 200
    assert chat.asked[0].history[0].skill_ids == ["review_queue"]


def test_ask_works_with_an_inline_executor(wire: Any) -> None:
    chat = FakeChat()
    res = wire(chat, executor_of(inline=True)).client.post(ASK, json=QUESTION)
    assert res.status_code == 200 and len(chat.asked) == 1
    assert not chat.threads[0].startswith(THREAD_NAME_PREFIX)


def test_openapi_declares_the_route_with_its_error_responses(api: Api) -> None:
    operation = api.client.get("/openapi.json").json()["paths"][ASK]["post"]
    assert operation["summary"] == "A-38 챗봇 질문"
    assert {"200", "413", "422", "429", "503"} <= set(operation["responses"])
    assert route_body_kind("POST", ASK, body_routes(api.client.app.routes)) == "json"  # type: ignore[attr-defined]


# ---------------------------------------------------------------- 503 CHAT_DISABLED


def test_503_when_the_chat_service_is_not_wired(api: Api) -> None:
    res = api.client.post(ASK, json=QUESTION)  # ApiFactory 기본 서비스: chat=None
    assert res.status_code == 503 and code(res) == "CHAT_DISABLED"
    assert res.json()["error"]["message"] == "챗봇을 사용할 수 없습니다"


def test_503_when_the_executor_is_missing_or_closed(wire: Any) -> None:
    chat = FakeChat()
    assert wire(chat, None).client.post(ASK, json=QUESTION).status_code == 503
    closed = executor_of()
    closed.close()
    res = wire(chat, closed).client.post(ASK, json=QUESTION)
    assert res.status_code == 503 and code(res) == "CHAT_DISABLED"
    assert chat.asked == []


# ---------------------------------------------------------------- 429 CHAT_BUSY


def test_429_with_retry_after_when_the_queue_is_full(wire: Any) -> None:
    release = threading.Event()
    chat = FakeChat(gate=release)
    executor = executor_of(concurrency=1, queue=0, timeout=7.2)
    app = wire(chat, executor)
    running = executor.submit(lambda: chat.ask(ChatAskIn.model_validate(QUESTION)))  # 유일한 스레드를 막는다
    assert chat.started.wait(WAIT)
    res = app.client.post(ASK, json=QUESTION)
    assert res.status_code == 429 and code(res) == "CHAT_BUSY"
    assert res.headers["retry-after"] == "8"  # 질문 제한 시간(7.2초)의 올림
    assert res.json()["error"]["details"] == {"retry_after_seconds": 8}
    assert len(chat.asked) == 1  # 거절된 질문은 서비스에 닿지 않았다
    release.set()
    assert running.result(WAIT) == chat.out


# ---------------------------------------------------------------- 제한 시간


def test_timeout_is_200_with_the_service_timeout_answer(wire: Any) -> None:
    release = threading.Event()
    chat = FakeChat(gate=release)  # 풀어 주기 전에는 끝나지 않는다: 제한 시간이 반드시 먼저 지난다
    app = wire(chat, executor_of(concurrency=1, queue=0, timeout=0.05))
    res = app.client.post(ASK, json=QUESTION)
    assert res.status_code == 200, res.text
    out = ChatAskOut.model_validate(res.json())
    assert out == chat.timeout and out.outcome == "error"
    assert chat.timeout_asked == [ChatAskIn.model_validate(QUESTION)]
    release.set()


# ---------------------------------------------------------------- 입력 검증 422, 본문 상한 413


@pytest.mark.parametrize("body", [
    {}, {"question": ""}, {"question": "가" * 301}, {"question": 5},
    {"question": "q", "unknown": 1},
    {"question": "q", "history": [{"question": "a"}] * 4},
    {"question": "q", "history": [{"question": "a", "skill_ids": ["x"] * 6}]},
    {"question": "q", "history": [{"question": "a", "references": [{"kind": "nope", "value": "1"}]}]},
    {"question": "q", "context": {"screen": "admin", "id": "x"}},
    {"question": "q", "context": {"screen": "review", "id": "doc-0003"}},
    {"question": "q", "context": {"screen": "part", "id": "A" * 65}},
    {"question": "q", "context": {"screen": "review", "id": "rv-0003", "label": "x"}},
], ids=["빈 본문", "빈 질문", "301자", "숫자 질문", "모르는 필드", "이어 묻기 4턴", "스킬 6개", "모르는 참조 종류",
        "모르는 화면 종류", "화면과 맞지 않는 id", "긴 id", "컨텍스트의 모르는 필드"])
def test_invalid_input_is_422_and_never_reaches_the_service(wire: Any, body: dict[str, Any]) -> None:
    chat = FakeChat()
    res = wire(chat, executor_of()).client.post(ASK, json=body)
    assert res.status_code == 422 and code(res) == "INVALID_REQUEST"
    assert chat.asked == []


def test_context_reaches_the_service_as_a_validated_model(wire: Any) -> None:
    """화면 컨텍스트(KAN-130)는 계약 모델로 검증돼 서비스에 닿는다. 없는 요청은 context가 None이다."""
    chat = FakeChat()
    app = wire(chat, executor_of(inline=True))
    body = {"question": "지금 보는 건이 왜 반려야?", "context": {"screen": "review", "id": "01JBX3K7Q2M4V8N6R1T5Y9W0ZC"}}
    assert app.client.post(ASK, json=body).status_code == 200
    assert app.client.post(ASK, json=QUESTION).status_code == 200
    first, second = chat.asked
    assert first.context is not None and (first.context.screen, first.context.id) == ("review", "01JBX3K7Q2M4V8N6R1T5Y9W0ZC")
    assert second.context is None


def ask_limit(api: Api) -> int:
    return limit_for("POST", ASK, *compile_limits(api.services.settings.api.body_limit))


def test_oversized_body_is_413_declared_and_chunked(api: Api, wire: Any) -> None:
    chat = FakeChat()
    app = wire(chat, executor_of())
    body = json.dumps({"question": "a" * ask_limit(api)}).encode()
    declared = app.client.post(ASK, content=body, headers={"content-type": "application/json"})
    assert declared.status_code == 413 and code(declared) == "REQUEST_TOO_LARGE"
    assert declared.json()["error"]["details"] == {"max_bytes": ask_limit(api)}

    def stream() -> Iterator[bytes]:
        for i in range(0, len(body), 4096):  # Content-Length 없이 청크로
            yield body[i:i + 4096]

    chunked = app.client.post(ASK, content=stream(), headers={"content-type": "application/json"})
    assert chunked.status_code == 413 and code(chunked) == "REQUEST_TOO_LARGE"
    assert chat.asked == []


# ---------------------------------------------------------------- Host·Origin·Content-Type 검사(BUG-006)


def test_guards_apply_to_the_chat_post(wire: Any) -> None:
    chat = FakeChat()
    client = wire(chat, executor_of()).client
    wrong_type = client.post(ASK, content=json.dumps(QUESTION), headers={"content-type": "text/plain"})
    assert wrong_type.status_code == 415 and code(wrong_type) == "UNSUPPORTED_MEDIA_TYPE"
    foreign = client.post(ASK, json=QUESTION, headers={"origin": "https://evil.example"})
    assert foreign.status_code == 403 and code(foreign) == "FORBIDDEN_ORIGIN"
    bad_host = client.post(ASK, json=QUESTION, headers={"host": "evil.example"})
    assert bad_host.status_code == 400 and code(bad_host) == "INVALID_HOST"
    assert chat.asked == []  # 거부된 요청은 앱에 닿지 않았다
    same_origin = client.post(ASK, json=QUESTION, headers={"origin": "http://testserver"})
    assert same_origin.status_code == 200 and len(chat.asked) == 1


def test_get_is_not_allowed(wire: Any) -> None:
    assert wire(FakeChat(), executor_of()).client.get(ASK).status_code == 405


# ---------------------------------------------------------------- 조립(context.Backend·build_backend·app 수명 주기, PRD-chatbot 9절)

GOLD_ENV = {**TEST_ENV, "REGISTRY_BACKEND": "gold"}


def gold_settings() -> Settings:
    return load_settings(environ=GOLD_ENV, dotenv_path=None)


def disabled(conf: ChatSettings) -> ChatSettings:
    return conf.model_copy(update={"enabled": False})


def test_existing_services_have_no_chat_by_default(api: Api) -> None:
    """기존 ApiServices 생성부는 챗봇 두 필드를 모른다: 기본값 None이다."""
    assert api.services.chat is None and api.services.chat_executor is None


def test_demo_backend_gets_the_demo_chat_llm_and_settings() -> None:
    backend = build_backend(gold_settings())
    try:
        assert isinstance(backend.chat_llm, DemoChatLLM)
        assert backend.chat_settings is not None and backend.chat_settings.enabled
    finally:
        backend.close()


def test_production_backend_builds_the_chat_model_only_for_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """운영 분기: server=True일 때만 get_chat_llm(chat_settings). CLI(server=False)는 챗봇 모델을 만들지 않는다."""
    sentinel = object()
    seen: list[ChatSettings] = []

    def fake_llm(conf: ChatSettings) -> object:
        seen.append(conf)
        return sentinel

    monkeypatch.setattr(chat_llm_module, "get_chat_llm", fake_llm)
    prod = load_settings(environ=TEST_ENV, dotenv_path=None)
    assert context._chat_parts(prod, server=False) == {}
    parts = context._chat_parts(prod, server=True)
    assert parts["chat_llm"] is sentinel and parts["chat_settings"] is seen[0]
    assert isinstance(context._chat_parts(gold_settings(), server=False)["chat_llm"], DemoChatLLM)  # 데모는 server와 상관없다


def test_disabled_setting_builds_no_chat_model(monkeypatch: pytest.MonkeyPatch) -> None:
    real = load_chat_settings(environ={})
    monkeypatch.setattr(context, "load_chat_settings", lambda environ=None: disabled(real))
    monkeypatch.setattr(chat_llm_module, "get_chat_llm", lambda conf: pytest.fail("끄면 모델을 만들지 않는다"))
    for conf, server in ((gold_settings(), False), (load_settings(environ=TEST_ENV, dotenv_path=None), True)):
        parts = context._chat_parts(conf, server=server)
        assert "chat_llm" not in parts and parts["chat_settings"].enabled is False


class Events:
    def __init__(self) -> None:
        self.order: list[str] = []


@pytest.fixture
def lifespan(monkeypatch: pytest.MonkeyPatch) -> Iterator[Events]:
    """수명 주기 시험의 공통 준비: 데모 설정, 스킬 구현과 무관한 빈 등록부, 닫는 순서 기록."""
    events = Events()
    monkeypatch.setattr(app_module, "get_settings", gold_settings)
    monkeypatch.setattr(factory_module, "default_registry", SkillRegistry)  # 스킬 구현(S)에 묶이지 않는다
    real_executor_close, real_runner_close = ChatExecutor.close, Runner.close

    def executor_close(self: ChatExecutor, *, wait: bool = True) -> None:
        events.order.append("chat_executor")
        real_executor_close(self, wait=wait)

    def runner_close(self: Runner) -> None:
        events.order.append("runner")
        real_runner_close(self)

    monkeypatch.setattr(ChatExecutor, "close", executor_close)
    monkeypatch.setattr(Runner, "close", runner_close)
    yield events


def test_lifespan_builds_the_chat_service_and_closes_the_executor_before_the_runner(lifespan: Events) -> None:
    with TestClient(app_module.create_app()) as client:
        svc = client.app.state.services  # type: ignore[attr-defined]
        assert isinstance(svc.chat, ChatService) and isinstance(svc.chat_executor, ChatExecutor)
        assert isinstance(svc.chat.source, ApiChatReadSource) and isinstance(svc.chat.llm, DemoChatLLM)
        res = client.post(ASK, json={"question": "오늘 날씨 어때?"})  # 데모 계획표: 범위 밖 → 코드 문장
        assert res.status_code == 200, res.text
        out = ChatAskOut.model_validate(res.json())
        assert out.outcome == "unsupported" and out.skill_ids == []
        assert out.environment == svc.chat.settings.environment
    assert lifespan.order == ["chat_executor", "runner"]  # 종료 때 실행기를 Runner보다 먼저 닫는다


def test_lifespan_skips_the_chat_when_the_setting_is_off(lifespan: Events, monkeypatch: pytest.MonkeyPatch) -> None:
    real = load_chat_settings(environ={})
    monkeypatch.setattr(context, "load_chat_settings", lambda environ=None: disabled(real))
    with TestClient(app_module.create_app()) as client:
        svc = client.app.state.services  # type: ignore[attr-defined]
        assert svc.chat is None and svc.chat_executor is None
        res = client.post(ASK, json=QUESTION)
        assert res.status_code == 503 and code(res) == "CHAT_DISABLED"
    assert lifespan.order == ["runner"]


def test_lifespan_does_not_build_when_services_are_injected(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(factory_module, "build_chat_service", lambda **_: pytest.fail("주입된 서비스에는 만들지 않는다"))
    with TestClient(app_module.create_app(api.services)) as client:
        assert client.post(ASK, json=QUESTION).status_code == 503
    assert api.services.chat is None


def test_lifespan_failure_to_build_the_service_stops_the_start(lifespan: Events, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(**_: object) -> object:
        raise RuntimeError("조립 실패")

    monkeypatch.setattr(factory_module, "build_chat_service", broken)
    with pytest.raises(RuntimeError, match="조립 실패"):
        with TestClient(app_module.create_app()):
            pass
    assert lifespan.order == []  # 아직 실행기를 만들지 않았고 Runner도 시작 전이다


@pytest.mark.skipif(not hasattr(skills_module, "build_default_registry"), reason="스킬 구현(S)이 아직 없다")
def test_demo_backend_answers_a_real_question_with_the_default_skills(monkeypatch: pytest.MonkeyPatch) -> None:
    """V·S 모듈이 모두 있을 때만: 데모 백엔드 조립 전체(기본 스킬 21개 + DemoChatLLM + 읽기 통로)가 실제 질문에 계약 응답을 낸다."""
    monkeypatch.setattr(app_module, "get_settings", gold_settings)
    with TestClient(app_module.create_app()) as client:
        res = client.post(ASK, json={"question": "검토 대기 중인 건이 몇 건이야?"})
        assert res.status_code == 200, res.text
        out = ChatAskOut.model_validate(res.json())
        assert out.skill_ids == ["review_queue"] and out.outcome in ("found", "empty")


@pytest.fixture
def reviewed(make: ApiFactory) -> tuple[Api, dict[str, Any]]:
    api = make(GoldLLM.from_file(PROJECT_ROOT / "data" / "gold" / "spec_03_bom_sts.llm.json"))
    return api, api.start("spec_03_bom_sts.txt")


@pytest.mark.parametrize("question, screen, with_review_id", [
    ("메인 페이지로 이동해줘", "upload", False),
    ("검토 대기 화면 열어줘", "review_queue", False),
    ("{review_no} 열어줘", "review", True),
    ("rv-9999 열어줘", None, False),
])
def test_real_service_opens_a_screen_directly_with_open_screen(
        reviewed: tuple[Api, dict[str, Any]], wire: Any, question: str, screen: str | None, with_review_id: bool) -> None:
    """이동 요청은 open_screen이 만든 링크 하나로 바로 이동한다(navigate). 상세 화면은 존재를 확인하고 ULID로 잇는다. 없으면 이동하지 않는다."""
    api, draft = reviewed
    conf = load_chat_settings(environ={})
    chat = build_chat_service(source=ApiChatReadSource(api.services), llm=DemoChatLLM(), settings=conf)
    app = wire(chat, ChatExecutor(conf.executor))
    res = app.client.post(ASK, json={"question": question.format(review_no=draft["review_no"])})
    assert res.status_code == 200, res.text
    out = ChatAskOut.model_validate(res.json())
    assert out.skill_ids == ["open_screen"]
    if screen is None:
        assert out.outcome == "empty" and out.navigate is None and out.links == []
        return
    assert out.outcome == "found" and out.navigate is not None and out.navigate.screen == screen
    assert out.links == [link for link in out.links if link.target == out.navigate] and len(out.links) == 1
    assert out.navigate.id == (draft["review_id"] if with_review_id else None)  # 표시 번호가 아니라 ULID
    assert out.answer.endswith("\n\n해당 화면으로 이동할게요.") and "아래 버튼" not in out.answer


@pytest.mark.parametrize("question, skill_id", [
    ("검토 대기 중인 건이 몇 건이야?", "review_queue"),
    ("{review_no} 검토 건 승인할 수 있어?", "review_detail"),
    ("P-00000000001 부품 상세 알려줘", "part_detail"),
    ("온톨로지 버전 이력 알려줘", "ontology_versions"),
    ("업로드한 문서 목록 보여줘", "documents"),
])
def test_real_service_reads_server_values_through_the_api_source(
        reviewed: tuple[Api, dict[str, Any]], wire: Any, question: str, skill_id: str) -> None:
    """실제 ChatService(기본 스킬 21개 + DemoChatLLM) + ApiChatReadSource + 실행기를 A-38로 끝까지 부른다. 값은 서버 값 그대로다."""
    api, draft = reviewed
    conf = load_chat_settings(environ={})
    chat = build_chat_service(source=ApiChatReadSource(api.services), llm=DemoChatLLM(), settings=conf)
    app = wire(chat, ChatExecutor(conf.executor))
    res = app.client.post(ASK, json={"question": question.format(review_no=draft["review_no"])})
    assert res.status_code == 200, res.text
    out = ChatAskOut.model_validate(res.json())
    assert out.skill_ids == [skill_id] and out.outcome == "found", out.answer
    assert out.links and out.sources and out.facts  # 서버 값(facts)과 출처, 존재를 확인한 화면 링크
    if skill_id == "review_detail":  # 승인 가능 여부·차단 사유는 서버가 계산한 값 그대로다(챗봇이 다시 판단하지 않는다)
        facts = {f.label: f.value.value for f in out.facts}
        assert draft["approve_blockers"] and facts["승인 가능 여부"] == "아니오"
        assert facts["승인 차단 사유 수"] == len(draft["approve_blockers"])
        blockers = next(t for t in out.tables if t.title == "승인 차단 사유")
        assert [f"{r['이슈 코드'].value}:{r['속성 코드'].value}" for r in blockers.rows] == draft["approve_blockers"]
