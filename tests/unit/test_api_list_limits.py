"""목록 API 상한·검색 조회 정리(B2-FIX-B).

- 쪽 번호 상한 PAGE_MAX(A-08·A-11·A-21·A-22): 상한까지는 빈 쪽, 넘으면 422 INVALID_REQUEST(A-29는 test_api_ontology.py)
- A-22 동시 검색 게이트(429 SEARCH_BUSY + Retry-After)와 후보 읽기 시한(503 SEARCH_TIMEOUT)
Neo4j 없이 메모리 제품 저장소로 돈다. 쪽 단위 묶음 읽기와 대기 목록 카드 묶음은 test_api_review_queue.py가 본다.
"""

from __future__ import annotations

import dataclasses
import logging
import math
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from registry import contract_examples as ex
from registry.api.app import create_app
from registry.api.gates import ConcurrencyGate
from registry.contracts import PAGE_MAX, SEARCH_SCHEMA_MAX_PAGE_SIZE, ApiError, PartSearchIn, ReviewQueueQuery
from registry.ontology.catalog import SLICE_BOUND
from registry.stores import product_repo
from registry.stores.neo4j_client import ReadTimedOut
from registry.stores.product_repo import CandidateScope, Neo4jProductRepo, SearchTimedOut
from tests.api_util import Api, ApiFactory, api_factory
from tests.conftest import part_no_format

SEARCH = "/api/v1/parts/search"
INT32_MAX = 2**31 - 1
# 쪽 크기 상한: A-08 500, A-11 200, A-21 200(계약), A-22 계약 경계 1000
LIST_ROUTES = {"/api/v1/parts": 500, "/api/v1/documents": 200, "/api/v1/review-queue": 200}


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    return make()


def code_of(res: Any) -> str:
    return ApiError.model_validate(res.json()).error.code


# ---------------------------------------------------------------- PAGE_MAX


def test_page_max_keeps_offsets_far_below_int32() -> None:
    """(PAGE_MAX-1) × 가장 큰 쪽 크기가 Neo4j 목록 조각 인덱스(32비트)·SKIP·SQLite OFFSET 경계 아래다(오버플로 500이 없다)."""
    largest = max(SEARCH_SCHEMA_MAX_PAGE_SIZE, *LIST_ROUTES.values())
    assert (PAGE_MAX - 1) * largest * 10 < INT32_MAX  # 열 배 넘게 여유
    assert SLICE_BOUND == INT32_MAX


@pytest.mark.parametrize("model", [ReviewQueueQuery, PartSearchIn])
def test_contract_page_fields_publish_the_bound(model: type[Any]) -> None:
    """계약 JSON Schema에 상한이 나간다(화면 타입·예시 검사가 같은 경계를 본다)."""
    page = model.model_json_schema(by_alias=True)["properties"]["page"]
    assert (page["minimum"], page["maximum"]) == (1, PAGE_MAX)


@pytest.mark.parametrize("path", LIST_ROUTES)
def test_list_page_max_is_empty_page(api: Api, path: str) -> None:
    res = api.client.get(path, params={"page": PAGE_MAX, "size": LIST_ROUTES[path]})
    assert res.status_code == 200, res.text
    assert res.json()["items"] == [] and res.json()["page"] == PAGE_MAX


@pytest.mark.parametrize("page", [PAGE_MAX + 1, 2**63, 10**30])
@pytest.mark.parametrize("path", LIST_ROUTES)
def test_list_page_over_max_is_422(api: Api, path: str, page: int) -> None:
    """예전에는 (page-1)*size가 int64를 넘으면 sqlite3 OverflowError·Neo4j SKIP 오류로 500이었다."""
    res = api.client.get(path, params={"page": page, "size": LIST_ROUTES[path]})
    assert res.status_code == 422 and code_of(res) == "INVALID_REQUEST", res.text
    assert res.json()["error"]["details"]["errors"][0]["loc"] == ["query", "page"]


def test_search_page_max_is_empty_page(api: Api) -> None:
    res = api.client.post(SEARCH, json={**ex.SEARCH_BOLT_M8_STAINLESS, "page": PAGE_MAX})
    assert res.status_code == 200, res.text
    assert res.json()["items"] == [] and res.json()["total"] == 2


@pytest.mark.parametrize("page", [PAGE_MAX + 1, 10**30])
def test_search_page_over_max_is_422(api: Api, page: int) -> None:
    res = api.client.post(SEARCH, json={**ex.SEARCH_BOLT_M8_STAINLESS, "page": page})
    assert res.status_code == 422 and code_of(res) == "INVALID_REQUEST", res.text
    assert res.json()["error"]["details"]["errors"][0]["loc"] == ["body", "page"]


# ---------------------------------------------------------------- A-22 동시 검색 게이트


def with_gate(api: Api, gate: ConcurrencyGate) -> TestClient:
    return TestClient(create_app(dataclasses.replace(api.services, search_gate=gate)))


def test_search_gate_full_is_429_with_retry_after(api: Api) -> None:
    gate = ConcurrencyGate(1)
    client = with_gate(api, gate)
    release = gate.try_enter()  # 다른 검색이 자리를 쥐고 있다
    timeout = api.services.settings.part_search.query_timeout_seconds
    res = client.post(SEARCH, json=ex.SEARCH_BOLT_M8_STAINLESS)
    assert res.status_code == 429 and code_of(res) == "SEARCH_BUSY", res.text
    assert res.json()["error"]["details"] == {"max_concurrent": 1, "retry_after_seconds": math.ceil(timeout)}
    assert res.headers["Retry-After"] == str(math.ceil(timeout))
    release()
    assert client.post(SEARCH, json=ex.SEARCH_BOLT_M8_STAINLESS).status_code == 200


@pytest.mark.parametrize("body", [ex.SEARCH_BOLT_M8_STAINLESS, ex.SEARCH_INVALID,
                                  {"class_code": "Nope", "criteria": [{"kind": "equals", "prop_key": "x", "value": "1"}]}],
                         ids=["ok", "invalid_criteria", "class_not_found"])
def test_search_releases_the_slot_on_every_outcome(api: Api, body: dict[str, Any]) -> None:
    """성공·오류 어느 쪽이든 자리를 놓는다(상한 1로 두 번 연달아 부를 수 있다)."""
    client = with_gate(api, ConcurrencyGate(1))
    first, second = client.post(SEARCH, json=body), client.post(SEARCH, json=body)
    assert first.status_code == second.status_code != 429


def test_search_properties_route_is_not_gated(api: Api) -> None:
    """A-23(스냅샷만 읽음)은 게이트 밖이다."""
    gate = ConcurrencyGate(1)
    gate.try_enter()
    assert with_gate(api, gate).get("/api/v1/classes/Bolt/search-properties").status_code == 200


# ---------------------------------------------------------------- A-22 후보 읽기 시한


@dataclasses.dataclass
class _SlowProducts:
    """search_candidates만 시한 초과를 내는 제품 저장소(나머지는 안쪽 구현)."""

    inner: Any

    def search_candidates(self, scopes: Sequence[CandidateScope], limit: int) -> list[dict[str, Any]]:
        raise SearchTimedOut(2.5)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def test_search_timeout_is_503(api: Api) -> None:
    ctx = dataclasses.replace(api.services.ctx, products=_SlowProducts(api.services.ctx.products))
    gate = ConcurrencyGate(1)
    client = TestClient(create_app(dataclasses.replace(api.services, ctx=ctx, search_gate=gate)))
    res = client.post(SEARCH, json=ex.SEARCH_BOLT_M8_STAINLESS)
    assert res.status_code == 503 and code_of(res) == "SEARCH_TIMEOUT", res.text
    assert res.json()["error"]["details"] == {"timeout_seconds": 2.5}
    gate.try_enter()()  # 시한 초과에도 자리를 놓았다(잡고 바로 놓을 수 있다)


@dataclasses.dataclass
class _StubClient:
    """Neo4jClient 대역: 어느 읽기를 불렀는지 남기고, timed_error가 있으면 read_timed에서 던진다."""

    calls: list[tuple[str, float | None]] = dataclasses.field(default_factory=list)
    timed_error: Exception | None = None

    def read(self, fn: Callable[..., Any], **kwargs: Any) -> Any:
        self.calls.append(("read", None))
        return []

    def read_timed(self, fn: Callable[..., Any], timeout_seconds: float, **kwargs: Any) -> Any:
        self.calls.append(("read_timed", timeout_seconds))
        if self.timed_error is not None:
            raise self.timed_error
        return []


SCOPES = [CandidateScope(("HexBolt",), None)]


def test_neo4j_repo_uses_timed_read_only_when_configured() -> None:
    plain, timed = _StubClient(), _StubClient()
    Neo4jProductRepo(plain, fmt=part_no_format()).search_candidates(SCOPES, 10)  # type: ignore[arg-type]
    Neo4jProductRepo(timed, fmt=part_no_format(),  # type: ignore[arg-type]
                     search_timeout_seconds=3.0).search_candidates(SCOPES, 10)
    assert plain.calls == [("read", None)] and timed.calls == [("read_timed", 3.0)]


def test_neo4j_repo_turns_read_timeout_into_search_timed_out() -> None:
    client = _StubClient(timed_error=ReadTimedOut(3.0))
    repo = Neo4jProductRepo(client, fmt=part_no_format(), search_timeout_seconds=3.0)  # type: ignore[arg-type]
    with pytest.raises(SearchTimedOut) as caught:
        repo.search_candidates(SCOPES, 10)
    assert caught.value.timeout_seconds == 3.0


# ---------------------------------------------------------------- 후보 읽기 LIMIT 두 배 재읽기 로그


@dataclasses.dataclass
class _Tx:
    """tx.run 대역: 부를 때마다 batches에서 한 묶음을 돌려주고 LIMIT 값을 남긴다."""

    batches: list[list[str]]
    limits: list[int] = dataclasses.field(default_factory=list)

    def run(self, query: str, **params: Any) -> list[dict[str, Any]]:
        self.limits.append(params["limit"])
        return [{"part_no": no, "class_code": "HexBolt", "values": {}, "created_at": None, "created_ms": None}
                for no in self.batches.pop(0)]


def test_read_scope_logs_when_it_doubles_the_limit(caplog: pytest.LogCaptureFixture) -> None:
    tx = _Tx([["A", "A"], ["A", "B"]])  # 첫 읽기가 LIMIT을 채웠는데 같은 품목이 두 번 나와 새 품목이 모자란다
    found: dict[str, dict[str, Any]] = {}
    with caplog.at_level(logging.INFO, logger=product_repo.__name__):
        product_repo._read_scope(tx, CandidateScope(("HexBolt",), None), 2, found)
    assert tx.limits == [2, 4] and sorted(found) == ["A", "B"]
    assert [r.levelno for r in caplog.records] == [logging.INFO] and "LIMIT을 4로" in caplog.records[0].getMessage()


def test_read_scope_does_not_log_without_rereading(caplog: pytest.LogCaptureFixture) -> None:
    tx = _Tx([["A", "B"]])  # LIMIT을 채웠고 새 품목도 다 찼다: 다시 읽지 않는다
    with caplog.at_level(logging.INFO, logger=product_repo.__name__):
        product_repo._read_scope(tx, CandidateScope(("HexBolt",), None), 2, {})
    assert tx.limits == [2] and caplog.records == []
