"""웹 API 골격과 조회 경로(PRD 9.2절). 흐름 전체는 test_api_flow.py."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from registry.api.app import create_app
from registry.config import PROJECT_ROOT
from registry.contracts import CONTRACT_VERSION, ApiError, ClassNode, PartPage, PartView, SupplierView
from registry.stores.memory_product_repo import InMemoryProductRepo
from tests.api_util import ONTOLOGY, Api, ApiFactory, api_factory
from tests.conftest import part_no_format

# 9.2절 표의 경로 전부(A-01~A-16)
DECLARED = [
    ("POST", "/api/v1/documents"), ("POST", "/api/v1/documents/{doc_id}/process"),
    ("GET", "/api/v1/documents/{doc_id}/status"), ("GET", "/api/v1/documents"),
    ("GET", "/api/v1/drafts/{review_id}"), ("PATCH", "/api/v1/drafts/{review_id}"),
    ("POST", "/api/v1/drafts/{review_id}/apply"), ("POST", "/api/v1/drafts/{review_id}/approve"),
    ("POST", "/api/v1/drafts/{review_id}/reject"), ("POST", "/api/v1/drafts/{review_id}/class"),
    ("GET", "/api/v1/actions/{action_id}"), ("GET", "/api/v1/parts"), ("GET", "/api/v1/parts/{part_no}"),
    ("GET", "/api/v1/parts/{part_no}/export"), ("GET", "/api/v1/suppliers"), ("GET", "/api/v1/classes"),
]


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    return make()


def error_code(res: object) -> str:
    return ApiError.model_validate(res.json()).error.code  # type: ignore[attr-defined]


def test_health() -> None:
    res = TestClient(create_app()).get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "contract_version": CONTRACT_VERSION}


def test_openapi_lists_all_routes() -> None:
    paths = TestClient(create_app()).get("/openapi.json").json()["paths"]
    for method, path in DECLARED:
        assert method.lower() in paths[path], path


def test_cors_allows_vite_dev_server() -> None:
    res = TestClient(create_app()).options(
        "/api/health", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_invalid_request_uses_error_format(api: Api) -> None:
    res = api.post("R1", "reject", reviewer="kim", review_round=1, reject_reason="BAD")
    assert res.status_code == 422 and error_code(res) == "INVALID_REQUEST"


def test_not_found_uses_error_format(api: Api) -> None:
    assert error_code(api.client.get("/api/v1/drafts/NOPE")) == "DRAFT_NOT_FOUND"
    assert error_code(api.client.get("/api/v1/documents/NOPE/status")) == "DOCUMENT_NOT_FOUND"
    assert error_code(api.client.get("/api/v1/actions/NOPE-r1")) == "ACTION_NOT_FOUND"
    assert error_code(api.client.get("/api/v1/parts/NOPE")) == "PART_NOT_FOUND"


def test_suppliers_classes_and_seed_parts(api: Api) -> None:
    suppliers = [SupplierView.model_validate(s) for s in api.client.get("/api/v1/suppliers").json()]
    assert [s.code for s in suppliers] == ["SupplierA", "SupplierB"]
    tree = [ClassNode.model_validate(n) for n in api.client.get("/api/v1/classes").json()]
    assert [n.code for n in tree] == ["MechanicalPart"] and tree[0].part_count == 3 and not tree[0].leaf

    page = PartPage.model_validate(api.client.get("/api/v1/parts", params={"class": "Bolt"}).json())
    assert sorted(p.part_no for p in page.items) == ["P-00000000001", "P-00000000002", "P-00000000003"]  # 상위 클래스는 하위 전부
    flange = PartPage.model_validate(api.client.get("/api/v1/parts", params={"class": "HexFlangeBolt"}).json())
    assert [p.part_no for p in flange.items] == ["P-00000000003"] and flange.items[0].label.startswith("육각플랜지볼트")
    search = PartPage.model_validate(api.client.get("/api/v1/parts", params={"q": "p-0000000000"}).json())
    assert search.total == 3  # 품번 일부, 대소문자 무시
    search = PartPage.model_validate(api.client.get("/api/v1/parts", params={"q": "00000000002"}).json())
    assert [p.part_no for p in search.items] == ["P-00000000002"]
    paged = PartPage.model_validate(api.client.get("/api/v1/parts", params={"size": 2, "page": 2}).json())
    assert paged.total == 3 and len(paged.items) == 1

    part = PartView.model_validate(api.client.get("/api/v1/parts/P-00000000001").json())
    assert part.label == "육각볼트 M8 30mm SUS304 아연도금" and part.path_labels[-1] == "육각볼트"
    assert [(s.supplier, s.supplier_part_no, s.source) for s in part.supplier_parts] == [("SupplierB", "HB-0830", "seed")]
    assert part.origin == "seed"  # 서버가 준 출처(CR-002 D10). 화면은 이 값으로 문구만 고른다
    length = next(v for v in part.values if v.prop_key == "length")
    assert (length.value, length.unit, length.display) == (30.0, "mm", "30 mm")
    exported = api.client.get("/api/v1/parts/P-00000000001/export").json()
    assert exported["values"]["material"] == "SUS304" and exported["doc_ids"] == []


class _BeforeMigration(InMemoryProductRepo):
    """출처 기록이 없는 품목(이전 전 데이터)을 흉내 낸다. 저장소는 추정하지 않고 record_origin None을 그대로 준다(CR-002 D10)."""

    def get_part_detail(self, part_no: str) -> dict[str, Any] | None:
        detail = super().get_part_detail(part_no)
        return None if detail is None else {**detail, "record_origin": None}


def test_part_without_provenance_is_409_only_on_detail(make: ApiFactory) -> None:
    """A-09만 409 PROVENANCE_MISSING이다. 출처를 쓰지 않는 A-08 목록·A-10 내보내기는 이전 전에도 200, 없는 품번은 404."""
    repo = _BeforeMigration.from_seed(ONTOLOGY.compiled, PROJECT_ROOT / "data" / "seed", fmt=part_no_format())
    api = make(products=repo)
    res = api.client.get("/api/v1/parts/P-00000000001")
    assert res.status_code == 409
    error = ApiError.model_validate(res.json()).error
    assert error.code == "PROVENANCE_MISSING"
    assert error.details == {"part_no": "P-00000000001", "command": "registry migrate parts --apply"}
    assert "registry migrate parts --apply" in error.message
    assert api.client.get("/api/v1/parts/P-00000000001/export").status_code == 200
    listed = api.client.get("/api/v1/parts")
    assert listed.status_code == 200 and PartPage.model_validate(listed.json()).total == 3
    assert api.client.get("/api/v1/parts/NOPE").status_code == 404
