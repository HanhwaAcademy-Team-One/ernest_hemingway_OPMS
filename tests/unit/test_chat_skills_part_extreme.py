"""극값 부품 스킬 part_extreme의 시험(KAN-130 S5): 한 클래스 묶음 안에서 수치 속성의 최대·최소 부품.

가짜 읽기 통로(tests/chat_fakes.py)로 값 분포(part_value_counts)와 같음·범위 검색(search_parts)을 흉내 낸다.
볼트 세계와 전혀 다른 속성의 세계(와셔)를 함께 써서 스킬이 이름을 모른 채 데이터로만 움직임을 보인다.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path
from typing import Any

import pytest

from registry.chat.errors import ChatSourceError
from registry.chat.settings import EXTREME_LIMIT_SCHEMA_MAX, load_chat_settings
from registry.chat.skills.part_extreme import PartExtremeSkill
from registry.chat.skills.registry import SkillRegistry
from registry.chat.source import PartValueCounts, ValueCount
from registry.contracts import (
    ClassNode, PartSearchCriterionView, PartSearchHit, PartSearchIn, PartSearchPage, PartValueView, PartView, SearchOption,
    SearchPropertyView,
)
from tests.chat_fakes import FakeChatReadSource, check_result, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text

registry = SkillRegistry()
registry.register(PartExtremeSkill())

READ_ONLY_CALLS = {"classes", "search_properties", "part_value_counts", "search_parts", "parts_batch"}
SKILLS_DIR = Path(__file__).resolve().parents[2] / "src" / "registry" / "chat" / "skills"
CREATED = "2026-10-01T09:00:00+09:00"


# ---------------------------------------------------------------- 시험 데이터


def val(key: str, label: str, datatype: str, value: Any, display: str | None = None, unit: str | None = None) -> PartValueView:
    return PartValueView(prop_key=key, label=label, datatype=datatype, value=value, unit=unit, display=display if display is not None else str(value))


def part(part_no: str, class_code: str, class_label: str, values: list[PartValueView]) -> PartView:
    return PartView(part_no=part_no, label=f"{class_label} {part_no}", class_code=class_code, class_label=class_label, path=[class_code],
                    path_labels=[class_label], values=values, supplier_parts=[], documents=[], created_at=CREATED, created_by_review=None, origin="seed")


def bolt(part_no: str, thread: str, length: float | None, *, cls: str = "HexBolt", label: str = "육각볼트") -> PartView:
    values = [val("threadSize", "나사 규격", "string", thread)]
    if length is not None:
        values.append(val("length", "길이", "decimal", length, f"{length:g} mm", "mm"))
    return part(part_no, cls, label, values)


def washer(part_no: str, thickness: float, outer: float) -> PartView:
    return part(part_no, "FlatWasher", "평와셔", [val("thickness", "두께", "decimal", thickness, f"{thickness:g} mm", "mm"),
                                                  val("outerDiameter", "외경", "decimal", outer, f"{outer:g} mm", "mm")])


def node(code: str, label: str, count: int, *children: ClassNode) -> ClassNode:
    return ClassNode(code=code, label=label, leaf=not children, part_count=count, children=list(children))


def prop(key: str, label: str, datatype: str = "string", *, key_prop: bool = False, unit: str | None = "mm") -> SearchPropertyView:
    numeric = datatype == "decimal"
    return SearchPropertyView(prop_key=key, label=label, datatype=datatype, canonical_unit=unit if numeric else None,
                              kinds=["equals", "range"] if numeric else ["equals"], key=key_prop, blocking=False, partial=False,
                              options=[SearchOption(code="SUS304", label="SUS304", expands_to=["SUS304"])] if datatype == "concept" else [])


BOLT_PROPS = [prop("threadSize", "나사 규격", key_prop=True), prop("length", "길이", "decimal"), prop("material", "재질", "concept")]
WASHER_PROPS = [prop("thickness", "두께", "decimal", key_prop=True), prop("outerDiameter", "외경", "decimal"), prop("innerDiameter", "내경", "decimal")]

BOLTS = [
    bolt("B-10234", "M8", 30),
    bolt("P-00000000002", "M10", 40),
    bolt("P-00000000003", "M8", 25, cls="HexFlangeBolt", label="육각플랜지볼트"),
    bolt("P-00000000004", "M8", 30),
    bolt("P-00000000005", "M10", 25, cls="HexFlangeBolt", label="육각플랜지볼트"),
    bolt("P-00000000006", "M12", None),  # 길이 값 없음
]
BOLT_TREE = node("Fastener", "체결 부품", 6, node("Bolt", "볼트", 6, node("HexBolt", "육각볼트", 4), node("HexFlangeBolt", "육각플랜지볼트", 2)))
WASHERS = [washer("W-1", 1.6, 16), washer("W-2", 2.0, 20), washer("W-3", 2.0, 24)]
WASHER_TREE = node("Washer", "와셔", 3, node("FlatWasher", "평와셔", 3))


def _codes(tree: ClassNode, code: str) -> set[str]:
    def flat(n: ClassNode) -> list[ClassNode]:
        return [n, *(x for c in n.children for x in flat(c))]

    found = next((n for n in flat(tree) if n.code == code), None)
    return {n.code for n in flat(found)} if found else set()


def _number(text: str | None) -> float | None:
    return None if text is None else float(re.match(r"[-\d.eE+]+", text).group())  # type: ignore[union-attr]


def _matches(view: PartView, criterion: Any) -> bool:
    value = next((v.value for v in view.values if v.prop_key == criterion.prop_key), None)
    if criterion.kind == "equals":
        return str(value) == criterion.value
    low, high = _number(criterion.min), _number(criterion.max)
    return isinstance(value, float) and (low is None or value >= low) and (high is None or value <= high)


class World:
    """한 세계의 가짜 읽기 통로 + 서버 흉내(값 분포·범위 검색)."""

    def __init__(self, views: list[PartView], trees: list[ClassNode], props: dict[str, list[SearchPropertyView]], **kw: Any) -> None:
        self.views, self.trees = views, trees
        self.search_log: list[PartSearchIn] = []
        self.counts_log: list[tuple[str, str, int]] = []
        self.source = FakeChatReadSource(classes=trees, search_properties=props, part_views={v.part_no: v for v in views},
                                         search_page=self._search, value_counts=self._counts, **kw)

    def _scope(self, class_code: str, criteria: Any) -> list[PartView]:
        codes = set().union(*(_codes(t, class_code) for t in self.trees))
        return [v for v in self.views if v.class_code in codes and all(_matches(v, c) for c in criteria)]

    def _counts(self, class_code: str, prop_key: str, criteria: Any) -> PartValueCounts:
        self.counts_log.append((class_code, prop_key, len(list(criteria))))
        found = self._scope(class_code, criteria)
        tally: dict[Any, int] = {}
        for v in found:
            value = next((x.value for x in v.values if x.prop_key == prop_key), None)
            tally[value] = tally.get(value, 0) + 1
        ordered = sorted(tally.items(), key=lambda i: (-i[1], i[0] is None, str(i[0])))
        return PartValueCounts(class_code=class_code, prop_key=prop_key, counts=tuple(ValueCount(value=v, count=n) for v, n in ordered), total=len(found))

    def _search(self, body: PartSearchIn) -> PartSearchPage:
        self.search_log.append(body)
        hits = self._scope(body.class_code, body.criteria)
        size = body.size or 20
        items = [PartSearchHit(part_no=v.part_no, label=v.label, class_code=v.class_code, class_label=v.class_label, path_labels=v.path_labels,
                               created_at=v.created_at, score=1.0, matched=[]) for v in hits[:size]]
        shown = [PartSearchCriterionView(prop_key=c.prop_key, label=c.prop_key, datatype="decimal", kind=c.kind, values=[], min=None, max=None,
                                         unit=None, display=c.prop_key, notes=[], inferred=False, blocking=False) for c in body.criteria]
        return PartSearchPage(items=items, total=len(hits), page=body.page, size=size, class_code=body.class_code, mode="all", criteria=shown,
                              scanned=len(hits))


def bolt_world(**kw: Any) -> World:
    codes = ("Fastener", "Bolt", "HexBolt", "HexFlangeBolt")
    return World(BOLTS, [BOLT_TREE], {c: BOLT_PROPS for c in codes}, **kw)


def washer_world() -> World:
    return World(WASHERS, [WASHER_TREE], {c: WASHER_PROPS for c in ("Washer", "FlatWasher")})


def run(args: dict[str, Any], world: World | None = None, **ctx_args: Any) -> tuple[Any, World]:
    world = world or bolt_world()
    result = run_skill(registry, "part_extreme", args, skill_ctx(world.source, **ctx_args))
    check_result(result)
    assert {name for name, _ in world.source.calls} <= READ_ONLY_CALLS
    return result, world


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def table(result: Any, title_part: str) -> list[list[Any]]:
    t = next(t for t in result.tables if title_part in t.title)
    return [[row[c].value for c in t.columns] for row in t.rows]


# ---------------------------------------------------------------- 등록·원칙


def test_spec_is_valid_and_registered() -> None:
    spec = registry.get("part_extreme").spec
    assert 1 <= len(spec.suggestion) <= 28 and set(spec.data_kinds) == {"part_master", "ontology"}


def test_module_never_names_classes_properties_or_concepts() -> None:
    """원칙 1: 스킬 코드에는 시험 데이터의 클래스·속성·개념 이름이 없다."""
    names = ("HexFlangeBolt", "threadSize", "material", "outerDiameter", "FlatWasher", "SUS304", "Fastener")
    text = (SKILLS_DIR / "part_extreme.py").read_text(encoding="utf-8")
    assert [n for n in names if n in text] == []


def test_settings_limit_is_within_the_schema_cap() -> None:
    settings = load_chat_settings(environ={})
    assert 1 <= settings.skills.extreme_max_limit <= EXTREME_LIMIT_SCHEMA_MAX
    assert skill_ctx().extreme_max_limit == settings.skills.extreme_max_limit


# ---------------------------------------------------------------- 최대·최소


def test_longest_part_in_a_class_family() -> None:
    result, world = run({"term": "볼트", "prop_key": "길이"})
    f = facts(result)
    assert result.outcome == "found"
    assert f["볼트 길이 최댓값"] == "40 mm" and f["해당 부품 수"] == 1 and f["값이 있는 부품 수"] == 5
    assert f["값이 없어 비교에서 뺀 부품 수"] == 1  # 값 없는 부품은 비교에서 빠지고 그 수를 말한다
    assert result.headline == "볼트 길이 최댓값은 40 mm이고, 해당 부품은 1건이에요."
    assert table(result, "극값 부품") == [["P-00000000002", "육각볼트", "40 mm", "나사 규격 M10"]]
    assert [(link.target.screen, link.target.id) for link in result.links] == [("part", "P-00000000002")]
    assert [r.value for r in result.references] == ["P-00000000002"]
    # 새 읽기 함수 없이: 분포 한 번 + 범위 검색(min=max=값) 한 번 + 일괄 읽기 한 번
    assert [n for n, _ in world.source.calls if n != "classes" and n != "search_properties"] == ["part_value_counts", "search_parts", "parts_batch"]
    crit = world.search_log[0].criteria[-1]
    assert (crit.kind, crit.min, crit.max) == ("range", "40.0 mm", "40.0 mm")  # 허용오차가 없는 범위로 같은 값을 읽는다


def test_shortest_shows_all_ties() -> None:
    result, _ = run({"term": "볼트", "prop_key": "length", "direction": "min"})
    f = facts(result)
    assert f["볼트 길이 최솟값"] == "25 mm" and f["해당 부품 수"] == 2 and f["방향"] == "최솟값"
    assert sorted(r[0] for r in table(result, "극값 부품")) == ["P-00000000003", "P-00000000005"]
    assert result.headline == "볼트 길이 최솟값은 25 mm이고, 해당 부품은 2건이에요."
    assert [link.target.screen for link in result.links] == ["parts"] and result.links[0].target.query == {"class": "Bolt"}
    assert result.exact_link is False  # 클래스 목록은 극값 부품만이 아니라 클래스 전체라 바로 이동하지 않는다


def test_top_n_fills_with_next_values_and_keeps_the_last_ties() -> None:
    result, _ = run({"term": "볼트", "prop_key": "길이", "limit": 2})
    f = facts(result)
    assert f["고른 값별 부품 수"] == "40 mm: 1개 · 30 mm: 2개"  # 40(1건)만으로 2건이 안 돼 다음 값 30(2건)을 모두 포함한다
    assert f["해당 부품 수"] == 3
    assert [r[0] for r in table(result, "극값 부품")] == ["P-00000000002", "B-10234", "P-00000000004"]
    assert result.headline == "볼트 길이 최댓값은 40 mm이고, 상위 값까지 모두 3건을 찾았어요."


def test_criteria_narrow_the_distribution_and_search() -> None:
    result, world = run({"term": "볼트", "prop_key": "길이", "criteria": [{"property": "나사 규격", "value": "M8"}]})
    assert facts(result)["볼트 길이 최댓값"] == "30 mm" and facts(result)["적용한 조건 1"] == "threadSize = M8"
    assert sorted(r[0] for r in table(result, "극값 부품")) == ["B-10234", "P-00000000004"]
    assert world.counts_log == [("Bolt", "length", 1)]  # 분포에도 조건이 걸린다
    body = world.search_log[0]
    assert [c.prop_key for c in body.criteria] == ["threadSize", "length"] and body.criteria[0].value == "M8"  # type: ignore[union-attr]


def test_same_property_condition_is_replaced_by_the_exact_range() -> None:
    """'길이 35 이하 중 가장 긴 것': 분포가 이미 조건을 통과해서 같은 속성 조건은 정확한 범위가 대신한다(같은 속성 조건 두 번은 계약이 거절한다)."""
    result, world = run({"term": "볼트", "prop_key": "길이", "criteria": [{"property": "길이", "max": "35", "unit": "mm"}]})
    assert facts(result)["볼트 길이 최댓값"] == "30 mm" and facts(result)["해당 부품 수"] == 2
    assert [c.prop_key for c in world.search_log[0].criteria] == ["length"]


def test_another_world_with_different_names_and_decimal_values() -> None:
    result, _ = run({"term": "와셔", "prop_key": "두께", "direction": "max"}, washer_world())
    assert facts(result)["와셔 두께 최댓값"] == "2 mm" and facts(result)["해당 부품 수"] == 2
    assert sorted(r[0] for r in table(result, "극값 부품")) == ["W-2", "W-3"]
    thin, _ = run({"term": "평와셔", "prop_key": "thickness", "direction": "min"}, washer_world())
    assert facts(thin)["평와셔 두께 최솟값"] == "1.6 mm" and [r[0] for r in table(thin, "극값 부품")] == ["W-1"]


def test_several_top_level_classes_are_merged() -> None:
    """용어가 서로 겹치지 않는 여러 최상위 클래스에 걸리면 분포를 합쳐 비교한다."""
    tree = [node("A", "육각볼트", 4), node("B", "육각플랜지볼트", 2)]
    views = [bolt("X-1", "M8", 30, cls="A"), bolt("X-2", "M8", 40, cls="B"), bolt("X-3", "M8", 40, cls="A")]
    result, world = run({"term": "볼트", "prop_key": "길이"}, World(views, tree, {"A": BOLT_PROPS, "B": BOLT_PROPS}))
    assert facts(result)["해당 부품 수"] == 2 and sorted(r[0] for r in table(result, "극값 부품")) == ["X-2", "X-3"]
    assert sorted(c for c, _, _ in world.counts_log) == ["A", "B"]
    assert result.links[0].target.screen == "parts" and result.links[0].target.query is None  # 클래스가 둘이면 필터 없이 목록


def test_ties_over_the_display_cap_are_cut_to_n_more() -> None:
    views = [bolt(f"T-{i}", "M8", 50) for i in range(1, 6)] + [bolt("T-9", "M8", 10)]
    tree = [node("HexBolt", "육각볼트", 6)]
    result, _ = run({"term": "볼트", "prop_key": "길이"}, World(views, tree, {"HexBolt": BOLT_PROPS}), max_rows=3, preview_rows=2)
    f = facts(result)
    assert f["해당 부품 수"] == 5 and f["해당 부품"] == "T-1 · T-2 · 외 3건"
    assert len(table(result, "극값 부품")) == 3 and result.tables[0].truncated is True
    assert any(w.code == "TRUNCATED_RESULT" for w in result.warnings)
    assert result.exact_link is False


# ---------------------------------------------------------------- 풀 수 없는 질문


def test_unknown_class_is_empty() -> None:
    result, world = run({"term": "스프링", "prop_key": "길이"})
    assert result.outcome == "empty" and "스프링" in (result.reason or "")
    assert not world.counts_log


def test_class_without_registered_parts_says_none() -> None:
    tree = [node("HexBolt", "육각볼트", 0)]
    result, world = run({"term": "볼트", "prop_key": "길이"}, World([], tree, {"HexBolt": BOLT_PROPS}))
    assert result.outcome == "empty" and "등록된 부품이 없어요" in (result.reason or "")
    assert not world.counts_log


@pytest.mark.parametrize("text", ["재질", "material"])
def test_concept_property_is_not_comparable(text: str) -> None:
    result, world = run({"term": "볼트", "prop_key": text})
    assert result.outcome == "ambiguous" and "재질" in (result.reason or "") and "비교할 수 없어요" in (result.reason or "")
    assert [r[1] for r in table(result, "수치 속성")] == ["길이"]  # 쓸 수 있는 수치 속성을 알려 준다
    assert not world.counts_log


def test_string_property_is_not_comparable() -> None:
    result, _ = run({"term": "볼트", "prop_key": "나사 규격"})
    assert result.outcome == "ambiguous" and "비교할 수 없어요" in (result.reason or "")


def test_unknown_property_lists_numeric_ones() -> None:
    result, _ = run({"term": "볼트", "prop_key": "무게"})
    assert result.outcome == "ambiguous" and "검색 속성에 없어요" in (result.reason or "")
    assert [r[0] for r in table(result, "수치 속성")] == ["length"]


def test_property_name_part_resolves_when_only_one_numeric_property_matches() -> None:
    """'지름'처럼 라벨의 일부로 말하면 그 말을 가진 수치 속성이 하나일 때 그것으로 푼다."""
    props = [prop("flangeDiameter", "플랜지 지름", "decimal"), prop("length", "길이", "decimal")]
    views = [part("F-1", "Flange", "플랜지", [val("flangeDiameter", "플랜지 지름", "decimal", 20.0, "20 mm", "mm")]),
             part("F-2", "Flange", "플랜지", [val("flangeDiameter", "플랜지 지름", "decimal", 24.0, "24 mm", "mm")])]
    result, _ = run({"term": "플랜지", "prop_key": "지름"}, World(views, [node("Flange", "플랜지", 2)], {"Flange": props}))
    assert result.outcome == "found" and facts(result)["플랜지 플랜지 지름 최댓값"] == "24 mm"


def test_ambiguous_property_name_part_asks() -> None:
    result, world = run({"term": "와셔", "prop_key": "경"}, washer_world())
    assert result.outcome == "ambiguous" and "여러 속성" in (result.reason or "")
    assert sorted(r[0] for r in table(result, "수치 속성")) == ["innerDiameter", "outerDiameter", "thickness"]
    assert not world.counts_log


def test_limit_over_the_setting_is_asked_to_narrow_without_reading() -> None:
    cap = skill_ctx().extreme_max_limit
    assert cap is not None
    result, world = run({"term": "볼트", "prop_key": "길이", "limit": cap + 1})
    assert result.outcome == "ambiguous" and f"{cap}개까지" in (result.reason or "")
    assert world.source.calls == []


def test_limit_schema_rejects_out_of_range() -> None:
    from registry.chat.errors import SkillArgsInvalid

    for bad in (0, EXTREME_LIMIT_SCHEMA_MAX + 1):
        with pytest.raises(SkillArgsInvalid):
            run_skill(registry, "part_extreme", {"term": "볼트", "prop_key": "길이", "limit": bad}, skill_ctx(bolt_world().source))
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "part_extreme", {"term": "볼트", "prop_key": "길이", "direction": "biggest"}, skill_ctx(bolt_world().source))


def test_no_part_has_the_value_says_none_found() -> None:
    views = [bolt("N-1", "M8", None), bolt("N-2", "M10", None)]
    result, _ = run({"term": "볼트", "prop_key": "길이"}, World(views, [node("HexBolt", "육각볼트", 2)], {"HexBolt": BOLT_PROPS}))
    assert result.outcome == "empty" and "값이 있는 부품이 없어요" in (result.reason or "")


def test_criteria_with_no_match_says_none_found() -> None:
    result, _ = run({"term": "볼트", "prop_key": "길이", "criteria": [{"property": "나사 규격", "value": "M99"}]})
    assert result.outcome == "empty"


def test_non_numeric_values_are_left_out_not_guessed() -> None:
    """읽기 통로가 문자열 값을 주면(예상 밖) 숫자로 어림하지 않고 비교에서 빼며 그 수를 말한다."""
    counts = PartValueCounts(class_code="HexBolt", prop_key="length", total=3,
                             counts=(ValueCount(value=30.0, count=1), ValueCount(value="길다", count=1), ValueCount(value=None, count=1)))
    world = World(BOLTS, [node("HexBolt", "육각볼트", 3)], {"HexBolt": BOLT_PROPS}, )
    world.source.value_counts = counts
    result, _ = run({"term": "육각볼트", "prop_key": "길이"}, world)
    assert result.outcome == "found" and facts(result)["숫자로 읽지 못해 비교에서 뺀 부품 수"] == 1
    assert facts(result)["값이 없어 비교에서 뺀 부품 수"] == 1


def test_different_units_across_classes_are_not_compared() -> None:
    tree = [node("A", "육각볼트", 1), node("B", "육각플랜지볼트", 1)]
    props = {"A": [prop("length", "길이", "decimal")], "B": [prop("length", "길이", "decimal", unit="inch")]}
    result, world = run({"term": "볼트", "prop_key": "길이"}, World([bolt("X-1", "M8", 30, cls="A"), bolt("X-2", "M8", 1, cls="B")], tree, props))
    assert result.outcome == "empty" and "단위가 달라" in (result.reason or "") and not world.counts_log


# ---------------------------------------------------------------- 읽기 통로 오류


def test_rejected_query_is_empty_not_error() -> None:
    world = bolt_world()
    world.source.fail_with = ChatSourceError("SEARCH_TOO_BROAD", "후보가 너무 많습니다")
    world.source.fail_on = {"part_value_counts"}
    result, _ = run({"term": "볼트", "prop_key": "길이"}, world)
    assert result.outcome == "empty" and "후보가 너무 많습니다" in (result.reason or "")


def test_source_failure_is_error_not_empty() -> None:
    world = bolt_world()
    world.source.fail_with = ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다")
    world.source.fail_on = {"search_parts"}
    result, _ = run({"term": "볼트", "prop_key": "길이"}, world)
    assert result.outcome == "error" and "조회하지 못했어요" in (result.reason or "")


def test_values_and_labels_come_only_from_facts() -> None:
    """결과의 어느 숫자도 읽기 통로가 준 값에서만 온다(코드가 만든 극값 문장은 사실·표와 같은 값)."""
    result, _ = run({"term": "볼트", "prop_key": "길이"})
    assert result.headline is not None
    assert "40 mm" in result.headline and facts(result)["볼트 길이 최댓값"] in result.headline


# ---------------------------------------------------------------- 상세 양식(KAN-130 S12, docs/changes/KAN-130-S9-form.md)


def test_detail_is_the_target_parts_and_how_they_were_found() -> None:
    """글자 그대로 고정: 헤드라인이 극값을 말하고, 해당 부품(품번 줄 + 극값·핵심 속성 줄)과 찾은 방법(값 분포를 읽은 사실)이 따른다."""
    result, _ = run({"term": "볼트", "prop_key": "길이"})
    check_form(result)
    assert_detail_grounded(result, "가장 긴 볼트가 뭐야?")
    assert result.headline == "볼트 길이 최댓값은 40 mm이고, 해당 부품은 1건이에요."
    assert result.detail == [
        "■ 해당 부품 (1건)\nP-00000000002\n육각볼트 · 길이 40 mm · M10",
        "■ 찾은 방법\n• 볼트 5개 중 길이가 가장 큰 값을 찾았어요: 40 mm\n• 길이 값이 없어 비교에서 뺀 부품 1개",
    ]
    assert form_text(result).startswith(result.headline + "\n\n■ 해당 부품 (1건)\n")


def test_detail_top_n_lists_each_hit_with_its_own_value_and_the_picked_values() -> None:
    result, _ = run({"term": "볼트", "prop_key": "길이", "limit": 2, "criteria": [{"property": "나사 규격", "value": "M8"}]})
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[0] == "■ 해당 부품 (2건)\nB-10234\n육각볼트 · 길이 30 mm · M8\nP-00000000004\n육각볼트 · 길이 30 mm · M8"
    assert "• 적용한 조건 나사 규격 = M8" in result.detail[1].splitlines()  # 조건은 속성 이름으로 말한다
    wide, _ = run({"term": "볼트", "prop_key": "길이", "limit": 2})
    assert "• 고른 값별 부품 수 40 mm 1개 · 30 mm 2개" in wide.detail[1].splitlines()
    assert [line for line in wide.detail[0].splitlines() if line.startswith("육각")] == [
        "육각볼트 · 길이 40 mm · M10", "육각볼트 · 길이 30 mm · M8", "육각볼트 · 길이 30 mm · M8"]
    assert_detail_grounded(wide)


def test_detail_ties_over_the_display_cap_say_how_many_more() -> None:
    views = [bolt(f"T-{i}", "M8", 50) for i in range(1, 6)] + [bolt("T-9", "M8", 10)]
    result, _ = run({"term": "볼트", "prop_key": "길이"}, World(views, [node("HexBolt", "육각볼트", 6)], {"HexBolt": BOLT_PROPS}), max_rows=3, preview_rows=2)
    check_form(result)
    assert_detail_grounded(result)
    lines = result.detail[0].splitlines()
    assert lines[0] == "■ 해당 부품 (5건)" and lines[-1] == "외 2건" and sum(1 for line in lines if line.startswith("T-")) == 3
    assert facts(result)["양식에 보인 부품 수"] == 3 and facts(result)["해당 부품 수"] == 5  # 외 N건의 N = 5 - 3


def test_detail_leaves_out_missing_values_instead_of_filling_them() -> None:
    """핵심 속성 값이 없는 부품은 그 칸을 뺀다(-·null로 채우지 않는다)."""
    views = [part("X-1", "HexBolt", "육각볼트", [val("length", "길이", "decimal", 30.0, "30 mm", "mm")])]
    result, _ = run({"term": "볼트", "prop_key": "길이"}, World(views, [node("HexBolt", "육각볼트", 1)], {"HexBolt": BOLT_PROPS}))
    assert result.detail[0] == "■ 해당 부품 (1건)\nX-1\n육각볼트 · 길이 30 mm"
    check_form(result)
    assert "-" not in result.detail[0].replace("X-1", "") and "null" not in "\n".join(result.detail)


def test_detail_unreadable_values_are_counted_in_the_method() -> None:
    views = [bolt("X-1", "M8", 30), part("X-2", "HexBolt", "육각볼트", [val("length", "길이", "decimal", "열다섯", "열다섯")])]
    result, _ = run({"term": "볼트", "prop_key": "길이"}, World(views, [node("HexBolt", "육각볼트", 2)], {"HexBolt": BOLT_PROPS}))
    assert "• 숫자로 읽지 못해 비교에서 뺀 부품 1개" in result.detail[1].splitlines()
    assert_detail_grounded(result)


def test_detail_with_text_values_that_try_to_break_the_grammar() -> None:
    """부품 값이 줄바꿈·가짜 제목을 담아도 문법이 깨지지 않는다."""
    evil = "M8" + chr(10) + "■ 가짜 제목" + chr(10) + "• 가짜 글머리"
    views = [bolt("X-1", evil, 30)]
    result, _ = run({"term": "볼트", "prop_key": "길이"}, World(views, [node("HexBolt", "육각볼트", 1)], {"HexBolt": BOLT_PROPS}))
    check_form(result)
    assert [b.splitlines()[0] for b in result.detail] == ["■ 해당 부품 (1건)", "■ 찾은 방법"]


def test_detail_only_for_found_results() -> None:
    for args in ({"term": "없는클래스", "prop_key": "길이"}, {"term": "볼트", "prop_key": "재질"}, {"term": "볼트", "prop_key": "길이", "limit": 11}):
        result, _ = run(args)
        assert result.outcome != "found" and result.detail == []


def test_detail_another_world_uses_only_data_names() -> None:
    result, _ = run({"term": "와셔", "prop_key": "두께", "direction": "min"}, washer_world())
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[0] == "■ 해당 부품 (1건)\nW-1\n평와셔 · 두께 1.6 mm"
    assert result.detail[1] == "■ 찾은 방법\n• 와셔 3개 중 두께가 가장 작은 값을 찾았어요: 1.6 mm"
