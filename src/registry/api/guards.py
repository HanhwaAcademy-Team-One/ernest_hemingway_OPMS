"""요청 출처 검사 미들웨어(BUG-006). 인증 없이 127.0.0.1에 여는 API를 다른 사이트의 페이지가 부르지 못하게 한다.

파이프라인 규칙이 없는 순수 ASGI 미들웨어다. 허용 목록은 요청 때 `app.state.services.settings.api.request_guard`에서 읽는다
(BodyLimitMiddleware와 같은 방식이라 테스트 설정이 그대로 먹는다). 서비스가 없으면(수명 주기 전) 검사하지 않는다. 실제 서버는
수명 주기가 서비스를 넣은 뒤에야 요청을 받고, 서비스가 없으면 /api/health 밖의 라우트는 어차피 실패한다.

검사 순서(앞에서 걸리면 앱을 부르지 않는다):
1. Host: 머리의 호스트(포트 제외, 소문자)가 allowed_hosts에 있어야 한다. 없거나 다르면 400 INVALID_HOST(DNS rebinding 방지).
   Starlette TrustedHostMiddleware와 같은 규칙(포트 무시, 대소문자 무시)이지만 와일드카드는 받지 않고 오류는 프로젝트 형식이다
2. Origin(쓰기 메서드만): Origin 머리가 있으면 Host와 같은 출처(scheme://Host)이거나 allowed_origins에 있어야 한다.
   아니면 403 FORBIDDEN_ORIGIN. 브라우저는 다른 출처의 POST·PUT·PATCH·DELETE에 Origin을 늘 붙인다. 'null' 출처도 거부한다.
   Origin이 없으면(curl·CLI·테스트 클라이언트) 통과한다
3. Content-Type(쓰기 메서드이고 본문이 있을 때만): 경로가 JSON 본문을 받으면 application/json·application/*+json,
   폼(File·Form)을 받으면 multipart/form-data·application/x-www-form-urlencoded(FastAPI 폼 파싱과 같다)여야 한다.
   아니면 415 UNSUPPORTED_MEDIA_TYPE. 경로별 본문 형식은 앱의 OpenAPI 문서(FastAPI가 라우트 선언에서 만든 requestBody)에서
   한 번 읽는다. 본문을 받지 않는 경로(A-02 등)와 없는 경로(404·405는 앱이 낸다)는 보지 않는다
오류 본문은 기존 형식 {"error": {"code", "message", "details"}}이다. 이 미들웨어는 가장 바깥에서 돈다(CORS 헤더가 붙지 않는다).
"""

from __future__ import annotations

import email.message
import logging
import re
from collections.abc import Awaitable, Callable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from registry.api.body_limit import PLACEHOLDER, path_pattern
from registry.contracts import ApiError, ErrorBody

log = logging.getLogger(__name__)

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]
BodyKind = Literal["json", "form"]

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
JSON_TYPE = "application/json"
FORM_TYPE = "multipart/form-data"
FORM_TYPES = frozenset({FORM_TYPE, "application/x-www-form-urlencoded"})


class RequestGuardConfig(Protocol):
    """settings api.request_guard(config.RequestGuardSettings)."""

    @property
    def allowed_hosts(self) -> Sequence[str]: ...

    @property
    def allowed_origins(self) -> Sequence[str]: ...


def host_name(host_header: str | None) -> str | None:
    """Host 머리에서 포트를 뺀 소문자 호스트. IPv6는 대괄호째('[::1]'). 비었거나 대괄호가 닫히지 않으면 None."""
    value = (host_header or "").strip().lower()
    if value.startswith("["):
        end = value.find("]")
        return value[:end + 1] if end > 1 else None
    name = value.split(":", 1)[0]
    return name or None


def origin_allowed(origin: str, scheme: str, host_header: str, allowed: Sequence[str]) -> bool:
    """Origin이 Host와 같은 출처이거나 허용 목록에 있다. 'null'은 어느 쪽에도 맞지 않는다."""
    value = origin.strip().lower()
    return value == f"{scheme}://{host_header.strip().lower()}" or value in allowed


@dataclass(frozen=True)
class BodyRoute:
    """본문을 받는 쓰기 경로 하나. OpenAPI 문서의 requestBody에서 읽는다."""

    method: str
    path: str  # OpenAPI 경로 틀(/api/v1/drafts/{review_id})
    pattern: re.Pattern[str]
    kind: BodyKind


def body_routes(openapi: Mapping[str, Any]) -> list[BodyRoute]:
    """앱의 OpenAPI 문서에서 본문을 받는 쓰기 경로 표를 만든다. 본문 형식은 FastAPI가 선언한 그대로다
    (File·Form 매개변수면 multipart/form-data, 모델이면 application/json). 자리 표시가 적은 경로가 먼저다(고정 경로 우선)."""
    rows: list[BodyRoute] = []
    for path, operations in openapi.get("paths", {}).items():
        for method, operation in operations.items():
            content = (operation.get("requestBody") or {}).get("content") or {}
            if method.upper() not in UNSAFE_METHODS or not content:
                continue
            kind: BodyKind = "form" if FORM_TYPES & set(content) else "json"
            rows.append(BodyRoute(method=method.upper(), path=path, pattern=path_pattern(path), kind=kind))
    return sorted(rows, key=lambda row: len(PLACEHOLDER.findall(row.path)))


def route_body_kind(method: str, path: str, routes: Sequence[BodyRoute]) -> BodyKind | None:
    """요청 경로·메서드에 맞는 첫 행의 본문 종류. 본문을 받지 않는 경로(A-02 등)와 없는 경로는 None."""
    for route in routes:
        if route.method == method and route.pattern.fullmatch(path):
            return route.kind
    return None


def has_body(headers: Headers) -> bool:
    """본문이 있다: Content-Length가 0이 아니거나(읽지 못하는 값 포함) Transfer-Encoding이 있다."""
    if "transfer-encoding" in headers:
        return True
    length = headers.get("content-length")
    if length is None:
        return False
    text = length.strip()
    return not (text.isascii() and text.isdigit() and int(text) == 0)


def content_type_fits(content_type: str | None, kind: BodyKind) -> bool:
    """FastAPI와 같은 방식(email.message)으로 미디어 형식을 읽는다. 매개변수(charset·boundary)는 보지 않는다."""
    if not content_type:
        return False
    message = email.message.Message()
    message["content-type"] = content_type
    main, sub = message.get_content_maintype(), message.get_content_subtype()
    if kind == "json":
        return main == "application" and (sub == "json" or sub.endswith("+json"))
    return f"{main}/{sub}" in FORM_TYPES  # FastAPI 폼 파싱이 받는 두 형식(파일은 multipart에만 실린다)


def error_response(status: int, code: str, message: str, details: dict[str, Any] | None = None) -> JSONResponse:
    body = ApiError(error=ErrorBody(code=code, message=message, details=details))
    return JSONResponse(body.model_dump(mode="json"), status_code=status)


def guard_config(scope: Scope) -> RequestGuardConfig | None:
    services = getattr(getattr(scope.get("app"), "state", None), "services", None)
    settings = getattr(services, "settings", None)
    return None if settings is None else settings.api.request_guard


def check_host_and_origin(scope: Scope, headers: Headers, cfg: RequestGuardConfig) -> JSONResponse | None:
    """Host·Origin 검사. 거부 응답 또는 None(통과)."""
    host_header = headers.get("host")
    if host_name(host_header) not in cfg.allowed_hosts:
        log.warning("허용하지 않은 Host로 온 요청을 거부했다: %r", host_header)
        return error_response(400, "INVALID_HOST", "허용하지 않은 Host로 온 요청입니다")
    origin = headers.get("origin")
    if scope["method"] not in UNSAFE_METHODS or origin is None:
        return None
    if origin_allowed(origin, scope.get("scheme", "http"), host_header or "", cfg.allowed_origins):
        return None
    log.warning("허용하지 않은 출처의 쓰기 요청을 거부했다: %r %s %s", origin, scope["method"], scope["path"])
    return error_response(403, "FORBIDDEN_ORIGIN", "허용하지 않은 출처(Origin)에서 온 쓰기 요청입니다", {"origin": origin})


def check_content_type(scope: Scope, headers: Headers, routes: Sequence[BodyRoute]) -> JSONResponse | None:
    """쓰기 요청 본문의 Content-Type 검사. 거부 응답 또는 None(통과)."""
    if scope["method"] not in UNSAFE_METHODS or not has_body(headers):
        return None
    kind = route_body_kind(scope["method"], scope["path"], routes)
    content_type = headers.get("content-type")
    if kind is None or content_type_fits(content_type, kind):
        return None
    expected = JSON_TYPE if kind == "json" else FORM_TYPE
    return error_response(415, "UNSUPPORTED_MEDIA_TYPE", f"이 경로는 {expected} 본문만 받습니다",
                          {"expected": expected, "content_type": content_type})


class RequestGuardMiddleware:
    """HTTP 요청만 본다. 허용 목록은 요청마다 scope['app'].state.services.settings.api.request_guard에서 읽는다.
    본문 경로 표는 처음 쓸 때 scope['app'].openapi()에서 한 번 만든다(라우트는 앱을 만든 뒤 바뀌지 않는다)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._routes: list[BodyRoute] | None = None

    def _body_routes(self, scope: Scope) -> list[BodyRoute]:
        if self._routes is None:
            self._routes = body_routes(scope["app"].openapi())
        return self._routes

    def _rejection(self, scope: Scope, cfg: RequestGuardConfig) -> JSONResponse | None:
        headers = Headers(scope=scope)
        rejected = check_host_and_origin(scope, headers, cfg)
        if rejected is not None or scope["method"] not in UNSAFE_METHODS:
            return rejected
        return check_content_type(scope, headers, self._body_routes(scope))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        cfg = guard_config(scope) if scope["type"] == "http" else None
        rejected = None if cfg is None else self._rejection(scope, cfg)
        if rejected is None:
            await self.app(scope, receive, send)
            return
        await rejected(scope, receive, send)
