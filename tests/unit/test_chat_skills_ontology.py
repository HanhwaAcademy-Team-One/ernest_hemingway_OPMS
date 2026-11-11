"""온톨로지 스킬 3개(KAN-110, PRD-chatbot 5절): ontology_schema, ontology_versions, ontology_proposals."""

from __future__ import annotations

from typing import Any

import pytest

from registry.chat.errors import SkillArgsInvalid
from registry.chat.skills import build_default_registry
from registry.contracts import SchemaClassView
from tests.chat_fakes import FakeChatReadSource, all_values, check_result, demo_source, example, run_skill, skill_ctx

registry = build_default_registry()


def run(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None, **ctx_args: Any):
    source = source or demo_source()
    result = run_skill(registry, skill_id, args, skill_ctx(source, **ctx_args))
    check_result(result)
    return result, source


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def rows(result: Any, title: str) -> list[list[Any]]:
    table = next(t for t in result.tables if t.title == title)
    return [[row[c].value for c in table.columns] for row in table.rows]


# ---------------------------------------------------------------- ontology_schema


def test_schema_overview_counts_and_tables() -> None:
    result, source = run("ontology_schema", {})
    schema = example("OntologySchemaView.small")
    f = facts(result)
    assert f["스키마 버전"] == schema.version and f["클래스 수"] == len(schema.classes) == 3
    assert f["속성 수"] == 2 and f["개념 수"] == 1 and f["개념 체계 수"] == 1 and f["규칙 수"] == len(schema.rules)
    assert [r[0] for r in rows(result, "클래스")] == ["MechanicalPart", "Bolt", "HexBolt"]
    assert rows(result, "속성")[0][:3] == ["length", "길이", "수치"]
    assert source.called("ontology_schema") == [{"version": None}]  # 버전을 안 주면 읽기 통로가 현재 버전을 고른다
    assert [(l.target.screen, l.target.id) for l in result.links] == [("ontology_version", schema.version)]
    assert [(r.kind, r.value) for r in result.references] == [("ontology_version", schema.version)]


def test_schema_overview_lists_selectable_concept_codes_per_scheme() -> None:
    result, _ = run("ontology_schema", {})
    schema = example("OntologySchemaView.small")
    concept = schema.concepts[0]
    assert rows(result, "개념 체계") == [[concept.scheme, 1, 1, concept.code]]


def test_schema_scheme_table_skips_unselectable_codes_and_caps_the_list() -> None:
    schema = example("OntologySchemaView.small")
    base = schema.concepts[0]
    concepts = [base.model_copy(update={"code": f"C{i}", "selectable": i != 0}) for i in range(5)]
    patched = schema.model_copy(update={"concepts": concepts})
    result, _ = run("ontology_schema", {}, demo_source(schemas={patched.version: patched}), max_rows=2)
    assert rows(result, "개념 체계") == [[base.scheme, 5, 4, "C1, C2 외 2개"]]


def test_schema_class_detail_has_properties_required_flags_and_concepts() -> None:
    result, _ = run("ontology_schema", {"class_code": "HexBolt"})
    f = facts(result)
    assert f["클래스 코드"] == "HexBolt" and f["상위 클래스"] == "Bolt" and f["리프 여부"] == "예"
    props = {r[0]: r for r in rows(result, "속성")}
    schema = example("OntologySchemaView.small")
    hexbolt = next(c for c in schema.classes if c.code == "HexBolt")
    assert set(props) == {p.prop_key for p in hexbolt.properties}
    for p in hexbolt.properties:
        row = props[p.prop_key]
        assert row[4] == ("예" if p.required else "아니오") and row[5] == p.min and row[6] == p.max


def test_schema_class_lookup_accepts_label_and_ignores_case() -> None:
    by_label, _ = run("ontology_schema", {"class_code": "볼트"})
    by_case, _ = run("ontology_schema", {"class_code": "bolt"})
    assert facts(by_label)["클래스 코드"] == facts(by_case)["클래스 코드"] == "Bolt"
    assert facts(by_label)["정의"] == "수나사 체결 부품"


def test_schema_concept_property_adds_a_concept_table_per_scheme() -> None:
    schema = example("OntologySchemaView.small")
    mat = schema.properties[0].model_copy(update={"key": "material", "label": "재질", "datatype": "concept", "scheme": "Material"})
    cls = schema.classes[1]
    eff = cls.properties[0].model_copy(update={"prop_key": "material"})
    cls2 = cls.model_copy(update={"properties": [*cls.properties, eff]})
    patched = schema.model_copy(update={"properties": [*schema.properties, mat], "classes": [schema.classes[0], cls2, schema.classes[2]]})
    result, _ = run("ontology_schema", {"class_code": "Bolt"}, demo_source(schemas={patched.version: patched}))
    assert rows(result, "개념(Material)") == [["SUS304", example("OntologySchemaView.small").concepts[0].pref_label, "-", "예"]]


def test_schema_rules_of_the_class_are_listed() -> None:
    schema = example("OntologySchemaView.small")
    assert schema.rules, "예시 스키마에 규칙이 있어야 이 시험이 의미가 있다"
    rule = schema.rules[0]
    cls = schema.classes[2].model_copy(update={"rules": [rule.rule_id]})
    patched = schema.model_copy(update={"classes": [*schema.classes[:2], cls]})
    result, _ = run("ontology_schema", {"class_code": "HexBolt"}, demo_source(schemas={patched.version: patched}))
    assert rows(result, "적용 규칙")[0][0] == rule.rule_id


def test_schema_unknown_class_is_empty_with_the_condition() -> None:
    result, _ = run("ontology_schema", {"class_code": "Washer"})
    assert result.outcome == "empty" and "Washer" in (result.reason or "") and "0.3.0" in (result.reason or "")


def test_schema_ambiguous_class_label() -> None:
    schema = example("OntologySchemaView.small")
    twin: SchemaClassView = schema.classes[2].model_copy(update={"code": "HexBolt2", "label": schema.classes[1].label})
    patched = schema.model_copy(update={"classes": [*schema.classes, twin]})
    result, _ = run("ontology_schema", {"class_code": schema.classes[1].label}, demo_source(schemas={patched.version: patched}))
    assert result.outcome == "ambiguous" and [r[0] for r in rows(result, "후보 클래스")] == ["Bolt", "HexBolt2"]


@pytest.mark.parametrize(("args", "needle"), [({"version": "9.9.9"}, "9.9.9"), ({}, "현재 버전")])
def test_schema_missing_version_is_empty(args: dict[str, Any], needle: str) -> None:
    source = FakeChatReadSource() if not args else demo_source()
    result, _ = run("ontology_schema", args, source)
    assert result.outcome == "empty" and needle in (result.reason or "")


def test_schema_explicit_version_is_passed_through() -> None:
    _, source = run("ontology_schema", {"version": "0.3.0"})
    assert source.called("ontology_schema") == [{"version": "0.3.0"}]


# ---------------------------------------------------------------- ontology_versions


def test_versions_list_marks_the_current_version() -> None:
    result, source = run("ontology_versions", {})
    assert facts(result) == {"기록된 버전 수": 2, "현재 버전": "0.4.0", "현재 쪽": 1}
    assert rows(result, "온톨로지 버전")[0] == ["0.4.0", "예", "2026-11-01T01:00:00+00:00", "0.3.0"]
    assert rows(result, "온톨로지 버전")[1][1] == "아니오"
    assert [(r.kind, r.value) for r in result.references] == [("ontology_version", "0.4.0"), ("ontology_version", "0.3.0")]
    assert [(l.target.screen, l.target.id) for l in result.links] == [("ontology_versions", None)]
    assert source.called("ontology_versions") == [{"page": 1, "size": 20}]


def test_versions_list_with_a_single_item_still_links_to_the_list_screen() -> None:
    """목록을 물으면 버전이 하나뿐이어도 목록 화면이다(KAN-130 S11). 상세는 버전을 짚어 물을 때(version 인자)."""
    versions = example("OntologyVersionPage.two_versions").items[:1]
    result, _ = run("ontology_versions", {}, demo_source(versions=versions))
    assert [(l.target.screen, l.target.id) for l in result.links] == [("ontology_versions", None)] and result.exact_link is True


def test_versions_one_version_shows_counts_and_applied_proposals() -> None:
    result, _ = run("ontology_versions", {"version": "0.4.0"})
    f = facts(result)
    assert f["버전"] == "0.4.0" and f["현재 버전 여부"] == "예" and f["이전 버전"] == "0.3.0"
    assert f["클래스 수"] == 7 and f["리프 클래스 수"] == 3 and f["표기 수"] == 18
    table = rows(result, "이 버전에 반영된 제안")
    assert table[0][:2] == ["HexNut", "Class:HexNut, Class:Nut"] and table[0][3] == "예"
    assert [(r.kind) for r in result.references] == ["proposal", "ontology_version"]
    assert [(l.target.screen, l.target.id) for l in result.links] == [("ontology_version", "0.4.0")]


def test_versions_unreadable_snapshot_reports_the_problem_without_counts() -> None:
    view = example("OntologyVersionView.unreadable")
    result, _ = run("ontology_versions", {"version": view.summary.version}, demo_source(version_views={view.summary.version: view}))
    f = facts(result)
    assert f["스냅샷 문제"] == view.snapshot_problem and "클래스 수" not in f


def test_versions_unknown_version_is_empty() -> None:
    result, _ = run("ontology_versions", {"version": "9.9.9"})
    assert result.outcome == "empty" and "9.9.9" in (result.reason or "") and not result.links


def test_versions_nothing_recorded_and_page_beyond_the_end_are_empty() -> None:
    assert run("ontology_versions", {}, FakeChatReadSource())[0].outcome == "empty"
    beyond, _ = run("ontology_versions", {"page": 3})
    assert beyond.outcome == "empty" and "3쪽" in (beyond.reason or "")


def test_versions_truncation_with_a_small_row_limit() -> None:
    result, _ = run("ontology_versions", {}, max_rows=1)
    assert len(result.tables[0].rows) == 1 and result.tables[0].truncated and [w.code for w in result.warnings] == ["TRUNCATED_RESULT"]


# ---------------------------------------------------------------- ontology_proposals


def test_proposals_default_filter_lists_decidable_ones() -> None:
    result, source = run("ontology_proposals", {})
    assert facts(result) == {"조회 상태": "판단할 것(기본)", "조건에 맞는 제안 수": 2, "현재 쪽": 1}
    table = rows(result, "온톨로지 제안")
    assert table[0][:5] == ["판단 대기", "SpringPin", "스프링핀", "0.3.0", "rv-0012"]
    assert table[1][0] == "등록 승인 · 반영 대기"
    assert source.called("ontology_proposals") == [{"statuses": None, "page": 1, "size": 20}]
    assert [(r.kind) for r in result.references] == ["proposal", "proposal"]
    assert [(l.target.screen, l.target.id) for l in result.links] == [("ontology_proposals", None)]


def test_proposals_status_filter_is_sent_as_a_list() -> None:
    result, source = run("ontology_proposals", {"status": "accepted"})
    assert source.called("ontology_proposals")[0]["statuses"] == ["accepted"]
    assert facts(result)["조회 상태"] == "등록 승인 · 반영 대기(accepted)" and facts(result)["조건에 맞는 제안 수"] == 1
    assert [(l.target.screen, l.target.id) for l in result.links] == [("ontology_proposal", "01JBX8W0A2C4E6G8J0M2P4S6VK")]


def test_proposals_zero_hits_echoes_the_status() -> None:
    result, _ = run("ontology_proposals", {"status": "applied"})
    assert result.outcome == "empty" and "새 규칙에 반영됨(applied)" in (result.reason or "")


def test_proposals_page_beyond_the_end_is_empty() -> None:
    result, _ = run("ontology_proposals", {"page": 4})
    assert result.outcome == "empty" and "4쪽" in (result.reason or "")


def test_proposals_reject_an_unknown_status() -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "ontology_proposals", {"status": "merged"}, skill_ctx())


def test_proposal_sentences_are_only_cell_values_and_are_not_written_anywhere_else() -> None:
    """제안 문장(대상 이름)은 표의 값으로만 나가고 사실·참조·링크·이유에는 없다."""
    result, _ = run("ontology_proposals", {})
    label = "스프링핀"
    assert label in [v for v in all_values(result) if isinstance(v, str)]
    assert all(label not in str(f.value.value) and label not in f.label for f in result.facts)
    assert all(label not in link.label for link in result.links) and all(label not in r.value for r in result.references)
    assert label not in (result.reason or "")
