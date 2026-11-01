"""부품 속성 검색 웹 API(CR-005 A-22 POST /parts/search, A-23 GET /classes/{code}/search-properties). 메모리 저장소·시드로.

판단(해석·일치·점수)은 test_part_search.py가 본다. 여기서는 라우트가 part_search·views를 부르고 예외를 오류 본문으로
바꾸는지(PS1·PS2·PS14·PS16)와 계약 예시가 실제 응답과 같은지를 본다.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from registry import contract_examples as ex
from registry.api.app import create_app
from registry.contracts import (
    SEARCH_SCHEMA_MAX_CRITERIA, SEARCH_SCHEMA_MAX_PAGE_SIZE, SEARCH_SCHEMA_MAX_TEXT, ApiError, CriterionError,
    PartSearchPage, SearchPropertyView,
)
from tests.api_util import Api, ApiFactory, api_factory

SEARCH = "/api/v1/parts/search"


def props_url(class_code: str) -> str:
    return f"/api/v1/classes/{class_code}/search-properties"


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    return make()


def with_part_search(api: Api, **changes: Any) -> TestClient:
    """settings.part_search 값을 바꾼 앱(같은 저장소)."""
    conf = api.services.settings
    conf = conf.model_copy(update={"part_search": conf.part_search.model_copy(update=changes)})
    return TestClient(create_app(dataclasses.replace(api.services, settings=conf)))


def search(client: TestClient, body: dict[str, Any]) -> Any:
    return client.post(SEARCH, json=body)


def page_of(res: Any) -> dict[str, Any]:
    """200 응답을 계약으로 검증하고 created_at을 예시의 표시 시각으로 맞춘다(시드 적재 시각은 실행마다 다르다)."""
    assert res.status_code == 200, res.text
    data = PartSearchPage.model_validate(res.json()).model_dump(mode="json")
    for item in data["items"]:
        item["created_at"] = ex.SEARCH_CREATED_AT
    return data


def error_of(res: Any, status: int, code: str) -> dict[str, Any]:
    assert res.status_code == status, res.text
    body = ApiError.model_validate(res.json())
    assert body.error.code == code
    return res.json()


def test_openapi_lists_search_routes() -> None:
    """A-22·A-23 경로(DECLARED 목록은 test_api.py가 9.2절 원래 경로만 갖는다)."""
    paths = TestClient(create_app()).get("/openapi.json").json()["paths"]
    assert "post" in paths["/api/v1/parts/search"]
    assert "get" in paths["/api/v1/classes/{class_code}/search-properties"]


# ---------------------------------------------------------------- A-22 성공: 계약 예시 = 실제 응답


def test_bolt_m8_stainless_range_matches_example(api: Api) -> None:
    """Bolt + M8 + Stainless + 25~35 → P-00000000001·P-00000000003(M10인 P-00000000002는 블로킹 키로 읽지도 않는다)."""
    assert page_of(search(api.client, ex.SEARCH_BOLT_M8_STAINLESS)) == ex.search_page_bolt_m8_stainless()


def test_similar_matches_example(api: Api) -> None:
    """similar: 블로킹은 반드시 일치, 핵심 속성 하나가 어긋난 품목은 점수가 낮아 뒤에 온다."""
    assert page_of(search(api.client, ex.SEARCH_SIMILAR)) == ex.search_page_similar()


def test_leaf_class_narrows_scope(api: Api) -> None:
    page = page_of(search(api.client, {**ex.SEARCH_BOLT_M8_STAINLESS, "class_code": "HexBolt"}))
    assert [i["part_no"] for i in page["items"]] == ["P-00000000001"] and page["class_code"] == "HexBolt"


def test_range_min_only_converts_unit(api: Api) -> None:
    page = page_of(search(api.client, ex.SEARCH_RANGE_MIN_ONLY))
    (criterion,) = page["criteria"]
    assert (criterion["min"], criterion["max"], criterion["display"]) == (25.0, None, "길이 ≥ 25 mm")
    assert sorted(i["part_no"] for i in page["items"]) == ["P-00000000001", "P-00000000002"]  # 30·40 mm


def test_similar_range_scores_below_one(api: Api) -> None:
    body = {"class_code": "Bolt", "mode": "similar", "criteria": [
        {"kind": "equals", "prop_key": "threadSize", "value": "M8"},
        {"kind": "range", "prop_key": "length", "max": "29", "min": "28"}]}
    page = page_of(search(api.client, body))
    assert [i["part_no"] for i in page["items"]] == ["P-00000000001", "P-00000000003"]
    assert all(i["score"] < 1 for i in page["items"])
    assert [m["hit"] for m in page["items"][0]["matched"]] == [True, False]
    assert page["criteria"][1]["display"] == "길이 28~29 mm"


def test_paging_and_default_size(api: Api) -> None:
    body = {"class_code": "Bolt", "criteria": [{"kind": "range", "prop_key": "length", "min": "1"}]}
    first = page_of(search(api.client, body))
    assert (first["size"], first["total"], len(first["items"])) == (api.services.settings.part_search.page_size, 3, 3)
    second = page_of(search(api.client, {**body, "size": 2, "page": 2}))
    assert (second["total"], len(second["items"])) == (3, 1)
    assert second["items"][0]["part_no"] == first["items"][2]["part_no"]


def test_missing_value_is_none_in_matched(api: Api) -> None:
    """Bolt 범위의 일부 리프에만 있는 속성(flangeDiameter): 그 속성이 없는 품목은 hit·display가 None이다."""
    body = {"class_code": "Bolt", "mode": "similar", "criteria": [
        {"kind": "equals", "prop_key": "threadSize", "value": "M8"},
        {"kind": "equals", "prop_key": "flangeDiameter", "value": "17"}]}
    page = page_of(search(api.client, body))
    by_no = {i["part_no"]: i["matched"][1] for i in page["items"]}
    assert by_no["P-00000000003"] == {"prop_key": "flangeDiameter", "hit": True, "display": "17 mm"}
    assert by_no["P-00000000001"] == {"prop_key": "flangeDiameter", "hit": None, "display": None}


# ---------------------------------------------------------------- A-22 오류


def test_unknown_class_is_404(api: Api) -> None:
    res = search(api.client, {"class_code": "Nope", "criteria": [{"kind": "equals", "prop_key": "x", "value": "1"}]})
    assert error_of(res, 404, "CLASS_NOT_FOUND")["error"]["details"] == {"class_code": "Nope"}


LONG = "x" * (SEARCH_SCHEMA_MAX_TEXT + 1)
EQ = {"kind": "equals", "prop_key": "threadSize", "value": "M8"}
BAD_SHAPES = {
    "kind 없음": {"class_code": "Bolt", "criteria": [{"prop_key": "threadSize", "value": "M8"}]},
    "range에 끝 없음": {"class_code": "Bolt", "criteria": [{"kind": "range", "prop_key": "length"}]},
    "equals에 min": {"class_code": "Bolt", "criteria": [{**EQ, "min": "1"}]},
    "빈 조건": {"class_code": "Bolt", "criteria": []},
    "조건 65개": {"class_code": "Bolt", "criteria": [EQ] * (SEARCH_SCHEMA_MAX_CRITERIA + 1)},
    "257자 값": {"class_code": "Bolt", "criteria": [{**EQ, "value": LONG}]},
    "257자 분류": {"class_code": LONG, "criteria": [EQ]},
    "size 1001": {"class_code": "Bolt", "criteria": [EQ], "size": SEARCH_SCHEMA_MAX_PAGE_SIZE + 1},
    "page 0": {"class_code": "Bolt", "criteria": [EQ], "page": 0},
    "모르는 mode": {"class_code": "Bolt", "criteria": [EQ], "mode": "any"},
}


@pytest.mark.parametrize("body", BAD_SHAPES.values(), ids=BAD_SHAPES.keys())
def test_shape_errors_are_invalid_request(api: Api, body: dict[str, Any]) -> None:
    error_of(search(api.client, body), 422, "INVALID_REQUEST")


def test_size_over_settings_limit_is_invalid_request(api: Api) -> None:
    limit = api.services.settings.part_search.max_page_size
    res = search(api.client, {"class_code": "Bolt", "criteria": [EQ], "size": limit + 1})
    assert error_of(res, 422, "INVALID_REQUEST")["error"]["details"] == {"size": limit + 1, "max_page_size": limit}


def test_invalid_criteria_matches_example(api: Api) -> None:
    body = error_of(search(api.client, ex.SEARCH_INVALID), 422, "INVALID_CRITERIA")
    assert body == ex.invalid_criteria_error()
    for err in body["error"]["details"]["errors"]:
        CriterionError.model_validate(err)


def test_too_many_criteria_reported_once(api: Api) -> None:
    limit = api.services.settings.part_search.max_criteria
    criteria = [{"kind": "equals", "prop_key": f"p{i}", "value": "1"} for i in range(limit + 1)]
    body = error_of(search(api.client, {"class_code": "Bolt", "criteria": criteria}), 422, "INVALID_CRITERIA")
    (err,) = body["error"]["details"]["errors"]
    assert (err["index"], err["reason"]) == (None, "too_many_criteria")


def test_search_too_broad_matches_example(api: Api) -> None:
    """후보가 max_scan을 넘으면 조용히 자르지 않고 422(PS11). 좁히지 않은 계열의 블로킹 속성을 알린다."""
    client = with_part_search(api, max_scan=1)
    assert error_of(search(client, ex.SEARCH_TOO_BROAD), 422, "SEARCH_TOO_BROAD") == ex.search_too_broad_error(1)
    narrowed = search(client, {"class_code": "HexFlangeBolt", "criteria": [EQ]})  # 블로킹 키로 1건만 읽는다
    assert narrowed.status_code == 200 and page_of(narrowed)["scanned"] == 1


def test_search_writes_nothing(api: Api) -> None:
    """읽기 전용: 검색 뒤에도 운영 DB 검토 건·제품 품목이 그대로다."""
    before = api.client.get("/api/v1/parts").json()
    search(api.client, ex.SEARCH_BOLT_M8_STAINLESS)
    search(api.client, ex.SEARCH_INVALID)
    assert api.client.get("/api/v1/parts").json() == before
    assert api.client.get("/api/v1/documents").json()["total"] == 0


# ---------------------------------------------------------------- A-23


def test_search_properties_for_bolt(api: Api) -> None:
    res = api.client.get(props_url("Bolt"))
    assert res.status_code == 200, res.text
    views = [SearchPropertyView.model_validate(v).model_dump(mode="json") for v in res.json()]
    by_key = {v["prop_key"]: v for v in views}
    assert views[0]["prop_key"] == "threadSize" and views[0]["blocking"] is True  # 핵심 속성 먼저(PS3)
    assert by_key["material"] == ex.search_property_material()
    assert by_key["length"]["kinds"] == ["equals", "range"] and by_key["length"]["canonical_unit"] == "mm"
    assert by_key["flangeDiameter"]["partial"] is True  # HexFlangeBolt에만 있다


def test_search_properties_leaf_has_no_partial(api: Api) -> None:
    views = api.client.get(props_url("HexBolt")).json()
    assert views and not any(v["partial"] for v in views)
    assert "flangeDiameter" not in {v["prop_key"] for v in views}


def test_search_properties_unknown_class_is_404(api: Api) -> None:
    body = error_of(api.client.get(props_url("Nope")), 404, "CLASS_NOT_FOUND")
    assert body["error"]["details"] == {"class_code": "Nope"}
