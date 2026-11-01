"""요청 출처 검사(BUG-006, api/guards.py): Host(DNS rebinding), 쓰기 요청의 Origin, JSON 경로의 Content-Type.
동기 실행기 TestClient(tests/api_util)로 실제 라우트를 부른다. TestClient의 기본 Host는 testserver다(settings에 있다)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from registry.api import app as app_module
from registry.api.app import DEV_ORIGINS, create_app
from registry.api.guards import (
    BodyRoute, body_routes, content_type_fits, has_body, host_name, origin_allowed, route_body_kind,
)
from registry.config import RequestGuardSettings, Settings, load_settings
from registry.context import build_backend
from registry.contracts import ApiError
from starlette.datastructures import Headers
from tests.api_util import SPECS, Api, ApiFactory, api_factory
from tests.conftest import TEST_ENV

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


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "127.0.0.1.evil.example", "localhost.", "0.0.0.0:8000"])
def test_foreign_host_is_400(api: Api, host: str) -> None:
    res = api.client.get("/api/v1/suppliers", headers={"host": host})
    assert res.status_code == 400 and code(res) == "INVALID_HOST"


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


def test_health_is_guarded_in_the_real_lifespan(monkeypatch: pytest.MonkeyPatch) -> None:
    """수명 주기(context.build_backend)로 띄운 앱도 같은 검사를 한다. 데모 백엔드라 Neo4j·LLM이 없다."""
    settings = load_settings(environ={**TEST_ENV, "REGISTRY_BACKEND": "gold"}, dotenv_path=None)
    backend = build_backend(settings)
    monkeypatch.setattr(app_module, "get_settings", lambda: settings)
    monkeypatch.setattr(app_module, "build_backend", lambda _settings: backend)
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


def test_guard_is_off_without_services() -> None:
    """수명 주기 전(서비스 없음)에는 검사하지 않는다. 실제 서버는 수명 주기가 서비스를 넣은 뒤에야 요청을 받는다."""
    assert TestClient(create_app()).get("/api/health", headers={"host": "evil.example"}).status_code == 200


# ---------------------------------------------------------------- 본문 경로 표(OpenAPI에서 읽는다)


def test_body_routes_cover_every_write_with_a_body() -> None:
    routes = body_routes(create_app().openapi())
    kinds = {(r.method, r.path): r.kind for r in routes}
    assert kinds[("POST", DOCS)] == "form" and kinds[("POST", BATCHES)] == "form"
    assert {k for k, v in kinds.items() if v == "form"} == {("POST", DOCS), ("POST", BATCHES)}
    assert kinds[("PATCH", "/api/v1/drafts/{review_id}")] == "json"
    assert ("POST", "/api/v1/documents/{doc_id}/process") not in kinds  # 본문 없음
    for route in routes:  # 각 행은 자기 경로(자리 표시에 값)를 자기 종류로 찾는다
        sample = route.path.replace("{", "").replace("}", "")
        assert route_body_kind(route.method, sample, routes) == route.kind, route.path


def test_static_paths_win_over_templates() -> None:
    openapi = {"paths": {
        "/a/{x}": {"post": {"requestBody": {"content": {"application/json": {}}}}},
        "/a/b": {"post": {"requestBody": {"content": {"multipart/form-data": {}}}}},
    }}
    routes = body_routes(openapi)
    assert [r.path for r in routes] == ["/a/b", "/a/{x}"]
    assert route_body_kind("POST", "/a/b", routes) == "form" and route_body_kind("POST", "/a/c", routes) == "json"
    assert route_body_kind("GET", "/a/b", routes) is None
    assert isinstance(routes[0], BodyRoute)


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
