"""로그인 API와 /api/v1 보호(KAN-124). conftest가 바꿔 끼운 로그인 확인·이름 고정을 이 파일에서만 원래 함수로 되돌린다.

쿠키가 Secure라 TestClient는 https://testserver로 연다(http면 클라이언트가 쿠키를 보내지 않는다).
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from starlette import formparsers
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from registry.api import auth_guard
from registry.api.app import create_app
from registry.api.deps import ApiServices
from registry.api.gates import ConcurrencyGate
from registry.auth import Account, AuthService, AuthUser, hash_password
from registry import contracts as contract_models
from registry.contracts import ContractModel
from registry.stores.auth_store import SqlAccountStore, SqlSessionStore
from registry.stores.ops_repo import SqlOpsRepo
from tests.api_util import Api, ApiFactory, api_factory
from tests.conftest import REAL_BIND_REVIEWER, REAL_RESOLVE_USER
from tests.unit.test_auth_core import FAST, PASSWORD, Clock, auth_settings

BASE_URL = "https://testserver"


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def real_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth_guard, "resolve_user", REAL_RESOLVE_USER)
    monkeypatch.setattr(auth_guard, "bind_reviewer", REAL_BIND_REVIEWER)


@dataclasses.dataclass
class Env:
    api: Api
    auth: AuthService
    clock: Clock

    @property
    def client(self) -> TestClient:
        return self.api.client

    def login(self, name: str = "kim", password: str = PASSWORD) -> Any:
        return self.client.post("/api/auth/login", json={"username": name, "password": password})


def with_auth(api: Api, auth: AuthService, max_logins: int = 2) -> Api:
    svc = dataclasses.replace(api.services, auth=auth, login_gate=ConcurrencyGate(max_logins))
    return Api(client=TestClient(create_app(svc), base_url=BASE_URL), services=svc)


@pytest.fixture
def env(make: ApiFactory, tmp_path: Path, real_auth: None) -> Env:
    clock = Clock()
    api = make()
    ops = api.services.ctx.ops
    assert isinstance(ops, SqlOpsRepo)
    settings = auth_settings()
    auth = AuthService(settings, SqlAccountStore(ops, clock=clock), SqlSessionStore(ops, settings, clock=clock),
                       throttle_clock=clock)
    auth.accounts.upsert(Account("kim", "reviewer", True, hash_password(PASSWORD, FAST)))
    auth.accounts.upsert(Account("장혁", "admin", True, hash_password(PASSWORD, FAST)))
    return Env(with_auth(api, auth), auth, clock)


def v1_routes(app: Any) -> list[tuple[str, str]]:
    out = []
    for ctx in iter_route_contexts(app.routes):
        path = ctx.path_format or ""
        if path.startswith("/api/v1/"):
            out.extend((method, path) for method in sorted((ctx.methods or set()) - {"HEAD"}))
    return out


def fill(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


# ---------------------------------------------------------------- 보호 범위


def test_every_v1_route_requires_login(env: Env) -> None:
    """앱 라우트 목록에서 뽑으므로 새 경로도 저절로 검사된다(경로를 손으로 적지 않는다)."""
    routes = v1_routes(env.client.app)
    assert len(routes) > 30
    for method, path in routes:
        res = env.client.request(method, fill(path))
        assert res.status_code == 401, (method, path, res.status_code)
        assert res.json()["error"]["code"] == "UNAUTHENTICATED"


def test_health_and_login_stay_public(env: Env) -> None:
    assert env.client.get("/api/health").status_code == 200
    assert env.client.get("/api/auth/me").status_code == 401


def test_without_auth_service_everything_is_closed(make: ApiFactory, real_auth: None) -> None:
    api = make()  # 조립에 인증 묶음이 없다
    client = TestClient(api.client.app, base_url=BASE_URL)
    assert client.get("/api/v1/suppliers").status_code == 401
    res = client.post("/api/auth/login", json={"username": "kim", "password": PASSWORD})
    assert res.status_code == 401 and res.json()["error"]["code"] == "LOGIN_FAILED"


def test_unauthenticated_bodies_are_rejected_before_they_are_read(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """보안 점검 11/10: FastAPI는 본문을 의존성보다 먼저 읽는다. 로그인 없는 업로드를 받아 두지 않고 먼저 막는다."""
    parsed: list[int] = []
    original = formparsers.MultiPartParser.parse

    async def spy(self: formparsers.MultiPartParser) -> Any:
        parsed.append(1)
        return await original(self)

    monkeypatch.setattr(formparsers.MultiPartParser, "parse", spy)
    res = env.client.post("/api/v1/documents", files={"file": ("a.txt", b"x" * 1_000_000)})
    assert res.status_code == 401 and parsed == []
    res = env.client.post("/api/v1/upload-batches", files={"archive": ("a.zip", b"x" * 1_000_000)})
    assert res.status_code == 401 and parsed == []
    broken = env.client.post("/api/v1/parts/search", content=b"{broken", headers={"Content-Type": "application/json"})
    assert broken.status_code == 401  # 본문을 읽었다면 422였다
    env.login()
    assert env.client.post("/api/v1/documents", files={"file": ("a.txt", b"x")}).status_code != 401
    assert parsed  # 로그인하면 그대로 읽는다


def test_api_responses_are_not_cached(env: Env) -> None:
    assert env.client.get("/api/v1/suppliers").headers["cache-control"] == "no-store"  # 401도
    env.login()
    assert env.client.get("/api/v1/suppliers").headers["cache-control"] == "no-store"
    assert env.client.get("/api/auth/me").headers["cache-control"] == "no-store"


def test_cors_preflight_is_not_blocked_by_login(env: Env) -> None:
    res = env.client.options("/api/v1/suppliers", headers={"Origin": "http://localhost:5173",
                                                           "Access-Control-Request-Method": "GET"})
    assert res.status_code == 200  # 본문·데이터가 없는 preflight. 실제 요청은 로그인을 다시 본다


# ---------------------------------------------------------------- 로그인·쿠키


def test_login_sets_a_strict_host_only_cookie_and_opens_v1(env: Env) -> None:
    res = env.login()
    assert res.status_code == 200 and res.json() == {"username": "kim", "role": "reviewer"}
    cookie = res.headers["set-cookie"]
    assert cookie.startswith(f"{env.auth.settings.cookie_name}=")
    for part in ("HttpOnly", "Secure", "SameSite=strict", "Path=/", f"Max-Age={env.auth.sessions.absolute_seconds}"):
        assert part in cookie, part
    assert "Domain" not in cookie
    assert env.client.get("/api/v1/suppliers").status_code == 200
    assert env.client.get("/api/auth/me").json() == {"username": "kim", "role": "reviewer"}


def test_plain_http_login_works_with_a_non_secure_cookie(env: Env) -> None:
    """11/11: HTTP로 배포해도 설정 없이 로그인이 유지된다. 쿠키는 __Host- 접두사와 Secure 없이, 나머지 속성은 같다."""
    http = TestClient(env.client.app, base_url="http://testserver")
    res = http.post("/api/auth/login", json={"username": "kim", "password": PASSWORD})
    assert res.status_code == 200
    cookie = res.headers["set-cookie"]
    plain = env.auth.settings.cookie_name.removeprefix("__Host-")
    assert cookie.startswith(f"{plain}=") and "Secure" not in cookie
    for part in ("HttpOnly", "SameSite=strict", "Path=/"):
        assert part in cookie, part
    assert http.get("/api/v1/suppliers").status_code == 200
    assert http.get("/api/auth/me").json() == {"username": "kim", "role": "reviewer"}
    assert http.post("/api/auth/logout").status_code == 204
    assert http.get("/api/v1/suppliers").status_code == 401


def test_http_and_https_cookies_do_not_cross(env: Env) -> None:
    """HTTP에서 받은 토큰은 HTTPS 요청에서 읽지 않고(이름이 다르다), HTTPS 토큰도 HTTP 이름으로는 읽지 않는다."""
    plain, secure_name = env.auth.settings.cookie_name.removeprefix("__Host-"), env.auth.settings.cookie_name
    http = TestClient(env.client.app, base_url="http://testserver")
    http.post("/api/auth/login", json={"username": "kim", "password": PASSWORD})
    http_token = http.cookies.get(plain)
    env.login()
    https_token = env.client.cookies.get(secure_name)
    assert http_token and https_token
    over_https = TestClient(env.client.app, base_url=BASE_URL, cookies={plain: http_token})
    assert over_https.get("/api/v1/suppliers").status_code == 401
    over_http = TestClient(env.client.app, base_url="http://testserver", cookies={secure_name: https_token})
    assert over_http.get("/api/v1/suppliers").status_code == 401


def test_failed_logins_look_the_same(env: Env) -> None:
    wrong = env.login("kim", "wrong-password!")
    unknown = env.login("nobody", PASSWORD)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.json()["error"]["code"] == "LOGIN_FAILED" and "set-cookie" not in wrong.headers


def test_validation_errors_do_not_echo_the_password(env: Env) -> None:
    res = env.client.post("/api/auth/login", json={"username": "kim", "password": "x" * 300})
    assert res.status_code == 422 and "xxxxxxxx" not in res.text


def test_too_many_failures_return_429_with_retry_after(env: Env) -> None:
    for _ in range(env.auth.settings.max_failures_per_user):
        assert env.login("kim", "wrong-password!").status_code == 401
    res = env.login()
    assert res.status_code == 429 and res.json()["error"]["code"] == "LOGIN_THROTTLED"
    assert int(res.headers["retry-after"]) == res.json()["error"]["details"]["retry_after_seconds"] > 0
    env.clock.now += env.auth.settings.failure_window_seconds
    assert env.login().status_code == 200


def test_locked_attempts_do_not_take_a_login_slot(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    for _ in range(env.auth.settings.max_failures_per_user):
        env.login("kim", "wrong-password!")
    entered: list[int] = []
    gate = env.api.services.login_gate
    assert gate is not None
    original = gate.try_enter
    monkeypatch.setattr(gate, "try_enter", lambda: entered.append(1) or original())
    assert env.login().status_code == 429 and entered == []


def test_login_body_is_capped_small(env: Env) -> None:
    res = env.client.post("/api/auth/login", content=b'{"username": "' + b"a" * 5000 + b'"}',
                          headers={"Content-Type": "application/json"})
    assert res.status_code == 413


def test_login_gate_rejects_without_waiting(env: Env) -> None:
    held = env.api.services.login_gate.try_enter()  # type: ignore[union-attr]
    other = env.api.services.login_gate.try_enter()  # type: ignore[union-attr]
    try:
        res = env.login()
        assert res.status_code == 429 and res.headers["retry-after"] == "1"
    finally:
        held()
        other()
    assert env.login().status_code == 200


def test_logout_revokes_the_session_on_the_server(env: Env) -> None:
    env.login()
    token = env.client.cookies.get(env.auth.settings.cookie_name)
    assert env.client.post("/api/auth/logout").status_code == 204
    assert env.client.get("/api/auth/me").status_code == 401
    replay = TestClient(env.client.app, base_url=BASE_URL, cookies={env.auth.settings.cookie_name: token})
    assert replay.get("/api/v1/suppliers").status_code == 401  # 훔친 쿠키를 다시 써도 안 된다


def test_logging_in_again_revokes_the_previous_session(env: Env) -> None:
    env.login()
    old = env.client.cookies.get(env.auth.settings.cookie_name)
    assert env.login().status_code == 200
    assert env.client.cookies.get(env.auth.settings.cookie_name) != old
    assert len(env.auth.sessions) == 1  # 예전 세션이 메모리에 남지 않는다
    replay = TestClient(env.client.app, base_url=BASE_URL, cookies={env.auth.settings.cookie_name: old})
    assert replay.get("/api/v1/suppliers").status_code == 401
    assert env.client.get("/api/v1/suppliers").status_code == 200


def test_failed_login_keeps_the_current_session(env: Env) -> None:
    env.login()
    assert env.login("kim", "wrong-password!").status_code == 401
    assert env.client.get("/api/v1/suppliers").status_code == 200  # 틀린 재로그인이 지금 세션을 끊지 않는다


def test_logout_without_login_is_fine(env: Env) -> None:
    assert env.client.post("/api/auth/logout").status_code == 204


def test_expired_and_disabled_sessions_get_401(env: Env) -> None:
    env.login()
    env.clock.now += env.auth.settings.session_idle_minutes * 60 + 1
    assert env.client.get("/api/v1/suppliers").status_code == 401
    env.login()
    env.auth.accounts.upsert(Account("kim", "reviewer", False, hash_password(PASSWORD, FAST)))
    assert env.client.get("/api/v1/suppliers").status_code == 401


def test_forged_cookie_is_rejected(env: Env) -> None:
    forged = TestClient(env.client.app, base_url=BASE_URL, cookies={env.auth.settings.cookie_name: "made-up"})
    assert forged.get("/api/v1/suppliers").status_code == 401


# ---------------------------------------------------------------- 역할·검토자 이름


def test_proposal_decision_is_admin_only(env: Env) -> None:
    body = {"reviewer": "kim", "decision": "accept", "expected_status": "draft", "expected_digest": "v1:" + "0" * 64}
    env.login("kim")
    res = env.client.post("/api/v1/ontology-proposals/x/decision", json=body)
    assert res.status_code == 403 and res.json()["error"]["code"] == "FORBIDDEN_ROLE"
    env.login("장혁")
    assert env.client.post("/api/v1/ontology-proposals/x/decision", json=body).status_code != 403


REVIEWER_BODIES: dict[str, dict[str, Any]] = {
    "ProposalRequestIn": {"review_round": 1},
    "SplitDecisionIn": {"action": "no_split"},
    "DraftEditsIn": {"edits": {}, "review_round": 1},
    "ApplyIn": {"review_round": 1},
    "ApproveIn": {"review_round": 1},
    "RejectIn": {"review_round": 1, "reject_reason": "NOT_PART"},
    "SetClassIn": {"review_round": 1, "class_code": "HexBolt"},
    "RecheckIn": {"review_round": 1},
    "ProposalDecisionIn": {"decision": "accept", "expected_status": "draft", "expected_digest": "v1:" + "0" * 64},
}


class Bound(Exception):
    pass


def reviewer_routes(app: Any) -> list[tuple[str, str, str]]:
    """본문 모델에 reviewer가 있는 경로: (메서드, 경로, 모델 이름)."""
    out = []
    for ctx in iter_route_contexts(app.routes):
        route = ctx.original_route
        if not isinstance(route, APIRoute) or route.body_field is None:
            continue
        model = route.body_field.field_info.annotation
        if isinstance(model, type) and issubclass(model, ContractModel) and "reviewer" in model.model_fields:
            out.extend((m, ctx.path_format or "", model.__name__) for m in sorted(ctx.methods or ()))
    return out


def test_every_route_with_a_reviewer_binds_it_to_the_login_name(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """본문에 reviewer를 받는 경로는 모두 bind_reviewer를 거쳐 로그인 이름으로 바뀐다. 새 경로가 빠뜨리면 여기서 걸린다."""
    seen: list[tuple[str, str]] = []

    def spy(body: ContractModel, user: AuthUser) -> ContractModel:
        bound = REAL_BIND_REVIEWER(body, user)
        seen.append((type(body).__name__, bound.reviewer))  # type: ignore[attr-defined]
        raise Bound

    monkeypatch.setattr(auth_guard, "bind_reviewer", spy)
    env.login("장혁")
    client = TestClient(env.client.app, base_url=BASE_URL, raise_server_exceptions=False,
                        cookies=dict(env.client.cookies))
    routes = reviewer_routes(client.app)
    assert {name for _, _, name in routes} == set(REVIEWER_BODIES), "새 reviewer 경로면 REVIEWER_BODIES에 본문을 더한다"
    for method, path, name in routes:
        # 남의 이름을 보내도, 이름을 보내지 않아도(KAN-124 선택 칸) 기록되는 이름은 로그인 이름이다
        for body in ({**REVIEWER_BODIES[name], "reviewer": "남의이름"}, dict(REVIEWER_BODIES[name])):
            seen.clear()
            res = client.request(method, fill(path), json=body)
            assert res.status_code == 500, (path, res.status_code, res.text)  # spy가 멈춘 자리
            assert seen == [(name, "장혁")], (path, body)


def test_reviewer_in_request_bodies_is_optional_and_deprecated() -> None:
    """KAN-124: 요청 본문의 reviewer는 선택 칸이고 스키마에 deprecated로 보인다. 보내면 형식 검사는 그대로다(옛 화면 호환)."""
    for name in REVIEWER_BODIES:
        model = getattr(contract_models, name)
        assert not model.model_fields["reviewer"].is_required(), name
        schema = model.model_json_schema()
        assert "reviewer" not in schema.get("required", []), name
        assert schema["properties"]["reviewer"].get("deprecated") is True, name
        assert model.model_validate(REVIEWER_BODIES[name]).reviewer is None  # type: ignore[attr-defined]
        with pytest.raises(ValueError):
            model.model_validate({**REVIEWER_BODIES[name], "reviewer": "   "})


# ---------------------------------------------------------------- 배포(Nginx 뒤)


def test_writes_pass_the_origin_check_behind_an_https_proxy(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Nginx가 HTTPS를 풀어 http로 넘겨도 uvicorn이 X-Forwarded-Proto를 반영하면 같은 출처 비교가 맞는다(deploy/README.md)."""
    settings = env.api.services.settings.model_copy(update={"PUBLIC_HOST": "opms.example.com"})
    svc = dataclasses.replace(env.api.services, settings=settings)
    app = create_app(svc)
    behind = TestClient(ProxyHeadersMiddleware(app, trusted_hosts="127.0.0.1"), base_url="http://opms.example.com",  # type: ignore[arg-type]
                        client=("127.0.0.1", 5000))
    proxied = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.7", "Origin": "https://opms.example.com"}
    res = behind.post("/api/auth/login", json={"username": "kim", "password": PASSWORD}, headers=proxied)
    assert res.status_code == 200, res.text
    without = {k: v for k, v in proxied.items() if k != "X-Forwarded-Proto"}
    res = behind.post("/api/auth/login", json={"username": "kim", "password": PASSWORD}, headers=without)
    assert res.status_code == 403 and res.json()["error"]["code"] == "FORBIDDEN_ORIGIN"  # 프록시 머리가 빠지면 이렇게 된다
