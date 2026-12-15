"""저장형 관계(협력사 SUPPLIES)와 개체(Supplier): 원본 읽기·검사·컴파일, 해시 호환, diff, 그래프 행, 스키마 뷰. Neo4j 없이.

저장형 관계는 정의만 온톨로지에 둔다. 협력사 인스턴스와 단가는 제품 데이터라 여기서 다루지 않는다(sync 통합 테스트는
tests/integration/test_ontology_sync_stored_relation.py).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, get_args

import pytest

from registry.api.ontology_views import schema_view
from registry.config import PROJECT_ROOT, Settings
from registry.contracts import OntologySchemaView, SchemaRelationKind
from registry.ontology import compiled as compiled_module
from registry.ontology.compare import SECTION_ORDER, compare, section_counts
from registry.ontology.compile import CompileError, compile_ontology, compile_source
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import diff_compiled
from registry.ontology.loader import graph_rows
from registry.ontology.naming import name_problem
from registry.ontology.spec import SourceError, read_source
from registry.proposals.check import source_of
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml

# 저장형 관계를 더하기 전(0.15.0)의 내용 해시. 옛 원본을 새 컴파일러로 컴파일해도 같아야 한다(옛 스냅샷 무결성)
OLD_HASH = "sha256:ccec59b5c9cf7efed171eef6656b5af5613b9aac7a1fb39c4f2b1877f32a7423"
CURRENCY_CODES = ("KRW", "USD", "EUR", "JPY", "CNY")


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


def _filter_lines(path: Path, drop: Callable[[str], bool]) -> None:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(line for line in lines if not drop(line)), encoding="utf-8")


def _strip_supplier_price(src: Path) -> Path:
    """협력사·단가를 더하기 전의 원본으로 되돌린다(entities·SUPPLIES·unitPrice·currency·통화 개념과 표기를 뺀다)."""
    (src / "entities.yaml").unlink()
    edit_yaml(src / "relations.yaml", lambda d: d["relations"].pop("SUPPLIES"))
    edit_yaml(src / "properties.yaml", lambda d: [d["properties"].pop(k) for k in ("unitPrice", "currency")])
    _filter_lines(src / "vocab" / "concepts.csv", lambda line: line.startswith("currency,"))
    _filter_lines(src / "vocab" / "terms.csv",
                  lambda line: line.startswith(("property,unitPrice,", "property,currency,"))
                  or any(line.startswith(f"concept,{code},") for code in CURRENCY_CODES))
    return src


def _errors(src: Path) -> str:
    with pytest.raises(CompileError) as exc:
        compile_dir(src)
    return "\n".join(exc.value.errors)


def _supplies(data: Any) -> dict[str, Any]:
    return data["relations"]["SUPPLIES"]


# ---------------------------------------------------------------- 실제 원본


def test_real_ontology_has_stored_supplies(settings: Settings) -> None:
    compiled = compile_ontology(PROJECT_ROOT / "ontology", issue_levels=settings.issue_levels)
    supplies = compiled.relations["SUPPLIES"]
    assert supplies.kind == "stored" and not supplies.symmetric
    assert [(p.from_class, p.to_class, p.match, p.prefer) for p in supplies.pairs] == [("Supplier", "MechanicalPart", [], [])]
    assert supplies.attributes["unitPrice"].required and supplies.attributes["unitPrice"].min_exclusive == 0
    assert supplies.attributes["currency"].required and supplies.attributes["currency"].min_exclusive is None
    assert compiled.properties["unitPrice"].datatype == "decimal" and compiled.properties["unitPrice"].canonical_unit is None
    assert compiled.properties["currency"].scheme == "currency"
    assert {k for k, c in compiled.concepts.items() if c.scheme == "currency"} == set(CURRENCY_CODES)
    assert compiled.warnings == []  # unitPrice·currency가 관계의 속성으로 쓰여 W1이 없다
    assert compiled.relations["matesWith"].kind == "computed"


def test_price_is_not_a_part_property() -> None:
    """가격은 부품 속성이 아니다(중복 판정·:Part에 넣지 않는다). 어느 클래스의 유효 속성에도 없다."""
    assert not any(p in cls.properties for cls in BASE.classes.values() for p in ("unitPrice", "currency"))


def test_currency_terms_resolve_to_one_concept() -> None:
    for text, code in (("원", "KRW"), ("Won", "KRW"), ("달러", "USD"), ("US dollar", "USD"), ("유로", "EUR"), ("엔화", "JPY"),
                       ("위안", "CNY"), ("rmb", "CNY"), ("KRW", "KRW")):
        assert BASE.resolve_term("currency", text) == {"code": code, "candidates": [], "ambiguous": False}, text
    assert BASE.resolve_term("currency", "페소")["code"] is None


# ---------------------------------------------------------------- 개체는 클래스가 아니다


def test_supplier_is_an_entity_not_a_class() -> None:
    assert set(BASE.entities) == {"Supplier"} and BASE.entities["Supplier"].label["ko"] == "협력사"
    assert "Supplier" not in BASE.classes
    assert "Supplier" not in {c["class_code"] for c in BASE.leaf_classes()}
    assert BASE.class_info("Supplier") is None and not BASE.is_leaf("Supplier")
    assert "supplier" not in BASE.class_terms() and "협력사" not in BASE.class_terms()


def test_entity_does_not_enter_lint_family_rules(src: Path) -> None:
    """리프의 family_root(L1)·계열 루트의 핵심 속성(L6)은 클래스에만 적용된다. 개체는 이를 요구받지 않는다."""
    compiled = compile_dir(src)
    assert compiled.warnings == []
    assert "Supplier" not in compiled.classes


def test_entity_with_class_code_is_error(src: Path) -> None:
    edit_yaml(src / "entities.yaml", lambda d: d["entities"].__setitem__("Bolt", d["entities"].pop("Supplier")))
    assert "같은 코드의 클래스가 있다" in _errors(src)


def test_entity_name_follows_pascal_case(src: Path) -> None:
    edit_yaml(src / "entities.yaml", lambda d: d["entities"].__setitem__("supplier", d["entities"].pop("Supplier")))
    edit_yaml(src / "relations.yaml", _set_pair(**{"from": "supplier"}))  # 참조 오류에 가려지지 않게 관계도 따라 바꾼다
    assert "[L2] Entity:supplier" in _errors(src)


# ---------------------------------------------------------------- 저장형 관계 컴파일 오류


def _set_pair(**changes: Any) -> Callable[[Any], None]:
    return lambda d: _supplies(d)["pairs"][0].update(changes)


def _set_attr(name: str, spec: dict[str, Any]) -> Callable[[Any], None]:
    return lambda d: _supplies(d)["attributes"].__setitem__(name, spec)


def _rename(old: str, new: str) -> Callable[[Any], None]:
    return lambda d: d["relations"].__setitem__(new, d["relations"].pop(old))


CASES: list[tuple[str, Callable[[Any], None], str]] = [
    ("to_class_missing", _set_pair(to="Screw"), "'Screw'"),
    ("from_is_not_entity", _set_pair(**{"from": "Bolt"}), "from 'Bolt'은(는) 개체(entities)가 아니다"),
    ("from_missing", _set_pair(**{"from": "Vendor"}), "from 'Vendor'은(는) 개체(entities)가 아니다"),
    ("to_is_entity", _set_pair(to="Supplier"), "to 'Supplier'은(는) 부품 클래스가 없다"),
    ("attribute_property_missing", _set_attr("price", {"required": True}), "속성 'price'이(가) properties에 없다"),
    ("bound_on_concept", _set_attr("currency", {"required": True, "min_exclusive": 0}), "decimal 속성만 된다(concept)"),
    ("min_and_min_exclusive", _set_attr("unitPrice", {"min": 0, "min_exclusive": 0}), "함께 쓰지 않는다"),
    ("empty_range_exclusive", _set_attr("unitPrice", {"min_exclusive": 5, "max": 5}), "가능한 값이 없다"),
    ("empty_range", _set_attr("unitPrice", {"min": 9, "max": 5}), "가능한 값이 없다"),
    ("stored_with_match", _set_pair(match=["threadSize"]), "저장형 관계는 match·prefer를 쓰지 않는다"),
    ("stored_without_attributes", lambda d: _supplies(d).__setitem__("attributes", {}), "속성이 하나 이상 있어야 한다"),
    ("stored_symmetric", lambda d: _supplies(d).__setitem__("symmetric", True), "symmetric을 쓰지 않는다"),
    ("duplicate_pair", lambda d: _supplies(d)["pairs"].append(dict(_supplies(d)["pairs"][0])), "같은 from·to 쌍이 두 번"),
    ("stored_name_camel_case", _rename("SUPPLIES", "supplies"), "stored 관계 이름은 UPPER_SNAKE다"),
    ("computed_name_upper_snake", _rename("matesWith", "MATES_WITH"), "computed 관계 이름은 camelCase다"),
    ("computed_with_attributes",
     lambda d: d["relations"]["matesWith"].__setitem__("attributes", {"unitPrice": {"required": True}}),
     "속성은 저장형(stored) 관계만 갖는다"),
    ("computed_without_match", lambda d: d["relations"]["matesWith"]["pairs"][0].__setitem__("match", []),
     "계산형 관계는 match(성립 조건)가 하나 이상 필요하다"),
]


@pytest.mark.parametrize(("change", "message"), [pytest.param(c, m, id=i) for i, c, m in CASES])
def test_stored_relation_errors(src: Path, change: Callable[[Any], None], message: str) -> None:
    edit_yaml(src / "relations.yaml", change)
    assert message in _errors(src)


def test_unknown_kind_is_source_error(src: Path) -> None:
    edit_yaml(src / "relations.yaml", lambda d: _supplies(d).__setitem__("kind", "virtual"))
    with pytest.raises(SourceError, match="kind"):
        read_source(src)


def test_currency_scheme_missing_is_error(src: Path) -> None:
    """currency 속성의 체계가 concepts.csv에 없으면 컴파일 오류다."""
    _filter_lines(src / "vocab" / "concepts.csv", lambda line: line.startswith("currency,"))
    _filter_lines(src / "vocab" / "terms.csv", lambda line: any(line.startswith(f"concept,{c},") for c in CURRENCY_CODES))
    assert "properties.currency: 개념 체계 'currency'이(가) concepts.csv에 없다" in _errors(src)


def test_unit_price_must_be_positive_is_recorded_as_exclusive_bound(src: Path) -> None:
    """양수는 min_exclusive: 0이다(0은 양수가 아니다). 스냅샷에서 그대로 읽을 수 있고, 0 이하로 완화하려면 원본을 고쳐야 한다."""
    attr = BASE.stored_relation_attributes("SUPPLIES")
    price = next(a for a in attr if a["prop_key"] == "unitPrice")
    assert price["min_exclusive"] == 0 and price["min"] is None and price["required"]
    edit_yaml(src / "relations.yaml", lambda d: _supplies(d)["attributes"]["unitPrice"].pop("min_exclusive"))
    relaxed = compile_dir(src).stored_relation_attributes("SUPPLIES")
    assert next(a for a in relaxed if a["prop_key"] == "unitPrice")["min_exclusive"] is None


def test_unused_relation_attribute_properties_warn_without_the_relation(src: Path) -> None:
    """관계의 속성도 '사용'으로 센다. 관계를 빼면 unitPrice·currency가 W1(쓰이지 않는 속성)이 된다."""
    edit_yaml(src / "relations.yaml", lambda d: d["relations"].pop("SUPPLIES"))
    warnings = compile_dir(src).warnings
    assert "[W1] Property:unitPrice: 어느 리프의 유효 속성도 아니고 관계의 속성도 아니다" in warnings
    assert any(w.startswith("[W1] Property:currency:") for w in warnings)


# ---------------------------------------------------------------- 상속·계산형 관계와의 분리


def test_stored_relation_leaves_inherit_from_to_class() -> None:
    """to에 상위 클래스(MechanicalPart)를 적으면 모든 리프가 물려받는다(계산형과 같은 상속)."""
    leaves = BASE.stored_relation_leaves("SUPPLIES")
    assert leaves == sorted(c for c, cls in BASE.classes.items() if cls.leaf) and "HexBolt" in leaves
    assert BASE.stored_relation_leaves("matesWith") == [] and BASE.stored_relation_leaves("nope") == []


def test_stored_to_narrower_class_limits_leaves(src: Path) -> None:
    edit_yaml(src / "relations.yaml", _set_pair(to="Nut"))
    assert compile_dir(src).stored_relation_leaves("SUPPLIES") == ["HexFlangeNut", "HexNut", "WingNut"]


def test_computed_relation_logic_skips_stored() -> None:
    assert BASE.relation_rule("SUPPLIES", "HexBolt", "HexNut") is None
    assert BASE.related_classes("SUPPLIES", "HexBolt") == []
    assert BASE.relation_match("SUPPLIES", "HexBolt", {}, "HexNut", {}) is None
    assert BASE.related_classes("matesWith", "HexBolt")  # 계산형은 그대로다


def test_stored_relation_attributes_carry_property_specs() -> None:
    attrs = {a["prop_key"]: a for a in BASE.stored_relation_attributes("SUPPLIES")}
    assert list(attrs) == ["currency", "unitPrice"]
    assert attrs["currency"]["datatype"] == "concept" and attrs["currency"]["scheme"] == "currency"
    assert {a["code"] for a in attrs["currency"]["allowed"]} == set(CURRENCY_CODES)
    assert attrs["unitPrice"]["datatype"] == "decimal" and attrs["unitPrice"]["allowed"] == []


# ---------------------------------------------------------------- 해시 호환·JSON 왕복


def test_old_source_keeps_its_hash_and_json_shape(tmp_path: Path, src: Path) -> None:
    """저장형 관계·개체가 없는 옛 원본은 새 컴파일러로도 같은 해시이고, 새 필드 없이 저장된다(옛 스냅샷 무결성)."""
    old = compile_dir(_strip_supplier_price(src))
    assert old.hash == OLD_HASH
    content = old.content()
    assert "entities" not in content
    assert all(set(r) == {"label", "definition", "symmetric", "terms", "pairs"} for r in content["relations"].values())
    stored = json.loads(old.to_json())
    assert "entities" not in stored
    assert all("kind" not in r and "attributes" not in r for r in stored["relations"].values())
    assert CompiledOntology.from_json(old.to_json()) == old


def test_new_content_changes_hash_and_round_trips() -> None:
    assert BASE.hash != OLD_HASH
    stored = json.loads(BASE.to_json())
    assert stored["relations"]["SUPPLIES"]["kind"] == "stored" and "attributes" in stored["relations"]["SUPPLIES"]
    assert "kind" not in stored["relations"]["matesWith"]  # 계산형은 기본값이라 뺀다
    assert stored["entities"] == {"Supplier": BASE.entities["Supplier"].model_dump()}
    again = CompiledOntology.from_json(BASE.to_json())
    assert again == BASE and again.hash == BASE.hash
    assert compile_source(read_source(PROJECT_ROOT / "tests" / "fixtures" / "ontology"), issue_levels=set()).hash == BASE.hash


def test_hash_ignores_attribute_order_but_not_values(src: Path) -> None:
    edit_yaml(src / "relations.yaml", lambda d: _supplies(d).__setitem__(
        "attributes", dict(reversed(list(_supplies(d)["attributes"].items())))))
    assert compile_dir(src).hash == BASE.hash
    edit_yaml(src / "relations.yaml", lambda d: _supplies(d)["attributes"]["unitPrice"].__setitem__("min_exclusive", 1))
    assert compile_dir(src).hash != BASE.hash


def test_source_of_restores_stored_relation_and_entity() -> None:
    """제안 검사가 스냅샷에서 되살린 원본을 다시 컴파일해도 같은 해시다."""
    restored = source_of(BASE)
    assert set(restored.entities) == {"Supplier"} and restored.relations["SUPPLIES"].kind == "stored"
    assert restored.relations["SUPPLIES"].attributes["unitPrice"].min_exclusive == 0
    assert compile_source(restored, issue_levels=set()).hash == BASE.hash


def test_compiled_relation_kind_matches_contract() -> None:
    assert get_args(SchemaRelationKind) == get_args(compiled_module.RelationKind)


# ---------------------------------------------------------------- diff


def test_diff_reports_added_relation_entity_and_property(tmp_path: Path, src: Path) -> None:
    old = compile_dir(_strip_supplier_price(src))
    diff = diff_compiled(old, BASE)
    added = {(c.section, c.code) for c in diff.changes if c.kind == "added" and c.field is None}
    assert {("relation", "SUPPLIES"), ("entity", "Supplier"), ("property", "unitPrice"), ("property", "currency"),
            ("concept", "KRW")} <= added
    assert diff.level == "minor"
    relation = next(c for c in diff.changes if c.section == "relation")
    assert (relation.target, relation.level) == ("Relation:SUPPLIES", "minor")
    assert next(c for c in diff.changes if c.section == "entity").target == "Entity:Supplier"
    counts = {s: (a, r, c) for s, a, r, c in section_counts(diff.changes)}
    assert counts["relation"] == (1, 0, 0) and counts["entity"] == (1, 0, 0)


def test_diff_removing_relation_or_entity_requires_major(src: Path) -> None:
    old = compile_dir(_strip_supplier_price(src))
    diff = diff_compiled(BASE, old)
    removed = {(c.section, c.code): c.level for c in diff.changes if c.kind == "removed" and c.field is None}
    assert removed[("relation", "SUPPLIES")] == "major" and removed[("entity", "Supplier")] == "major"
    assert diff.level == "major"


def test_diff_relation_field_levels(tmp_path: Path) -> None:
    def levels(change: Callable[[Any], None]) -> dict[str, str]:
        src = copy_fixture(tmp_path / f"ontology{len(list(tmp_path.iterdir()))}")  # 변경마다 기준 원본에서 새로 시작한다
        edit_yaml(src / "relations.yaml", change)
        diff = diff_compiled(BASE, compile_dir(src))
        return {c.field or "": c.level for c in diff.changes if c.section == "relation"}

    assert levels(lambda d: _supplies(d)["label"].__setitem__("ko", "납품")) == {"label": "patch"}
    assert levels(lambda d: _supplies(d)["attributes"]["unitPrice"].__setitem__("min_exclusive", 1)) == {"attributes": "minor"}
    assert levels(lambda d: d["relations"]["matesWith"].__setitem__("symmetric", False)) == {"symmetric": "minor"}


def test_diff_relation_kind_change_requires_major(src: Path) -> None:
    """같은 코드의 관계가 계산형↔저장형으로 바뀌면 기존 값의 뜻이 달라진다."""
    edit_yaml(src / "relations.yaml", lambda d: d["relations"]["matesWith"].__setitem__("kind", "computed"))
    assert diff_compiled(BASE, compile_dir(src)).level == "none"  # 기본값을 명시한 것은 변경이 아니다
    changed = BASE.model_copy(update={"relations": {
        **BASE.relations, "matesWith": BASE.relations["matesWith"].model_copy(update={"kind": "stored"})}})
    kind = next(c for c in diff_compiled(BASE, changed).changes if c.field == "kind")
    assert (kind.level, kind.before, kind.after) == ("major", "computed", "stored")


def test_compare_includes_relation_and_entity_sections(src: Path) -> None:
    old = compile_dir(_strip_supplier_price(src))
    result = compare(old, BASE, max_changes=500)
    sections = {s for s, *_ in result.sections}
    assert {"relation", "entity"} <= sections
    assert [s for s in SECTION_ORDER if s in sections] == [s for s, *_ in result.sections]
    assert result.required_bump == "minor"


# ---------------------------------------------------------------- 그래프 행(sync)


def test_graph_rows_have_relation_rows() -> None:
    rows = graph_rows(BASE)
    assert rows["entities"] == [{"code": "Supplier", "label_ko": "협력사", "label_en": "Supplier",
                                 "definition": BASE.entities["Supplier"].definition}]
    by_code = {r["code"]: r for r in rows["relations"]}
    assert by_code["SUPPLIES"]["kind"] == "stored" and by_code["SUPPLIES"]["symmetric"] is False
    assert by_code["matesWith"]["kind"] == "computed" and by_code["matesWith"]["symmetric"] is True
    assert rows["relation_from_entity"] == [
        {"code": "SUPPLIES", "pair": 0, "target": "Supplier", "match": [], "prefer": []}]
    assert {"code": "SUPPLIES", "pair": 0, "target": "MechanicalPart"} in rows["relation_to"]
    mates_from = [r for r in rows["relation_from_class"] if r["code"] == "matesWith"]
    assert [(r["pair"], r["target"], r["match"]) for r in mates_from] == [
        (0, "Bolt", ["threadSize", "pitch", "threadDirection"]), (1, "Bolt", ["threadSize"])]
    assert [r["target"] for r in rows["relation_to"] if r["code"] == "matesWith"] == ["Nut", "Washer"]
    attrs = {(r["code"], r["prop"]): r["props"] for r in rows["has_attribute"]}
    assert attrs == {("SUPPLIES", "unitPrice"): {"required": True, "min_exclusive": 0.0},
                     ("SUPPLIES", "currency"): {"required": True}}  # None인 범위는 속성으로 쓰지 않는다


def test_graph_rows_do_not_touch_product_labels() -> None:
    """온톨로지 행에는 :Supplier·:SupplierPart·:Part 데이터가 없다(개체 종류는 :Entity 노드다)."""
    rows = graph_rows(BASE)
    assert all(set(r) == {"code", "label_ko", "label_en", "definition"} for r in rows["entities"])
    assert "Supplier" not in {r["code"] for r in rows["classes"]}


# ---------------------------------------------------------------- 이름 규칙


@pytest.mark.parametrize("code", ["SUPPLIES", "MATES_WITH", "matesWith", "supplies"])
def test_relation_names_allowed(code: str) -> None:
    assert name_problem("relation", code) is None


@pytest.mark.parametrize("code", ["Supplies", "SUPPLIES_", "_SUPPLIES", "S", "NULL", "ON", "rel-ation", "Supplies_To"])
def test_relation_names_rejected(code: str) -> None:
    assert name_problem("relation", code) is not None


# ---------------------------------------------------------------- 스키마 뷰


def test_schema_view_exposes_relations_and_entities() -> None:
    view = schema_view(BASE)
    by_code = {r.code: r for r in view.relations}
    assert list(by_code) == ["SUPPLIES", "matesWith"]  # 코드순
    supplies = by_code["SUPPLIES"]
    assert (supplies.kind, supplies.label, supplies.label_en, supplies.symmetric) == ("stored", "공급", "Supplies", False)
    assert [(p.from_class, p.to_class, p.match) for p in supplies.pairs] == [("Supplier", "MechanicalPart", [])]
    assert [(a.prop, a.required, a.min_exclusive, a.min) for a in supplies.attributes] == [
        ("currency", True, None, None), ("unitPrice", True, 0.0, None)]
    assert by_code["matesWith"].kind == "computed" and by_code["matesWith"].attributes == []
    assert [(e.code, e.label, e.label_en) for e in view.entities] == [("Supplier", "협력사", "Supplier")]
    assert "Supplier" not in {c.code for c in view.classes}
    assert OntologySchemaView.model_validate_json(view.model_dump_json()) == view


def test_schema_view_defaults_keep_old_responses_valid() -> None:
    """relations·entities는 기본값이 있어 옛 응답(필드 없음)도 통과한다(contract_version 그대로, 하위 호환)."""
    data = json.loads(schema_view(BASE).model_dump_json())
    data.pop("relations"), data.pop("entities")
    old = OntologySchemaView.model_validate(data)
    assert old.relations == [] and old.entities == []


def test_schema_view_of_old_snapshot_has_computed_relations_only(src: Path) -> None:
    view = schema_view(compile_dir(_strip_supplier_price(src)))
    assert [r.code for r in view.relations] == ["matesWith"] and view.entities == []
