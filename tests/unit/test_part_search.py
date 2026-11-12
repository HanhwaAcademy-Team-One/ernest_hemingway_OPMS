"""부품 속성 검색 코어(registry.part_search, CR-005 U2). LLM·Neo4j 없이 픽스처 온톨로지와 메모리·가짜 저장소로."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest

from registry import part_search as ps
from registry.config import PROJECT_ROOT, Settings
from registry.ontology.compiled import CompiledOntology
from registry.part_search import Criterion
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.product_repo import CandidateScope
from tests.conftest import part_no_format
from tests.ontology_util import BASE
from tests.part_search_util import (MODES, REQUESTS, eq, memory_repo, outcome, request, rng, search_snapshot,
                                    with_search, with_spacer)

SEARCH = search_snapshot()
SPACER = with_spacer()
BOLT_FAMILY = ("Bolt", "ButtonHeadBolt", "CountersunkHeadBolt", "HandTightBolt", "HexBolt", "HexFlangeBolt", "SocketHeadBolt",
               "WingBolt")  # 손조임·나비볼트(KAN-121), 소켓 헤드(PDM 시연), 버튼·접시 머리(0.20.0)
# 원본 온톨로지의 너트 계열(KAN-112), 손조임·나비너트(KAN-121)
NUT_FAMILY = ("HandTightNut", "HexFlangeNut", "HexNut", "Nut", "WingNut")
WASHER_FAMILY = ("FlatWasher", "LockWasher", "SpringWasher", "Washer")  # 원본 온톨로지의 와셔 계열(KAN-115)
TOOTH_FAMILY = ("ToothLockWasher",)  # 톱니 종류까지 비교하는 자기 계열(KAN-121)


def interpret(settings: Settings, criteria: list[Any], class_code: str = "Bolt",
              snapshot: CompiledOntology = BASE) -> list[Criterion]:
    return ps.interpret(snapshot, class_code, criteria, cfg=settings.part_search, normalize=settings.normalize)


def one(settings: Settings, crit: Any, class_code: str = "Bolt", snapshot: CompiledOntology = BASE) -> Criterion:
    return interpret(settings, [crit], class_code, snapshot)[0]


def errors(settings: Settings, criteria: list[Any], class_code: str = "Bolt",
           snapshot: CompiledOntology = BASE) -> list[dict[str, Any]]:
    with pytest.raises(ps.CriteriaInvalid) as caught:
        interpret(settings, criteria, class_code, snapshot)
    return caught.value.errors


def reasons(settings: Settings, criteria: list[Any], class_code: str = "Bolt",
            snapshot: CompiledOntology = BASE) -> list[str]:
    return [e["reason"] for e in errors(settings, criteria, class_code, snapshot)]


# ---------------------------------------------------------------------------- 검색 칸(PS3·PS18)


def test_leaf_properties_put_key_properties_first() -> None:
    props = ps.search_properties(BASE, "HexBolt")
    assert [p["prop_key"] for p in props][:4] == ["threadSize", "length", "material", "surfaceTreatment"]
    assert [p["prop_key"] for p in props] == [s["prop_key"] for s in BASE.property_specs("HexBolt")]
    assert not any(p["partial"] for p in props)


def test_parent_class_is_the_union_of_leaves_with_partial() -> None:
    props = {p["prop_key"]: p for p in ps.search_properties(BASE, "Bolt")}
    order = [p["prop_key"] for p in ps.search_properties(BASE, "Bolt")]
    assert order[:4] == ["threadSize", "length", "material", "surfaceTreatment"]
    assert order.index("widthAcrossFlats") < order.index("flangeDiameter")  # HexBolt(코드순 앞) 먼저
    # 나비볼트에는 육각 면이 없어 이면폭도 일부 리프에만 있다(KAN-121)
    assert props["flangeDiameter"]["partial"] and props["widthAcrossFlats"]["partial"] and props["wingSpan"]["partial"]
    assert not props["strengthGrade"]["partial"] and not props["threadSize"]["partial"]


def test_kinds_key_blocking_and_units() -> None:
    props = {p["prop_key"]: p for p in ps.search_properties(BASE, "Bolt")}
    assert props["length"]["kinds"] == ["equals", "range"] and props["length"]["canonical_unit"] == "mm"
    assert props["threadSize"]["kinds"] == props["material"]["kinds"] == ["equals"]
    assert (props["threadSize"]["key"], props["threadSize"]["blocking"]) == (True, True)
    assert (props["length"]["key"], props["length"]["blocking"]) == (True, False)
    assert (props["strengthGrade"]["key"], props["strengthGrade"]["blocking"]) == (True, False)  # KAN-131
    assert (props["widthAcrossFlats"]["key"], props["widthAcrossFlats"]["blocking"]) == (False, False)


def test_concept_options_list_groups_first_then_selectable() -> None:
    props = {p["prop_key"]: p for p in ps.search_properties(BASE, "Bolt")}
    assert props["material"]["options"] == [
        {"code": "CarbonSteel", "label": "탄소강(강종 미상)", "expands_to": ["SS400", "SWCH10A"]},  # KAN-121
        {"code": "Stainless", "label": "스테인리스(강종 미상)", "expands_to": ["SUS304", "SUS316"]},
        {"code": "SCM435", "label": "SCM435", "expands_to": ["SCM435"]},
        {"code": "SS400", "label": "SS400", "expands_to": ["SS400"]},
        {"code": "SUS304", "label": "SUS304", "expands_to": ["SUS304"]},
        {"code": "SUS316", "label": "SUS316", "expands_to": ["SUS316"]},
        {"code": "SWCH10A", "label": "SWCH10A", "expands_to": ["SWCH10A"]},
    ]
    assert props["length"]["options"] == props["threadSize"]["options"] == []


def test_blocking_flag_is_any_leaf_in_scope() -> None:
    props = {p["prop_key"]: p for p in ps.search_properties(SEARCH, "Fastener")}
    assert props["material"]["blocking"]  # Standoff에서만 블로킹
    assert props["widthAcrossFlats"]["key"] and props["widthAcrossFlats"]["partial"]  # Standoff에서만 핵심, 와셔 리프에는 없다(KAN-115)


def test_unknown_class_is_class_not_found() -> None:
    with pytest.raises(ps.ClassNotFound):
        ps.search_properties(BASE, "Nope")


# ---------------------------------------------------------------------------- 해석(PS4·PS5·PS14·PS15·PS19·PS24)


def test_string_value_patterns(settings: Settings) -> None:
    lower = one(settings, eq("threadSize", "m8"))
    assert (lower.values, lower.inferred) == (("M8",), False) and ps.BLOCKING_NOTE in lower.notes
    nominal = one(settings, eq("threadSize", "8 mm"))
    assert (nominal.values, nominal.inferred) == (("M8",), True) and any("추정" in n for n in nominal.notes)


def test_string_not_matching_pattern_is_searched_as_is_with_note(settings: Settings) -> None:
    c = one(settings, eq("threadSize", "X8"))
    assert c.values == ("X8",) and any("형식에 맞지 않아" in n for n in c.notes)


def test_decimal_unit_conversion_and_tolerance_note(settings: Settings) -> None:
    c = one(settings, eq("length", "2.5 cm"))
    assert (c.values, c.unit, c.kind) == ((25.0,), "mm", "equals")
    assert "핵심 속성이라 허용오차(±0.2 mm)를 적용합니다" in c.notes


def test_decimal_without_unit_is_assumed_with_note(settings: Settings) -> None:
    c = one(settings, eq("length", "30"))
    assert c.values == (30.0,) and any("기준 단위(mm)로 간주" in n for n in c.notes)


def test_relative_tolerance_note(settings: Settings) -> None:
    c = one(settings, eq("widthAcrossFlats", "13"), "Standoff", SEARCH)
    assert "핵심 속성이라 허용오차(±5%)를 적용합니다" in c.notes


@pytest.mark.parametrize(("crit", "reason"), [
    (eq("length", "3 kg"), "unit_unconvertible"),
    (eq("length", "abc"), "not_a_number"),
    (eq("length", "1" + "0" * 15), "not_a_number"),  # 정수부 16자리(BUG-003)
    (eq("length", "1" + "0" * 14 + " m"), "not_a_number"),  # 단위를 바꿔 상한을 넘음
    (eq("material", "없는재질"), "unresolved_concept"),
    (eq("threadSize", "n/a"), "empty_value"),
    (eq("material", "-"), "empty_value"),
    (eq("length", "   "), "empty_value"),
    (eq("strengthGrade", "x" * 65), "value_too_long"),
    (eq("length", "30" + "0" * 70), "value_too_long"),  # 앞부분만 보면 숫자. 정규화보다 길이 검사가 먼저(PS14 ④)
    (rng("length", "3" * 65), "value_too_long"),
    (rng("threadSize", "1"), "range_not_allowed"),
    (rng("material", "1"), "range_not_allowed"),
    (rng("length", "3 cm", "25"), "min_greater_than_max"),  # 단위를 섞어 30 > 25
    (eq("nope", "1"), "unknown_property"),
])
def test_criterion_errors(settings: Settings, crit: Any, reason: str) -> None:
    assert reasons(settings, [crit]) == [reason]


def test_property_outside_scope_is_unknown(settings: Settings) -> None:
    assert reasons(settings, [eq("flangeDiameter", "17")], "HexBolt") == ["unknown_property"]
    assert one(settings, eq("flangeDiameter", "17"), "Bolt").values == (17.0,)


def test_error_messages_use_labels_and_never_echo_long_values(settings: Settings) -> None:
    [unit] = errors(settings, [eq("length", "3 kg")])
    assert unit == {"index": 0, "prop_key": "length", "reason": "unit_unconvertible",
                    "message": "길이의 단위 'kg'을(를) mm로 바꿀 수 없습니다"}
    [nan] = errors(settings, [eq("length", "abc")])
    assert nan["message"] == "길이 'abc'을(를) 숫자로 읽을 수 없습니다(정수부 15자리까지)"
    [long] = errors(settings, [eq("strengthGrade", "y" * 65)])
    assert "y" not in long["message"] and "64자까지" in long["message"]


def test_concept_terms_codes_and_groups(settings: Settings) -> None:
    assert one(settings, eq("material", "스텐304")).values == ("SUS304",)
    stainless = one(settings, eq("material", "스텐"))
    assert stainless.values == ("SUS304", "SUS316") and any("펼쳐" in n for n in stainless.notes)
    group = one(settings, eq("material", "Stainless"))
    assert group.values == ("SUS304", "SUS316") and any("펼쳐" in n for n in group.notes)
    assert one(settings, eq("material", "SUS316")).values == ("SUS316",)


def test_concept_code_matching_a_null_token_is_that_concept(settings: Settings) -> None:
    """PS24: 코드 정확 일치가 null 표기 검사보다 먼저다. 대소문자가 다르면 코드가 아니라 null 표기다."""
    assert "na" in [t.casefold() for t in settings.normalize.null_tokens]
    assert one(settings, eq("material", "NA"), "Standoff", SEARCH).values == ("NA",)
    assert reasons(settings, [eq("material", "na")], "Standoff", SEARCH) == ["empty_value"]


def test_range_has_no_tolerance_note_only_on_key_property_with_tolerance(settings: Settings) -> None:
    key = one(settings, rng("length", "25", "35"))
    assert (key.kind, key.low, key.high, key.values) == ("range", 25.0, 35.0, ())
    assert ps.RANGE_NO_TOLERANCE_NOTE in key.notes and not any("적용합니다" in n and "±" in n for n in key.notes)
    assert ps.RANGE_NO_TOLERANCE_NOTE not in one(settings, rng("pitch", "1")).notes
    open_end = one(settings, rng("length", None, "3 cm"))
    assert (open_end.low, open_end.high) == (None, 30.0)


def test_duplicate_is_reported_on_the_second(settings: Settings) -> None:
    errs = errors(settings, [eq("length", "30"), rng("length", "1", "2")])
    assert [(e["index"], e["reason"]) for e in errs] == [(1, "duplicate_property")]


def test_too_many_criteria_comes_before_other_checks(settings: Settings) -> None:
    small = with_search(settings, max_criteria=2)
    errs = errors(small, [eq("nope", "1"), eq("length", "abc"), eq("threadSize", "M8")])
    assert errs == [{"index": None, "prop_key": None, "reason": "too_many_criteria",
                     "message": "조건은 2개까지 넣을 수 있습니다"}]


def test_all_errors_are_reported_at_once(settings: Settings) -> None:
    errs = errors(settings, [eq("threadSize", "M8"), eq("length", "abc"), eq("nope", "1"), eq("material", "없는재질")])
    assert [(e["index"], e["reason"]) for e in errs] == [(1, "not_a_number"), (2, "unknown_property"),
                                                         (3, "unresolved_concept")]


def test_blocking_in_is_per_class(settings: Settings) -> None:
    material = one(settings, eq("material", "SUS304"), "Fastener", SEARCH)
    assert material.blocking_in == frozenset({"Standoff"}) and ps.BLOCKING_NOTE in material.notes
    thread = one(settings, eq("threadSize", "M8"), "Fastener", SEARCH)
    assert thread.blocking_in == frozenset({*BOLT_FAMILY, *NUT_FAMILY, *WASHER_FAMILY, *TOOTH_FAMILY, "Standoff"})


# ---------------------------------------------------------------------------- 일치(PS5·PS6·PS20)


def hits(settings: Settings, crit: Any, part_class: str, values: dict[str, Any], scope: str = "Bolt",
         snapshot: CompiledOntology = BASE) -> bool | None:
    c = one(settings, crit, scope, snapshot)
    [hit] = ps.match(snapshot, {"class_code": part_class, "values": values}, [c],
                     decimal_places=settings.normalize.decimal_places)
    return hit


def test_blocking_string_is_exact_and_non_blocking_string_is_casefold(settings: Settings) -> None:
    assert hits(settings, eq("threadSize", "M8"), "HexBolt", {"threadSize": "M8"}) is True
    assert hits(settings, eq("threadSize", "M8"), "HexBolt", {"threadSize": "m8"}) is False
    assert hits(settings, eq("strengthGrade", "A2-70"), "HexBolt", {"strengthGrade": "a2-70"}) is True
    assert hits(settings, eq("strengthGrade", "A2-70"), "HexBolt", {"strengthGrade": "A2-80"}) is False


def test_blocking_concept_is_exact(settings: Settings) -> None:
    assert hits(settings, eq("material", "Stainless"), "Standoff", {"material": "SUS316"}, "Standoff", SEARCH) is True
    assert hits(settings, eq("material", "Stainless"), "Standoff", {"material": "sus316"}, "Standoff", SEARCH) is False


@pytest.mark.parametrize(("stored", "expected"), [(30.0, True), (30.2, True), (29.8, True), (30.21, False)])
def test_key_decimal_tolerance_boundary(settings: Settings, stored: float, expected: bool) -> None:
    assert hits(settings, eq("length", "30"), "HexBolt", {"length": stored}) is expected


def test_range_does_not_apply_tolerance(settings: Settings) -> None:
    assert hits(settings, rng("length", "30", "30"), "HexBolt", {"length": 30.0}) is True
    assert hits(settings, rng("length", "30", "30"), "HexBolt", {"length": 30.2}) is False


@pytest.mark.parametrize(("crit", "stored", "expected"), [
    (rng("length", "25", "35"), 25.0, True), (rng("length", "25", "35"), 35.0, True),
    (rng("length", "25", "35"), 35.01, False), (rng("length", "25", "35"), 24.99, False),
    (rng("length", "25"), 1000.0, True), (rng("length", None, "35"), -1.0, True), (rng("length", "25"), 24.99, False),
])
def test_range_bounds_are_inclusive_and_open_ends(settings: Settings, crit: Any, stored: float, expected: bool) -> None:
    assert hits(settings, crit, "HexBolt", {"length": stored}) is expected


def test_non_key_decimal_has_no_tolerance(settings: Settings) -> None:
    assert hits(settings, eq("pitch", "1.25"), "HexBolt", {"pitch": 1.25}) is True
    assert hits(settings, eq("pitch", "1.25"), "HexBolt", {"pitch": 1.26}) is False


@pytest.mark.parametrize(("stored", "expected"), [(13.6, True), (12.4, True), (13.7, False), (12.3, False)])
def test_relative_tolerance_uses_the_part_value(settings: Settings, stored: float, expected: bool) -> None:
    """상대 허용오차 0.05 × |부품 값|(similarity.same_value): 13.6 → 0.6 ≤ 0.68, 12.4 → 0.6 ≤ 0.62, 13.7 → 0.7 > 0.685."""
    assert hits(settings, eq("widthAcrossFlats", "13"), "Standoff", {"widthAcrossFlats": stored}, "Standoff", SEARCH) is expected


def test_concept_set_missing_and_bad_stored_values(settings: Settings) -> None:
    assert hits(settings, eq("material", "Stainless"), "HexBolt", {"material": "SUS316"}) is True
    assert hits(settings, eq("material", "Stainless"), "HexBolt", {"material": "SCM435"}) is False
    assert hits(settings, eq("length", "30"), "HexBolt", {}) is None
    assert hits(settings, eq("length", "30"), "HexBolt", {"length": None}) is None
    assert hits(settings, eq("length", "30"), "HexBolt", {"length": "thirty"}) is False
    assert hits(settings, eq("length", "1"), "HexBolt", {"length": True}) is False
    assert hits(settings, rng("length", "0", "2"), "HexBolt", {"length": True}) is False
    assert hits(settings, eq("strengthGrade", "10"), "HexBolt", {"strengthGrade": 10}) is False


# ---------------------------------------------------------------------------- 점수·남김(PS7·PS8·PS9)


def criteria(settings: Settings, *crits: Any, class_code: str = "Bolt") -> list[Criterion]:
    return interpret(settings, list(crits), class_code)


def test_score_weights_key_and_non_key(settings: Settings) -> None:
    cs = criteria(settings, eq("threadSize", "M8"), eq("widthAcrossFlats", "13"))  # 핵심 + 비핵심
    cfg = settings.part_search
    assert ps.score(BASE, "HexBolt", cs, [True, True], cfg=cfg) == 1.0
    assert ps.score(BASE, "HexBolt", cs, [True, False], cfg=cfg) == 0.6667  # 1 / 1.5
    assert ps.score(BASE, "HexBolt", cs, [True, None], cfg=cfg) == 0.6667  # 값 없음도 분모에 남는다
    assert ps.score(BASE, "HexBolt", cs, [False, True], cfg=cfg) == 0.3333


def test_keep_all_needs_every_hit(settings: Settings) -> None:
    cs = criteria(settings, eq("threadSize", "M8"), eq("widthAcrossFlats", "13"))
    cfg = settings.part_search
    assert ps.keep("all", "HexBolt", cs, [True, True], 1.0, cfg=cfg)
    assert not ps.keep("all", "HexBolt", cs, [True, None], 0.6667, cfg=cfg)


def test_similar_threshold_is_inclusive(settings: Settings) -> None:
    cs = criteria(settings, eq("threadSize", "M8"), eq("widthAcrossFlats", "13"))
    assert ps.keep("similar", "HexBolt", cs, [True, False], 0.6667, cfg=with_search(settings, similar_min_score=0.6667).part_search)
    assert not ps.keep("similar", "HexBolt", cs, [True, False], 0.6667,
                       cfg=with_search(settings, similar_min_score=0.6668).part_search)


def test_blocking_mismatch_is_dropped_regardless_of_score(settings: Settings) -> None:
    cs = criteria(settings, eq("threadSize", "M8"), eq("length", "30"), eq("material", "SUS304"))
    low = with_search(settings, similar_min_score=0.01).part_search
    assert not ps.keep("similar", "HexBolt", cs, [False, True, True], 0.6667, cfg=low)
    assert not ps.keep("similar", "HexBolt", cs, [None, True, True], 0.6667, cfg=low)
    assert ps.keep("similar", "HexBolt", cs, [True, False, False], 0.3333, cfg=low)


def test_zero_weight_sum(settings: Settings) -> None:
    cls = BASE.classes["HexBolt"]
    zero = BASE.model_copy(update={"classes": {**BASE.classes, "HexBolt": cls.model_copy(update={
        "key_properties": [kp.model_copy(update={"weight": 0.0}) for kp in cls.key_properties]})}})
    cs = criteria(settings, eq("threadSize", "M8"), eq("length", "30"))
    assert ps.score(zero, "HexBolt", cs, [True, True], cfg=settings.part_search) == 1.0
    assert ps.score(zero, "HexBolt", cs, [True, False], cfg=settings.part_search) == 0.0


def test_non_key_condition_only_reorders_in_similar(settings: Settings) -> None:
    """PS7 예시: 블로킹 + 비핵심 조건을 similar로 찾으면 비핵심이 어긋나거나 없는 품목도 0.667로 남고 뒤로 간다."""
    repo = memory_repo(SEARCH)
    crits = [eq("threadSize", "M8"), eq("flangeDiameter", "17")]  # 비핵심은 플랜지 지름(강도 등급은 KAN-131부터 핵심)
    similar = ps.search(SEARCH, repo, request("Bolt", crits, "similar"), settings)
    assert [(i["part_no"], i["score"]) for i in similar.items] == [
        ("T-B3", 1.0), ("T-B2", 0.6667), ("T-B1", 0.6667), ("T-B6", 0.6667)]  # m8(T-B4)·M10(T-B5)은 블로킹 불일치
    exact = ps.search(SEARCH, repo, request("Bolt", crits, "all"), settings)
    assert [i["part_no"] for i in exact.items] == ["T-B3"] and {i["score"] for i in exact.items} == {1.0}


# ---------------------------------------------------------------------------- 정렬(PS12)


def test_sort_by_score_then_newest_with_missing_time_last_then_part_no() -> None:
    items = [{"part_no": "A", "score": 0.5, "created_ms": 9}, {"part_no": "B", "score": 1.0, "created_ms": None},
             {"part_no": "C", "score": 1.0, "created_ms": 5}, {"part_no": "D", "score": 1.0, "created_ms": 7},
             {"part_no": "E", "score": 1.0, "created_ms": None}, {"part_no": "F", "score": 1.0, "created_ms": 7}]
    assert [i["part_no"] for i in sorted(items, key=ps.sort_key)] == ["D", "F", "C", "B", "E", "A"]


def test_rounded_scores_tie_and_fall_back_to_time(settings: Settings) -> None:
    cfg = with_search(settings, round_digits=1).part_search
    cs = criteria(settings, eq("threadSize", "M8"), eq("widthAcrossFlats", "13"), eq("flangeDiameter", "17"))
    a = ps.score(BASE, "HexBolt", cs, [True, True, False], cfg=cfg)  # 1.5/2 = 0.75 → 0.8
    b = ps.score(BASE, "HexBolt", cs, [True, False, True], cfg=cfg)  # 같은 0.75
    assert a == b
    items = [{"part_no": "X", "score": a, "created_ms": 1}, {"part_no": "Y", "score": b, "created_ms": 2}]
    assert [i["part_no"] for i in sorted(items, key=ps.sort_key)] == ["Y", "X"]


def test_time_order_is_numeric_across_fraction_digits(settings: Settings) -> None:
    result = ps.search(SEARCH, memory_repo(SEARCH), request("Bolt", [eq("threadSize", "M8")], "all"), settings)
    assert [i["part_no"] for i in result.items] == ["T-B2", "T-B3", "T-B1", "T-B6"]  # .5Z > .25Z > 00Z > 시각 없음


# ---------------------------------------------------------------------------- 후보 조회 계획(PS10)


def plan(settings: Settings, crits: list[Any], class_code: str = "Bolt", snapshot: CompiledOntology = BASE,
         **changes: Any) -> list[CandidateScope]:
    cfg = with_search(settings, **changes)
    cs = interpret(cfg, crits, class_code, snapshot)
    return ps.fetch_plan(snapshot, class_code, cs, cfg=cfg.part_search)


def test_blocking_condition_gives_the_registration_key(settings: Settings) -> None:
    assert plan(settings, [eq("threadSize", "m8"), eq("length", "30")]) == [
        CandidateScope(BOLT_FAMILY, (BASE.blocking_key("HexBolt", {"threadSize": "M8"}),))]
    assert plan(settings, [eq("threadSize", "M8")], "HexBolt") == [CandidateScope(("HexBolt",), ("Bolt|threadSize=M8",))]


def test_concept_expansion_gives_several_keys(settings: Settings) -> None:
    assert plan(settings, [eq("threadSize", "M8"), eq("material", "스텐")], "Standoff", SEARCH) == [
        CandidateScope(("Standoff",), ("Standoff|material=SUS304|threadSize=M8", "Standoff|material=SUS316|threadSize=M8"))]


def test_too_many_keys_or_zero_means_the_whole_scope(settings: Settings) -> None:
    crits = [eq("threadSize", "M8"), eq("material", "스텐")]
    assert plan(settings, crits, "Standoff", SEARCH, max_blocking_keys=1) == [CandidateScope(("Standoff",), None)]
    assert plan(settings, crits, "Standoff", SEARCH, max_blocking_keys=2)[0].blocking_keys is not None
    assert plan(settings, [eq("threadSize", "M8")], max_blocking_keys=0) == [CandidateScope(BOLT_FAMILY, None)]


def test_without_every_blocking_condition_the_family_is_scanned(settings: Settings) -> None:
    assert plan(settings, [eq("length", "30")]) == [CandidateScope(BOLT_FAMILY, None)]
    assert plan(settings, [rng("widthAcrossFlats", "1", "20"), eq("threadSize", "M8")], "Standoff", SEARCH) == [
        CandidateScope(("Standoff",), None)]  # material이 없다


def test_two_families_and_a_class_without_family(settings: Settings) -> None:
    assert plan(settings, [eq("threadSize", "M8"), eq("material", "SUS304")], "Fastener", SEARCH) == [
        CandidateScope(BOLT_FAMILY, ("Bolt|threadSize=M8",)),
        CandidateScope(NUT_FAMILY, ("Nut|threadSize=M8",)),
        CandidateScope(("Standoff",), ("Standoff|material=SUS304|threadSize=M8",)),
        CandidateScope(TOOTH_FAMILY, ("ToothLockWasher|threadSize=M8",)),
        CandidateScope(WASHER_FAMILY, ("Washer|threadSize=M8",)),
        CandidateScope(("Fastener",), None),  # 계열 뿌리 위의 분류(그 자신에 속한 품목)는 계열이 없다
    ]
    scopes = plan(settings, [eq("threadSize", "M8")], "Fastener", SPACER)
    assert scopes == [CandidateScope(BOLT_FAMILY, ("Bolt|threadSize=M8",)), CandidateScope(NUT_FAMILY, ("Nut|threadSize=M8",)),
                      CandidateScope(("Standoff",), None),
                      CandidateScope(TOOTH_FAMILY, ("ToothLockWasher|threadSize=M8",)),
                      CandidateScope(WASHER_FAMILY, ("Washer|threadSize=M8",)),
                      CandidateScope(("Fastener", "Spacer"), None)]
    assert ps.narrow_by(SPACER, scopes) == [{"prop_key": "threadSize", "label": "나사 규격"},
                                            {"prop_key": "material", "label": "재질"}]


# ---------------------------------------------------------------------------- 불변식(PS20)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(("class_code", "crits"), REQUESTS, ids=lambda v: v if isinstance(v, str) else None)
def test_narrowed_plan_equals_full_scan(settings: Settings, class_code: str, crits: list[Any], mode: str) -> None:
    repo = memory_repo(SPACER)
    narrowed = ps.search(SPACER, repo, request(class_code, crits, mode), settings)
    full = ps.search(SPACER, repo, request(class_code, crits, mode), with_search(settings, max_blocking_keys=0))
    assert outcome(narrowed) == outcome(full)
    assert narrowed.scanned <= full.scanned


def test_invariant_table_is_meaningful(settings: Settings) -> None:
    """요청 표가 좁혀지는 경우·결과가 있는 경우·대소문자만 다른 블로킹 값이 빠지는 경우를 실제로 포함한다."""
    repo = memory_repo(SPACER)
    results = [ps.search(SPACER, repo, request(c, crits, "similar"), settings) for c, crits in REQUESTS]
    full = [ps.search(SPACER, repo, request(c, crits, "similar"), with_search(settings, max_blocking_keys=0))
            for c, crits in REQUESTS]
    assert sum(r.scanned < f.scanned for r, f in zip(results, full, strict=True)) >= 4
    assert all(r.total for r in results)
    found = {i["part_no"] for r in results for i in r.items}
    assert {"T-W1", "T-N3", "T-B6", "T-B4"} <= found
    blocked = {i["part_no"] for i in results[4].items}  # Fastener + threadSize M8 + material SUS304
    assert {"T-B1", "T-N1"} <= blocked and {"T-B4", "T-N4"}.isdisjoint(blocked)  # 대소문자만 다른 m8은 빠진다


# ---------------------------------------------------------------------------- search(가짜 저장소)


class FakeRepo:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls: list[tuple[list[CandidateScope], int]] = []

    def search_candidates(self, scopes: Sequence[CandidateScope], limit: int) -> list[dict[str, Any]]:
        self.calls.append((list(scopes), limit))
        return [dict(r) for r in self.rows]


def row(part_no: str, **values: Any) -> dict[str, Any]:
    return {"part_no": part_no, "class_code": "HexBolt", "values": values, "created_at": None, "created_ms": None}


def test_more_than_max_scan_is_too_broad_with_narrow_by(settings: Settings) -> None:
    small = with_search(settings, max_scan=2)
    repo = FakeRepo([row("A", length=30.0), row("B", length=30.0), row("C", length=30.0)])
    with pytest.raises(ps.SearchTooBroad) as caught:
        ps.search(BASE, repo, request("Bolt", [eq("length", "30")], "all"), small)  # type: ignore[arg-type]
    assert (caught.value.class_code, caught.value.limit) == ("Bolt", 2)
    assert caught.value.narrow_by == [{"prop_key": "threadSize", "label": "나사 규격"}]
    assert repo.calls[0][1] == 3  # limit = max_scan + 1
    with pytest.raises(ps.SearchTooBroad) as narrowed:
        ps.search(BASE, repo, request("Bolt", [eq("threadSize", "M8")], "all"), small)  # type: ignore[arg-type]
    assert narrowed.value.narrow_by == []  # 이미 좁혔으면 하위 분류를 고르라는 뜻


def test_duplicate_part_no_from_the_repo_is_counted_once(settings: Settings) -> None:
    repo = FakeRepo([row("A", length=30.0), row("A", length=30.0)])
    result = ps.search(BASE, repo, request("Bolt", [eq("length", "30")], "all"),  # type: ignore[arg-type]
                       with_search(settings, max_scan=1))
    assert (result.total, result.scanned, [i["part_no"] for i in result.items]) == (1, 1, ["A"])
    assert result.items[0]["hits"] == [True] and result.items[0]["score"] == 1.0


def test_pages_and_default_size(settings: Settings) -> None:
    repo = memory_repo(SEARCH)
    crits = [eq("threadSize", "M8")]
    first = ps.search(SEARCH, repo, request("Bolt", crits, "all", size=2), settings)
    second = ps.search(SEARCH, repo, request("Bolt", crits, "all", size=2).model_copy(update={"page": 2}), settings)
    third = ps.search(SEARCH, repo, request("Bolt", crits, "all", size=2).model_copy(update={"page": 3}), settings)
    assert [i["part_no"] for i in first.items + second.items] == ["T-B2", "T-B3", "T-B1", "T-B6"]
    assert (first.total, first.page, first.size, third.items) == (4, 1, 2, [])
    default = ps.search(SEARCH, repo, request("Bolt", crits, "all").model_copy(update={"size": None}), settings)
    assert default.size == settings.part_search.page_size


def test_page_size_above_settings_limit(settings: Settings) -> None:
    big = request("Bolt", [eq("threadSize", "M8")], "all", size=settings.part_search.max_page_size + 1)
    with pytest.raises(ps.PageTooLarge) as caught:
        ps.search(BASE, FakeRepo([]), big, settings)  # type: ignore[arg-type]
    assert (caught.value.size, caught.value.max_page_size) == (101, 100)


def test_scanned_counts_candidates_read(settings: Settings) -> None:
    repo = memory_repo(SEARCH)
    crits = [eq("threadSize", "M8")]
    narrowed = ps.search(SEARCH, repo, request("Bolt", crits, "all"), settings)
    full = ps.search(SEARCH, repo, request("Bolt", crits, "all"), with_search(settings, max_blocking_keys=0))
    assert (narrowed.scanned, full.scanned) == (4, 6)  # T-B4(m8)·T-B5(M10)는 키가 달라 읽지 않는다


def test_unknown_class_in_search(settings: Settings) -> None:
    with pytest.raises(ps.ClassNotFound):
        ps.search(BASE, FakeRepo([]), request("Nope", [eq("length", "1")], "all"), settings)  # type: ignore[arg-type]


def test_seed_search_from_the_design(settings: Settings) -> None:
    """설계 7.1 U3 시드 예: Bolt + M8 + Stainless + 25~35 → P-00000000001·P-00000000003(M10은 빠짐)."""
    repo = InMemoryProductRepo.from_seed(BASE, PROJECT_ROOT / "data" / "seed", fmt=part_no_format())
    crits = [eq("threadSize", "M8"), eq("material", "Stainless"), rng("length", "25", "35")]
    result = ps.search(BASE, repo, request("Bolt", crits, "all"), settings)
    assert sorted(i["part_no"] for i in result.items) == ["P-00000000001", "P-00000000003"]
    assert [c.prop_key for c in result.criteria] == ["threadSize", "material", "length"]
    hex_only = ps.search(BASE, repo, request("HexBolt", crits, "all"), settings)
    assert [i["part_no"] for i in hex_only.items] == ["P-00000000001"]
    similar = ps.search(BASE, repo, request("Bolt", [eq("threadSize", "M8"), rng("length", "28", "29")], "similar"),
                        settings)
    assert sorted(i["part_no"] for i in similar.items) == ["P-00000000001", "P-00000000003"]
    assert all(i["score"] < 1 for i in similar.items)
