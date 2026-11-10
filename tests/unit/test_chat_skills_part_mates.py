"""짝 부품 스킬 part_mates의 시험(KAN-130 S7): 온톨로지 짝 규칙(mates_with)을 스키마 뷰에서 읽어 맞는 부품을 찾는다.

규칙은 tests/fixtures/ontology를 컴파일한 스키마 뷰(0.13.0 규칙)에서 읽고, 판정이 규칙 모듈(mates_with)과 같은 의미인지 서로 견준다.
부품은 볼트·너트·와셔(tests/mates_util.py)이고 가짜 읽기 통로가 서버를 흉내 낸다(같음 검색·쪽 넘김·값 분포·일괄 읽기).
"""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Any

import pytest

from registry.chat.errors import ChatSourceError
from registry.chat.settings import MATES_LIMIT_SCHEMA_MAX, MATES_SCAN_SCHEMA_MAX, load_chat_settings
from registry.chat.skills.common import SOURCE_PAGE_SIZE_MAX
from registry.chat.skills.part_mates import _Ontology, _Rule, judge
from registry.chat.skills.part_mates import PartMatesSkill
from registry.chat.skills.registry import SkillRegistry
from registry.contracts import SchemaClassView, SchemaRuleView
from registry.ontology.compile import compile_ontology
from registry.ontology.rules import mates_with
from tests.chat_fakes import check_result, run_skill, skill_ctx
from tests.mates_util import BOLTS, FIXTURE_ONTOLOGY, NUTS, WASHERS, MatesWorld, fixture_view, make_part, val

registry = SkillRegistry()
registry.register(PartMatesSkill())

READ_ONLY_CALLS = {"ontology_schema", "classes", "part", "parts", "search_properties", "part_value_counts", "search_parts", "parts_batch"}
SKILL_FILE = Path(__file__).resolve().parents[2] / "src" / "registry" / "chat" / "skills" / "part_mates.py"
ONTOLOGY = _Ontology(fixture_view())
HEX_BOLT = "P-00000000001"  # M8 피치 1.25 육각볼트


def run(args: dict[str, Any], world: MatesWorld | None = None, **ctx_args: Any) -> tuple[Any, MatesWorld]:
    world = world or MatesWorld()
    result = run_skill(registry, "part_mates", args, skill_ctx(world.source, **ctx_args))
    check_result(result)
    assert {name for name, _ in world.source.calls} <= READ_ONLY_CALLS
    return result, world


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def table(result: Any, title_part: str) -> list[list[Any]]:
    t = next(t for t in result.tables if title_part in t.title)
    return [[row[c].value for c in t.columns] for row in t.rows]


def fit_parts(result: Any) -> list[str]:
    return [row[0] for row in table(result, "맞는 부품")]


# ---------------------------------------------------------------- 등록·원칙


def test_spec_is_valid_and_registered() -> None:
    spec = registry.get("part_mates").spec
    assert 1 <= len(spec.suggestion) <= 28 and set(spec.data_kinds) == {"part_master", "ontology"}


def test_module_never_names_classes_properties_or_concepts() -> None:
    """원칙 1: 스킬 코드에는 온톨로지의 클래스·속성·개념 이름이 없다(분류 쌍과 비교 속성은 규칙에서 읽는다)."""
    names = ("Bolt", "Nut", "Washer", "Fastener", "threadSize", "pitch", "material", "SUS304", "HexBolt", "볼트", "너트", "와셔")
    code = re.sub(r'"""(?s:.*?)"""|#[^\n]*', "", SKILL_FILE.read_text(encoding="utf-8"))  # 설명 문장·주석은 뺀다(설명은 예시를 든다)
    code = re.sub(r'(?:description|suggestion)=(?:\s*"[^"\n]*"\s*)+', "", code)  # 계획 LLM이 읽는 설명·예시 질문은 예를 든다
    assert [n for n in names if n in code] == []


def test_module_does_not_import_the_compiled_ontology_or_the_rule_module() -> None:
    """원칙 9: 스냅샷 뷰와 Protocol에만 의존한다. CompiledOntology·mates_with를 가져오지 않는다."""
    imports = " ".join(line for line in SKILL_FILE.read_text(encoding="utf-8").splitlines() if line.startswith(("from ", "import ")))
    assert "CompiledOntology" not in imports and "registry.ontology" not in imports and "neo4j" not in imports


def test_settings_keys_are_within_the_schema_caps() -> None:
    settings = load_chat_settings(environ={})
    assert 1 <= settings.skills.mates_scan_parts <= MATES_SCAN_SCHEMA_MAX
    assert 1 <= settings.skills.mates_max_shown <= MATES_LIMIT_SCHEMA_MAX
    assert MATES_SCAN_SCHEMA_MAX == SOURCE_PAGE_SIZE_MAX
    ctx = skill_ctx()
    assert (ctx.mates_scan_parts, ctx.mates_max_shown) == (settings.skills.mates_scan_parts, settings.skills.mates_max_shown)


# ---------------------------------------------------------------- 규칙 읽기: 분류 계층을 따라 하위 분류에도 적용한다


def rule_tuples(rules: list[_Rule]) -> list[tuple[str, str, str, tuple[str, ...]]]:
    return [(r.rule_id, r.partner_class, r.blocking, r.match) for r in rules]


def test_class_view_has_no_declared_rules_so_the_view_level_rules_are_used() -> None:
    """함정: 클래스 뷰의 rules에는 선언 규칙이 없다. 뷰 전체 rules의 유형으로 거른다."""
    view = fixture_view()
    assert {r.rule_id for r in view.rules if r.type == "mates_with"} == {"bolt_nut", "bolt_washer", "nut_washer"}
    assert not any(set(c.rules) & {"bolt_nut", "bolt_washer", "nut_washer"} for c in view.classes)


@pytest.mark.parametrize("class_code, expected", [
    ("HexBolt", [("bolt_nut", "Nut", "threadSize", ("pitch",)), ("bolt_washer", "Washer", "threadSize", ())]),  # 하위 분류가 Bolt의 규칙을 물려받는다
    ("WingBolt", [("bolt_nut", "Nut", "threadSize", ("pitch",)), ("bolt_washer", "Washer", "threadSize", ())]),  # 두 단계 아래
    ("Bolt", [("bolt_nut", "Nut", "threadSize", ("pitch",)), ("bolt_washer", "Washer", "threadSize", ())]),
    ("HexNut", [("bolt_nut", "Bolt", "threadSize", ("pitch",)), ("nut_washer", "Washer", "threadSize", ())]),  # 규칙의 반대쪽(with)에서도 찾는다
    ("ToothLockWasher", [("bolt_washer", "Bolt", "threadSize", ()), ("nut_washer", "Nut", "threadSize", ())]),
    ("Fastener", []),  # 상위 분류는 짝이 아니다
    ("MechanicalPart", []),
])
def test_rules_follow_the_class_hierarchy(class_code: str, expected: list[tuple[str, str, str, tuple[str, ...]]]) -> None:
    assert rule_tuples(ONTOLOGY.rules_for(class_code)) == expected


def test_rule_reading_matches_the_rule_module_for_every_class() -> None:
    """같은 의미인지: 규칙 모듈(mates_with.partners)이 컴파일한 스냅샷에서 찾는 것과 모든 분류에서 같다."""
    snapshot = compile_ontology(FIXTURE_ONTOLOGY)
    for code in snapshot.classes:
        theirs = [(p.rule_id, p.partner_class, p.blocking, p.match) for p in mates_with.partners(snapshot, code)]
        assert rule_tuples(ONTOLOGY.rules_for(code)) == theirs, code


def test_malformed_rule_specs_are_skipped_not_guessed() -> None:
    view = fixture_view()
    broken = [SchemaRuleView(rule_id="x1", type="mates_with", applies_to="Bolt", severity="warning", message="m", spec_json="not json"),
              SchemaRuleView(rule_id="x2", type="mates_with", applies_to="Bolt", severity="warning", message="m", spec_json='{"with": 1}'),
              SchemaRuleView(rule_id="x3", type="mates_with", applies_to="Bolt", severity="warning", message="m", spec_json="[]")]
    onto = _Ontology(view.model_copy(update={"rules": broken}))
    assert onto.rules_for("HexBolt") == []


def test_parent_cycle_does_not_loop_forever() -> None:
    view = fixture_view()
    classes: list[SchemaClassView] = [c.model_copy(update={"parent": "HexNut"}) if c.code == "Nut" else c for c in view.classes]
    onto = _Ontology(view.model_copy(update={"classes": [c.model_copy(update={"parent": "Nut"}) if c.code == "HexNut" else c for c in classes]}))
    assert onto.chain("HexNut")[:2] == ["HexNut", "Nut"] and len(onto.chain("HexNut")) == 2


# ---------------------------------------------------------------- 판정 넷(규칙 모듈과 같은 의미)

BOLT_NUT = _Rule("bolt_nut", "Nut", "threadSize", ("pitch",))
DATATYPES = {"threadSize": "string", "pitch": "decimal"}


@pytest.mark.parametrize("a, b, verdict, props", [
    ({"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M8", "pitch": 1.25}, "fits", ()),
    ({"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M8", "pitch": 1.250}, "fits", ()),  # 숫자는 값으로 견준다
    ({"threadSize": "M8", "pitch": 0.5}, {"threadSize": "M8", "pitch": 0.50}, "fits", ()),
    ({"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M10", "pitch": 1.25}, "unrelated", ()),  # 호칭이 다르면 후보가 아니다
    ({"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M8", "pitch": 1.0}, "mismatch", ("pitch",)),  # 보통 나사 볼트와 가는 나사 너트
    ({"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M8"}, "unknown", ("pitch",)),  # 한쪽에 값이 없으면 알 수 없다
    ({"threadSize": "M8"}, {"threadSize": "M8"}, "unknown", ("pitch",)),
    ({"threadSize": "M8", "pitch": None}, {"threadSize": "M8", "pitch": 1.25}, "unknown", ("pitch",)),
    ({"pitch": 1.25}, {"threadSize": "M8", "pitch": 1.25}, "unknown", ("threadSize",)),  # blocking 값이 없다
    ({"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M8", "pitch": 1.0, "extra": 1}, "mismatch", ("pitch",)),
    ({"threadSize": "M8", "pitch": None}, {"threadSize": "M8", "pitch": None}, "unknown", ("pitch",)),
])
def test_judgement_matches_the_rule_module(a: dict[str, Any], b: dict[str, Any], verdict: str, props: tuple[str, ...]) -> None:
    mine = judge(BOLT_NUT, a, b, DATATYPES)
    assert (mine.verdict, mine.props) == (verdict, props)
    assert judge(BOLT_NUT, b, a, DATATYPES) == mine  # 순서와 무관하다
    theirs = mates_with.judge(mates_with.Spec.model_validate({"id": "r", "type": "mates_with", "applies_to": "Bolt", "with": "Nut",
                                                              "blocking": "threadSize", "match": ["pitch"], "severity": "warning", "message": "m"}), a, b)
    assert (mine.verdict, mine.props) == (theirs.verdict, theirs.props)


def test_blank_string_counts_as_no_value() -> None:
    """정규형에는 빈 문자열 값이 없다(값이 없으면 None). 읽어 온 값이 빈 문자열이면 값 없음으로 본다."""
    assert judge(BOLT_NUT, {"threadSize": "M8", "pitch": ""}, {"threadSize": "M8", "pitch": 1.25}, DATATYPES).verdict == "unknown"
    assert judge(BOLT_NUT, {"threadSize": "", "pitch": 1.25}, {"threadSize": "M8", "pitch": 1.25}, DATATYPES).props == ("threadSize",)


def test_judgement_follows_the_datatype_not_the_property_name() -> None:
    """같음 비교는 속성 자료형을 따른다: 수치는 값으로, 그 밖은 문자열로. 같은 값이라도 자료형이 string이면 글자 그대로 견준다."""
    rule = _Rule("r", "X", "key", ("size",))
    assert judge(rule, {"key": "A", "size": 0.5}, {"key": "A", "size": 0.50}, {"key": "string", "size": "decimal"}).verdict == "fits"
    assert judge(rule, {"key": "A", "size": "0.5"}, {"key": "A", "size": "0.50"}, {"key": "string", "size": "string"}).verdict == "mismatch"
    assert judge(rule, {"key": "A", "size": "x"}, {"key": "A", "size": 1.0}, {"key": "string", "size": "decimal"}).verdict == "mismatch"


def test_judgement_agrees_with_the_rule_module_on_all_combinations() -> None:
    spec = mates_with.Spec.model_validate({"id": "r", "type": "mates_with", "applies_to": "Bolt", "with": "Nut", "blocking": "threadSize",
                                           "match": ["pitch"], "severity": "warning", "message": "m"})
    values = [{}, {"threadSize": "M8"}, {"threadSize": "M10"}, {"threadSize": "M8", "pitch": 1.25}, {"threadSize": "M8", "pitch": 1.0},
              {"threadSize": "M10", "pitch": 1.25}, {"pitch": 1.25}]
    for a, b in itertools.product(values, repeat=2):
        mine, theirs = judge(BOLT_NUT, a, b, DATATYPES), mates_with.judge(spec, a, b)
        assert (mine.verdict, mine.props) == (theirs.verdict, theirs.props), (a, b)


# ---------------------------------------------------------------- 품번 기준: 판정 넷이 분류별로 나뉜다


def test_part_mates_split_into_fits_mismatch_and_unknown_per_class() -> None:
    result, _ = run({"part_no": HEX_BOLT})
    f = facts(result)
    assert result.outcome == "found"
    assert f["기준 부품"] == f"{HEX_BOLT} (육각볼트)" and f["기준 값"] == "나사 규격 M8 · 피치 1.25 mm"
    # 너트: 호칭 M8 여섯 건 중 피치까지 같은 것은 육각·나비·플랜지(하위 분류 포함), 피치가 다른 건 어긋남, 피치가 없는 건 알 수 없음
    assert f["너트 맞는 부품 수"] == 4 and f["나사 규격 같은 너트 수"] == 6
    assert f["맞는 너트"] == "N-0001 · N-0003 · N-0006 · N-0007"
    assert f["너트 어긋난 부품 수"] == 1 and f["너트 어긋난 부품"] == "N-0002(피치)"
    assert f["너트 알 수 없는 부품 수"] == 1 and f["너트 알 수 없는 부품"] == "N-0004(피치)"
    # 와셔: 호칭만 같으면 맞다(비교 속성이 없다). 하위 분류(톱니와셔)도 걸린다. M10 스프링와셔는 후보가 아니다(무관)
    assert f["와셔 맞는 부품 수"] == 2 and f["맞는 와셔"] == "W-0001 · W-0002" and "와셔 어긋난 부품 수" not in f
    assert f["너트 짝 규칙"] == "나사 규격이 같고 피치도 같으면 맞아요" and f["와셔 짝 규칙"] == "나사 규격이 같으면 맞아요"
    assert f["온톨로지 버전"] == fixture_view().version
    assert result.headline == f"{HEX_BOLT}(육각볼트)에 맞는 부품은 너트 4건 · 와셔 2건이에요."
    assert sorted(fit_parts(result)) == ["N-0001", "N-0003", "N-0006", "N-0007", "W-0001", "W-0002"]


def test_unrelated_parts_are_not_counted() -> None:
    result, _ = run({"part_no": HEX_BOLT})
    assert "W-0003" not in str(facts(result)) and "N-0005" not in str(facts(result))  # M10은 후보가 아니다


def test_table_shows_class_label_matched_props_and_key_props() -> None:
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "너트"})
    rows = table(result, "맞는 부품")
    assert rows[0] == ["N-0001", "너트", "육각너트", "나사 규격 M8 · 피치 1.25 mm", "-"]  # 너트 값에는 핵심 속성이 더 없다
    assert [r[2] for r in rows] == ["육각너트", "나비너트", "육각플랜지너트", "육각너트"]
    nut_side, _ = run({"part_no": "N-0001", "partner_term": "볼트"})
    assert table(nut_side, "맞는 부품")[0] == ["P-00000000001", "볼트", "육각볼트", "나사 규격 M8 · 피치 1.25 mm", "재질 SUS304"]  # 규칙 속성이 아닌 핵심 속성


def test_partner_class_is_derived_from_the_nut_side_too() -> None:
    result, _ = run({"part_no": "N-0001"})
    f = facts(result)
    assert f["볼트 맞는 부품 수"] == 2 and f["맞는 볼트"] == "P-00000000001 · P-00000000003" and f["볼트 어긋난 부품"] == "P-00000000004(피치)"
    assert f["와셔 맞는 부품 수"] == 2
    assert result.headline == "N-0001(육각너트)에 맞는 부품은 볼트 2건 · 와셔 2건이에요."


def test_washer_base_finds_bolts_and_nuts_by_thread_size_only() -> None:
    result, _ = run({"part_no": "W-0001"})
    f = facts(result)
    # 와셔에는 피치가 없다: 규칙(bolt_washer·nut_washer)은 호칭만 견주므로 호칭이 M8인 볼트(3)와 너트(6)가 모두 맞는다(피치가 달라도)
    assert f["볼트 맞는 부품 수"] == 3 and f["너트 맞는 부품 수"] == 6 and f["나사 규격 같은 볼트 수"] == 3


def test_partner_term_narrows_to_one_class() -> None:
    result, world = run({"part_no": HEX_BOLT, "partner_term": "와셔"})
    assert result.headline == f"{HEX_BOLT}(육각볼트)에 맞는 부품은 와셔 2건이에요."
    assert {b.class_code for b in world.search_log} == {"Washer"} and "너트 맞는 부품 수" not in facts(result)


def test_partner_term_narrower_than_the_rule_class_reads_only_that_subclass() -> None:
    """'육각너트'는 규칙의 분류(Nut)보다 좁다: 후보를 육각너트에서만 읽는다(나비너트·플랜지너트는 빠진다)."""
    result, world = run({"part_no": HEX_BOLT, "partner_term": "육각너트"})
    assert [b.class_code for b in world.search_log] == ["HexNut"] and fit_parts(result) == ["N-0001", "N-0007"]
    assert facts(result)["육각너트 맞는 부품 수"] == 2


def test_partner_term_broader_than_the_rule_class_keeps_the_rule_classes() -> None:
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "체결 부품"})
    assert {"너트 맞는 부품 수", "와셔 맞는 부품 수"} <= set(facts(result))


def test_partner_term_that_is_not_a_partner_class_is_reported() -> None:
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "볼트"})
    assert result.outcome == "empty" and "짝 분류가 아니에요" in result.reason and "너트·와셔" in result.reason


def test_unknown_partner_term_is_empty() -> None:
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "나사못"})
    assert result.outcome == "empty" and "짝 분류 '나사못'" in result.reason


# ---------------------------------------------------------------- 링크·참조값

def test_links_use_existing_rules_and_never_claim_an_exact_list() -> None:
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "너트"})
    assert [(link.target.screen, link.target.query) for link in result.links] == [("parts", {"class": "Nut"})]
    assert result.exact_link is False  # 분류 목록은 맞는 부품만 담지 못한다
    both, _ = run({"part_no": HEX_BOLT})
    assert [(link.target.screen, link.target.query) for link in both.links] == [("parts", None)] and both.exact_link is False


def test_single_fit_links_to_that_part_exactly() -> None:
    world = MatesWorld([*BOLTS, make_part("N-0001", "HexNut", "육각너트", "M8", 1.25)])
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "너트"}, world)
    assert result.outcome == "found" and [(link.target.screen, link.target.id) for link in result.links] == [("part", "N-0001")]
    assert result.exact_link is True


def test_references_are_the_base_and_shown_parts() -> None:
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "너트"})
    assert [r.value for r in result.references] == [HEX_BOLT, "N-0001", "N-0003", "N-0006", "N-0007"]


# ---------------------------------------------------------------- 기준이 규격(값 집합)인 경우


def test_spec_base_uses_the_single_value_of_each_rule_property() -> None:
    result, world = run({"term": "볼트", "criteria": [{"property": "나사 규격", "value": "M10"}], "partner_term": "너트"})
    f = facts(result)
    assert f["기준 클래스"] == "볼트" and f["기준 부품 수"] == 1 and f["기준 값"] == "나사 규격 M10 · 피치 1.5 mm"
    assert fit_parts(result) == ["N-0005"] and result.headline == "볼트(나사 규격 M10 · 피치 1.5 mm)에 맞는 부품은 너트 1건이에요."
    assert world.search_log[0].criteria[0].value == "M10"


def test_spec_base_with_all_same_values_covers_several_parts() -> None:
    """M8이라도 피치가 모두 1.25이면(두 건) 한 규격으로 본다. 그 규격에 맞는 너트를 낸다."""
    result, _ = run({"term": "볼트", "criteria": [{"property": "나사 규격", "value": "M8"}, {"property": "피치", "value": "1.25"}], "partner_term": "너트"})
    f = facts(result)
    assert f["기준 부품 수"] == 2 and f["너트 맞는 부품 수"] == 4 and f["너트 어긋난 부품"] == "N-0002(피치)"


def test_spec_base_with_several_values_asks_instead_of_guessing() -> None:
    """M8 볼트는 피치 1.25와 1.0이 섞여 있다. 어느 규격인지 정하지 않고 값 분포를 보여 되묻는다."""
    result, world = run({"term": "볼트", "criteria": [{"property": "나사 규격", "value": "M8"}]})
    assert result.outcome == "ambiguous" and "피치 값이 여러 가지" in result.reason
    assert table(result, "피치 값 분포") == [["1.25 mm", 2], ["1 mm", 1]]
    # 품번으로 고를 수 있게 기준 후보 부품을 보인다(M8 볼트 세 건)
    assert sorted(r[0] for r in table(result, "기준 후보 부품")) == ["P-00000000001", "P-00000000003", "P-00000000004"]
    assert {r.value for r in result.references} == {"P-00000000001", "P-00000000003", "P-00000000004"}
    assert all(b.class_code == "Bolt" and len(b.criteria) == 1 for b in world.search_log)  # 짝 후보(너트·와셔)를 읽지 않았다


def test_spec_base_without_conditions_asks_for_the_spec() -> None:
    result, world = run({"term": "볼트"})
    assert result.outcome == "ambiguous" and any("나사 규격" in t.title for t in result.tables)
    assert len(table(result, "기준 후보 부품")) == 5 and world.search_log == [] and [c["class_code"] for c in world.source.called("parts")] == ["Bolt"]


def test_spec_base_with_a_missing_value_among_present_ones_is_ambiguous() -> None:
    world = MatesWorld([*BOLTS, make_part("P-00000000009", "HexBolt", "육각볼트", "M10", None), *NUTS, *WASHERS])
    result, _ = run({"term": "볼트", "criteria": [{"property": "나사 규격", "value": "M10"}]}, world)
    assert result.outcome == "ambiguous" and "피치 값이 여러 가지" in result.reason  # 피치 1.5인 건과 값 없는 건이 섞였다


def test_spec_base_with_no_matching_parts_is_empty() -> None:
    result, _ = run({"term": "볼트", "criteria": [{"property": "나사 규격", "value": "M99"}]})
    assert result.outcome == "empty" and "조건에 맞는 볼트 부품이 없어요" in result.reason


def test_spec_base_whose_rule_value_is_missing_judges_unknown() -> None:
    """기준에 피치가 없으면(모든 M6 볼트에 값이 없다) 너트가 맞는지 알 수 없다. 맞는다고 하지 않는다."""
    world = MatesWorld([*BOLTS, make_part("N-0010", "HexNut", "육각너트", "M6", 1.0), *WASHERS])
    result, _ = run({"term": "볼트", "criteria": [{"property": "나사 규격", "value": "M6"}], "partner_term": "너트"}, world)
    assert result.outcome == "empty" and "맞는지 알 수 없어요" in result.reason and "피치" in result.reason
    assert "기준 값" not in facts(result)


def test_criteria_with_an_unknown_property_lists_usable_properties() -> None:
    result, _ = run({"term": "볼트", "criteria": [{"property": "색깔", "value": "빨강"}]})
    assert result.outcome == "ambiguous" and "색깔" in result.reason and table(result, "조건에 쓸 수 있는 속성")


def test_term_matching_several_classes_asks_for_one() -> None:
    world = MatesWorld()
    result, _ = run({"term": "플랜지"}, world)  # 육각플랜지볼트·육각플랜지너트
    assert result.outcome == "ambiguous" and {r[0] for r in table(result, "후보 클래스")} == {"HexFlangeBolt", "HexFlangeNut"}


def test_term_with_no_class_is_empty() -> None:
    result, _ = run({"term": "나사못"})
    assert result.outcome == "empty" and "클래스 '나사못'" in result.reason


# ---------------------------------------------------------------- 맞는 부품이 없는 경우


def test_no_registered_partner_class_is_empty_with_a_clear_sentence() -> None:
    world = MatesWorld(BOLTS)  # 너트·와셔가 아직 하나도 없다
    result, world = run({"part_no": HEX_BOLT, "partner_term": "너트"}, world)
    assert result.outcome == "empty"
    assert result.reason == f"{HEX_BOLT}(육각볼트)에 맞는 너트가 아직 등록돼 있지 않아요. 너트는 등록된 부품이 없어요."
    assert world.search_log == []  # 등록 부품 수가 0이면 후보를 찾으러 가지 않는다


def test_no_registered_partners_in_any_class() -> None:
    result, _ = run({"part_no": HEX_BOLT}, MatesWorld(BOLTS))
    assert result.reason.startswith(f"{HEX_BOLT}(육각볼트)에 맞는 너트·와셔가 아직 등록돼 있지 않아요.")


def test_only_mismatching_partners_explain_why() -> None:
    world = MatesWorld([*BOLTS, make_part("N-0002", "HexNut", "육각너트", "M8", 1.0), make_part("N-0004", "HexNut", "육각너트", "M8", None)])
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "너트"}, world)
    assert result.outcome == "empty"
    assert "나사 규격이 같은 너트 2건을 살펴봤어요" in result.reason
    assert "1건은 피치 값이 달라 맞지 않아요" in result.reason and "1건은 피치 값이 없어 맞는지 알 수 없어요" in result.reason


def test_registered_partners_with_a_different_size_say_so() -> None:
    world = MatesWorld([*BOLTS, make_part("N-0005", "HexNut", "육각너트", "M10", 1.5)])
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "너트"}, world)
    assert result.outcome == "empty" and "나사 규격이 같은 너트가 없어요" in result.reason


def test_base_without_the_blocking_value_cannot_search() -> None:
    world = MatesWorld([make_part("P-00000000020", "HexBolt", "육각볼트", None, 1.25), *NUTS])
    result, world = run({"part_no": "P-00000000020", "partner_term": "너트"}, world)
    assert result.outcome == "empty" and "기준에 나사 규격 값이 없어" in result.reason and world.search_log == []


def test_class_without_a_mate_rule_says_so() -> None:
    result, _ = run({"term": "체결 부품"})
    assert result.outcome == "empty" and "짝 규칙이 없어요" in result.reason


def test_part_not_found_is_empty() -> None:
    result, _ = run({"part_no": "P-00000009999"})
    assert result.outcome == "empty" and "해당하는 등록 부품이 없어요" in result.reason


def test_no_base_asks_for_a_part_or_a_spec() -> None:
    result, _ = run({"partner_term": "너트"})
    assert result.outcome == "ambiguous" and "품번" in result.reason


def test_missing_schema_is_empty_not_error() -> None:
    world = MatesWorld()
    world.source.schema_map.clear()
    result, _ = run({"part_no": HEX_BOLT}, world)
    assert result.outcome == "empty" and "스키마를 찾지 못해" in result.reason


# ---------------------------------------------------------------- 한도(표시·판정 범위)


def test_shown_parts_are_limited_per_class_and_flagged_as_truncated() -> None:
    nuts = [make_part(f"N-{i:04d}", "HexNut", "육각너트", "M8", 1.25) for i in range(1, 8)]
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "너트", "limit": 3}, MatesWorld([*BOLTS, *nuts]))
    f = facts(result)
    assert f["너트 맞는 부품 수"] == 7 and f["맞는 너트"] == "N-0001 · N-0002 · N-0003 · 외 4건"  # 개수는 전체이고 보이는 것만 줄인다
    assert fit_parts(result) == ["N-0001", "N-0002", "N-0003"]
    assert next(t for t in result.tables if t.title == "맞는 부품").truncated and [w.code for w in result.warnings] == ["TRUNCATED_RESULT"]


def test_limit_is_capped_by_the_server_setting() -> None:
    nuts = [make_part(f"N-{i:04d}", "HexNut", "육각너트", "M8", 1.25) for i in range(1, 8)]
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "너트", "limit": 6}, MatesWorld([*BOLTS, *nuts]), mates_max_shown=4)
    assert len(fit_parts(result)) == 4 and facts(result)["너트 맞는 부품 수"] == 7


def test_limit_above_the_schema_cap_is_rejected_by_the_registry() -> None:
    from registry.chat.errors import SkillArgsInvalid

    with pytest.raises(SkillArgsInvalid):
        run({"part_no": HEX_BOLT, "limit": MATES_LIMIT_SCHEMA_MAX + 1})


def test_candidates_over_the_scan_cap_are_judged_in_part_and_say_so() -> None:
    nuts = [make_part(f"N-{i:04d}", "HexNut", "육각너트", "M8", 1.25) for i in range(1, 8)]
    result, world = run({"part_no": HEX_BOLT, "partner_term": "너트"}, MatesWorld([*BOLTS, *nuts]), mates_scan_parts=5, max_rows=3)
    f = facts(result)
    assert f["나사 규격 같은 너트 수"] == 7 and f["너트 판정한 부품 수"] == 5 and f["너트 맞는 부품 수"] == 5  # 앞쪽 5건만 판정했다
    assert [b.page for b in world.search_log] == [1, 2]  # 검색 쪽 크기(max_rows=3)만큼 쪽을 넘겨 읽는다
    assert any(t.truncated for t in result.tables)


def test_partial_judgement_is_mentioned_when_nothing_fits() -> None:
    nuts = [make_part(f"N-{i:04d}", "HexNut", "육각너트", "M8", 1.0) for i in range(1, 8)]  # 모두 가는 나사
    result, _ = run({"part_no": HEX_BOLT, "partner_term": "너트"}, MatesWorld([*BOLTS, *nuts]), mates_scan_parts=4)
    assert result.outcome == "empty" and "앞쪽 4건만 판정했어요" in result.reason and "4건은 피치 값이 달라" in result.reason


def test_candidates_are_read_in_batches() -> None:
    nuts = [make_part(f"N-{i:04d}", "HexNut", "육각너트", "M8", 1.25) for i in range(1, 8)]
    _, world = run({"part_no": HEX_BOLT, "partner_term": "너트"}, MatesWorld([*BOLTS, *nuts]), batch_max_parts=3)
    assert [len(c["part_nos"]) for c in world.source.called("parts_batch")] == [3, 3, 1]  # 건별 part() 호출이 아니다
    assert [c["part_no"] for c in world.source.called("part")] == [HEX_BOLT]  # 기준 부품 하나만 part()로 읽는다


# ---------------------------------------------------------------- 오류 구분


def test_storage_failure_is_an_error_not_empty() -> None:
    world = MatesWorld()
    world.source.fail_with, world.source.fail_on = ChatSourceError("SOURCE_UNAVAILABLE", "조회하지 못했습니다"), {"search_parts"}
    result, _ = run({"part_no": HEX_BOLT}, world)
    assert result.outcome == "error" and "SOURCE_UNAVAILABLE" in (result.reason or "")


@pytest.mark.parametrize("failing", ["search_parts", "part_value_counts"])
def test_rejected_conditions_are_empty_with_the_server_sentence(failing: str) -> None:
    world = MatesWorld()
    world.source.fail_with, world.source.fail_on = ChatSourceError("SEARCH_TOO_BROAD", "후보가 너무 많습니다"), {failing}
    args = {"part_no": HEX_BOLT} if failing == "search_parts" else {"term": "볼트", "criteria": [{"property": "나사 규격", "value": "M8"}]}
    result, _ = run(args, world)
    assert result.outcome == "empty" and "후보가 너무 많습니다" in result.reason


# ---------------------------------------------------------------- 다른 이름의 세계: 규칙에서만 읽는다(원칙 1)


def other_world() -> MatesWorld:
    """볼트·너트와 전혀 다른 분류·속성: 병(Jar) 계열과 뚜껑(Lid) 계열이 '지름'(blocking)과 '나사산 수'(match)로 짝을 이룬다."""
    view = fixture_view()

    def cls(code: str, label: str, parent: str | None) -> SchemaClassView:
        return view.classes[0].model_copy(update={"code": code, "label": label, "parent": parent, "properties": [], "key_properties": [], "rules": []})

    classes = [cls("Item", "물품", None), cls("Jar", "병", "Item"), cls("GlassJar", "유리병", "Jar"), cls("Lid", "뚜껑", "Item"), cls("TwistLid", "돌림 뚜껑", "Lid")]
    props = [p.model_copy(update={"key": k, "label": lb, "datatype": dt, "canonical_unit": u, "scheme": None})
             for p, (k, lb, dt, u) in zip(view.properties[:2], [("caliber", "구경", "string", None), ("turns", "나사산 수", "decimal", None)], strict=True)]
    rule = SchemaRuleView(rule_id="jar_lid", type="mates_with", applies_to="Jar", severity="warning", message="m",
                          spec_json='{"blocking":"caliber","match":["turns"],"with":"Lid"}')
    other = view.model_copy(update={"classes": classes, "properties": props, "rules": [rule], "concepts": []})

    def item(no: str, code: str, label: str, caliber: str, turns: float) -> Any:
        return make_part(no, code, label, None, None, val("caliber", "구경", "string", caliber), val("turns", "나사산 수", "decimal", turns, f"{turns:g}"))

    parts = [item("J-1", "GlassJar", "유리병", "70", 3), item("L-1", "TwistLid", "돌림 뚜껑", "70", 3), item("L-2", "Lid", "뚜껑", "70", 2),
             item("L-3", "Lid", "뚜껑", "82", 3)]
    return MatesWorld(parts, other)


def test_a_world_with_other_names_works_from_the_rule_alone() -> None:
    result, world = run({"part_no": "J-1"}, other_world())
    f = facts(result)
    assert result.outcome == "found" and f["뚜껑 맞는 부품 수"] == 1 and f["맞는 뚜껑"] == "L-1"
    assert f["뚜껑 어긋난 부품"] == "L-2(나사산 수)" and f["뚜껑 짝 규칙"] == "구경이 같고 나사산 수도 같으면 맞아요"
    assert {b.criteria[0].prop_key for b in world.search_log} == {"caliber"}  # 비교 속성 이름은 규칙에서 읽었다


# ---------------------------------------------------------------- 카탈로그


def test_catalog_entry_documents_every_field_and_has_no_auto_titles() -> None:
    entry = next(e for e in registry.catalog() if e["skill_id"] == "part_mates")
    schema = entry["args_schema"]
    assert set(schema["properties"]) == {"part_no", "term", "criteria", "partner_term", "limit"} and schema.get("required") is None
    assert all(p.get("description") for p in schema["properties"].values()) and "title" not in schema
