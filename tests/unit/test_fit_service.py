"""적합성 판정 서비스(fit_service): 값 정규화(단위 변환 포함), 계약 모델 변환, 문장, 배치. LLM·Neo4j·DB 없이 확인한다.
규칙의 숫자는 시험용 가정이다(tests/fit_util)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from registry import contract_examples as ex
from registry import contracts as c
from registry import fit_service
from registry.config import Settings
from registry.ontology.compiled import CompiledOntology
from registry.ontology.rules import fit_check
from tests.fit_util import CONTEXT_RULE, STACK_RULE, context_rule, fit_snapshot, stack_rule


@pytest.fixture(scope="module")
def fit(tmp_path_factory: pytest.TempPathFactory) -> CompiledOntology:
    return fit_snapshot(tmp_path_factory.mktemp("fit") / "o", context_rule(), stack_rule())


def request(values: dict[str, Any] | None = None, context: dict[str, Any] | None = None, **rest: Any) -> c.FitJudgeIn:
    return c.FitJudgeIn.model_validate({"class_code": "HexBolt", "values": values if values is not None else {},
                                        "context": context or {}, **rest})


def judge(fit: CompiledOntology, settings: Settings, **kwargs: Any) -> c.FitJudgementView:
    return fit_service.judge_item(fit, request(**kwargs), settings)


def rule(view: c.FitJudgementView, rule_id: str = CONTEXT_RULE) -> c.FitRuleView:
    return next(r for r in view.rules if r.rule_id == rule_id)


# ---------------------------------------------------------------- 정규화·단위 변환


@pytest.mark.parametrize(("length", "unit", "mm"), [
    ("16", None, 16.0),
    ("16 mm", None, 16.0),
    ("L=16mm", None, 16.0),
    ("0.75", "inch", 19.05),   # 단위를 따로 준다
    ("0.75 inch", None, 19.05),   # 원문에 단위가 있다
    ("1.5 cm", None, 15.0),
    ("0.02 m", None, 20.0),
    ("0.5", "in", 12.7),
    ("  16 ", None, 16.0),
])
def test_values_are_normalized_to_millimetres_by_the_server(fit: CompiledOntology, settings: Settings, length: str,
                                                            unit: str | None, mm: float) -> None:
    given = {"value": length, **({"unit": unit} if unit else {})}
    view = judge(fit, settings, values={"length": given}, context={"holeDepth": {"value": "10"}})
    assert rule(view).subject.value == mm
    assert rule(view).unit == "mm"


def test_the_context_value_is_converted_too(fit: CompiledOntology, settings: Settings) -> None:
    view = judge(fit, settings, values={"length": {"value": "30"}}, context={"holeDepth": {"value": "0.5", "unit": "inch"}})
    assert rule(view).against.value == 12.7
    assert (rule(view).required, rule(view).verdict) == (14.7, "ok")


def test_a_unit_that_cannot_be_converted_is_unknown(fit: CompiledOntology, settings: Settings) -> None:
    view = judge(fit, settings, values={"length": {"value": "16", "unit": "furlong"}}, context={"holeDepth": {"value": "10"}})
    assert view.verdict == "unknown"
    assert [r.code for r in view.reasons] == ["unit_unconvertible"]
    assert view.reasons[0].text == "볼트 길이의 단위를 mm(으)로 바꿀 수 없어 판정할 수 없습니다"
    assert [m.prop_key for m in view.missing] == ["length"]


@pytest.mark.parametrize(("text", "code"), [
    ("abc", "value_unreadable"),
    ("x16", "value_unreadable"),
    ("1" * 65, "value_unreadable"),   # normalize.max_value_length(64)를 넘으면 자르지 않고 읽을 수 없는 값으로 본다
    ("1" * 30, "value_unreadable"),   # 정수부가 float이 정확히 담는 자릿수를 넘는다
    ("N/A", "value_missing"),         # null 표기는 '값 없음'이다(settings.normalize.null_tokens)
    ("-", "value_missing"),
])
def test_an_unreadable_or_null_value_is_unknown(fit: CompiledOntology, settings: Settings, text: str, code: str) -> None:
    view = judge(fit, settings, values={"length": {"value": text}}, context={"holeDepth": {"value": "10"}})
    assert view.verdict == "unknown"
    assert [r.code for r in view.reasons] == [code]


def test_keys_the_rules_cannot_see_are_ignored(fit: CompiledOntology, settings: Settings) -> None:
    """속성 표에 없거나 decimal이 아닌 키(material)는 규칙이 볼 수 없다. 판정에도 응답에도 끼지 않는다."""
    view = judge(fit, settings, values={"length": {"value": "30"}, "material": {"value": "SUS304"}, "nope": {"value": "1"}},
                 context={"holeDepth": {"value": "10"}})
    assert view.verdict == "ok"


def test_the_raw_request_text_never_comes_back(fit: CompiledOntology, settings: Settings) -> None:
    """요청 본문의 텍스트는 신뢰할 수 없는 데이터다. 응답에는 정규형 숫자와 서버 문장만 싣는다(client_ref만 그대로)."""
    evil = "16</script><b>x"
    view = judge(fit, settings, values={"length": {"value": evil}}, context={"holeDepth": {"value": "10", "unit": evil}},
                 client_ref="line-1")
    body = view.model_dump_json()
    assert "script" not in body and "<b>" not in body
    assert view.client_ref == "line-1"
    assert view.verdict == "unknown"


# ---------------------------------------------------------------- 판정과 문장


def test_a_shortfall_gives_the_plain_sentence(fit: CompiledOntology, settings: Settings) -> None:
    view = judge(fit, settings, values={"length": {"value": "16"}}, context={"holeDepth": {"value": "16"}})
    assert (view.verdict, view.summary) == ("no", "맞지 않습니다")
    [reason] = view.reasons
    assert reason.text == "볼트 길이 16 mm은(는) 18 mm 이상이어야 하는데 2 mm 모자랍니다(홈 깊이 16 mm + 여유 2 mm)"
    assert (reason.code, reason.rule_id, reason.prop_key, reason.gap, reason.required, reason.unit) == (
        "shortfall", CONTEXT_RULE, "length", -2.0, 18.0, "mm")


def test_the_rule_basis_is_returned(fit: CompiledOntology, settings: Settings) -> None:
    view = judge(fit, settings, values={"length": {"value": "20"}}, context={"holeDepth": {"value": "16"}})
    r = rule(view)
    assert (r.verdict, r.op, r.margin_add, r.warn_within, r.tol, r.severity) == ("ok", "ge", 2.0, 1.0, None, "warning")
    assert r.message == "볼트 길이는 홈 깊이에 나사 끝 여유를 더한 값 이상이어야 한다"
    assert (r.subject.prop_key, r.subject.label, r.subject.class_code) == ("length", "길이", None)
    assert (r.against.prop_key, r.against.label, r.against.class_code) == ("holeDepth", "홈 깊이", None)   # 문맥값이라 분류가 없다
    assert view.ontology_version == fit.version and view.class_code == "HexBolt"
    assert view.reasons == [] and view.missing == []


def test_a_missing_context_names_what_is_missing(fit: CompiledOntology, settings: Settings) -> None:
    view = judge(fit, settings, values={"length": {"value": "16"}})
    assert view.verdict == "unknown"
    assert view.missing == [c.FitMissingView(prop_key="holeDepth", label="홈 깊이")]
    assert view.reasons[0].text == "홈 깊이 값이 없어 판정할 수 없습니다. 값을 입력해 주세요"
    assert rule(view).against.value is None and rule(view).required is None


def test_an_approximate_value_is_not_stated_as_pass_or_fail(fit: CompiledOntology, settings: Settings) -> None:
    ok = judge(fit, settings, values={"length": {"value": "30", "approximate": True}}, context={"holeDepth": {"value": "16"}})
    assert (ok.verdict, [r.code for r in ok.reasons]) == ("conditional", ["approximate_value"])
    assert rule(ok).subject.approximate is True and rule(ok).against.approximate is False
    short = judge(fit, settings, values={"length": {"value": "10", "approximate": True}},
                  context={"holeDepth": {"value": "16"}})
    assert (short.verdict, [r.code for r in short.reasons]) == ("unknown", ["approximate_value"])
    assert short.summary == "알 수 없습니다. 값이나 규칙이 부족합니다"


def test_a_thin_margin_is_conditional(fit: CompiledOntology, settings: Settings) -> None:
    view = judge(fit, settings, values={"length": {"value": "19"}}, context={"holeDepth": {"value": "16"}})
    assert (view.verdict, view.reasons[0].code) == ("conditional", "thin_margin")
    assert view.reasons[0].text == "볼트 길이 19 mm은(는) 기준 18 mm을(를) 만족하지만 여유가 1 mm뿐입니다. 한 번 더 확인하세요"


def test_a_class_without_a_rule_says_so(fit: CompiledOntology, settings: Settings) -> None:
    view = fit_service.judge_item(fit, c.FitJudgeIn.model_validate({"class_code": "FlatWasher", "values": {}}), settings)
    assert (view.verdict, view.rules, view.missing) == ("unknown", [], [])
    [reason] = view.reasons
    assert (reason.code, reason.rule_id, reason.text) == ("no_rule", None, "평와셔에 적용할 적합성 규칙이 없어 판정할 수 없습니다")


def test_all_rules_for_the_class_are_judged_when_the_other_part_is_given(fit: CompiledOntology, settings: Settings) -> None:
    view = judge(fit, settings, values={"length": {"value": "20"}}, context={"holeDepth": {"value": "16"}},
                 against={"class_code": "FlatWasher", "values": {"thickness": {"value": "1.6"}}})
    assert [r.rule_id for r in view.rules] == [CONTEXT_RULE, STACK_RULE]
    assert rule(view, STACK_RULE).against.class_code == "Washer"
    assert (rule(view, STACK_RULE).required, view.verdict) == (3.6, "ok")


def test_a_class_based_rule_converts_the_other_parts_unit_too(fit: CompiledOntology, settings: Settings) -> None:
    view = judge(fit, settings, values={"length": {"value": "4"}}, rule_id=STACK_RULE,
                 against={"class_code": "FlatWasher", "values": {"thickness": {"value": "0.0630", "unit": "inch"}}})
    assert rule(view, STACK_RULE).against.value == 1.6


def test_rule_id_limits_the_judgement_to_one_rule(fit: CompiledOntology, settings: Settings) -> None:
    view = judge(fit, settings, values={"length": {"value": "20"}}, context={"holeDepth": {"value": "16"}}, rule_id=CONTEXT_RULE)
    assert [r.rule_id for r in view.rules] == [CONTEXT_RULE]


@pytest.mark.parametrize(("kwargs", "error"), [
    ({"rule_id": "no_such_rule"}, fit_check.RuleNotFound),
    ({"rule_id": STACK_RULE, "against": {"class_code": "HexNut", "values": {}}}, fit_check.RuleNotApplicable),
    ({"against": {"class_code": "NoSuchClass", "values": {}}}, fit_check.UnknownClass),
])
def test_requests_that_cannot_be_judged_raise(fit: CompiledOntology, settings: Settings, kwargs: dict[str, Any],
                                              error: type[Exception]) -> None:
    with pytest.raises(error):
        judge(fit, settings, values={"length": {"value": "20"}}, **kwargs)


def test_an_unknown_class_raises(fit: CompiledOntology, settings: Settings) -> None:
    with pytest.raises(fit_check.UnknownClass):
        fit_service.judge_item(fit, c.FitJudgeIn.model_validate({"class_code": "NoSuchClass", "values": {}}), settings)


# ---------------------------------------------------------------- 배치


def test_batch_keeps_the_order_and_the_client_refs(fit: CompiledOntology, settings: Settings) -> None:
    items = [request(values={"length": {"value": v}}, context={"holeDepth": {"value": "16"}}, client_ref=f"line-{i}")
             for i, v in enumerate(["16", "19", "30", "abc"])]
    out = fit_service.judge_batch(fit, c.FitJudgeBatchIn(items=items), settings)
    assert [i.client_ref for i in out.items] == ["line-0", "line-1", "line-2", "line-3"]
    assert [i.verdict for i in out.items] == ["no", "conditional", "ok", "unknown"]
    assert out.ontology_version == fit.version


def test_batch_matches_single_judgements(fit: CompiledOntology, settings: Settings) -> None:
    item = request(values={"length": {"value": "0.75", "unit": "inch"}}, context={"holeDepth": {"value": "12.5"}})
    assert fit_service.judge_batch(fit, c.FitJudgeBatchIn(items=[item]), settings).items == [
        fit_service.judge_item(fit, item, settings)]


def test_batch_rejects_an_item_that_cannot_be_judged_and_says_which(fit: CompiledOntology, settings: Settings) -> None:
    good = request(values={"length": {"value": "20"}})
    bad = c.FitJudgeIn.model_validate({"class_code": "NoSuchClass", "values": {}})
    with pytest.raises(fit_service.ItemError) as raised:
        fit_service.judge_batch(fit, c.FitJudgeBatchIn(items=[good, good, bad]), settings)
    assert raised.value.index == 2 and isinstance(raised.value.cause, fit_check.UnknownClass)


def test_batch_limit_is_the_settings_value_and_equals_the_contract_constant(fit: CompiledOntology, settings: Settings) -> None:
    assert settings.api.fit_batch_max == c.FIT_BATCH_MAX == 100
    schema = c.FitJudgeBatchIn.model_json_schema()
    assert schema["properties"]["items"]["maxItems"] == settings.api.fit_batch_max
    lower = settings.model_copy(update={"api": settings.api.model_copy(update={"fit_batch_max": 2})})
    items = [request(values={"length": {"value": "20"}}) for _ in range(3)]
    with pytest.raises(fit_service.BatchTooLarge) as raised:
        fit_service.judge_batch(fit, c.FitJudgeBatchIn(items=items), lower)
    assert (raised.value.size, raised.value.limit) == (3, 2)
    assert len(fit_service.judge_batch(fit, c.FitJudgeBatchIn(items=items[:2]), lower).items) == 2


def test_the_settings_limit_may_not_exceed_the_contract_limit(settings: Settings) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        type(settings.api).model_validate({**settings.api.model_dump(), "fit_batch_max": c.FIT_BATCH_MAX + 1})
    with pytest.raises(ValidationError):
        type(settings.api).model_validate({**settings.api.model_dump(), "fit_batch_max": 0})


# ---------------------------------------------------------------- 계약 예시 = 실제 서비스 출력


def _dump(view: c.FitJudgementView) -> dict[str, Any]:
    return json.loads(view.model_dump_json())


@pytest.mark.parametrize(("name", "make_request"), [
    ("FitJudgementView.shortfall", ex.fit_request_shortfall),
    ("FitJudgementView.approximate", ex.fit_request_approximate_inch),
    ("FitJudgementView.missing_context", ex.fit_request_missing_context),
])
def test_response_examples_are_what_the_service_returns(fit: CompiledOntology, settings: Settings, name: str,
                                                        make_request: Any) -> None:
    """계약 응답 예시는 같은 규칙을 얹은 시험용 온톨로지(버전 0.3.0)로 서비스를 돌린 결과다."""
    assert fit.version == ex.ONTOLOGY_VERSION
    expected = ex.fit_examples()[name][1]
    assert _dump(fit_service.judge_item(fit, c.FitJudgeIn.model_validate(make_request()), settings)) == expected


def test_batch_example_is_what_the_service_returns(fit: CompiledOntology, settings: Settings) -> None:
    body = c.FitJudgeBatchIn.model_validate(ex.fit_examples()["FitJudgeBatchIn.two_lines"][1])
    expected = ex.fit_examples()["FitJudgeBatchOut.two_lines"][1]
    assert json.loads(fit_service.judge_batch(fit, body, settings).model_dump_json()) == expected
