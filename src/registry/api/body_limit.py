"""요청 본문 크기 미들웨어(CR-006 H44·H51). 표준 라이브러리만 쓰는 순수 ASGI 미들웨어이고 파이프라인 규칙이 없다.

상한은 경로별 표 settings `api.body_limit.routes`(method·path·max_bytes)에서 처음 맞는 행, 없으면 `default_bytes`다. path는 정확한
경로이거나 `{name}` 자리 표시가 있는 틀이다. 상한은 요청 때 `app.state.services.settings`에서 읽는다(테스트 설정이 그대로 먹는다).

검사(후속 결정 반영):
- Content-Length가 상한을 넘으면 본문을 받기 전에 413을 보내고 앱을 부르지 않는다
- 그 밖(청크 전송, 거짓 Content-Length)에는 receive를 감싸 누적 바이트가 상한을 넘는 순간 '넘침' 표지를 세우고 BodyTooLarge를 던진다.
  FastAPI 폼 파싱은 receive에서 난 예외를 400으로 바꾸므로, send도 감싸 넘친 뒤의 http.response.start를 413으로 바꿔치고 나머지
  응답은 버린다. 앱이 예외를 그대로 올리면 응답이 시작되기 전이면 413을 보낸다
- 넘치기 전에 응답이 이미 시작됐으면 바꿀 수 없으므로 BodyTooLarge를 다시 던진다(연결이 끊긴다). 업로드 경로는 본문을 다 받은 뒤
  응답하므로 해당하지 않는다
오류 본문은 기존 형식 {"error": {"code": "REQUEST_TOO_LARGE", "message", "details": {"max_bytes"}}}이다.
이 미들웨어는 CORS 미들웨어보다 바깥에서 돈다(add_middleware는 나중에 붙인 것이 바깥). 그래서 413 응답에는 CORS 헤더가 없다.
지금 웹은 같은 출처(Vite 프록시)로 부르므로 문제가 없고, 다른 출처에서 부르면 브라우저는 413 본문 대신 CORS 오류를 본다.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Awaitable, Callable, MutableMapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

log = logging.getLogger(__name__)

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

ERROR_CODE = "REQUEST_TOO_LARGE"
STATUS = 413
PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")
SEGMENT = "[^/]+"


class RouteRow(Protocol):
    """settings api.body_limit.routes의 한 행(config.BodyLimitRoute)."""

    @property
    def method(self) -> str: ...

    @property
    def path(self) -> str: ...

    @property
    def max_bytes(self) -> int: ...


class BodyLimitConfig(Protocol):
    """settings api.body_limit(config.BodyLimitSettings)."""

    @property
    def default_bytes(self) -> int: ...

    @property
    def routes(self) -> Sequence[RouteRow]: ...


class BodyTooLarge(Exception):
    """요청 본문 누적 바이트가 상한을 넘었다."""


@dataclass(frozen=True)
class RouteLimit:
    method: str
    pattern: re.Pattern[str]  # path 틀의 {name}을 [^/]+로 바꾼 정규식(fullmatch)
    max_bytes: int


def path_pattern(path: str) -> re.Pattern[str]:
    parts: list[str] = []
    last = 0
    for match in PLACEHOLDER.finditer(path):
        parts.append(re.escape(path[last:match.start()]))
        parts.append(SEGMENT)
        last = match.end()
    parts.append(re.escape(path[last:]))
    return re.compile("".join(parts))


def compile_limits(cfg: BodyLimitConfig) -> tuple[list[RouteLimit], int]:
    """(경로 표, 기본 상한)."""
    routes = [RouteLimit(method=r.method.upper(), pattern=path_pattern(r.path), max_bytes=r.max_bytes) for r in cfg.routes]
    return routes, cfg.default_bytes


def limit_for(method: str, path: str, routes: Sequence[RouteLimit], default: int) -> int:
    """처음 맞는 행의 상한, 없으면 기본."""
    for route in routes:
        if route.method == method.upper() and route.pattern.fullmatch(path):
            return route.max_bytes
    return default


def error_body(max_bytes: int) -> bytes:
    return json.dumps({"error": {"code": ERROR_CODE, "message": f"요청 본문이 {max_bytes:,}바이트를 넘습니다",
                                 "details": {"max_bytes": max_bytes}}}, ensure_ascii=False).encode("utf-8")


async def send_too_large(send: Send, max_bytes: int) -> None:
    body = error_body(max_bytes)
    await send({"type": "http.response.start", "status": STATUS,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


def declared_length(scope: Scope) -> int | None:
    for name, value in scope.get("headers", ()):
        if name.lower() == b"content-length":
            text = value.decode("latin-1").strip()
            return int(text) if text.isascii() and text.isdigit() else None  # '²'·전각 숫자는 isdigit()만으로 통과한다
    return None


class _Exchange:
    """요청 하나의 receive·send 감싸기. 넘침 표지와 응답 시작 여부를 둔다."""

    def __init__(self, receive: Receive, send: Send, max_bytes: int) -> None:
        self._receive, self._send, self.max_bytes = receive, send, max_bytes
        self.received = 0
        self.exceeded = False
        self.started = False  # 넘치기 전에 앱이 응답을 시작했다
        self.replaced = False  # 413을 보냈다

    async def receive(self) -> Message:
        message = await self._receive()
        if message["type"] == "http.request":
            self.received += len(message.get("body", b""))
            if self.received > self.max_bytes:
                self.exceeded = True
                raise BodyTooLarge(self.max_bytes)
        return message

    async def send(self, message: Message) -> None:
        if not self.exceeded:
            if message["type"] == "http.response.start":
                self.started = True
            await self._send(message)
            return
        if self.started:  # 이미 시작한 응답은 바꿀 수 없다
            raise BodyTooLarge(self.max_bytes)
        if not self.replaced and message["type"] == "http.response.start":
            await self.too_large()
        # 넘친 뒤 앱이 만든 응답(폼 파싱 400 등)은 버린다

    async def too_large(self) -> None:
        self.replaced = True
        await send_too_large(self._send, self.max_bytes)


class BodyLimitMiddleware:
    """HTTP 요청만 본다. 상한은 요청마다 scope['app'].state.services.settings.api.body_limit에서 읽는다
    (컴파일 결과는 설정 객체별로 한 번)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._compiled: tuple[object, list[RouteLimit], int] | None = None

    def _limits(self, scope: Scope) -> tuple[list[RouteLimit], int] | None:
        services = getattr(getattr(scope.get("app"), "state", None), "services", None)
        settings = getattr(services, "settings", None)
        if settings is None:  # 수명 주기 전(서비스가 없으면 라우트가 어차피 실패한다)
            return None
        cfg = settings.api.body_limit
        cached = self._compiled
        if cached is None or cached[0] is not cfg:
            routes, default = compile_limits(cfg)
            cached = self._compiled = (cfg, routes, default)
        return cached[1], cached[2]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        limits = self._limits(scope) if scope["type"] == "http" else None
        if limits is None:
            await self.app(scope, receive, send)
            return
        max_bytes = limit_for(scope["method"], scope["path"], *limits)
        length = declared_length(scope)
        if length is not None and length > max_bytes:
            await send_too_large(send, max_bytes)
            return
        exchange = _Exchange(receive, send, max_bytes)
        try:
            await self.app(scope, exchange.receive, exchange.send)
        except BodyTooLarge:
            if exchange.started:
                raise
            if not exchange.replaced:
                await exchange.too_large()
            return
        if exchange.exceeded and not exchange.started and not exchange.replaced:
            await exchange.too_large()
