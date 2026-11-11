"""A-42·A-43 적합성 판정 API(POST /api/v1/fit/judge, /fit/judge-batch). 읽기 전용 참고 판정이다.
시험용 온톨로지(기준 사본 + holeDepth + fit_check 규칙, tests/fit_util)로 동기 TestClient를 만든다. 규칙의 숫자는 시험용 가정이다."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from registry import contract_examples as ex
from registry import contracts as c
from registry.api.body_limit import compile_limits, limit_for
from registry.ontology.source import FileOntologySource
from tests.api_util import Api, ApiFactory, api_factory
from tests.fit_util import CONTEXT_RULE, STACK_RULE, context_rule, fit_source, stack_rule

JUDGE = "/api/v1/fit/judge"
BATCH = "/api/v1/fit/judge-batch"


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory, tmp_path: Path) -> Api:
    return make(ontology=FileOntologySource(fit_source(tmp_path / "fit-ontology", context_rule(), stack_rule())))


def line(length: str, depth: str = "16", **rest: Any) -> dict[str, Any]:
    return {"class_code": "HexBolt", "values": {"length": {"value": length}}, "context": {"holeDepth": {"value": depth}}, **rest}


# ---------------------------------------------------------------- A-42


def test_judge_returns_the_plain_verdict(api: Api) -> None:
    res = api.client.post(JUDGE, json=line("16", client_ref="bom-3"))
    assert res.status_code == 200, res.text
    view = c.FitJudgementView.model_validate(res.json())
    assert (view.verdict, view.client_ref, view.class_code) == ("no", "bom-3", "HexBolt")
    assert view.reasons[0].text == "볼트 길이 16 mm은(는) 18 mm 이상이어야 하는데 2 mm 모자랍니다(홈 깊이 16 mm + 여유 2 mm)"
    assert view.ontology_version == api.services.ctx.ontology.current_version()


def test_judge_converts_units_on_the_server(api: Api) -> None:
    body = {"class_code": "HexBolt", "values": {"length": {"value": "0.75", "unit": "inch"}},
            "context": {"holeDepth": {"value": "12.5"}}}
    view = api.client.post(JUDGE, json=body).json()
    assert view["verdict"] == "ok"
    assert view["rules"][0]["subject"]["value"] == 19.05


@pytest.mark.parametrize(("name", "make_response"), [
    ("FitJudgeIn.hole_depth_shortfall", "FitJudgementView.shortfall"),
    ("FitJudgeIn.inch_approximate", "FitJudgementView.approximate"),
    ("FitJudgeIn.missing_context", "FitJudgementView.missing_context"),
])
def test_contract_examples_round_trip_through_the_api(api: Api, name: str, make_response: str) -> None:
    """요청 예시를 보내면 응답 예시와 같은 값이 온다(계약 예시가 실제 API 출력과 같다)."""
    examples = ex.fit_examples()
    res = api.client.post(JUDGE, json=examples[name][1])
    assert res.status_code == 200
    assert res.json() == examples[make_response][1]


def test_judge_is_read_only(api: Api) -> None:
    """GET·PUT은 없고, 판정을 해도 문서·부품·검토 대기열이 늘지 않는다."""
    def counts() -> tuple[int, int]:
        return api.client.get("/api/v1/documents").json()["total"], api.client.get("/api/v1/parts").json()["total"]

    before = counts()
    assert api.client.get(JUDGE).status_code == 405
    assert api.client.put(JUDGE, json=line("20")).status_code == 405
    assert api.client.post(JUDGE, json=line("20")).status_code == 200
    assert api.client.post(BATCH, json={"items": [line("20")]}).status_code == 200
    assert counts() == before


def test_judge_with_the_other_part(api: Api) -> None:
    body = line("4", rule_id=STACK_RULE, against={"class_code": "FlatWasher", "values": {"thickness": {"value": "1.6"}}})
    view = api.client.post(JUDGE, json=body).json()
    assert [r["rule_id"] for r in view["rules"]] == [STACK_RULE]
    assert view["verdict"] == "ok"


@pytest.mark.parametrize(("change", "status", "code", "details"), [
    ({"class_code": "NoSuchClass"}, 404, "CLASS_NOT_FOUND", {"class_code": "NoSuchClass"}),
    ({"rule_id": "no_such_rule"}, 404, "FIT_RULE_NOT_FOUND", {"rule_id": "no_such_rule"}),
    ({"rule_id": STACK_RULE, "against": {"class_code": "HexNut", "values": {}}}, 422, "FIT_RULE_NOT_APPLICABLE",
     {"rule_id": STACK_RULE, "class_code": "HexBolt"}),
    ({"against": {"class_code": "NoSuchClass", "values": {}}}, 404, "CLASS_NOT_FOUND", {"class_code": "NoSuchClass"}),
])
def test_judge_errors(api: Api, change: dict[str, Any], status: int, code: str, details: dict[str, Any]) -> None:
    res = api.client.post(JUDGE, json={**line("20"), **change})
    assert res.status_code == status, res.text
    assert res.json()["error"]["code"] == code
    assert res.json()["error"]["details"] == details


def test_a_class_without_a_rule_is_unknown_not_an_error(api: Api) -> None:
    res = api.client.post(JUDGE, json={"class_code": "FlatWasher", "values": {}})
    assert res.status_code == 200
    assert (res.json()["verdict"], res.json()["reasons"][0]["code"]) == ("unknown", "no_rule")


def too_many() -> dict[str, Any]:
    return {f"p{i}": {"value": "1"} for i in range(c.FIT_MAX_VALUES + 1)}


@pytest.mark.parametrize("body", [
    {"values": {}},                                                                   # class_code 없음
    {"class_code": "", "values": {}},
    {"class_code": "HexBolt"},                                                         # values 없음
    {"class_code": "HexBolt", "values": {}, "extra": 1},                               # 모르는 필드
    {"class_code": "HexBolt", "values": {"length": {"value": ""}}},                    # 빈 값
    {"class_code": "HexBolt", "values": {"length": {"value": "x" * (c.FIT_TEXT_MAX + 1)}}},
    {"class_code": "HexBolt", "values": {"length": {"value": "1", "unit": "u" * (c.FIT_UNIT_MAX + 1)}}},
    {"class_code": "HexBolt", "values": {"length": {"value": 16}}},                    # 값은 원문 문자열
    {"class_code": "HexBolt", "values": {"k" * (c.FIT_KEY_MAX + 1): {"value": "1"}}},
    {"class_code": "HexBolt", "values": {}, "client_ref": "r" * (c.FIT_REF_MAX + 1)},
    {"class_code": "HexBolt", "values": {}, "rule_id": "r" * (c.FIT_KEY_MAX + 1)},
    {"class_code": "HexBolt", "values": too_many()},
    {"class_code": "HexBolt", "values": {}, "context": too_many()},
    {"class_code": "HexBolt", "values": {}, "against": {"class_code": "Washer", "values": too_many()}},
    {"class_code": "HexBolt", "values": {}, "against": {"values": {}}},
])
def test_malformed_requests_are_422(api: Api, body: dict[str, Any]) -> None:
    res = api.client.post(JUDGE, json=body)
    assert res.status_code == 422, res.text
    assert res.json()["error"]["code"] == "INVALID_REQUEST"


# ---------------------------------------------------------------- A-43


def test_batch_keeps_the_order(api: Api) -> None:
    items = [line("16", client_ref="a"), line("19", client_ref="b"), line("30", client_ref="c"), line("abc", client_ref="d")]
    res = api.client.post(BATCH, json={"items": items})
    assert res.status_code == 200, res.text
    out = c.FitJudgeBatchOut.model_validate(res.json())
    assert [(i.client_ref, i.verdict) for i in out.items] == [("a", "no"), ("b", "conditional"), ("c", "ok"), ("d", "unknown")]


def test_batch_example_round_trips(api: Api) -> None:
    examples = ex.fit_examples()
    res = api.client.post(BATCH, json=examples["FitJudgeBatchIn.two_lines"][1])
    assert res.status_code == 200 and res.json() == examples["FitJudgeBatchOut.two_lines"][1]


def test_batch_with_an_item_that_cannot_be_judged_says_which(api: Api) -> None:
    res = api.client.post(BATCH, json={"items": [line("20"), line("20"), {**line("20"), "rule_id": "no_such_rule"}]})
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "FIT_RULE_NOT_FOUND"
    assert res.json()["error"]["details"] == {"rule_id": "no_such_rule", "index": 2}
    bad = api.client.post(BATCH, json={"items": [{**line("20"), "class_code": "NoSuchClass"}]})
    assert bad.json()["error"]["details"] == {"class_code": "NoSuchClass", "index": 0}


def test_batch_size_limit_is_422(api: Api) -> None:
    ok = api.client.post(BATCH, json={"items": [line("20")] * c.FIT_BATCH_MAX})
    assert ok.status_code == 200 and len(ok.json()["items"]) == c.FIT_BATCH_MAX
    too_big = api.client.post(BATCH, json={"items": [line("20")] * (c.FIT_BATCH_MAX + 1)})
    assert too_big.status_code == 422 and too_big.json()["error"]["code"] == "INVALID_REQUEST"
    assert api.client.post(BATCH, json={"items": []}).status_code == 422


def test_batch_limit_in_settings_is_enforced_with_its_own_error(api: Api) -> None:
    """운영 상한(settings.api.fit_batch_max)을 계약 경계보다 낮추면 서버가 FIT_BATCH_TOO_LARGE로 거절한다."""
    lowered = api.services.settings.model_copy(update={"api": api.services.settings.api.model_copy(update={"fit_batch_max": 2})})
    api.client.app.state.services = replace(api.services, settings=lowered)  # type: ignore[attr-defined]
    res = api.client.post(BATCH, json={"items": [line("20")] * 3})
    assert res.status_code == 422
    assert res.json()["error"] == {"code": "FIT_BATCH_TOO_LARGE", "message": "한 번에 2개까지 판정할 수 있습니다",
                                   "details": {"size": 3, "max_items": 2}}
    assert api.client.post(BATCH, json={"items": [line("20")] * 2}).status_code == 200


# ---------------------------------------------------------------- 요청 본문 상한


def worst_item() -> dict[str, Any]:
    """계약이 허용하는 가장 큰 항목: 모든 문자열이 최대 길이이고 문자 하나가 JSON 이스케이프 6바이트다."""
    ko = "가"

    def values() -> dict[str, Any]:
        return {ko * (c.FIT_KEY_MAX - 1) + chr(0xAC00 + i): {"value": ko * c.FIT_TEXT_MAX, "unit": ko * c.FIT_UNIT_MAX,
                                                             "approximate": False} for i in range(c.FIT_MAX_VALUES)}

    return {"class_code": ko * c.FIT_KEY_MAX, "values": values(), "context": values(),
            "against": {"class_code": ko * c.FIT_KEY_MAX, "values": values()}, "rule_id": ko * c.FIT_KEY_MAX,
            "client_ref": ko * c.FIT_REF_MAX}


def dumps(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode()


def test_body_limit_rows_cover_the_largest_contract_request(api: Api) -> None:
    """경로 표의 두 행은 계약이 허용하는 가장 큰 본문(공백 여유 30%)을 받는다. 그 한도는 스키마 상한에서 나온다."""
    routes, default = compile_limits(api.services.settings.api.body_limit)
    item = worst_item()
    c.FitJudgeIn.model_validate(item)   # 가장 큰 항목도 계약을 통과한다
    one, many = len(dumps(item)), len(dumps({"items": [item] * c.FIT_BATCH_MAX}))
    judge_limit, batch_limit = limit_for("POST", JUDGE, routes, default), limit_for("POST", BATCH, routes, default)
    assert judge_limit != default and batch_limit != default   # 경로 표에 행이 있다
    assert one * 1.3 <= judge_limit and many * 1.3 <= batch_limit
    assert judge_limit < 2 * one * 1.3 and batch_limit < 2 * many * 1.3   # 한도가 터무니없이 크지 않다


def test_a_body_over_the_limit_is_413(api: Api) -> None:
    routes, default = compile_limits(api.services.settings.api.body_limit)
    limit = limit_for("POST", JUDGE, routes, default)
    res = api.client.post(JUDGE, content=b'{"class_code":"' + b"x" * limit + b'"}', headers={"content-type": "application/json"})
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "REQUEST_TOO_LARGE"
