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
from registry.similarity import same_value
from registry.state import PropValue
from registry.stores.memory_product_repo import InMemoryProductRepo
from tests.conftest import part_no_format
from tests.ontology_util import BASE, FakeOntologySource, compile_dir, copy_fixture, edit_yaml, set_version

SEED_DIR = PROJECT_ROOT / "data" / "seed"
B10234 = {"threadSize": "M8", "length": 30, "material": "SUS304", "surfaceTreatment": "ZincPlated"}


def nv(key: str, value: Any, *, candidates: list[str] | None = None, raw: str | None = None) -> PropValue:
    return {"prop_key": key, "value": value, "unit": "mm" if isinstance(value, float) else None,
            "raw_value": raw if raw is not None else (None if value is None else str(value)), "raw_unit": None,
            "candidates": candidates, "presence": "stated" if value is not None or candidates or raw else "not_found",
            "evidence": {"raw_text": None, "block_id": None, "methods": ["llm", "code"], "confidence": 0.9,
                         "trace_id": None, "note": None}}


def values(**overrides: PropValue | None) -> dict[str, PropValue]:
    base = {"threadSize": nv("threadSize", "M8"), "length": nv("length", 30.0), "material": nv("material", "SUS304"),
            "surfaceTreatment": nv("surfaceTreatment", "ZincPlated"), "strengthGrade": nv("strengthGrade", "A2-70")}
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


def supplier_unknown_on(ctx: RegistryContext) -> RegistryContext:
    """supplier_unknown을 내는 설정(협력사를 쓸 때의 동작). 운영 기본값은 끔이다(KAN-105)"""
    assert ctx.settings is not None
    dedupe_cfg = ctx.settings.dedupe.model_copy(update={"report_supplier_unknown": True})
    return dataclasses.replace(ctx, settings=ctx.settings.model_copy(update={"dedupe": dedupe_cfg}))


def test_exact_key_props_are_confirmed_with_seed_part_values(ctx: RegistryContext) -> None:
    out = run(ctx, values())
    assert ranked(out)[0] == ("P-00000000001", "confirmed", 1.0, False)
    top = out["duplicates"][0]
    assert top["part_values"] == B10234 and top["via"] == "key_props" and top["conflicts"] == {}
    assert issue_codes(out) == ["duplicate_confirmed"]


def test_sibling_class_parts_are_candidates(ctx: RegistryContext) -> None:
    out = run(ctx, values())
    flange = next(d for d in out["duplicates"] if d["part_no"] == "P-00000000003")
    assert flange["class_code"] == "HexFlangeBolt" and flange["score"] == 0.75
    assert flange["matched"]["length"] is False and flange["conflicts"]["length"] == {"doc": 30.0, "part": 25}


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
                          surfaceTreatment=nv("surfaceTreatment", "Plain")))
    assert ranked(out)[0] == ("P-00000000002", "suspected", 1.0, True)  # 블로킹 없이 M10 품목도 찾는다


def test_low_scores_are_dropped(ctx: RegistryContext) -> None:
    out = run(ctx, values(length=nv("length", 400.0), material=nv("material", "SCM435"),
                          surfaceTreatment=nv("surfaceTreatment", "Plain")))
    assert out["duplicates"] == []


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
    assert ("P-00000000003", "suspected", 0.75, False) in ranked(out)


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
    out = run(supplier_unknown_on(ctx), values(length=nv("length", 40.0)), doc_supplier_part_no=doc_spn("HB-0830"))
    assert out["duplicates"] and all(d["via"] == "key_props" for d in out["duplicates"])
    assert issue_codes(out) == ["supplier_unknown"]


def test_without_supplier_and_report_off_there_is_no_supplier_unknown(ctx: RegistryContext) -> None:
    """협력사를 쓰지 않는 동안(report_supplier_unknown=false, KAN-105)은 이슈 없이 협력사 품번 조회만 하지 않는다"""
    assert ctx.settings is not None and not ctx.settings.dedupe.report_supplier_unknown  # settings.yaml 기본값
    out = run(ctx, values(length=nv("length", 40.0)), doc_supplier_part_no=doc_spn("HB-0830"))
    assert out["duplicates"] and all(d["via"] == "key_props" for d in out["duplicates"])
    assert issue_codes(out) == []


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

    assert dedupe_scope(BASE, "HexBolt", values()) == DedupeScope("Bolt", "Bolt|threadSize=M8")
    assert dedupe_scope(BASE, "HexBolt", values(threadSize=nv("threadSize", None))) == DedupeScope("Bolt", None)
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
    for normalized in (values(), values(threadSize=nv("threadSize", None))):
        seen.clear()
        run(ctx, normalized)
        found = dedupe_scope(BASE, "HexBolt", normalized)
        assert found is not None and seen == [(BASE.descendants(found.family_root), found.blocking_key)]


@pytest.mark.parametrize("blank", ["-", "/", ".", " "])
def test_separator_only_supplier_part_no_is_treated_as_absent(ctx: RegistryContext, blank: str) -> None:
    """비교 키가 빈 협력사 품번은 협력사 품번이 없는 것과 같다(협력사 없음·불일치 이슈도 없다)."""
    out = run(ctx, values(), supplier_part_no=blank)
    assert issue_codes(out) == ["duplicate_confirmed"] and out["duplicates"][0]["via"] == "key_props"
    out = run(ctx, values(), supplier="SupplierB", supplier_part_no="HB-0830", doc_supplier_part_no=doc_spn(blank))
    assert issue_codes(out) == ["duplicate_confirmed"] and out["duplicates"][0]["via"] == "supplier_part_no"
