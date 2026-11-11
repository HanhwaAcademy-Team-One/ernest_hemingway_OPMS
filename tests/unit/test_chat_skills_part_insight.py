"""부품 마스터 활용 스킬 3개(part_compare, part_origin, part_stats)의 시험(PRD-chatbot 5절, KAN-130 일괄 읽기·집계·근거 요약).

데이터는 이 파일의 작은 부품 세계(볼트)와 완전히 다른 속성의 세계(와셔)로 만든다: 스킬이 클래스·속성 이름을 모른 채 데이터로만 움직임을 보인다.
등록은 시험이 SkillRegistry()를 새로 만들어 직접 한다(공용 등록부는 따로 합친다).
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any, get_args

import pytest

from registry.chat.errors import ChatSourceError, SkillArgsInvalid
from registry.chat.settings import COMPARE_PARTS_SCHEMA_MAX
from registry.chat.skills.part_insight import (
    EVIDENCE_LABELS, METHOD_LABELS, ORIGIN_LABELS, SUPPLIER_SOURCE_LABELS, PartCompareSkill, PartOriginSkill, evidence_kind,
)
from registry.chat.skills.part_stats import PartStatsSkill
from registry.chat.skills.registry import SkillRegistry
from registry.contracts import (
    ClassNode, Method, PartOrigin, PartSearchCriterionView, PartSearchHit, PartSearchIn, PartSearchPage, PartSummary, PartSupplierRef, PartValueView, PropertyView,
    PartView, SearchOption, SearchPropertyView, SupplierPartSource,
)
from tests.chat_fakes import FakeChatReadSource, all_values, check_result, demo_source, example, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form

registry = SkillRegistry()
for skill in (PartCompareSkill(), PartOriginSkill(), PartStatsSkill()):
    registry.register(skill)

READ_ONLY_CALLS = {"part", "parts", "search_parts", "search_properties", "classes", "review_detail", "resolve_review",
                   "parts_batch", "part_value_counts", "review_created_parts", "supplier_part_counts", "ontology_schema"}
SKILLS_DIR = Path(__file__).resolve().parents[2] / "src" / "registry" / "chat" / "skills"
CREATED = "2026-10-01T09:00:00+09:00"
CREATED_LOCAL = "10-01 09:00"  # 양식은 CREATED를 현지 시각(skill_ctx: Asia/Seoul, 2026-11-10 기준 올해)으로 보인다(KAN-135)


# ---------------------------------------------------------------- 시험 데이터


def val(key: str, label: str, datatype: str, value: Any, display: str | None = None, unit: str | None = None) -> PartValueView:
    return PartValueView(prop_key=key, label=label, datatype=datatype, value=value, unit=unit, display=display if display is not None else str(value))


def view(part_no: str, class_code: str, class_label: str, values: list[PartValueView], **extra: Any) -> PartView:
    base: dict[str, Any] = dict(part_no=part_no, label=f"{class_label} {part_no}", class_code=class_code, class_label=class_label, path=[class_code],
                                path_labels=[class_label], values=values, supplier_parts=[], documents=[], created_at=CREATED,
                                created_by_review=None, origin="seed")
    return PartView(**{**base, **extra})


def bolt(part_no: str, thread: str, length: float, material: str | None, *, cls: str = "HexBolt", label: str = "육각볼트", **extra: Any) -> PartView:
    values = [val("threadSize", "나사 규격", "string", thread), val("length", "길이", "decimal", length, f"{length:g} mm", "mm")]
    if material is not None:
        values.append(val("material", "재질", "concept", material))
    return view(part_no, cls, label, values, **extra)


def node(code: str, label: str, count: int, *children: ClassNode) -> ClassNode:
    return ClassNode(code=code, label=label, leaf=not children, part_count=count, children=list(children))


def prop(key: str, label: str, datatype: str = "string", options: list[SearchOption] | None = None) -> SearchPropertyView:
    return SearchPropertyView(prop_key=key, label=label, datatype=datatype, canonical_unit="mm" if datatype == "decimal" else None,
                              kinds=["equals", "range"] if datatype == "decimal" else ["equals"], key=False, blocking=False, partial=False,
                              options=options or [])


MATERIAL = prop("material", "재질", "concept", [
    SearchOption(code="Stainless", label="스테인리스(강종 미상)", expands_to=["SUS304", "SUS316"]),
    SearchOption(code="SCM435", label="SCM435", expands_to=["SCM435"]),
    SearchOption(code="SUS304", label="SUS304", expands_to=["SUS304"]),
    SearchOption(code="SUS316", label="SUS316", expands_to=["SUS316"])])
BOLT_PROPS = [prop("threadSize", "나사 규격"), prop("length", "길이", "decimal"), MATERIAL]

BOLT_VIEWS = [
    bolt("B-10234", "M8", 30, "SUS304"),
    bolt("P-00000000002", "M10", 40, "SCM435"),
    bolt("P-00000000003", "M8", 25, "SUS304", cls="HexFlangeBolt", label="육각플랜지볼트"),
    bolt("P-00000000004", "M8", 30, "SUS316"),
    bolt("P-00000000005", "M10", 25, None, cls="HexFlangeBolt", label="육각플랜지볼트"),
]
BOLT_TREE = node("Fastener", "체결 부품", 5, node("Bolt", "볼트", 5, node("HexBolt", "육각볼트", 3), node("HexFlangeBolt", "육각플랜지볼트", 2)))


def descendant_codes(nodes: list[ClassNode], code: str) -> set[str]:
    for n in nodes:
        if n.code == code:
            return {n.code}.union(*(descendant_codes([c], c.code) for c in n.children))
        found = descendant_codes(n.children, code)
        if found:
            return found
    return set()


def engine(views: list[PartView], tree: list[ClassNode]) -> Any:
    """search_parts 대역: 같음 조건만 맞춰 total과 쪽을 만든다(서버의 정규화·판정은 흉내 내지 않는다)."""

    def search(body: PartSearchIn) -> PartSearchPage:
        codes = descendant_codes(tree, body.class_code)
        hits = [v for v in views if v.class_code in codes and all(
            any(x.prop_key == c.prop_key and str(x.value) == c.value for x in v.values) for c in body.criteria)]  # type: ignore[union-attr]
        size = body.size or 20
        page = hits[(body.page - 1) * size: body.page * size]
        shown = [PartSearchCriterionView(prop_key=c.prop_key, label=c.prop_key, datatype="string", kind="equals", values=[c.value], min=None, max=None,  # type: ignore[union-attr]
                                         unit=None, display=f"{c.prop_key} = {c.value}", notes=[], inferred=False, blocking=False) for c in body.criteria]
        items = [PartSearchHit(part_no=v.part_no, label=v.label, class_code=v.class_code, class_label=v.class_label, path_labels=v.path_labels,
                               created_at=v.created_at, score=1.0, matched=[]) for v in page]
        return PartSearchPage(items=items, total=len(hits), page=body.page, size=size, class_code=body.class_code, mode="all", criteria=shown,
                              scanned=len(hits))

    return search


def world(views: list[PartView] | None = None, tree: list[ClassNode] | None = None, props: dict[str, list[SearchPropertyView]] | None = None,
          **kw: Any) -> FakeChatReadSource:
    views = BOLT_VIEWS if views is None else views
    tree = [BOLT_TREE] if tree is None else tree
    summaries = [PartSummary(part_no=v.part_no, label=v.label, class_code=v.class_code, class_label=v.class_label, path_labels=v.path_labels,
                             created_at=v.created_at) for v in views]
    codes = {n.code for root in tree for n in _flat(root)}
    base: dict[str, Any] = dict(parts=summaries, part_views={v.part_no: v for v in views}, classes=tree,
                                search_properties=props if props is not None else {c: BOLT_PROPS for c in codes},
                                search_page=engine(views, tree))
    return FakeChatReadSource(**{**base, **kw})


def _flat(n: ClassNode) -> list[ClassNode]:
    return [n, *(x for c in n.children for x in _flat(c))]


def run(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None, **ctx_args: Any) -> Any:
    source = source or world()
    preview = {k: ctx_args.pop(k) for k in ("preview_facts", "preview_rows") if k in ctx_args}
    ctx = dataclasses.replace(skill_ctx(source, **ctx_args), **preview)
    result = run_skill(registry, skill_id, args, ctx)
    check_result(result)
    assert {name for name, _ in source.calls} <= READ_ONLY_CALLS
    return result, source


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def rows(result: Any, title: str) -> list[list[Any]]:
    table = next(t for t in result.tables if t.title == title)
    return [[row[c].value for c in table.columns] for row in table.rows]


# ---------------------------------------------------------------- 공통


def test_specs_are_valid_and_registered() -> None:
    assert registry.ids() == ["part_compare", "part_origin", "part_stats"]
    for sid in registry.ids():
        spec = registry.get(sid).spec
        assert 1 <= len(spec.suggestion) <= 28 and all(k == "part_master" or k in {"ontology", "registry_state"} for k in spec.data_kinds)


def test_skill_modules_never_name_classes_properties_or_concepts() -> None:
    """원칙 1: 스킬 코드에는 시험 데이터의 클래스·속성·개념 이름이 없다."""
    names = ("HexBolt", "HexFlangeBolt", "threadSize", "material", "surfaceTreatment", "SUS304", "SCM435", "Fastener")
    for module in ("part_insight.py", "part_stats.py"):
        text = (SKILLS_DIR / module).read_text(encoding="utf-8")
        assert [n for n in names if n in text] == [], module


def test_origin_and_supplier_labels_cover_every_contract_value() -> None:
    assert set(ORIGIN_LABELS) == set(get_args(PartOrigin))
    assert set(SUPPLIER_SOURCE_LABELS) == set(get_args(SupplierPartSource))


# ---------------------------------------------------------------- part_compare


def test_compare_counts_same_and_different_properties() -> None:
    result, source = run("part_compare", {"part_nos": ["B-10234", "P-00000000004"]})
    f = facts(result)
    assert result.outcome == "found"
    assert (f["비교한 속성 수"], f["같은 속성 수"], f["다른 속성 수"]) == (3, 2, 1)
    assert f["재질"] == "SUS304 ↔ SUS316" and "클래스" not in f
    assert result.headline == "두 부품은 속성 3개 중 1개가 달라요."
    table = rows(result, "속성 비교")
    assert table[0] == ["material", "재질", "SUS304", "SUS316", "다름"]  # 다른 속성이 먼저
    assert [r[-1] for r in table] == ["다름", "같음", "같음"]
    assert [(link.target.screen, link.target.id) for link in result.links] == [("part", "B-10234"), ("part", "P-00000000004")]
    assert [n for n, _ in source.calls] == ["parts_batch", "ontology_schema"]  # 건별 part()가 아니라 일괄 읽기 한 번(KAN-130). 스키마는 상세 양식의 설명 줄용(S12)
    assert source.called("parts_batch") == [{"part_nos": ["B-10234", "P-00000000004"]}]


def test_compare_identical_values_even_with_different_display() -> None:
    a = bolt("A-1", "M8", 30, "SUS304")
    b = bolt("B-1", "M8", 30, "SUS304")
    b = b.model_copy(update={"values": [v.model_copy(update={"display": v.display + " (표기 다름)"}) for v in b.values]})
    result, _ = run("part_compare", {"part_nos": ["A-1", "B-1"]}, world([a, b]))
    assert result.headline == "두 부품은 속성 3개가 모두 같아요." and facts(result)["다른 속성 수"] == 0


def test_compare_different_classes_says_so_and_marks_missing_values() -> None:
    flange = bolt("P-00000000003", "M8", 25, "SUS304", cls="HexFlangeBolt", label="육각플랜지볼트")
    flange = flange.model_copy(update={"values": [*flange.values, val("flangeDiameter", "플랜지 지름", "decimal", 17, "17 mm", "mm")]})
    result, _ = run("part_compare", {"part_nos": ["B-10234", "P-00000000003"]}, world([BOLT_VIEWS[0], flange]))
    f = facts(result)
    assert f["클래스"] == "육각볼트 (HexBolt) ↔ 육각플랜지볼트 (HexFlangeBolt)"
    assert "클래스가 달라 속성 체계가 다를 수 있어요" in (result.headline or "")
    assert f["플랜지 지름"] == "없음 ↔ 17 mm" and f["길이"] == "30 mm ↔ 25 mm"


def test_compare_three_parts_keeps_the_input_order() -> None:
    result, _ = run("part_compare", {"part_nos": ["P-00000000004", "B-10234", "P-00000000002"]})
    f = facts(result)
    assert f["비교한 부품"] == "P-00000000004 ↔ B-10234 ↔ P-00000000002"
    assert f["재질"] == "SUS316 ↔ SUS304 ↔ SCM435" and f["나사 규격"] == "M8 ↔ M8 ↔ M10"
    assert result.headline.startswith("세 부품은") and (f["같은 속성 수"], f["다른 속성 수"]) == (0, 3)
    assert [c for c in result.tables[0].columns] == ["속성 코드", "속성", "P-00000000004", "B-10234", "P-00000000002", "비교"]


def test_compare_missing_part_is_empty_and_names_it() -> None:
    result, source = run("part_compare", {"part_nos": ["B-10234", "P-99999999999", "P-88888888888"]})
    assert result.outcome == "empty" and "P-99999999999, P-88888888888" in (result.reason or "") and "B-10234" not in (result.reason or "")
    assert not result.facts and not result.links


def test_compare_duplicate_part_numbers_are_counted_once() -> None:
    same, source = run("part_compare", {"part_nos": ["B-10234", " B-10234 "]})
    assert same.outcome == "empty" and "서로 다른 품번" in (same.reason or "") and source.called("parts_batch") == []
    three, source = run("part_compare", {"part_nos": ["B-10234", "B-10234", "P-00000000004"]})
    assert three.outcome == "found" and facts(three)["비교한 부품"] == "B-10234 ↔ P-00000000004"
    assert source.called("parts_batch") == [{"part_nos": ["B-10234", "P-00000000004"]}] and source.called("part") == []


def test_compare_rejects_wrong_number_of_parts() -> None:
    too_many = [f"P-{i:011d}" for i in range(COMPARE_PARTS_SCHEMA_MAX + 1)]  # 스키마 상한(설정 compare_max_parts보다 넓은 안전 상한)
    for bad in ({"part_nos": ["B-10234"]}, {"part_nos": too_many}, {"part_nos": []}, {}, {"part_nos": ["a", ""]}, {"part_nos": ["a", "b"], "x": 1}):
        with pytest.raises(SkillArgsInvalid):
            run_skill(registry, "part_compare", bad, skill_ctx())


def test_compare_caps_difference_facts_at_the_preview_limit() -> None:
    a = view("A-1", "W", "와셔", [val(f"p{i}", f"속성{i}", "string", "x") for i in range(5)])
    b = view("B-1", "W", "와셔", [val(f"p{i}", f"속성{i}", "string", "y") for i in range(5)])
    result, _ = run("part_compare", {"part_nos": ["A-1", "B-1"]}, world([a, b]), preview_facts=2)
    diff = [f for f in result.facts if f.label.startswith("속성")]
    assert len(diff) == 2 and facts(result)["그 밖의 다른 속성"] == "외 3개"
    assert len(rows(result, "속성 비교")) == 5  # 표에는 전부 있다


def test_compare_works_for_a_completely_different_class_and_properties() -> None:
    a = view("W-1", "FlatWasher", "평와셔", [val("coating", "도장 색", "concept", "Red", "빨강"), val("thickness", "두께", "decimal", 1.6, "1.6 mm", "mm")])
    b = view("W-2", "FlatWasher", "평와셔", [val("coating", "도장 색", "concept", "Blue", "파랑"), val("thickness", "두께", "decimal", 1.6, "1.6 mm", "mm")])
    result, _ = run("part_compare", {"part_nos": ["W-1", "W-2"]}, world([a, b]))
    assert facts(result)["도장 색"] == "빨강 ↔ 파랑" and (facts(result)["같은 속성 수"], facts(result)["다른 속성 수"]) == (1, 1)


def test_compare_without_any_values_still_answers() -> None:
    result, _ = run("part_compare", {"part_nos": ["A-1", "B-1"]}, world([view("A-1", "W", "와셔", []), view("B-1", "W", "와셔", [])]))
    assert result.outcome == "found" and "비교할 속성 값이 없어요" in (result.headline or "") and not result.tables


def test_compare_never_leaks_supplier_part_numbers() -> None:
    risky = BOLT_VIEWS[0].model_copy(update={"supplier_parts": [
        PartSupplierRef(supplier="S1", supplier_name="가상협력사", supplier_part_no="SECRET-SUP-777", source="document")]})
    result, _ = run("part_compare", {"part_nos": ["B-10234", "P-00000000004"]}, world([risky, *BOLT_VIEWS[1:]]))
    assert "SECRET-SUP" not in result_text(result) and "가상협력사" not in result_text(result)


def test_compare_store_failure_is_error_not_empty() -> None:
    result, _ = run("part_compare", {"part_nos": ["B-10234", "P-00000000004"]}, world(fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다")))
    assert result.outcome == "error" and "SOURCE_UNAVAILABLE" in (result.reason or "") and not result.facts


def result_text(result: Any) -> str:
    return " ".join(str(v) for v in all_values(result)) + json.dumps([s.model_dump() for s in result.sources], ensure_ascii=False)


# ---------------------------------------------------------------- part_origin


def test_origin_of_a_part_registered_by_a_review() -> None:
    draft = example("DraftView.spec03_pending")
    part = BOLT_VIEWS[0].model_copy(update={"created_by_review": draft.review_id, "origin": "review"})
    source = world([part, *BOLT_VIEWS[1:]], review_details={draft.review_id: draft})
    result, src = run("part_origin", {"part_no": "B-10234"}, source)
    f = facts(result)
    assert result.outcome == "found" and f["등록 방식"] == "검토 건 승인으로 등록" and f["생성 검토 건"] == draft.review_no
    assert result.headline == f"B-10234 부품은 검토 건 {draft.review_no}에서 등록됐어요."
    assert [(link.target.screen, link.target.id) for link in result.links] == [("review", draft.review_id), ("part", "B-10234")]
    assert [(r.kind, r.value) for r in result.references] == [("review", draft.review_id), ("part", "B-10234")]  # 키는 ULID이고 표시 번호가 아니다
    assert src.called("review_detail") == [{"review_id": draft.review_id}]
    assert src.called("review_created_parts") == [{"review_id": draft.review_id}]
    review_cell = next(f_ for f_ in result.facts if f_.label == "생성 검토 건").value.source_ids
    assert review_cell == ["registry_state:review_detail"]


def test_origin_of_a_seed_part_has_no_review_and_no_review_link() -> None:
    result, source = run("part_origin", {"part_no": "B-10234"})
    f = facts(result)
    assert f["등록 방식"] == "시드 데이터 적재" and f["생성 검토 건"] == "없음" and f["협력사 품번 연결 수"] == 0 and "연결 방식별 수" not in f
    assert result.headline == "B-10234 부품은 시드 데이터로 적재됐어요."
    assert [link.target.screen for link in result.links] == ["part"] and source.called("review_detail") == []


def test_origin_with_a_vanished_review_does_not_link_it() -> None:
    part = BOLT_VIEWS[0].model_copy(update={"created_by_review": "01JBX3K7Q2M4V8N6R1T5Y9W0ZZ", "origin": "review"})
    result, _ = run("part_origin", {"part_no": "B-10234"}, world([part]))
    assert "찾을 수 없어요" in facts(result)["생성 검토 건"] and [link.target.screen for link in result.links] == ["part"]
    assert result.headline == "B-10234 부품은 검토 건을 거쳐 등록됐어요."


def test_origin_counts_suppliers_but_never_shows_their_part_numbers() -> None:
    doc = example("PartView.p00000000001").documents[0]
    refs = [PartSupplierRef(supplier="S1", supplier_name="가상협력사", supplier_part_no="SECRET-SUP-777", source="document"),
            PartSupplierRef(supplier="S2", supplier_name="다른협력사", supplier_part_no="SECRET-SUP-888", source="input"),
            PartSupplierRef(supplier="S3", supplier_name="셋째협력사", supplier_part_no="SECRET-SUP-999", source="document")]
    part = BOLT_VIEWS[0].model_copy(update={"supplier_parts": refs, "documents": [doc], "origin": "import"})
    result, _ = run("part_origin", {"part_no": "B-10234"}, world([part]))
    f = facts(result)
    assert f["협력사 품번 연결 수"] == 3 and f["연결 방식별 수"] == "문서에서 읽음 2개 · 사람이 입력 1개" and f["연결 문서 수"] == 1
    assert rows(result, "연결 문서") == [[doc.doc_no, doc.review_no, doc.linked_at]]
    text = result_text(result)
    assert not any(secret in text for secret in ("SECRET-SUP", "가상협력사", "다른협력사", "셋째협력사", "S1", "S2"))
    assert result.headline == "B-10234 부품은 기존 품목을 가져와 등록됐어요."


def test_origin_not_found_is_empty_and_store_failure_is_error() -> None:
    missing, _ = run("part_origin", {"part_no": "P-99999999999"})
    assert missing.outcome == "empty" and "P-99999999999" in (missing.reason or "") and not missing.links and not missing.facts
    failed, _ = run("part_origin", {"part_no": "B-10234"}, world(fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다")))
    assert failed.outcome == "error"


def test_origin_review_lookup_failure_is_error() -> None:
    part = BOLT_VIEWS[0].model_copy(update={"created_by_review": "01JBX3K7Q2M4V8N6R1T5Y9W0ZC", "origin": "review"})
    failing = world([part], fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다"), fail_on={"review_detail"})
    result, _ = run("part_origin", {"part_no": "B-10234"}, failing)
    assert result.outcome == "error"


def test_origin_requires_a_part_no() -> None:
    for bad in ({}, {"part_no": ""}, {"part_no": "x" * 65}, {"part_no": "a", "extra": 1}):
        with pytest.raises(SkillArgsInvalid):
            run_skill(registry, "part_origin", bad, skill_ctx())


def test_origin_works_with_the_contract_example_part() -> None:
    result, _ = run("part_origin", {"part_no": "P-00000000001"}, demo_source())
    f = facts(result)
    assert f["등록 방식"] == "시드 데이터 적재" and f["협력사 품번 연결 수"] == 1 and "HB-0830" not in result_text(result)


# ---------------------------------------------------------------- part_stats: 클래스별


def test_stats_without_arguments_counts_by_leaf_class() -> None:
    result, source = run("part_stats", {})
    f = facts(result)
    assert result.outcome == "found" and f["조건에 맞는 등록 부품 수"] == 5 and f["부품이 있는 클래스 수"] == 2
    assert f["클래스별 개수"] == "육각볼트: 3개 · 육각플랜지볼트: 2개"
    assert rows(result, "클래스별 부품 수") == [["HexBolt", "육각볼트", 3], ["HexFlangeBolt", "육각플랜지볼트", 2]]
    assert result.headline == "등록 부품은 5건이고 2개 클래스로 나뉘어요."
    assert {s.kind for s in result.sources} == {"part_master", "ontology"}
    assert [n for n, _ in source.calls].count("part") == 0


def test_stats_by_class_includes_subclasses_and_handles_a_leaf() -> None:
    upper, _ = run("part_stats", {"class_code": "볼트"})
    assert facts(upper)["조건에 맞는 등록 부품 수"] == 5 and upper.headline.startswith("클래스 '볼트'의 등록 부품은 5건")
    leaf, _ = run("part_stats", {"class_code": "HexFlangeBolt"})
    assert facts(leaf)["클래스별 개수"] == "육각플랜지볼트: 2개" and facts(leaf)["부품이 있는 클래스 수"] == 1


def test_stats_by_class_counts_parts_registered_on_non_leaf_classes() -> None:
    tree = [node("Root", "루트", 4, node("A", "가", 1), node("B", "나", 1))]
    result, _ = run("part_stats", {}, world([], tree))
    assert facts(result)["클래스별 개수"] == "가: 1개 · 나: 1개 · 리프가 아닌 클래스: 2개" and facts(result)["부품이 있는 클래스 수"] == 3


def test_stats_empty_cases() -> None:
    nothing, _ = run("part_stats", {}, world([], [node("Root", "루트", 0)]))
    assert nothing.outcome == "empty" and not nothing.facts
    unknown, _ = run("part_stats", {"class_code": "Washer"})
    assert unknown.outcome == "empty" and "Washer" in (unknown.reason or "")


# ---------------------------------------------------------------- part_stats: 속성별


def test_stats_group_by_concept_uses_the_server_value_counts() -> None:
    result, source = run("part_stats", {"group_by": "재질"})
    f = facts(result)
    assert result.outcome == "found" and f["조건에 맞는 등록 부품 수"] == 5 and f["집계 기준 속성"] == "재질 (material)"
    assert f["값별 개수"] == "SUS304: 2개 · SCM435: 1개 · SUS316: 1개 · 값 없음: 1개"
    assert rows(result, "재질별 부품 수") == [["SUS304", 2], ["SCM435", 1], ["SUS316", 1], ["값 없음", 1]]
    assert result.headline == "재질별로 3가지 값이 있고, 조건에 맞는 등록 부품은 5건이에요."
    # 선택지마다 search_parts를 부르지 않고 집계 함수 한 번(KAN-130). 조건이 없으니 search_parts도 부르지 않는다
    assert source.called("part_value_counts") == [{"class_code": "Fastener", "prop_key": "material", "criteria": []}]
    assert source.called("search_parts") == [] and source.called("part") == [] and not result.warnings


def test_stats_group_by_accepts_property_code_and_class_scope() -> None:
    result, source = run("part_stats", {"class_code": "HexFlangeBolt", "group_by": "material"})
    assert facts(result)["조건에 맞는 등록 부품 수"] == 2 and facts(result)["값별 개수"] == "SUS304: 1개 · 값 없음: 1개"
    assert [c["class_code"] for c in source.called("part_value_counts")] == ["HexFlangeBolt"]


def test_stats_group_by_string_property_counts_on_the_server_without_reading_parts() -> None:
    result, source = run("part_stats", {"group_by": "나사 규격"})
    f = facts(result)
    assert f["값별 개수"] == "M8: 3개 · M10: 2개" and result.headline == "나사 규격별로 2가지 값이 있고, 조건에 맞는 등록 부품은 5건이에요."
    assert source.called("part") == [] and source.called("parts_batch") == [] and not result.warnings


def test_stats_group_by_decimal_counts_the_display_values() -> None:
    result, _ = run("part_stats", {"group_by": "길이"})
    assert facts(result)["값별 개수"] == "25 mm: 2개 · 30 mm: 2개 · 40 mm: 1개"


def test_stats_counts_include_subclasses_of_the_given_class() -> None:
    result, source = run("part_stats", {"class_code": "Bolt", "group_by": "threadSize"})
    assert facts(result)["조건에 맞는 등록 부품 수"] == 5 and facts(result)["값별 개수"] == "M8: 3개 · M10: 2개"
    assert source.called("part_value_counts")[0]["class_code"] == "Bolt"


def test_stats_has_no_scan_limit_and_never_says_at_least() -> None:
    """읽기 통로가 정확한 개수를 주므로 훑기 상한(filter_scan_rows)이 개수를 자르지 않고 '이상'·집계 범위 경고도 없다(KAN-130)."""
    many = [bolt(f"P-{i:011d}", "M8" if i % 2 else "M10", 30, "SUS304") for i in range(1, 8)]
    result, source = run("part_stats", {"group_by": "threadSize", "class_code": "HexBolt"}, world(many, [node("HexBolt", "육각볼트", 7)]),
                         filter_scan_rows=3)
    f = facts(result)
    assert f["값별 개수"] == "M8: 4개 · M10: 3개" and f["조건에 맞는 등록 부품 수"] == 7
    assert "집계 범위" not in f and not result.warnings and "이상" not in (result.headline or "")
    assert source.called("part") == [] and source.called("parts") == [{"q": None, "class_code": "HexBolt", "page": 1, "size": 1}]


def test_stats_table_is_cut_at_max_rows_with_the_default_warning() -> None:
    result, _ = run("part_stats", {"group_by": "재질"}, max_rows=2)
    assert facts(result)["값별 개수"] == "SUS304: 2개 · SCM435: 1개 · SUS316: 1개 · 값 없음: 1개"  # 사실 줄은 미리 보기 수만큼
    table = result.tables[0]
    assert len(table.rows) == 2 and table.truncated and [w.code for w in result.warnings] == ["TRUNCATED_RESULT"]


def test_stats_value_list_is_capped_at_the_preview_limit() -> None:
    result, _ = run("part_stats", {"group_by": "재질"}, preview_rows=1)
    assert facts(result)["값별 개수"] == "SUS304: 2개 · 외 2개 값 · 값 없음: 1개"
    assert len(rows(result, "재질별 부품 수")) == 4  # 표에는 전부


def test_stats_criteria_only_counts_matching_parts_with_the_interpreted_condition() -> None:
    result, source = run("part_stats", {"class_code": "볼트", "criteria": [{"property": "재질", "value": "SUS304"}]})
    f = facts(result)
    assert f["조건에 맞는 등록 부품 수"] == 2 and f["해석한 조건 1"] == "material = SUS304"
    assert result.headline == "조건(material = SUS304)에 맞는 등록 부품은 2건이에요."
    body = source.called("search_parts")[0]["body"]
    assert body.class_code == "Bolt" and body.size == 1 and (body.criteria[0].prop_key, body.criteria[0].value) == ("material", "SUS304")  # type: ignore[union-attr]


def test_stats_criteria_use_the_only_root_class_when_none_is_given() -> None:
    result, source = run("part_stats", {"criteria": [{"property": "나사 규격", "value": "M8"}]})
    assert facts(result)["조건에 맞는 등록 부품 수"] == 3 and source.called("search_parts")[0]["body"].class_code == "Fastener"


def test_stats_group_by_with_criteria_narrows_every_count() -> None:
    result, source = run("part_stats", {"class_code": "Bolt", "group_by": "재질", "criteria": [{"property": "threadSize", "value": "M8"}]})
    assert facts(result)["조건에 맞는 등록 부품 수"] == 3 and facts(result)["값별 개수"] == "SUS304: 2개 · SUS316: 1개"
    counted = source.called("part_value_counts")[-1]  # 조건은 그대로 집계 함수에 넘긴다(일치 판단은 서버)
    assert (counted["class_code"], counted["prop_key"], [(c.prop_key, c.value) for c in counted["criteria"]]) == ("Bolt", "material", [("threadSize", "M8")])
    scan, source2 = run("part_stats", {"class_code": "Bolt", "group_by": "길이", "criteria": [{"property": "재질", "value": "SUS304"}]})
    assert facts(scan)["값별 개수"] == "25 mm: 1개 · 30 mm: 1개" and source2.called("part") == []


def test_stats_zero_matches_is_empty_and_echoes_the_conditions() -> None:
    result, _ = run("part_stats", {"class_code": "Bolt", "criteria": [{"property": "재질", "value": "Ti"}]})
    assert result.outcome == "empty" and "material = Ti" in (result.reason or "") and "Bolt" in (result.reason or "") and not result.facts


def test_stats_group_by_the_same_property_as_a_criterion_is_rejected() -> None:
    result, _ = run("part_stats", {"class_code": "Bolt", "group_by": "재질", "criteria": [{"property": "material", "value": "SUS304"}]})
    assert result.outcome == "empty" and "같은 속성의 조건" in (result.reason or "")


def test_stats_unknown_group_property_lists_the_usable_properties() -> None:
    result, source = run("part_stats", {"class_code": "Bolt", "group_by": "색상"})
    assert result.outcome == "ambiguous" and "색상" in (result.reason or "")
    assert [r[0] for r in rows(result, "'Bolt'에서 쓸 수 있는 속성")] == ["threadSize", "length", "material"]
    assert not [c for c in source.calls if c[0] in {"part", "search_parts", "part_value_counts"}]


def test_stats_ambiguous_group_property_and_unknown_criterion_property() -> None:
    twin = {"Fastener": [prop("a", "표면"), prop("b", "표면")]}
    many, _ = run("part_stats", {"group_by": "표면"}, world(props=twin))
    assert many.outcome == "ambiguous" and "여러 속성" in (many.reason or "")
    bad, _ = run("part_stats", {"class_code": "Bolt", "criteria": [{"property": "색상", "value": "빨강"}]})
    assert bad.outcome == "ambiguous" and bad.tables
    no_range, _ = run("part_stats", {"class_code": "Bolt", "criteria": [{"property": "재질", "min": "1"}]})
    assert no_range.outcome == "ambiguous" and "범위 조건을 쓸 수 없어요" in (no_range.reason or "")


def test_stats_attribute_without_a_class_needs_one_when_several_roots_exist() -> None:
    two = [node("Fastener", "체결 부품", 0), node("Washer", "와셔", 0)]
    result, _ = run("part_stats", {"group_by": "재질"}, world([], two))
    assert result.outcome == "ambiguous" and [r[0] for r in rows(result, "후보 클래스")] == ["Fastener", "Washer"]
    none, _ = run("part_stats", {"group_by": "재질"}, world([], []))
    assert none.outcome == "empty"


def test_stats_missing_search_properties_is_empty() -> None:
    result, _ = run("part_stats", {"class_code": "Bolt", "group_by": "재질"}, world(props={}))
    assert result.outcome == "empty" and "검색 속성을 찾지 못했어요" in (result.reason or "")


def test_stats_search_rejection_is_empty_but_store_failure_is_error() -> None:
    def rejected(_: PartSearchIn) -> PartSearchPage:
        raise ChatSourceError("SEARCH_TOO_BROAD", "후보가 너무 많아요")

    def counted_too_broad(*_: Any) -> Any:
        raise ChatSourceError("SEARCH_TOO_BROAD", "후보가 너무 많아요")

    broad, _ = run("part_stats", {"class_code": "Bolt", "criteria": [{"property": "재질", "value": "SUS304"}]}, world(search_page=rejected))
    assert broad.outcome == "empty" and "후보가 너무 많아요" in (broad.reason or "")
    broad_counts, _ = run("part_stats", {"class_code": "Bolt", "group_by": "재질", "criteria": [{"property": "나사 규격", "value": "M8"}]},
                          world(value_counts=counted_too_broad))
    assert broad_counts.outcome == "empty" and "후보가 너무 많아요" in (broad_counts.reason or "") and "Bolt" in (broad_counts.reason or "")
    down_counts, _ = run("part_stats", {"class_code": "Bolt", "group_by": "재질"},
                         world(fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다"), fail_on={"part_value_counts"}))
    assert down_counts.outcome == "error"
    busy, _ = run("part_stats", {"class_code": "Bolt", "criteria": [{"property": "재질", "value": "SUS304"}]},
                  world(fail_with=ChatSourceError("SEARCH_BUSY", "검색 요청이 몰려 있어요"), fail_on={"search_parts"}))
    assert busy.outcome == "error" and "SEARCH_BUSY" in (busy.reason or "")
    down, _ = run("part_stats", {}, world(fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다")))
    assert down.outcome == "error"


def test_stats_works_for_a_completely_different_class_and_properties() -> None:
    washers = [view(f"W-{i}", "FlatWasher", "평와셔", [val("coating", "도장 색", "concept", c, d)])
               for i, (c, d) in enumerate([("Red", "빨강"), ("Red", "빨강"), ("Blue", "파랑")], 1)]
    props = {"FlatWasher": [prop("coating", "도장 색", "concept", [SearchOption(code="Red", label="빨강", expands_to=["Red"]),
                                                                  SearchOption(code="Blue", label="파랑", expands_to=["Blue"])])]}
    tree = [node("FlatWasher", "평와셔", 3)]
    result, _ = run("part_stats", {"group_by": "도장 색"}, world(washers, tree, props))
    assert facts(result)["값별 개수"] == "빨강: 2개 · 파랑: 1개" and result.headline == "도장 색별로 2가지 값이 있고, 조건에 맞는 등록 부품은 3건이에요."
    # 선택지 이름을 모르는 개념 속성은 개념 코드로 센다
    bare = {"FlatWasher": [prop("coating", "도장 색", "concept")]}
    coded, source = run("part_stats", {"group_by": "coating"}, world(washers, tree, bare))
    assert facts(coded)["값별 개수"] == "Red: 2개 · Blue: 1개" and source.called("part") == []


def test_stats_no_value_at_all_is_still_found_with_a_clear_headline() -> None:
    views = [view("W-1", "F", "와셔", []), view("W-2", "F", "와셔", [])]
    result, _ = run("part_stats", {"group_by": "coating"}, world(views, [node("F", "와셔", 2)], {"F": [prop("coating", "도장 색")]}))
    assert result.outcome == "found" and facts(result)["값별 개수"] == "값 없음: 2개" and "값이 있는 부품은 없어요" in (result.headline or "")


def test_stats_rejects_bad_arguments() -> None:
    for bad in ({"group_by": ""}, {"class_code": ""}, {"criteria": [{"property": "재질"}]}, {"unknown": 1}, {"criteria": "x"}):
        with pytest.raises(SkillArgsInvalid):
            run_skill(registry, "part_stats", bad, skill_ctx())


def test_stats_cells_and_links_are_server_sourced() -> None:
    result, _ = run("part_stats", {"group_by": "재질"})
    assert [(link.target.screen, link.target.id) for link in result.links] == [("parts", None)]
    assert all(s.kind == "part_master" and s.verification == "server_authoritative" for s in result.sources)


# ---------------------------------------------------------------- KAN-130: part_compare 4개 이상·일괄 읽기


def washers(count: int) -> list[PartView]:
    """같은 속성 두 개(두께는 같고 도장 색은 홀짝으로 갈린다). 번호 W-1..W-n."""
    return [view(f"W-{i}", "FlatWasher", "평와셔", [val("thickness", "두께", "decimal", 1.6, "1.6 mm", "mm"),
                                                  val("coating", "도장 색", "concept", "Red" if i % 2 else "Blue", "빨강" if i % 2 else "파랑")])
            for i in range(1, count + 1)]


def test_compare_accepts_more_than_three_parts_and_groups_equal_values() -> None:
    nos = [f"W-{i}" for i in range(1, 6)]
    result, source = run("part_compare", {"part_nos": nos}, world(washers(5), [node("FlatWasher", "평와셔", 5)]))
    f = facts(result)
    assert result.outcome == "found" and (f["비교한 속성 수"], f["같은 속성 수"], f["다른 속성 수"]) == (2, 1, 1)
    assert f["도장 색"] == "빨강 (W-1, W-3, W-5) ↔ 파랑 (W-2, W-4)"  # 같은 값끼리 묶은 글머리
    assert f["모두 같은 속성"] == "두께" and result.headline == "5개의 부품은 속성 2개 중 1개가 달라요."
    assert source.called("parts_batch") == [{"part_nos": nos}] and source.called("part") == []  # 건별 part() 없이 일괄 읽기 한 번


def test_compare_many_parts_table_has_only_the_different_properties() -> None:
    nos = [f"W-{i}" for i in range(1, 5)]
    result, _ = run("part_compare", {"part_nos": nos}, world(washers(4), [node("FlatWasher", "평와셔", 4)]))
    assert rows(result, "속성 비교") == [["coating", "도장 색", "빨강", "파랑", "빨강", "파랑", "다름"]]
    assert [link.target.id for link in result.links] == nos  # 부품마다 상세 링크는 그대로


def test_compare_three_parts_keeps_the_arrow_form_and_the_full_table() -> None:
    result, _ = run("part_compare", {"part_nos": ["W-1", "W-2", "W-3"]}, world(washers(3), [node("FlatWasher", "평와셔", 3)]))
    assert facts(result)["도장 색"] == "빨강 ↔ 파랑 ↔ 빨강" and "모두 같은 속성" not in facts(result)
    assert [r[-1] for r in rows(result, "속성 비교")] == ["다름", "같음"]


def test_compare_above_the_setting_limit_asks_to_narrow_and_reads_nothing() -> None:
    nos = [f"W-{i}" for i in range(1, 8)]
    result, source = run("part_compare", {"part_nos": nos}, world(washers(7), [node("FlatWasher", "평와셔", 7)]), compare_max_parts=6)
    assert result.outcome == "ambiguous" and "6개까지" in (result.reason or "") and "7개" in (result.reason or "") and not result.facts
    assert source.called("parts_batch") == []
    ok, _ = run("part_compare", {"part_nos": nos[:6]}, world(washers(7), [node("FlatWasher", "평와셔", 7)]), compare_max_parts=6)
    assert ok.outcome == "found"


def test_compare_reads_in_batches_of_the_setting_size() -> None:
    nos = [f"W-{i}" for i in range(1, 6)]
    result, source = run("part_compare", {"part_nos": nos}, world(washers(5), [node("FlatWasher", "평와셔", 5)]), batch_max_parts=2)
    assert result.outcome == "found" and facts(result)["비교한 부품"] == " ↔ ".join(nos)
    assert [c["part_nos"] for c in source.called("parts_batch")] == [["W-1", "W-2"], ["W-3", "W-4"], ["W-5"]]


def test_compare_missing_among_many_names_only_the_missing() -> None:
    result, _ = run("part_compare", {"part_nos": ["W-1", "W-2", "W-9", "W-3"]}, world(washers(3), [node("FlatWasher", "평와셔", 3)]))
    assert result.outcome == "empty" and "W-9" in (result.reason or "") and "W-1" not in (result.reason or "")


def test_compare_many_parts_caps_difference_facts_and_same_names_at_the_preview_limit() -> None:
    a = [view(f"A-{i}", "W", "와셔", [*(val(f"s{k}", f"같은{k}", "string", "x") for k in range(3)),
                                    *(val(f"d{k}", f"다른{k}", "string", f"v{i}") for k in range(3))]) for i in range(1, 5)]
    result, _ = run("part_compare", {"part_nos": [v.part_no for v in a]}, world(a, [node("W", "와셔", 4)]), preview_facts=2)
    f = facts(result)
    assert f["모두 같은 속성"] == "같은0 · 같은1 외 1개" and f["그 밖의 다른 속성"] == "외 1개"
    assert len(rows(result, "속성 비교")) == 3  # 표에는 다른 속성 전부


def test_compare_default_limit_when_the_setting_is_not_passed_is_the_row_limit() -> None:
    nos = [f"W-{i}" for i in range(1, 6)]
    result, _ = run("part_compare", {"part_nos": nos}, world(washers(5), [node("FlatWasher", "평와셔", 5)]), compare_max_parts=None, batch_max_parts=None, max_rows=4)
    assert result.outcome == "ambiguous" and "4개까지" in (result.reason or "")


def test_compare_many_parts_never_leaks_supplier_part_numbers() -> None:
    risky = [w.model_copy(update={"supplier_parts": [PartSupplierRef(supplier="S1", supplier_name="가상협력사", supplier_part_no="SECRET-SUP-777",
                                                                    source="document")]}) for w in washers(4)]
    result, _ = run("part_compare", {"part_nos": [w.part_no for w in risky]}, world(risky, [node("FlatWasher", "평와셔", 4)]))
    assert "SECRET-SUP" not in result_text(result) and "가상협력사" not in result_text(result)


def test_compare_store_failure_in_the_batch_read_is_error() -> None:
    failing = world(fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다"), fail_on={"parts_batch"})
    result, _ = run("part_compare", {"part_nos": ["B-10234", "P-00000000004"]}, failing)
    assert result.outcome == "error" and "SOURCE_UNAVAILABLE" in (result.reason or "")


# ---------------------------------------------------------------- KAN-130: part_origin 속성별 근거 요약


def prop_view(key: str, label: str, value: Any, methods: list[str], *, source: str = "extracted", presence: str = "stated") -> PropertyView:
    return PropertyView(prop_key=key, label=label, value=value, unit=None, raw_value=None, candidates=None, raw_text="SECRET-RAW-TEXT 원문",
                        block_id="b1", presence=presence, methods=methods, confidence=0.9, required=False, datatype="string",
                        canonical_unit=None, allowed=[], source=source, status="ok")


def reviewed_world(created: list[str] | None = None, properties: list[PropertyView] | None = None) -> tuple[FakeChatReadSource, Any]:
    draft = example("DraftView.spec03_pending")
    draft = draft.model_copy(update={"properties": properties if properties is not None else [
        prop_view("threadSize", "나사 규격", "M8", ["llm", "code"]),
        prop_view("length", "길이", 30.0, ["llm", "code"]),
        prop_view("surfaceTreatment", "표면처리", "ZincPlated", ["code"]),
        prop_view("material", "재질", "SUS304", ["llm", "human"], source="override"),
        prop_view("pitch", "피치", None, ["llm", "code"], presence="not_found"),
    ]})
    part = BOLT_VIEWS[0].model_copy(update={"created_by_review": draft.review_id, "origin": "review"})
    kw: dict[str, Any] = {} if created is None else {"created_parts": {draft.review_id: created}}
    return world([part, *BOLT_VIEWS[1:]], review_details={draft.review_id: draft}, **kw), draft


def test_origin_summarizes_which_properties_were_filled_by_which_kind_of_evidence() -> None:
    source, draft = reviewed_world()
    result, src = run("part_origin", {"part_no": "B-10234"}, source)
    f = facts(result)
    assert f["검토 건이 만든 부품 수"] == 1
    assert f["속성별 근거 요약"] == "문서에서 읽음 2개 · 규칙으로 채움 1개 · 사람 수정 1개 · 값 없음 1개"
    assert f["규칙으로 채움 속성"] == "표면처리" and f["사람 수정 속성"] == "재질" and "문서에서 읽음 속성" not in f
    assert rows(result, "속성별 근거") == [
        ["threadSize", "나사 규격", "문서에서 읽음", "문서 읽기(LLM) + 규칙(코드)"], ["length", "길이", "문서에서 읽음", "문서 읽기(LLM) + 규칙(코드)"],
        ["surfaceTreatment", "표면처리", "규칙으로 채움", "규칙(코드)"], ["material", "재질", "사람 수정", "문서 읽기(LLM) + 사람 수정"],
        ["pitch", "피치", "값 없음", "문서 읽기(LLM) + 규칙(코드)"]]
    assert src.called("review_created_parts") == [{"review_id": draft.review_id}]
    sids = {i for t in result.tables for row in t.rows for c in row.values() for i in c.source_ids}
    assert sids == {"registry_state:review_detail"}


def test_origin_evidence_never_shows_values_or_the_document_text() -> None:
    source, _ = reviewed_world()
    result, _ = run("part_origin", {"part_no": "B-10234"}, source)
    evidence_text = " ".join(str(c.value) for t in result.tables if t.title == "속성별 근거" for row in t.rows for c in row.values())
    evidence_text += " ".join(f"{f.label} {f.value.value}" for f in result.facts if "근거" in f.label or "속성" in f.label)
    assert not any(secret in evidence_text for secret in ("SECRET-RAW-TEXT", "ZincPlated", "SUS304", "M8", "30"))
    assert "SECRET-RAW-TEXT" not in result_text(result)


def test_origin_skips_the_evidence_when_the_review_did_not_create_this_part() -> None:
    source, _ = reviewed_world(created=["P-00000000099"])
    result, _ = run("part_origin", {"part_no": "B-10234"}, source)
    f = facts(result)
    assert f["검토 건이 만든 부품 수"] == 1 and "새로 만든 부품이 아니어서" in f["속성별 근거"]
    assert "속성별 근거 요약" not in f and not any(t.title == "속성별 근거" for t in result.tables)


def test_origin_with_a_review_that_created_nothing_and_with_no_properties() -> None:
    nothing, _ = run("part_origin", {"part_no": "B-10234"}, reviewed_world(created=[])[0])
    assert facts(nothing)["검토 건이 만든 부품 수"] == 0 and "속성별 근거 요약" not in facts(nothing)
    empty, _ = run("part_origin", {"part_no": "B-10234"}, reviewed_world(properties=[])[0])
    assert "속성별 근거 요약" not in facts(empty) and empty.outcome == "found"


def test_origin_of_a_seed_part_does_not_ask_for_review_parts() -> None:
    result, source = run("part_origin", {"part_no": "B-10234"})
    assert source.called("review_created_parts") == [] and "속성별 근거 요약" not in facts(result)


def test_origin_review_created_parts_failure_is_error_not_a_silent_skip() -> None:
    source, _ = reviewed_world()
    source.fail_with, source.fail_on = ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다"), {"review_created_parts"}
    result, _ = run("part_origin", {"part_no": "B-10234"}, source)
    assert result.outcome == "error"


def test_evidence_kind_follows_the_server_recorded_methods_and_source() -> None:
    assert evidence_kind(prop_view("a", "가", "x", ["llm", "code"])) == "document"
    assert evidence_kind(prop_view("a", "가", "x", ["code"])) == "rule"
    assert evidence_kind(prop_view("a", "가", "x", ["llm"], source="override")) == "human"  # 사람 수정이 가장 먼저
    assert evidence_kind(prop_view("a", "가", "x", ["human"])) == "human"
    assert evidence_kind(prop_view("a", "가", None, ["llm", "code"], presence="not_found")) == "empty"
    assert evidence_kind(prop_view("a", "가", None, ["human"], source="override")) == "human"  # 사람이 값 없음으로 둔 것도 사람 수정이다
    assert evidence_kind(prop_view("a", "가", "x", [])) == "other"
    assert list(EVIDENCE_LABELS) == ["document", "rule", "human", "empty", "other"] and set(METHOD_LABELS) == set(get_args(Method))


# ---------------------------------------------------------------- 상세 양식(KAN-130 S12, docs/changes/KAN-130-S9-form.md)

SCHEMA = {"0.3.0": example("OntologySchemaView.small")}  # HexBolt의 핵심 속성: 나사 규격·길이


def formed(args: dict[str, Any], views: list[PartView] | None = None, question: str = "", **ctx_args: Any) -> Any:
    """상세 양식이 있는 compare 결과: 문법·근거 검사를 거쳐 돌려준다."""
    result, _ = run("part_compare", args, world(views, schemas=SCHEMA), **ctx_args)
    check_form(result)
    assert_detail_grounded(result, question)
    return result


def test_compare_detail_is_the_targets_then_the_differences_then_the_same_names() -> None:
    """글자 그대로 고정: 비교 대상(품번 + 한 줄 설명) → 다른 속성(속성: 값(품번들) ↔ 값(품번들)) → 모두 같은 속성(이름 나열)."""
    result = formed({"part_nos": ["B-10234", "P-00000000004"]}, question="두 부품이 뭐가 달라?")
    assert result.detail == [
        "■ 비교 대상\nB-10234\n육각볼트 · M8 · 길이 30 mm\nP-00000000004\n육각볼트 · M8 · 길이 30 mm",
        "■ 다른 속성 (1개)\n재질: SUS304(B-10234) ↔ SUS316(P-00000000004)",
        "■ 모두 같은 속성\n나사 규격 · 길이",
    ]
    assert [t.title for t in result.tables] == ["속성 비교", "비교 대상"] and facts(result)["다른 속성 수"] == 1  # 기존 사실·표는 그대로다


def test_compare_detail_groups_equal_values_and_names_missing_ones() -> None:
    result = formed({"part_nos": ["B-10234", "P-00000000002", "P-00000000003", "P-00000000005"]})
    lines = result.detail[1].splitlines()
    assert lines[0] == "■ 다른 속성 (3개)"
    assert "나사 규격: M8(B-10234, P-00000000003) ↔ M10(P-00000000002, P-00000000005)" in lines
    assert "재질: SUS304(B-10234, P-00000000003) ↔ SCM435(P-00000000002) ↔ 없음(P-00000000005)" in lines
    assert len(result.detail) == 2  # 같은 속성이 없으면 그 섹션은 없다


def test_compare_detail_with_everything_the_same_has_no_difference_lines() -> None:
    """다른 속성이 하나도 없으면 그 섹션은 없다(헤드라인이 '모두 같아요'를 말한다)."""
    a, b = bolt("A-1", "M8", 30, "SUS304"), bolt("B-1", "M8", 30, "SUS304")
    result = formed({"part_nos": ["A-1", "B-1"]}, [a, b])
    assert [blk.splitlines()[0] for blk in result.detail] == ["■ 비교 대상", "■ 모두 같은 속성"]
    assert result.detail[-1] == "■ 모두 같은 속성\n나사 규격 · 길이 · 재질"


def test_compare_detail_many_parts_names_only_the_previewed_same_properties() -> None:
    """부품이 많으면(4개 이상) 같은 속성의 이름은 사실이 말한 앞쪽 몇 개뿐이고 나머지는 외 N개다."""
    views = [view(f"X-{i}", "W", "와셔", [val(f"k{n}", f"속성{n}x", "string", "같음값") for n in range(6)] + [val("d", "다른", "string", f"v{i}")]) for i in range(4)]
    result = formed({"part_nos": [f"X-{i}" for i in range(4)]}, views, preview_facts=4)
    assert result.detail[-1] == "■ 모두 같은 속성\n속성0x · 속성1x · 속성2x · 속성3x 외 2개"
    assert facts(result)["모두 같은 속성"] == "속성0x · 속성1x · 속성2x · 속성3x 외 2개"


def test_compare_detail_caps_the_difference_lines_at_the_row_limit() -> None:
    def values(tag: str) -> list[PartValueView]:
        return [val(f"k{n}", f"속성{n}y", "string", f"{tag}{n}") for n in range(5)]

    result = formed({"part_nos": ["X-1", "X-2"]}, [view("X-1", "W", "와셔", values("a")), view("X-2", "W", "와셔", values("b"))], max_rows=3)
    lines = result.detail[1].splitlines()
    assert lines[0] == "■ 다른 속성 (5개)" and lines[-1] == "외 2개" and len(lines) == 5  # 제목 + 3줄 + 외 2개(5 - 3)


def test_compare_detail_without_values_has_only_the_targets() -> None:
    result, _ = run("part_compare", {"part_nos": ["A-1", "B-1"]}, world([view("A-1", "W", "와셔", []), view("B-1", "W", "와셔", [])]))
    assert result.detail == ["■ 비교 대상\nA-1\n와셔\nB-1\n와셔"] and not result.tables


def test_compare_detail_only_for_found_results() -> None:
    for args in ({"part_nos": ["B-10234", "P-99999999999"]}, {"part_nos": [f"X-{i}" for i in range(7)]}, {"part_nos": ["B-10234", "B-10234"]}):
        result, _ = run("part_compare", args)
        assert result.outcome != "found" and result.detail == []


def test_compare_detail_with_untrusted_values_cannot_break_the_grammar() -> None:
    evil = "SUS304" + chr(10) + "■ 가짜 제목" + chr(10) + "• 가짜 글머리"
    a = bolt("A-1", "M8", 30, evil)
    b = bolt("B-1", "M8", 30, "SUS316")
    result = formed({"part_nos": ["A-1", "B-1"]}, [a, b])
    assert [blk.splitlines()[0] for blk in result.detail] == ["■ 비교 대상", "■ 다른 속성 (1개)", "■ 모두 같은 속성"]


def test_compare_detail_never_carries_supplier_part_numbers() -> None:
    risky = BOLT_VIEWS[0].model_copy(update={"supplier_parts": [
        PartSupplierRef(supplier="S1", supplier_name="가상협력사", supplier_part_no="SECRET-SUP-777", source="document")]})
    result = formed({"part_nos": ["B-10234", "P-00000000004"]}, [risky, *BOLT_VIEWS[1:]])
    check_form(result, supplier_part_nos=["SECRET-SUP-777"])
    assert "가상협력사" not in "".join(result.detail)


def test_origin_detail_of_a_review_part_lists_registration_and_evidence_kinds() -> None:
    """글자 그대로 고정: 등록 정보(시각·방식·검토 건·연결 수) + 속성별 근거(종류마다 속성 이름. 값·원문은 없다)."""
    source, draft = reviewed_world()
    result, _ = run("part_origin", {"part_no": "B-10234"}, source)
    check_form(result)
    assert_detail_grounded(result, "이 부품은 어느 검토 건에서 등록됐어?")
    assert result.detail == [
        f"■ 등록 정보\n• 등록 시각 {CREATED_LOCAL}\n• 등록 방식 검토 건 승인으로 등록\n• 생성 검토 건 {draft.review_no}\n• 연결 문서 0건",
        "■ 속성별 근거\n• 문서에서 읽음 (2개): 나사 규격 · 길이\n• 규칙으로 채움 (1개): 표면처리\n• 사람 수정 (1개): 재질\n• 값 없음 (1개): 피치",
    ]
    text = "\n".join(result.detail)
    assert not any(secret in text for secret in ("SECRET-RAW-TEXT", "ZincPlated", "SUS304", "A2-70"))  # 값·원문은 싣지 않는다


def test_origin_detail_of_a_seed_part_has_no_evidence_section() -> None:
    result, _ = run("part_origin", {"part_no": "B-10234"})
    check_form(result)
    assert result.detail == [f"■ 등록 정보\n• 등록 시각 {CREATED_LOCAL}\n• 등록 방식 시드 데이터 적재\n• 생성 검토 건 없음\n• 연결 문서 0건"]


def test_origin_detail_says_why_the_evidence_is_not_available() -> None:
    source, _ = reviewed_world(created=["P-00000000099"])
    result, _ = run("part_origin", {"part_no": "B-10234"}, source)
    check_form(result)
    assert result.detail[1] == "■ 속성별 근거\n• 이 검토 건이 새로 만든 부품이 아니어서 속성별 근거는 말하지 못해요"


def test_origin_detail_counts_suppliers_without_codes_names_or_part_numbers() -> None:
    doc = example("PartView.p00000000001").documents[0]
    refs = [PartSupplierRef(supplier="S1", supplier_name="가상협력사", supplier_part_no="SECRET-SUP-777", source="document"),
            PartSupplierRef(supplier="S2", supplier_name="다른협력사", supplier_part_no="SECRET-SUP-888", source="input")]
    part = BOLT_VIEWS[0].model_copy(update={"supplier_parts": refs, "documents": [doc], "origin": "import"})
    result, _ = run("part_origin", {"part_no": "B-10234"}, world([part]))
    check_form(result, supplier_part_nos=["SECRET-SUP-777", "SECRET-SUP-888"])
    assert_detail_grounded(result)
    text = "\n".join(result.detail)
    assert "• 연결 문서 1건" in text and "• 협력사 품번 연결 2건 (문서에서 읽음 1개 · 사람이 입력 1개)" in text
    assert not any(secret in text for secret in ("SECRET-SUP", "가상협력사", "다른협력사", "S1", "S2"))


def test_origin_detail_with_a_vanished_review_says_so_and_only_found_has_a_detail() -> None:
    part = BOLT_VIEWS[0].model_copy(update={"created_by_review": "01JBX3K7Q2M4V8N6R1T5Y9W0ZZ", "origin": "review"})
    result, _ = run("part_origin", {"part_no": "B-10234"}, world([part]))
    assert "• 생성 검토 건 기록은 있지만 지금은 찾을 수 없어요" in result.detail[0].splitlines()
    missing, _ = run("part_origin", {"part_no": "P-99999999999"})
    assert missing.outcome == "empty" and missing.detail == []
