from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from registry.api.app import create_app
from registry.contracts import CONTRACT_VERSION, ApiError

client = TestClient(create_app())

# 9.2절 표의 경로 전부(A-01~A-16)
DECLARED = [
    ("POST", "/api/v1/documents", {"files": {"file": ("spec_03.txt", b"BOLT", "text/plain")}}),
    ("POST", "/api/v1/documents/D1/process", {}),
    ("GET", "/api/v1/documents/D1/status", {}),
    ("GET", "/api/v1/documents", {}),
    ("GET", "/api/v1/drafts/R1", {}),
    ("PATCH", "/api/v1/drafts/R1", {"json": {"edits": {"material": "SUS304"}, "reviewer": "kim", "review_round": 1}}),
    ("POST", "/api/v1/drafts/R1/apply", {"json": {"reviewer": "kim", "review_round": 1}}),
    ("POST", "/api/v1/drafts/R1/approve", {"json": {"reviewer": "kim", "review_round": 1, "link_to": "B-10234"}}),
    ("POST", "/api/v1/drafts/R1/reject", {"json": {"reviewer": "kim", "review_round": 1, "reject_reason": "NOT_PART"}}),
    ("POST", "/api/v1/drafts/R1/class", {"json": {"reviewer": "kim", "review_round": 1, "class_code": "HexBolt"}}),
    ("GET", "/api/v1/actions/R1-r1", {}),
    ("GET", "/api/v1/parts", {}),
    ("GET", "/api/v1/parts/B-10234", {}),
    ("GET", "/api/v1/parts/B-10234/export", {}),
    ("GET", "/api/v1/suppliers", {}),
    ("GET", "/api/v1/classes", {}),
]


def test_health() -> None:
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "contract_version": CONTRACT_VERSION}


@pytest.mark.parametrize(("method", "path", "kwargs"), DECLARED)
def test_declared_routes_return_501_in_error_format(method: str, path: str, kwargs: dict[str, object]) -> None:
    res = client.request(method, path, **kwargs)  # type: ignore[arg-type]
    assert res.status_code == 501, res.text
    assert ApiError.model_validate(res.json()).error.code == "NOT_IMPLEMENTED"


def test_invalid_request_uses_error_format() -> None:
    res = client.post("/api/v1/drafts/R1/reject", json={"reviewer": "kim", "review_round": 1, "reject_reason": "BAD"})
    assert res.status_code == 422
    assert ApiError.model_validate(res.json()).error.code == "INVALID_REQUEST"


def test_openapi_lists_all_routes() -> None:
    paths = client.get("/openapi.json").json()["paths"]
    for method, path, _ in DECLARED:
        template = (path.replace("/D1", "/{doc_id}").replace("/R1-r1", "/{action_id}")
                    .replace("/R1", "/{review_id}").replace("/B-10234", "/{part_no}"))
        assert method.lower() in paths[template], template


def test_cors_allows_vite_dev_server() -> None:
    res = client.options("/api/health", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"
