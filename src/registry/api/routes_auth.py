"""로그인 API(KAN-124): POST /api/auth/login, GET /api/auth/me, POST /api/auth/logout.

/api/v1 밖에 둔다(/api/v1 전체는 로그인을 요구한다). 규칙은 registry/auth.py에 있고 여기는 쿠키와 응답 형식만 맞춘다.
쿠키: HTTPS면 settings.auth.cookie_name(__Host-) + Secure, HTTP면 접두사를 뗀 이름(Secure 없음, auth_guard.session_cookie).
둘 다 HttpOnly, SameSite=Strict, Path=/, Max-Age=절대 만료. HTTP는 비밀번호·토큰이 암호화 없이 오간다(배포 문서의 주의).
SameSite=Strict와 요청 출처 검사(BUG-006 guards.py)가 다른 사이트의 쓰기 요청을 막으므로 따로 CSRF 토큰을 두지 않는다.
비밀번호·토큰은 로그에 남기지 않는다.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from registry.api.auth_guard import CurrentUser, auth_service, session_cookie, session_token
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES, ApiException
from registry.api.gates import GateBusy
from registry.auth import AccountFileError, AuthService, LoginFailed, LoginThrottled
from registry.contracts import LoginIn, MeView

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]

LOGIN_FAILED_MESSAGE = "아이디 또는 비밀번호가 맞지 않습니다"


def _service(svc: ApiServices) -> AuthService:
    if svc.auth is None or svc.login_gate is None:
        log.error("인증 묶음이 없어 로그인을 거부했다(앱 수명 주기 확인)")
        raise ApiException(401, "LOGIN_FAILED", LOGIN_FAILED_MESSAGE)
    return svc.auth


def _throttled(wait: int) -> ApiException:
    return ApiException(429, "LOGIN_THROTTLED", "로그인 시도가 너무 많습니다. 잠시 뒤 다시 시도해 주세요",
                        {"retry_after_seconds": wait}, headers={"Retry-After": str(wait)})


def _client_ip(request: Request) -> str:
    """uvicorn이 신뢰하는 프록시(--forwarded-allow-ips)의 X-Forwarded-For를 이미 반영한 주소."""
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=MeView, summary="로그인")
def login(svc: Services, request: Request, body: LoginIn, response: Response) -> MeView:
    """200 + 세션 쿠키. 401 LOGIN_FAILED, 429 LOGIN_THROTTLED(Retry-After, 해시를 계산하기 전에 건다)."""
    auth = _service(svc)
    try:
        auth.check_throttle(body.username, _client_ip(request))  # 잠긴 시도는 게이트 자리를 차지하지 않는다
    except LoginThrottled as exc:
        raise _throttled(exc.retry_after_seconds) from exc
    try:
        release = svc.login_gate.try_enter()  # type: ignore[union-attr]  # _service가 확인했다
    except GateBusy as exc:
        raise ApiException(429, "LOGIN_THROTTLED", "로그인 요청이 몰려 있습니다. 잠시 뒤 다시 시도해 주세요",
                           {"retry_after_seconds": 1}, headers={"Retry-After": "1"}) from exc
    try:
        user, token = auth.login(body.username, body.password, _client_ip(request))
    except LoginThrottled as exc:
        raise _throttled(exc.retry_after_seconds) from exc
    except LoginFailed as exc:
        log.info("로그인 실패(주소 %s)", _client_ip(request))
        raise ApiException(401, "LOGIN_FAILED", LOGIN_FAILED_MESSAGE) from exc
    except AccountFileError as exc:
        log.exception("계정 파일을 읽지 못해 로그인을 거부했다")
        raise ApiException(401, "LOGIN_FAILED", LOGIN_FAILED_MESSAGE) from exc
    finally:
        release()
    previous = session_token(request, auth.settings.cookie_name)
    if previous:
        auth.logout(previous)  # 같은 브라우저의 예전 세션은 새 쿠키로 덮이므로 서버에서도 지운다(남은 토큰이 만료까지 살지 않게)
    name, secure = session_cookie(request, auth.settings.cookie_name)
    response.set_cookie(name, token, max_age=auth.sessions.absolute_seconds, path="/",
                        secure=secure, httponly=True, samesite="strict")
    log.info("로그인: %s", user.username)
    return MeView(username=user.username, role=user.role)


@router.get("/me", response_model=MeView, summary="로그인 사용자")
def me(user: CurrentUser) -> MeView:
    """401 UNAUTHENTICATED: 로그인하지 않았거나 세션이 만료됐다."""
    return MeView(username=user.username, role=user.role)


@router.post("/logout", status_code=204, summary="로그아웃")
def logout(request: Request, response: Response) -> Response:
    """세션을 서버에서 지우고 쿠키를 만료시킨다. 로그인하지 않았어도 204다."""
    auth = auth_service(request)
    if auth is not None:
        token = session_token(request, auth.settings.cookie_name)
        if token:
            auth.logout(token)
        name, secure = session_cookie(request, auth.settings.cookie_name)
        response.delete_cookie(name, path="/", secure=secure, httponly=True, samesite="strict")
    response.status_code = 204
    return response
