"""로그인 확인과 검토자 이름 고정(KAN-124). 규칙(계정·세션)은 registry/auth.py에 있고 여기는 요청과 잇기만 한다.

- require_user: /api/v1 라우터 전체에 걸린다(app.py). 로그인하지 않았으면 401 UNAUTHENTICATED. 실패하면 닫힌다:
  인증 묶음이 없거나(조립 전) 계정 파일을 읽지 못해도 401이다.
- bind_reviewer: 요청 본문의 reviewer를 로그인 사용자 이름으로 바꾼다. 화면이 보낸 이름은 쓰지 않는다(계약 필드는 그대로).
  본문에 reviewer가 있는 경로는 모두 이 함수를 거친다(tests/unit/test_auth_api.py가 라우트 목록으로 확인한다).
- require_admin: 관리자 전용 경로(A-35 온톨로지 제안 판단). 아니면 403 FORBIDDEN_ROLE.

테스트는 conftest의 세션 픽스처가 resolve_user·bind_reviewer를 바꿔 끼운다(BUG-006의 guard_config와 같은 방식).
그래서 두 함수는 이 모듈의 이름으로 불러야 한다(라우트는 `auth_guard.bind_reviewer(...)`).
"""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Annotated, Any, TypeVar

from fastapi import Depends, Request
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

from registry.api.errors import ApiException
from registry.auth import AccountFileError, AuthService, AuthUser
from registry.contracts import ApiError, ContractModel, ErrorBody

log = logging.getLogger(__name__)

UNAUTHENTICATED = "UNAUTHENTICATED"
FORBIDDEN_ROLE = "FORBIDDEN_ROLE"
M = TypeVar("M", bound=ContractModel)


def auth_service(request: Request) -> AuthService | None:
    services = getattr(request.app.state, "services", None)
    return getattr(services, "auth", None)


HOST_PREFIX = "__Host-"  # 브라우저가 Secure를 강제하는 쿠키 이름 접두사(HTTPS에서만 저장된다)


def session_cookie(request: Request, cookie_name: str) -> tuple[str, bool]:
    """이 요청의 세션 쿠키 (이름, Secure). HTTPS면 설정 이름(__Host-) + Secure, HTTP면 접두사를 뗀 이름 + Secure 없음.
    HTTP 배포(11/11 사용자 결정: 교육 팀플이라 HTTP로 배포할 수 있다)에서도 설정 없이 로그인이 유지되게 한다.
    scheme은 uvicorn이 믿는 프록시(--forwarded-allow-ips)의 X-Forwarded-Proto를 반영한 값이다. 이름이 달라서
    HTTP에서 받은 쿠키는 HTTPS 요청에서 읽지 않는다(HTTPS 세션은 Secure 쿠키로만 다닌다)."""
    if request.url.scheme == "https":
        return cookie_name, True
    return cookie_name.removeprefix(HOST_PREFIX), False


def session_token(request: Request, cookie_name: str) -> str | None:
    return request.cookies.get(session_cookie(request, cookie_name)[0])


DEV_USER = AuthUser(username="local-dev", role="admin")  # 로그인 끄기(AUTH_DISABLED, 개발 PC 전용)의 요청자(이 PC에서 온 요청만)


def from_this_pc(request: Request) -> bool:
    """요청을 보낸 주소가 이 PC(루프백: 127.0.0.0/8, ::1)인가. 주소를 알 수 없으면 아니다.
    uvicorn이 믿는 프록시(--forwarded-allow-ips)의 X-Forwarded-For를 반영한 주소라, Nginx가 넘긴 바깥 요청은 바깥 주소로 보인다."""
    if request.client is None:
        return False
    try:
        address = ipaddress.ip_address(request.client.host)
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)  # ::ffff:127.0.0.1
    return bool((mapped or address).is_loopback)


def resolve_user(request: Request) -> AuthUser | None:
    """쿠키의 세션으로 사용자를 찾는다. 없거나 만료됐거나 계정이 꺼졌으면 None.
    로그인 끄기(ApiServices.auth_bypass, 개발 PC 전용)가 켜졌으면 **이 PC에서 온 요청만** 쿠키와 상관없이 그 사용자다.
    다른 주소에서 온 요청은 평소처럼 로그인을 본다(보안 점검 11/11): Host 검사(BUG-006)는 브라우저의 DNS rebinding을 막는
    장치이고 Host 머리는 보내는 쪽이 정하므로(`curl -H 'Host: localhost'`), 서버를 바깥 주소에 연 채 끄기가 켜져 있으면
    그것만으로는 막지 못한다."""
    bypass = getattr(getattr(request.app.state, "services", None), "auth_bypass", None)
    if bypass is not None and from_this_pc(request):
        return bypass
    auth = auth_service(request)
    if auth is None:
        log.error("인증 묶음이 없어 요청을 거부했다(앱 수명 주기 확인)")
        return None
    token = session_token(request, auth.settings.cookie_name)
    if not token:
        return None
    try:
        return auth.current(token)
    except AccountFileError:
        log.exception("계정 파일을 읽지 못해 요청을 거부했다")
        return None


def require_user(request: Request) -> AuthUser:
    user = resolve_user(request)
    if user is None:
        raise ApiException(401, UNAUTHENTICATED, "로그인이 필요합니다")
    return user


CurrentUser = Annotated[AuthUser, Depends(require_user)]


def require_admin(user: CurrentUser) -> AuthUser:
    if user.role != "admin":
        raise ApiException(403, FORBIDDEN_ROLE, "관리자만 할 수 있는 작업입니다", {"role": user.role})
    return user


AdminUser = Annotated[AuthUser, Depends(require_admin)]


def bind_reviewer(body: M, user: AuthUser) -> M:
    """본문의 reviewer를 로그인 이름으로. 계정 이름은 만들 때 Reviewer 형식을 통과했다(registry auth)."""
    return body.model_copy(update={"reviewer": user.username})


# ---------------------------------------------------------------- 본문을 읽기 전의 로그인 확인

PROTECTED_PREFIX = "/api/v1"
API_PREFIX = "/api/"
Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def is_protected(path: str) -> bool:
    return path == PROTECTED_PREFIX or path.startswith(PROTECTED_PREFIX + "/")


class LoginRequiredMiddleware:
    """/api/v1 요청의 로그인을 **본문을 읽기 전에** 확인한다(보안 점검 11/10).

    FastAPI는 JSON·multipart 본문을 의존성보다 먼저 읽는다. 라우터 의존성(require_user)만 있으면 로그인하지 않은 요청의
    업로드(최대 settings api.body_limit, 묶음 52MB)도 끝까지 읽어 임시 파일로 받은 뒤에야 401이 된다. 그래서 여기서 먼저 막는다.
    라우터 의존성은 그대로 둔다(이중 방어, 라우트가 사용자를 받는다). OPTIONS(CORS preflight)는 넘긴다: 본문·데이터가 없다.
    /api/ 응답에는 Cache-Control: no-store를 붙인다(여럿이 쓰는 PC에서 로그아웃 뒤 브라우저 캐시에 데이터가 남지 않게).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(API_PREFIX):
            await self.app(scope, receive, send)
            return
        if scope["method"] != "OPTIONS" and is_protected(scope["path"]) and resolve_user(Request(scope)) is None:
            body = ApiError(error=ErrorBody(code=UNAUTHENTICATED, message="로그인이 필요합니다"))
            response = JSONResponse(body.model_dump(mode="json"), status_code=401, headers={"Cache-Control": "no-store"})
            await response(scope, receive, send)
            return

        async def no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if "cache-control" not in headers:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, no_store)
