"""요청 출처 검사(BUG-006, api/guards.py): Host(DNS rebinding), 쓰기 요청의 Origin, JSON 경로의 Content-Type.
동기 실행기 TestClient(tests/api_util)로 실제 라우트를 부른다. TestClient의 기본 Host(testserver)는 배포 settings.yaml에 없고
tests/conftest.py의 _test_client_host 픽스처가 테스트에서만 허용한다(검토 25 D1). 배포 목록 그대로 보는 테스트는 그 픽스처를 되돌린다."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI, File, UploadFile
from fastapi.testclient import TestClient
from pydantic import BaseModel

from registry.api import app as app_module
from registry.api import guards
from registry.api.app import DEV_ORIGINS, create_app
from registry.api.guards import (
    FORM_TYPES, UNSAFE_METHODS, BodyRoute, body_routes, content_type_fits, deployed_guard, has_body, host_name,
    origin_allowed, route_body_kind,
)
from registry.config import RequestGuardSettings, Settings, load_settings
from registry.context import build_backend
from registry.contracts import ApiError
from starlette.datastructures import Headers
from tests.api_util import SPECS, Api, ApiFactory, api_factory
from tests.conftest import DEPLOYED_GUARD_CONFIG, TEST_CLIENT_HOST, TEST_ENV

REJECT = "/api/v1/drafts/NOPE/reject"  # JSON 본문 경로. 검사를 통과하면 앱이 404 DRAFT_NOT_FOUND를 낸다
REJECT_BODY = b'{"reviewer": "kim", "review_round": 1, "reject_reason": "OTHER", "comment": "x"}'
DOCS = "/api/v1/documents"
BATCHES = "/api/v1/upload-batches"
DEV_ORIGIN = "http://localhost:5173"
EVIL = "http://evil.example"


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    return make()


def code(res: Any) -> str:
    return ApiError.model_validate(res.json()).error.code


def reject(api: Api, headers: dict[str, str], body: bytes = REJECT_BODY) -> Any:
    return api.client.post(REJECT, content=body, headers=headers)


# ---------------------------------------------------------------- 설정


def test_cors_dev_origins_are_allowed_writers(settings: Settings) -> None:
    """CORS로 응답을 읽게 해 준 출처가 쓰기에서 403을 받으면 안 된다(app.DEV_ORIGINS와 settings가 갈라지지 않게)."""
    assert set(DEV_ORIGINS) <= set(settings.api.request_guard.allowed_origins)


# ---------------------------------------------------------------- Host(DNS rebinding)


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "127.0.0.1.evil.example", "0.0.0.0:8000", "[::1]:8000"])
def test_foreign_host_is_400(api: Api, host: str) -> None:
    res = api.client.get("/api/v1/suppliers", headers={"host": host})
    assert res.status_code == 400 and code(res) == "INVALID_HOST"


@pytest.mark.parametrize("host", ["localhost.", "localhost.:8000", "127.0.0.1."])
def test_host_with_trailing_dot_is_400(api: Api, host: str) -> None:
    """끝 점(FQDN 표기)은 같은 이름으로 보지 않는다. 의도한 fail-closed다(검토 25 S4)."""
    res = api.client.get("/api/v1/suppliers", headers={"host": host})
    assert res.status_code == 400 and code(res) == "INVALID_HOST"


def test_deployed_hosts_reject_the_test_client_host(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """픽스처를 되돌리면 배포 허용 목록 그대로다: TestClient 기본 Host(testserver)는 400, 127.0.0.1은 통과(검토 25 D1)."""
    monkeypatch.setattr(guards, "guard_config", DEPLOYED_GUARD_CONFIG)
    res = api.client.get("/api/v1/suppliers")
    assert res.status_code == 400 and code(res) == "INVALID_HOST"
    assert api.client.get("/api/v1/suppliers", headers={"host": "127.0.0.1:8000"}).status_code == 200
    assert TEST_CLIENT_HOST not in deployed_guard().allowed_hosts


@pytest.fixture(scope="module")
def module_scoped_guard() -> Any:
    """module 범위 픽스처가 만들어질 때 미들웨어가 볼 guard_config(tests/load의 reference 같은 픽스처가 요청을 보내는 시점)."""
    return guards.guard_config


def test_test_client_host_is_allowed_before_module_scoped_fixtures(module_scoped_guard: Any) -> None:
    """BUG-006 구현 뒤 발견: testserver 허용은 세션 범위라 module 범위 픽스처가 만들어질 때 이미 걸려 있다(load 테스트 회귀)."""
    assert module_scoped_guard is not DEPLOYED_GUARD_CONFIG
    assert TEST_CLIENT_HOST in module_scoped_guard({"type": "http"}).allowed_hosts


def test_foreign_host_is_rejected_before_the_app_on_writes(api: Api) -> None:
    res = reject(api, {"host": "evil.example:8000", "content-type": "application/json"})
    assert res.status_code == 400 and code(res) == "INVALID_HOST"


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:5173", "LOCALHOST", "testserver"])
def test_allowed_hosts_pass_with_any_port_and_case(api: Api, host: str) -> None:
    assert api.client.get("/api/v1/suppliers", headers={"host": host}).status_code == 200


@pytest.mark.parametrize("header, expected", [
    ("127.0.0.1:8000", "127.0.0.1"), ("LocalHost", "localhost"), ("[::1]:8000", "[::1]"), ("[::1", None),
    ("", None), (None, None), (":8000", None),
])
def test_host_name(header: str | None, expected: str | None) -> None:
    assert host_name(header) == expected


def test_guard_checks_hosts_even_without_services() -> None:
    """서비스가 없어도(수명 주기 전·후, create_app(services=None)) 배포 settings.yaml로 검사한다. 끄는 길이 없다(검토 25 R1)."""
    client = TestClient(create_app())
    res = client.get("/api/health", headers={"host": "evil.example"})
    assert res.status_code == 400 and code(res) == "INVALID_HOST"
    assert client.get("/api/health", headers={"host": "127.0.0.1:8000"}).status_code == 200
    assert client.get("/api/health").status_code == 200  # testserver: 테스트 픽스처가 더한 값
    bad = client.post(REJECT, content=REJECT_BODY, headers={"origin": EVIL, "content-type": "application/json"})
    assert bad.status_code == 403 and code(bad) == "FORBIDDEN_ORIGIN"


def test_health_is_guarded_in_the_real_lifespan(monkeypatch: pytest.MonkeyPatch) -> None:
    """수명 주기(context.build_backend)로 띄운 앱도 같은 검사를 한다. 데모 백엔드라 Neo4j·LLM이 없다."""
    settings = load_settings(environ={**TEST_ENV, "REGISTRY_BACKEND": "gold"}, dotenv_path=None)
    backend = build_backend(settings)
    monkeypatch.setattr(app_module, "get_settings", lambda: settings)
    monkeypatch.setattr(app_module, "build_backend", lambda _settings, **_kw: backend)
    with TestClient(app_module.create_app()) as client:
        assert client.get("/api/health").status_code == 200
        res = client.get("/api/health", headers={"host": "rebind.evil.example:8000"})
        assert res.status_code == 400 and code(res) == "INVALID_HOST"


# ---------------------------------------------------------------- Origin(쓰기만)


@pytest.mark.parametrize("origin", [EVIL, "null", "http://localhost:5174", "https://localhost:5173", "http://testserver:8000"])
def test_foreign_origin_write_is_403(api: Api, origin: str) -> None:
    res = reject(api, {"origin": origin, "content-type": "application/json"})
    assert res.status_code == 403 and code(res) == "FORBIDDEN_ORIGIN"


@pytest.mark.parametrize("origin", [DEV_ORIGIN, "http://127.0.0.1:5173", "http://testserver"])
def test_allowed_or_same_origin_write_reaches_the_app(api: Api, origin: str) -> None:
    res = reject(api, {"origin": origin, "content-type": "application/json"})
    assert res.status_code == 404 and code(res) == "DRAFT_NOT_FOUND"


def test_rejection_carries_cors_only_for_allowed_origins(api: Api) -> None:
    """거부 응답은 CORSMiddleware를 거치지 않는다. 허용 출처면 머리를 직접 붙여 화면이 415 본문을 읽고(검토 25 S2),
    낯선 출처와 Origin 없는 요청에는 붙이지 않는다."""
    dev = reject(api, {"origin": DEV_ORIGIN})
    assert dev.status_code == 415 and dev.headers["access-control-allow-origin"] == DEV_ORIGIN
    assert "Origin" in dev.headers["vary"]
    evil = reject(api, {"origin": EVIL, "content-type": "application/json"})
    assert evil.status_code == 403 and "access-control-allow-origin" not in evil.headers
    no_origin = reject(api, {})
    assert no_origin.status_code == 415 and "access-control-allow-origin" not in no_origin.headers


def test_write_without_origin_reaches_the_app(api: Api) -> None:
    """curl·CLI처럼 Origin을 보내지 않는 클라이언트는 막지 않는다(브라우저는 다른 출처의 쓰기에 Origin을 늘 붙인다)."""
    assert code(reject(api, {"content-type": "application/json"})) == "DRAFT_NOT_FOUND"


def test_foreign_origin_does_not_affect_reads(api: Api) -> None:
    """읽기는 CORS가 응답 읽기를 막는다. Origin 검사는 쓰기만 한다."""
    assert api.client.get("/api/v1/suppliers", headers={"origin": EVIL}).status_code == 200


def test_foreign_origin_upload_is_403_and_stores_nothing(api: Api) -> None:
    """multipart/form-data는 CORS 단순 요청이라 preflight가 없다. 업로드는 Origin 검사로 막는다."""
    res = api.client.post(DOCS, files={"file": ("spec01.md", b"# x")}, headers={"origin": EVIL})
    assert res.status_code == 403 and code(res) == "FORBIDDEN_ORIGIN"
    assert api.client.get("/api/v1/documents").json()["total"] == 0


# ---------------------------------------------------------------- Content-Type


@pytest.mark.parametrize("content_type", [None, "text/plain", "text/plain;charset=UTF-8",
                                          "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"])
def test_json_write_with_other_content_type_is_415(api: Api, content_type: str | None) -> None:
    headers = {} if content_type is None else {"content-type": content_type}
    res = reject(api, headers)
    assert res.status_code == 415 and code(res) == "UNSUPPORTED_MEDIA_TYPE"
    assert ApiError.model_validate(res.json()).error.details == {"expected": "application/json",
                                                                  "content_type": content_type}


@pytest.mark.parametrize("content_type", ["application/json", "application/json; charset=utf-8", "Application/JSON",
                                          "application/merge-patch+json"])
def test_json_write_with_json_content_type_reaches_the_app(api: Api, content_type: str) -> None:
    assert code(reject(api, {"content-type": content_type})) == "DRAFT_NOT_FOUND"


def test_patch_without_content_type_is_415(api: Api) -> None:
    res = api.client.patch("/api/v1/drafts/NOPE", content=b'{"edits": {}}')
    assert res.status_code == 415 and code(res) == "UNSUPPORTED_MEDIA_TYPE"


def test_bodyless_post_is_not_checked(api: Api) -> None:
    """A-02는 본문이 없다. Content-Type 없이 보내도 앱까지 간다(웹 client.ts도 본문 없이 보낸다)."""
    res = api.client.post("/api/v1/documents/NOPE/process")
    assert res.status_code == 404 and code(res) == "DOCUMENT_NOT_FOUND"


def test_upload_multipart_still_works(api: Api) -> None:
    doc = api.client.post(DOCS, files={"file": ("spec_01_hexbolt_clean.md", (SPECS / "spec_01_hexbolt_clean.md").read_bytes())},
                          headers={"origin": DEV_ORIGIN})
    assert doc.status_code == 201, doc.text
    assert api.process(doc.json()["doc_id"]).status_code == 202


def test_upload_with_json_body_is_415(api: Api) -> None:
    res = api.client.post(DOCS, json={"file": "x"})
    assert res.status_code == 415 and code(res) == "UNSUPPORTED_MEDIA_TYPE"
    assert ApiError.model_validate(res.json()).error.details == {"expected": "multipart/form-data",
                                                                  "content_type": "application/json"}


def test_batch_upload_multipart_passes_the_guard(api: Api) -> None:
    """A-26도 multipart를 받는다. 형식 검사(415 UNSUPPORTED_FILE_TYPE)는 라우트가 한다(가드가 막지 않았다는 뜻)."""
    res = api.client.post(BATCHES, files=[("archive", ("a.txt", b"not a zip"))])
    assert res.status_code == 415 and code(res) == "UNSUPPORTED_FILE_TYPE"
    assert code(api.client.post(BATCHES, content=b"x", headers={"content-type": "text/plain"})) == "UNSUPPORTED_MEDIA_TYPE"


# ---------------------------------------------------------------- 본문 경로 표(라우트 선언에서 만든다)


def openapi_body_kinds(openapi: dict[str, Any]) -> dict[tuple[str, str], str]:
    """OpenAPI requestBody로 본 (메서드, 경로) → 본문 종류. 표와 교차 확인용(검토 25 R2)."""
    kinds: dict[tuple[str, str], str] = {}
    for path, operations in openapi["paths"].items():
        for method, operation in operations.items():
            content = (operation.get("requestBody") or {}).get("content") or {}
            if method.upper() in UNSAFE_METHODS and content:
                kinds[(method.upper(), path)] = "form" if FORM_TYPES & set(content) else "json"
    return kinds


def test_body_routes_match_openapi_request_bodies() -> None:
    """라우트 선언(body_field)으로 만든 표가 OpenAPI requestBody와 같다. 숨긴 쓰기 라우트가 없으니 둘이 정확히 같아야 한다."""
    app = create_app()
    routes = body_routes(app.routes)
    kinds = {(r.method, r.path): r.kind for r in routes}
    assert kinds == openapi_body_kinds(app.openapi())
    assert {k for k, v in kinds.items() if v == "form"} == {("POST", DOCS), ("POST", BATCHES)}
    assert kinds[("PATCH", "/api/v1/drafts/{review_id}")] == "json"
    assert ("POST", "/api/v1/documents/{doc_id}/process") not in kinds  # 본문 없음
    for route in routes:  # 각 행은 자기 경로(자리 표시에 값)를 자기 종류로 찾는다
        sample = route.path.replace("{", "").replace("}", "")
        assert route_body_kind(route.method, sample, routes) == route.kind, route.path


class _Item(BaseModel):
    name: str


def _sample_app() -> FastAPI:
    app = FastAPI()
    router = APIRouter(prefix="/p")

    @router.post("/a/{x}")
    def by_template(x: str, item: _Item) -> None: ...

    @router.post("/a/b")
    def upload(file: UploadFile = File(...)) -> None: ...

    @router.post("/hidden", include_in_schema=False)
    def hidden(item: _Item) -> None: ...

    @router.post("/nobody")
    def nobody() -> None: ...

    app.include_router(router)
    return app


def test_body_routes_include_hidden_routes_and_put_static_paths_first() -> None:
    """include_in_schema=False 쓰기 라우트도 표에 든다(OpenAPI에는 없다). 고정 경로가 틀보다 먼저다."""
    app = _sample_app()
    routes = body_routes(app.routes)
    assert [(r.method, r.path, r.kind) for r in routes] == [
        ("POST", "/p/a/b", "form"), ("POST", "/p/hidden", "json"), ("POST", "/p/a/{x}", "json")]
    assert ("POST", "/p/hidden") not in openapi_body_kinds(app.openapi())
    assert route_body_kind("POST", "/p/a/b", routes) == "form" and route_body_kind("POST", "/p/a/c", routes) == "json"
    assert route_body_kind("GET", "/p/a/b", routes) is None and route_body_kind("POST", "/p/nobody", routes) is None
    assert isinstance(routes[0], BodyRoute)


def test_create_app_hands_the_table_to_the_guard() -> None:
    """표는 앱을 만들 때 한 번 만든다(첫 요청 때가 아니다). 만들지 못하면 create_app이 실패한다."""
    app = create_app()
    guard = next(m for m in app.user_middleware if m.cls is guards.RequestGuardMiddleware)
    assert {(r.method, r.path) for r in guard.kwargs["routes"]} == {(r.method, r.path) for r in body_routes(app.routes)}


@pytest.mark.parametrize("headers, expected", [
    ({}, False), ({"content-length": "0"}, False), ({"content-length": "12"}, True),
    ({"transfer-encoding": "chunked"}, True), ({"content-length": "x"}, True),
])
def test_has_body(headers: dict[str, str], expected: bool) -> None:
    assert has_body(Headers(headers=headers)) is expected


@pytest.mark.parametrize("content_type, kind, expected", [
    ("application/json", "json", True), ("application/problem+json", "json", True), ("application/jsonx", "json", False),
    ("text/json", "json", False), (None, "json", False), ("", "json", False),
    ("multipart/form-data; boundary=abc", "form", True), ("application/json", "form", False),
    ("application/x-www-form-urlencoded", "form", True), ("text/plain", "form", False), (None, "form", False),
])
def test_content_type_fits(content_type: str | None, kind: Any, expected: bool) -> None:
    assert content_type_fits(content_type, kind) is expected


def test_origin_allowed_same_origin_and_list() -> None:
    allowed = ("http://localhost:5173",)
    assert origin_allowed("http://127.0.0.1:8000", "http", "127.0.0.1:8000", allowed)
    assert origin_allowed("HTTP://LOCALHOST:5173", "http", "127.0.0.1:8000", allowed)
    assert not origin_allowed("https://127.0.0.1:8000", "http", "127.0.0.1:8000", allowed)
    assert not origin_allowed("null", "http", "127.0.0.1:8000", allowed)


# ---------------------------------------------------------------- 설정 검증


@pytest.mark.parametrize("field, value", [
    ("allowed_hosts", ()), ("allowed_hosts", ("*",)), ("allowed_hosts", ("*.example.com",)),
    ("allowed_hosts", ("localhost:8000",)), ("allowed_hosts", ("LOCALHOST",)), ("allowed_hosts", ("http://localhost",)),
    ("allowed_origins", ("null",)), ("allowed_origins", ("http://localhost:5173/",)),
    ("allowed_origins", ("localhost:5173",)), ("allowed_origins", ("http://LOCALHOST:5173",)),
    ("allowed_origins", ("*",)), ("allowed_origins", ("ftp://localhost",)),
])
def test_bad_guard_settings_are_rejected(field: str, value: tuple[str, ...]) -> None:
    good: dict[str, Any] = {"allowed_hosts": ("127.0.0.1",), "allowed_origins": ()}
    with pytest.raises(ValueError, match=field):
        RequestGuardSettings.model_validate({**good, field: value})


def test_good_guard_settings_are_accepted() -> None:
    cfg = RequestGuardSettings.model_validate({"allowed_hosts": ("127.0.0.1", "[::1]", "my-host.local"),
                                               "allowed_origins": ("http://[::1]:5173", "https://my-host.local")})
    assert cfg.allowed_hosts[1] == "[::1]"
