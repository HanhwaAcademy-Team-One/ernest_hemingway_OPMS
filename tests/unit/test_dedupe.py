"""dedupe 노드와 similarity(PRD 7절 '유사도', Step 7). InMemoryProductRepo(시드) + fixtures 컴파일, Neo4j 없이."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
from langgraph.runtime import Runtime

from registry.config import PROJECT_ROOT
from registry.context import RegistryContext
from registry.nodes.dedupe import dedupe
from registry.similarity import same_value, score_candidates
from registry.state import PropValue
from registry.stores.memory_product_repo import InMemoryProductRepo
from tests.conftest import part_no_format
from tests.ontology_util import BASE, FakeOntologySource, compile_dir, copy_fixture, edit_yaml, no_fixed, set_version

SEED_DIR = PROJECT_ROOT / "data" / "seed"
B10234 = {"threadSize": "M8", "length": 30, "material": "SUS304", "surfaceTreatment": "ZincPlated", "strengthGrade": "A2-70"}


def nv(key: str, value: Any, *, candidates: list[str] | None = None, raw: str | None = None) -> PropValue:
    return {"prop_key": key, "value": value, "unit": "mm" if isinstance(value, float) else None,
            "raw_value": raw if raw is not None else (None if value is None else str(value)), "raw_unit": None,
            "candidates": candidates, "presence": "stated" if value is not None or candidates or raw else "not_found",
            "evidence": {"raw_text": None, "block_id": None, "methods": ["llm", "code"], "confidence": 0.9,
                         "trace_id": None, "note": None}}


def values(**overrides: PropValue | None) -> dict[str, PropValue]:
    base = {"threadSize": nv("threadSize", "M8"), "length": nv("length", 30.0), "material": nv("material", "SUS304"),
            "surfaceTreatment": nv("surfaceTreatment", "ZincPlated"), "strengthGrade": nv("strengthGrade", "A2-70"),
            "pitch": nv("pitch", 1.25)}  # M8 보통 나사(정규화가 관례로 채운 값과 같다, KAN-104)
    base.update({k: v for k, v in overrides.items() if v is not None})
    return base


def run(ctx: RegistryContext, normalized: dict[str, PropValue], *, class_code: str = "HexBolt",
        **state: Any) -> dict[str, Any]:
    full = {"ontology_version": ctx.ontology.current_version() if ctx.ontology else BASE.version,
            "class_code": class_code, "normalized": normalized, "supplier": None, "supplier_part_no": None,
            "doc_supplier_part_no": None, "issues_by_stage": {}, **state}
    return dedupe(full, Runtime(context=ctx))


def ranked(out: dict[str, Any]) -> list[tuple[str, str, float, bool]]:
    return [(d["part_no"], d["verdict"], d["score"], d["capped"]) for d in out["duplicates"]]


def issue_codes(out: dict[str, Any]) -> list[str]:
    return [i["code"] for i in out["issues_by_stage"]["dedupe"]]


def test_exact_key_props_are_confirmed_with_seed_part_values(ctx: RegistryContext) -> None:
    out = run(ctx, values())
    assert ranked(out)[0] == ("P-00000000001", "confirmed", 1.0, False)
    top = out["duplicates"][0]
    assert top["part_values"] == {**B10234, "pitch": 1.25} and top["via"] == "key_props" and top["conflicts"] == {}
    assert issue_codes(out) == ["duplicate_confirmed"]


def no_fixed_ctx(ctx: RegistryContext) -> RegistryContext:
    """실제 ontology/가 머리 모양을 고정한 0.20.0부터, 고정 값이 없을 때(계열 전체가 후보 범위)의 동작을 보는 ctx."""
    legacy = no_fixed(BASE)
    return dataclasses.replace(ctx, ontology=FakeOntologySource(current=legacy.version, versions={legacy.version: legacy}))


def test_sibling_class_parts_are_candidates(ctx: RegistryContext) -> None:
    """고정 값이 없는 온톨로지에서는 같은 계열의 다른 클래스 품목도 후보다(실제 ontology/는 머리 모양이 달라 후보가 아니다)."""
    out = run(no_fixed_ctx(ctx), values())
    flange = next(d for d in out["duplicates"] if d["part_no"] == "P-00000000003")
    assert flange["class_code"] == "HexFlangeBolt" and flange["score"] == 5 / 6  # 핵심 속성 6개 중 길이만 다름
    assert flange["matched"]["length"] is False and flange["conflicts"]["length"] == {"doc": 30.0, "part": 25}


def test_socket_family_is_split_from_the_hex_family_in_the_real_ontology() -> None:
    """0.20.0: 소켓·버튼·접시 머리 볼트만 머리 모양을 고정한다. 육각볼트의 후보 범위에는 이 셋이 없고(머리가 다른 부품),
    육각·플랜지·나비볼트는 서로 후보로 남는다(고정 값이 없는 클래스끼리). 소켓 계열은 서로 다른 값이라 각자만 본다."""
    hex_scope = BASE.dedupe_class_codes("HexBolt")
    assert {"HexBolt", "HexFlangeBolt", "WingBolt"} <= set(hex_scope)
    assert not {"SocketHeadBolt", "ButtonHeadBolt", "CountersunkHeadBolt"} & set(hex_scope)
    for code in ("SocketHeadBolt", "ButtonHeadBolt", "CountersunkHeadBolt"):
        assert BASE.dedupe_class_codes(code) == [code]


def test_null_key_value_leaves_the_denominator_and_caps(ctx: RegistryContext) -> None:
    out = run(ctx, values(surfaceTreatment=nv("surfaceTreatment", None)))
    top = out["duplicates"][0]
    assert ranked(out)[0] == ("P-00000000001", "suspected", 1.0, True)
    assert top["matched"]["surfaceTreatment"] is None
    assert issue_codes(out) == []


def test_ambiguous_value_matches_a_candidate_and_caps(ctx: RegistryContext) -> None:
    out = run(ctx, values(material=nv("material", None, candidates=["SUS304", "SUS316"], raw="STS")))
    assert ranked(out)[0] == ("P-00000000001", "suspected", 1.0, True)
    assert out["duplicates"][0]["matched"]["material"] is True


def test_inferred_value_caps(ctx: RegistryContext) -> None:
    inferred = {"stage": "normalize", "level": "warning", "prop_key": "threadSize", "code": "inferred", "message": "",
                "data": None}
    out = run(ctx, values(), issues_by_stage={"normalize": [inferred]})
    assert ranked(out)[0] == ("P-00000000001", "suspected", 1.0, True)


def test_missing_blocking_value_scans_the_whole_family(ctx: RegistryContext) -> None:
    out = run(ctx, values(threadSize=nv("threadSize", None), length=nv("length", 40.0), material=nv("material", "SCM435"),
                          surfaceTreatment=nv("surfaceTreatment", "Plain"), pitch=nv("pitch", 1.5),
                          strengthGrade=nv("strengthGrade", "10.9")))
    assert ranked(out)[0] == ("P-00000000002", "suspected", 1.0, True)  # 블로킹 없이 M10 품목도 찾는다


def test_low_scores_are_dropped(ctx: RegistryContext) -> None:
    out = run(ctx, values(length=nv("length", 400.0), material=nv("material", "SCM435"),
                          surfaceTreatment=nv("surfaceTreatment", "Plain")))
    assert out["duplicates"] == []


@pytest.mark.parametrize(("doc_pitch", "part_pitch", "expected"), [
    (1.25, 1.25, ("confirmed", 1.0, False)),
    (1.25, 1.5, ("suspected", 5 / 6, False)),   # 피치가 다르면 충돌로 점수가 깎인다(핵심 속성 6개 중 1개)
    (None, 1.25, ("suspected", 1.0, True)),   # 문서 쪽이 비었다: 모르니 확정하지 않는다
    (1.25, None, ("suspected", 1.0, True)),   # 기존 품번 쪽이 비었다: 피치를 비교하지 못했으니 확정하지 않는다(KAN-112)
    (None, None, ("suspected", 1.0, True)),
])
def test_a_key_value_missing_on_either_side_is_never_confirmed(ctx: RegistryContext, doc_pitch: float | None,
                                                               part_pitch: float | None,
                                                               expected: tuple[str, float, bool]) -> None:
    """빈 쪽의 속성은 비교에서 빠져 나머지만 같아도 점수가 1.0이다. 문서 쪽이든 기존 품번 쪽이든 비었으면 최대 suspected."""
    part = {"part_no": "P-OLD", "class_code": "HexBolt", "values": {**B10234, "pitch": part_pitch}}
    doc = values(pitch=nv("pitch", doc_pitch)) if doc_pitch is not None else {**values(), "pitch": nv("pitch", None)}
    assert ctx.settings is not None
    [found] = score_candidates(BASE, "HexBolt", doc, [part], cfg=ctx.settings.dedupe,
                               decimal_places=ctx.settings.normalize.decimal_places)
    assert (found["verdict"], found["score"], found["capped"]) == expected


@pytest.mark.parametrize(("doc_class", "part_class", "expected"), [
    ("HexBolt", "HexBolt", ("confirmed", 1.0)),
    ("HexBolt", "HexFlangeBolt", ("suspected", 1.0)),   # 같은 계열의 형제: 값이 같아도 다른 종류다(KAN-115)
    ("FlatWasher", "SpringWasher", ("suspected", 1.0)),
])
def test_a_candidate_of_another_class_is_never_confirmed(ctx: RegistryContext, doc_class: str, part_class: str,
                                                         expected: tuple[str, float]) -> None:
    """클래스는 핵심 속성이 아니라 점수에 들지 않는다. 형제 클래스 후보는 핵심 값이 모두 같아도 최대 suspected이고,
    값이 불완전한 것이 아니므로 capped는 아니고, 화면에 사유를 보이도록 class_capped다."""
    keys = [kp["prop_key"] for kp in BASE.key_properties(doc_class)]
    same = {"threadSize": "M8", "length": 30.0, "material": "SUS304", "surfaceTreatment": "ZincPlated", "pitch": 1.25,
            "strengthGrade": "A2-70", "innerDiameter": 8.4, "outerDiameter": 16.0, "thickness": 1.6}
    doc = {k: nv(k, same[k]) for k in keys}
    part = {"part_no": "P-OLD", "class_code": part_class, "values": {k: same[k] for k in keys}}
    assert ctx.settings is not None
    [found] = score_candidates(BASE, doc_class, doc, [part], cfg=ctx.settings.dedupe,
                               decimal_places=ctx.settings.normalize.decimal_places)
    assert (found["verdict"], found["score"], found["capped"]) == (*expected, False)
    assert found["class_capped"] is (doc_class != part_class)



@pytest.mark.parametrize(("class_code", "doc_grade", "part_grade", "expected"), [
    ("HexBolt", "8.8", "8.8", ("confirmed", 1.0, False)),
    ("HexBolt", "8.8", "10.9", ("suspected", 5 / 6, False)),   # 강도 등급만 다르면 다른 부품이다
    ("HexNut", "8", "10", ("suspected", 0.8, False)),          # 너트도 같다(핵심 속성 5개 중 1개)
])
def test_a_different_strength_grade_is_never_confirmed(ctx: RegistryContext, class_code: str, doc_grade: str,
                                                       part_grade: str, expected: tuple[str, float, bool]) -> None:
    """강도 등급은 볼트·너트의 핵심 속성이다(KAN-131). 나머지가 모두 같아도 등급이 다르면 확정 중복이 아니고 비교표에 차이가 보인다."""
    same = {k: v for k, v in {"threadSize": "M8", "length": 30.0, "material": "SCM435", "surfaceTreatment": "Plain",
                              "pitch": 1.25}.items() if k in {kp["prop_key"] for kp in BASE.key_properties(class_code)}}
    doc = {**{k: nv(k, v) for k, v in same.items()}, "strengthGrade": nv("strengthGrade", doc_grade)}
    part = {"part_no": "P-OLD", "class_code": class_code, "values": {**same, "strengthGrade": part_grade}}
    assert ctx.settings is not None
    [found] = score_candidates(BASE, class_code, doc, [part], cfg=ctx.settings.dedupe,
                               decimal_places=ctx.settings.normalize.decimal_places)
    assert (found["verdict"], found["score"], found["capped"]) == expected
    assert found["conflicts"] == ({} if doc_grade == part_grade else
                                  {"strengthGrade": {"doc": doc_grade, "part": part_grade}})


@pytest.mark.parametrize("class_code", ["WingBolt", "WingNut"])
def test_wing_parts_without_a_grade_are_suspected_not_confirmed(ctx: RegistryContext, class_code: str) -> None:
    """나비볼트·나비너트는 강도 등급을 보통 적지 않는다(필수 아님). 볼트·너트 계열의 핵심 속성을 그대로 물려받으므로
    등급이 비면 나머지가 같아도 최대 suspected다. 등록은 막지 않고 사람이 연결을 판단한다(KAN-131, 손조임 계열을 나누지 않음)."""
    keys = {kp["prop_key"] for kp in BASE.key_properties(class_code)}
    assert "strengthGrade" in keys and BASE.family_root(class_code) in ("Bolt", "Nut")
    same = {k: v for k, v in {"threadSize": "M6", "length": 20.0, "material": "SUS304", "surfaceTreatment": "Plain",
                              "pitch": 1.0}.items() if k in keys}
    doc = {**{k: nv(k, v) for k, v in same.items()}, "strengthGrade": nv("strengthGrade", None)}
    part = {"part_no": "P-OLD", "class_code": class_code, "values": same}
    assert ctx.settings is not None
    [found] = score_candidates(BASE, class_code, doc, [part], cfg=ctx.settings.dedupe,
                               decimal_places=ctx.settings.normalize.decimal_places)
    assert (found["verdict"], found["score"], found["capped"]) == ("suspected", 1.0, True)


@pytest.mark.parametrize(("part_inner", "expected", "conflicts"), [
    (8.4, ("confirmed", 1.0), {}),
    (9.0, ("suspected", 5 / 6), {"innerDiameter": {"doc": 8.4, "part": 9.0}}),
])
def test_a_washer_with_another_hole_is_not_confirmed(ctx: RegistryContext, part_inner: float,
                                                     expected: tuple[str, float],
                                                     conflicts: dict[str, Any]) -> None:
    """내경은 와셔 중복 기준이다. 나머지가 같고 구멍만 다른 비표준 와셔(M8에 9.0)는 표준(8.4)에 확정 연결되지 않는다."""
    same = {"threadSize": "M8", "innerDiameter": 8.4, "outerDiameter": 16.0, "thickness": 1.6, "material": "SUS304",
            "surfaceTreatment": "ZincPlated"}
    doc = {k: nv(k, v) for k, v in same.items()}
    part = {"part_no": "P-OLD", "class_code": "FlatWasher", "values": {**same, "innerDiameter": part_inner}}
    assert ctx.settings is not None
    [found] = score_candidates(BASE, "FlatWasher", doc, [part], cfg=ctx.settings.dedupe,
                               decimal_places=ctx.settings.normalize.decimal_places)
    assert (found["verdict"], found["score"]) == expected
    assert found["conflicts"] == conflicts


@pytest.mark.parametrize(("part_tooth", "expected", "conflicts"), [
    ("Internal", ("confirmed", 1.0), {}),
    ("External", ("suspected", 6 / 7), {"toothType": {"doc": "Internal", "part": "External"}}),
])
def test_internal_and_external_tooth_washers_are_not_confirmed(ctx: RegistryContext, part_tooth: str,
                                                               expected: tuple[str, float],
                                                               conflicts: dict[str, Any]) -> None:
    """외치·내치 톱니와셔는 치수가 같아도 다른 부품이다. 톱니와셔는 톱니 종류를 핵심 속성에 더한 자기 계열이라
    톱니 종류만 다르면 확정되지 않고 비교표에 차이가 보인다(KAN-121)."""
    assert BASE.family_root("ToothLockWasher") == "ToothLockWasher"
    same = {"threadSize": "M10", "innerDiameter": 10.5, "outerDiameter": 18.0, "thickness": 0.9, "material": "SS400",
            "surfaceTreatment": "ZincChromate", "toothType": "Internal"}
    doc = {k: nv(k, v) for k, v in same.items()}
    part = {"part_no": "P-OLD", "class_code": "ToothLockWasher", "values": {**same, "toothType": part_tooth}}
    assert ctx.settings is not None
    [found] = score_candidates(BASE, "ToothLockWasher", doc, [part], cfg=ctx.settings.dedupe,
                               decimal_places=ctx.settings.normalize.decimal_places)
    assert (found["verdict"], found["score"]) == expected
    assert found["conflicts"] == conflicts


@pytest.mark.parametrize(("doc", "part", "hit"), [(40, 39.8, True), (50, 49.8, True), (8, 7.8, True),
                                                  (25, 24.8, True), (40, 39.79, False)])
def test_tolerance_boundary_rounds_before_comparing(doc: float, part: float, hit: bool) -> None:
    key_prop = {"prop_key": "length", "tolerance": 0.2, "tolerance_type": "absolute"}
    assert same_value(doc, part, key_prop, 2) is hit


@pytest.mark.parametrize(("doc", "part", "hit"), [(11.76, 11.2, True), (1.47, 1.4, True), (19.32, 18.4, True),
                                                  (11.77, 11.2, False)])
def test_relative_tolerance_boundary_is_exact(doc: float, part: float, hit: bool) -> None:
    """차이가 정확히 상대 허용오차(0.05 × 11.2 = 0.56)이면 일치. float 곱(0.5599…)으로 경계가 빠지지 않는다."""
    key_prop = {"prop_key": "widthAcrossFlats", "tolerance": 0.05, "tolerance_type": "relative"}
    assert same_value(doc, part, key_prop, 2) is hit


def test_tolerance_comes_from_the_ontology(ctx: RegistryContext, tmp_path: Path) -> None:
    spec04 = values(length=nv("length", 24.89), material=nv("material", "SUS304"))
    out = run(ctx, spec04, class_code="HexFlangeBolt")
    assert ranked(out)[0] == ("P-00000000003", "confirmed", 1.0, False)

    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "classes.yaml", lambda d: next(kp for kp in d["classes"]["Bolt"]["key_properties"]
                                                   if kp["prop"] == "length").__setitem__("tolerance", 0.05))
    set_version(src, "0.3.9")
    tight = dataclasses.replace(ctx, ontology=FakeOntologySource(current="0.3.9", versions={"0.3.9": compile_dir(src)}))
    out = run(tight, spec04, class_code="HexFlangeBolt")
    assert [d["part_no"] for d in out["duplicates"] if d["verdict"] == "confirmed"] == []
    assert ("P-00000000003", "suspected", 5 / 6, False) in ranked(out)  # 핵심 속성 6개 중 길이만 다름


# ---------------------------------------------------------------------------- 협력사 품번


def doc_spn(value: str) -> dict[str, Any]:
    return {"value": value, "raw_text": f"Supplier P/N: {value}", "block_id": "b1", "confidence": 1.0}


def test_document_supplier_part_no_is_confirmed_with_source(ctx: RegistryContext) -> None:
    out = run(ctx, values(length=nv("length", 25.0)), supplier="SupplierB", doc_supplier_part_no=doc_spn("HB-0830"))
    assert ranked(out) == [("P-00000000001", "confirmed", 1.0, False)]
    top = out["duplicates"][0]
    assert top["via"] == "supplier_part_no" and top["supplier_part_source"] == "document"
    assert top["conflicts"] == {"length": {"doc": 25.0, "part": 30}}  # 비교표는 그대로 보인다
    assert issue_codes(out) == ["duplicate_confirmed"]


def test_input_supplier_part_no_uses_the_comparison_key(ctx: RegistryContext) -> None:
    out = run(ctx, values(), supplier="SupplierB", supplier_part_no="hb 0830")
    assert out["duplicates"][0]["supplier_part_source"] == "input"


def test_input_wins_over_a_different_document_value(ctx: RegistryContext) -> None:
    out = run(ctx, values(), supplier="SupplierB", supplier_part_no="HB-0830", doc_supplier_part_no=doc_spn("ZZ-9999"))
    assert out["duplicates"][0]["supplier_part_source"] == "input"
    assert issue_codes(out) == ["supplier_part_mismatch", "duplicate_confirmed"]


def test_without_supplier_the_supplier_part_no_is_not_looked_up(ctx: RegistryContext) -> None:
    out = run(ctx, values(length=nv("length", 40.0)), doc_supplier_part_no=doc_spn("HB-0830"))
    assert out["duplicates"] and all(d["via"] == "key_props" for d in out["duplicates"])
    assert issue_codes(out) == ["supplier_unknown"]


def test_unknown_supplier_part_no_falls_back_to_key_props(ctx: RegistryContext) -> None:
    out = run(ctx, values(), supplier="SupplierA", supplier_part_no="NOPE-1")
    assert ranked(out)[0] == ("P-00000000001", "confirmed", 1.0, False) and out["duplicates"][0]["via"] == "key_props"


def test_memory_repo_reads_the_seed() -> None:
    repo = InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format())
    assert repo.find_by_supplier_part("SupplierB", "hb0830") == "P-00000000001"
    assert [p["part_no"] for p in repo.find_candidates(["HexBolt"], "Bolt|threadSize=M8")] == ["P-00000000001"]


# ---------------------------------------------------------------------------- 조회 범위(CR-004 D22)


def test_dedupe_scope_cases() -> None:
    from registry.similarity import DedupeScope, dedupe_scope

    legacy = no_fixed(BASE)
    family = legacy.dedupe_class_codes("HexBolt")  # 고정 값이 없으면 계열 전체(자신 먼저)
    assert set(family) == set(legacy.descendants("Bolt")) and family[0] == "HexBolt"
    assert dedupe_scope(legacy, "HexBolt", values()) == DedupeScope("Bolt", "Bolt|threadSize=M8", family)
    assert dedupe_scope(legacy, "HexBolt", values(threadSize=nv("threadSize", None))) == DedupeScope("Bolt", None, family)
    real = BASE.dedupe_class_codes("HexBolt")  # 0.20.0: 소켓·버튼·접시 머리 볼트는 머리 모양이 달라 범위에서 빠진다
    assert dedupe_scope(BASE, "HexBolt", values()) == DedupeScope("Bolt", "Bolt|threadSize=M8", real)
    assert set(real) == set(legacy.descendants("Bolt")) - {"SocketHeadBolt", "ButtonHeadBolt", "CountersunkHeadBolt"}
    assert dedupe_scope(BASE, None, values()) is None  # 클래스 없음
    assert dedupe_scope(BASE, "NoSuchClass", values()) is None  # family_root 없음


def test_dedupe_node_queries_with_the_shared_scope(ctx: RegistryContext) -> None:
    """dedupe 노드는 dedupe_scope로 find_candidates 인자를 만든다(service·register와 같은 범위)."""
    from registry.similarity import dedupe_scope

    assert isinstance(ctx.products, InMemoryProductRepo)
    seen: list[tuple[list[str], str | None]] = []
    real = ctx.products.find_candidates

    def spy(class_codes: list[str], blocking_key: str | None) -> list[dict[str, Any]]:
        seen.append((list(class_codes), blocking_key))
        return real(class_codes, blocking_key)

    products = ctx.products
    products.find_candidates = spy  # type: ignore[method-assign]
    legacy = no_fixed(BASE)
    for normalized in (values(), values(threadSize=nv("threadSize", None))):
        seen.clear()
        run(no_fixed_ctx(ctx), normalized)
        found = dedupe_scope(legacy, "HexBolt", normalized)
        assert found is not None and len(seen) == 1 and seen[0][1] == found.blocking_key
        assert seen[0][0] == found.class_codes and set(seen[0][0]) == set(legacy.descendants(found.family_root))


@pytest.mark.parametrize("blank", ["-", "/", ".", " "])
def test_separator_only_supplier_part_no_is_treated_as_absent(ctx: RegistryContext, blank: str) -> None:
    """비교 키가 빈 협력사 품번은 협력사 품번이 없는 것과 같다(협력사 없음·불일치 이슈도 없다)."""
    out = run(ctx, values(), supplier_part_no=blank)
    assert issue_codes(out) == ["duplicate_confirmed"] and out["duplicates"][0]["via"] == "key_props"
    out = run(ctx, values(), supplier="SupplierB", supplier_part_no="HB-0830", doc_supplier_part_no=doc_spn(blank))
    assert issue_codes(out) == ["duplicate_confirmed"] and out["duplicates"][0]["via"] == "supplier_part_no"
