"""요청 본문 크기 미들웨어(CR-006 H44, 후속 결정: 넘침 표지 + http.response.start 바꿔치기, 실제 A-01 경로로 확인)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from registry.api.body_limit import (
    BodyLimitMiddleware, BodyTooLarge, Message, Receive, Scope, Send, compile_limits, limit_for,
)
from registry.config import BodyLimitRoute, BodyLimitSettings, Settings
from registry.contracts import ApiError
from tests.api_util import Api, ApiFactory, api_factory

DOCS = "/api/v1/documents"


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def with_limits(settings: Settings, default: int, routes: tuple[BodyLimitRoute, ...]) -> Settings:
    api = settings.api.model_copy(update={"body_limit": BodyLimitSettings(default_bytes=default, routes=routes)})
    return settings.model_copy(update={"api": api})


def row(method: str, path: str, max_bytes: int) -> BodyLimitRoute:
    return BodyLimitRoute(method=method, path=path, max_bytes=max_bytes)  # type: ignore[arg-type]


# ---------------------------------------------------------------- 경로 표


def test_limit_for_matches_first_row_template_and_method(settings: Settings) -> None:
    cfg = BodyLimitSettings(default_bytes=100, routes=(
        row("POST", "/api/v1/documents", 10), row("PATCH", "/api/v1/drafts/{review_id}", 20),
        row("POST", "/api/v1/documents", 99),
    ))
    routes, default = compile_limits(cfg)
    assert default == 100
    assert limit_for("POST", "/api/v1/documents", routes, default) == 10  # 처음 맞는 행
    assert limit_for("post", "/api/v1/documents", routes, default) == 10
    assert limit_for("GET", "/api/v1/documents", routes, default) == 100  # 메서드가 다르면 기본
    assert limit_for("POST", "/api/v1/documents/x/process", routes, default) == 100
    assert limit_for("PATCH", "/api/v1/drafts/01ABC", routes, default) == 20
    assert limit_for("PATCH", "/api/v1/drafts/01ABC/apply", routes, default) == 100  # {name}은 한 조각
    assert limit_for("PATCH", "/api/v1/drafts/", routes, default) == 100


def test_deployed_routes_cover_upload_limits(settings: Settings) -> None:
    """배포 설정 테스트(4.6절): 경로 표의 업로드 행이 업로드 상한 이상이다(검증기가 경로 이름을 모르게 테스트로 지킨다)."""
    routes, default = compile_limits(settings.api.body_limit)
    batch = settings.upload.batch
    assert limit_for("POST", DOCS, routes, default) >= settings.upload.max_bytes
    assert limit_for("POST", "/api/v1/upload-batches", routes, default) >= max(batch.max_archive_bytes,
                                                                                batch.max_unpacked_bytes)
    assert default == 1_048_576


# ---------------------------------------------------------------- 순수 ASGI(가짜 앱)


class Recorder:
    def __init__(self) -> None:
        self.sent: list[Message] = []

    async def __call__(self, message: Message) -> None:
        self.sent.append(message)

    @property
    def status(self) -> int:
        return int(next(m["status"] for m in self.sent if m["type"] == "http.response.start"))

    @property
    def body(self) -> bytes:
        return b"".join(m.get("body", b"") for m in self.sent if m["type"] == "http.response.body")


def scope_of(settings: Settings, *, length: int | None = None, method: str = "POST", path: str = DOCS) -> Scope:
    headers = [] if length is None else [(b"content-length", str(length).encode())]
    app = SimpleNamespace(state=SimpleNamespace(services=SimpleNamespace(settings=settings)))
    return {"type": "http", "method": method, "path": path, "headers": headers, "app": app}


def chunks(*parts: bytes) -> Receive:
    queue = [{"type": "http.request", "body": p, "more_body": i < len(parts) - 1} for i, p in enumerate(parts)]

    async def receive() -> Message:
        return queue.pop(0) if queue else {"type": "http.disconnect"}

    return receive


def reading_app(calls: list[str], *, swallow: bool = False, start_first: bool = False) -> Any:
    """본문을 끝까지 읽고 200을 보내는 앱. swallow면 FastAPI 폼 파싱처럼 예외를 삼키고 400을 보낸다."""

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        calls.append("called")
        if start_first:
            await send({"type": "http.response.start", "status": 200, "headers": []})
        try:
            while True:
                message = await receive()
                if not message.get("more_body"):
                    break
        except BodyTooLarge:
            if not swallow:
                raise
            await send({"type": "http.response.start", "status": 400, "headers": []})
            await send({"type": "http.response.body", "body": b"bad form"})
            return
        if not start_first:
            await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    return app


def call(app: Any, scope: Scope, receive: Receive) -> Recorder:
    sent = Recorder()
    asyncio.run(BodyLimitMiddleware(app)(scope, receive, sent))
    return sent


def small(settings: Settings, limit: int = 10) -> Settings:
    return with_limits(settings, 1000, (row("POST", DOCS, limit),))


def assert_too_large(sent: Recorder, limit: int) -> None:
    assert sent.status == 413
    body = ApiError.model_validate(json.loads(sent.body))  # 기존 오류 형식
    assert body.error.code == "REQUEST_TOO_LARGE" and body.error.details == {"max_bytes": limit}


def test_declared_length_over_limit_is_413_without_calling_the_app(settings: Settings) -> None:
    calls: list[str] = []
    sent = call(reading_app(calls), scope_of(small(settings), length=11), chunks(b"x" * 11))
    assert_too_large(sent, 10)
    assert calls == []


@pytest.mark.parametrize("swallow", [False, True])
def test_chunked_body_over_limit_is_413(settings: Settings, swallow: bool) -> None:
    calls: list[str] = []
    sent = call(reading_app(calls, swallow=swallow), scope_of(small(settings)), chunks(b"x" * 6, b"y" * 5))
    assert_too_large(sent, 10)
    assert b"bad form" not in sent.body and calls == ["called"]  # 앱이 만든 400은 버렸다


def test_boundary_equal_passes(settings: Settings) -> None:
    calls: list[str] = []
    sent = call(reading_app(calls), scope_of(small(settings), length=10), chunks(b"x" * 4, b"y" * 6))
    assert sent.status == 200 and sent.body == b"ok"


def test_false_small_content_length_is_still_413(settings: Settings) -> None:
    calls: list[str] = []
    sent = call(reading_app(calls), scope_of(small(settings), length=3), chunks(b"x" * 8, b"y" * 8))
    assert_too_large(sent, 10)


def test_exceeding_after_the_response_started_is_reraised(settings: Settings) -> None:
    calls: list[str] = []
    with pytest.raises(BodyTooLarge):
        call(reading_app(calls, start_first=True), scope_of(small(settings)), chunks(b"x" * 11))


def test_other_paths_use_the_default_and_non_http_passes(settings: Settings) -> None:
    calls: list[str] = []
    sent = call(reading_app(calls), scope_of(small(settings), path="/api/v1/drafts/X"), chunks(b"x" * 500))
    assert sent.status == 200
    lifespan_calls: list[Scope] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        lifespan_calls.append(scope)

    asyncio.run(BodyLimitMiddleware(app)({"type": "lifespan"}, chunks(), Recorder()))
    assert len(lifespan_calls) == 1


# ---------------------------------------------------------------- 실제 A-01 경로


def multipart(content: bytes, name: str = "spec.txt") -> tuple[bytes, str]:
    boundary = "registry-test-boundary"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
            f"Content-Type: text/plain\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def limited(api: Api, limit: int) -> Api:
    """상한은 요청 때 services.settings에서 읽는다: 테스트 설정을 바꿔 끼우면 그대로 먹는다."""
    svc = replace(api.services, settings=small(api.services.settings, limit))
    api.client.app.state.services = svc  # type: ignore[attr-defined]
    return Api(client=api.client, services=svc)


def nothing_written(api: Api) -> bool:
    sources = api.services.ctx.sources
    assert sources is not None
    return api.ops.list_documents(status=None, page=1, size=10)[1] == 0 and list(sources.keys()) == []


def test_a01_rejects_declared_oversize_before_the_handler(make: ApiFactory) -> None:
    api = limited(make(), 200)
    res = api.upload("x.txt", data=b"a" * 300)
    assert res.status_code == 413 and res.json()["error"]["code"] == "REQUEST_TOO_LARGE"
    assert res.json()["error"]["details"] == {"max_bytes": 200}
    assert nothing_written(api)


def test_a01_rejects_chunked_oversize_as_413_not_400(make: ApiFactory) -> None:
    api = limited(make(), 200)
    body, content_type = multipart(b"a" * 300)

    def stream() -> Iterator[bytes]:
        for i in range(0, len(body), 64):  # Content-Length 없이 청크로
            yield body[i:i + 64]

    res = api.client.post(DOCS, content=stream(), headers={"content-type": content_type})
    assert res.status_code == 413, res.text
    assert res.json()["error"]["code"] == "REQUEST_TOO_LARGE"
    assert nothing_written(api)


def test_a01_under_the_limit_still_works(make: ApiFactory) -> None:
    api = limited(make(), 2000)
    res = api.upload("x.txt", data=b"Item: Hex bolt")
    assert res.status_code == 201, res.text


def test_a01_default_settings_allow_the_largest_upload(make: ApiFactory) -> None:
    api = make()
    big = api.upload("x.txt", data=b"a" * (api.services.settings.upload.max_bytes + 1))
    assert big.status_code == 413 and big.json()["error"]["code"] == "FILE_TOO_LARGE"  # 미들웨어가 아니라 업로드 정책


@pytest.mark.parametrize("value", ["²", "１２", "1²"])
def test_non_ascii_digit_content_length_is_treated_as_absent(settings: Settings, value: str) -> None:
    """후속(db 사소): isdigit()만으로는 위 첨자·전각 숫자가 통과해 int()가 실패한다. ASCII 숫자만 길이로 본다."""
    calls: list[str] = []
    scope = scope_of(small(settings))
    scope["headers"] = [(b"content-length", value.encode("utf-8"))]
    sent = call(reading_app(calls), scope, chunks(b"x" * 11))  # 길이 없음으로 보고 누적 바이트로 막는다
    assert_too_large(sent, 10)
    assert calls == ["called"]
