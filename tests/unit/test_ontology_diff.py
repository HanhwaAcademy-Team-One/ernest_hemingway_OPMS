"""스냅샷 비교, 버전 올림 수준, 제품 보호 검사(PRD 10.2·10.4절). Neo4j 없이."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology import queries
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import (
    CodeHistory, Diff, PartUsage, bump_of, codes_of, diff_compiled, history_of, protection_violations,
    retired_codes, revalidation_impacts, revived_codes,
)
from registry.ontology.loader import Report, _revived, graph_rows
from tests.ontology_util import FIXTURE_DIR, compile_dir, copy_fixture, edit_yaml, replace_text

BASE = compile_dir(FIXTURE_DIR)


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


def test_no_change_is_none() -> None:
    assert diff_compiled(BASE, BASE).level == "none"


def test_new_term_is_patch(src: Path) -> None:
    with (src / "vocab" / "terms.csv").open("a", encoding="utf-8") as fh:
        fh.write("class,HexBolt,육각 머리 볼트,ko\n")
    assert diff_compiled(BASE, compile_dir(src)).level == "patch"


def test_constraint_change_is_minor(src: Path) -> None:
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 100))
    assert diff_compiled(BASE, compile_dir(src)).level == "minor"


def test_canonical_unit_change_is_major(src: Path) -> None:
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].__setitem__("canonical_unit", "cm"))
    replace_text(src / "units.csv", "length,mm,mm,1", "length,mm,cm,0.1")
    replace_text(src / "units.csv", "length,cm,mm,10", "length,cm,cm,1")
    replace_text(src / "units.csv", "length,m,mm,1000", "length,m,cm,100")
    replace_text(src / "units.csv", "length,inch,mm,25.4", "length,inch,cm,2.54")
    replace_text(src / "units.csv", "length,in,mm,25.4", "length,in,cm,2.54")
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["pitch"].__setitem__("canonical_unit", "cm"))
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["widthAcrossFlats"].__setitem__("canonical_unit", "cm"))
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["flangeDiameter"].__setitem__("canonical_unit", "cm"))
    diff = diff_compiled(BASE, compile_dir(src))
    assert diff.level == "major"
    assert any(c.target == "Property:length.canonical_unit" for c in diff.changes)


def test_new_class_is_minor_and_removed_concept_is_major(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"].__setitem__(
        "SocketBolt", {"parent": "Bolt", "label": {"ko": "소켓볼트"}}))
    assert diff_compiled(BASE, compile_dir(src)).level == "minor"
    replace_text(src / "vocab" / "concepts.csv", "surface_treatment,ZincChromate,아연도금+크로메이트,,true,false\n", "")
    replace_text(src / "vocab" / "terms.csv", "concept,ZincChromate,ZnCr,en\n", "")
    assert diff_compiled(BASE, compile_dir(src)).level == "major"


@pytest.mark.parametrize(("old", "new", "level"), [
    ("0.3.0", "0.3.0", "none"), ("0.3.0", "0.3.1", "patch"), ("0.3.0", "0.4.0", "minor"),
    ("0.3.9", "1.0.0", "major"), ("0.3.0", "0.2.9", "lower"), ("0.10.0", "0.9.0", "lower"),
])
def test_bump_of(old: str, new: str, level: str) -> None:
    assert bump_of(old, new) == level


def test_protection_blocks_used_concept_removal(src: Path) -> None:
    replace_text(src / "vocab" / "concepts.csv", "material,SUS304,SUS304,Stainless,true,false\n", "")
    for line in ("concept,SUS304,STS304,ko\n", "concept,SUS304,Stainless 304,en\n", "concept,SUS304,SS304,en\n",
                 "concept,SUS304,스텐304,ko\n"):
        replace_text(src / "vocab" / "terms.csv", line, "")
    new = compile_dir(src)
    usage = PartUsage(concepts={"SUS304": ["P-00000000001", "P-00000000003"]})
    assert ["개념 SUS304 삭제: 품목 2건(예: P-00000000001, P-00000000003)이 쓴다"] == protection_violations(BASE, new, usage)
    assert protection_violations(BASE, new, PartUsage()) == []  # 쓰는 품목이 없으면 막지 않는다


def test_protection_blocks_property_meaning_changes(src: Path) -> None:
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].__setitem__("datatype", "string"))
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].pop("canonical_unit"))
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["length"].pop("assume_unit"))
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"].__setitem__("length", {"required": True}))
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][1].pop("tolerance"))
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][1].pop("tolerance_type"))
    violations = protection_violations(BASE, compile_dir(src), PartUsage(properties={"length": ["P-00000000001"]}))
    assert any("length의 datatype" in v for v in violations)
    assert any("length의 canonical_unit" in v for v in violations)


def test_protection_blocks_blocking_set_change(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"][2].__setitem__("blocking", True))
    violations = protection_violations(BASE, compile_dir(src), PartUsage(classes={"HexBolt": ["P-00000000001"]}))
    assert violations == ["클래스 HexBolt 계열의 블로킹 속성 변경(['threadSize']→['material', 'threadSize']): "
                          "품목 1건(예: P-00000000001)"]


def test_revalidation_counts_parts_broken_by_changed_range() -> None:
    """바뀐 범위 제약에 새로 걸리는 기존 품목만 센다(옛 constraint_impacts 사례를 revalidation_impacts로 옮김).
    두 버전 모두에서 걸리는 필수 누락(값이 length뿐)은 새로 생긴 위반이 아니라 빠진다."""
    src_parts = [("P-00000000001", "HexBolt", {"length": 30}), ("P-00000000002", "HexBolt", {"length": 40}),
                 ("P-00000000003", "HexFlangeBolt", {"length": 25})]
    new = BASE.model_copy(deep=True)
    hexbolt = new.classes["HexBolt"]
    hexbolt.properties["length"] = hexbolt.properties["length"].model_copy(update={"max": 35.0})
    impacts = revalidation_impacts(BASE, new, src_parts)
    assert impacts == ["HexBolt.length(out_of_range): 기존 품목 1건(예: P-00000000002)이 규칙에 맞지 않게 됨"]


def test_graph_rows_keep_declared_constraints_and_terms() -> None:
    rows = graph_rows(BASE)
    length = next(r for r in rows["has_property"] if r["class_code"] == "Bolt" and r["prop"] == "length")
    assert length["props"] == {"required": True, "min": 3.0, "max": 300.0}
    assert {"class_code": "Bolt", "prop": "threadSize",
            "props": {"blocking": True, "weight": 1.0, "tolerance": None, "tolerance_type": None}} in rows["key_property"]
    assert not any(r["class_code"] == "HexBolt" for r in rows["key_property"])  # 정의한 클래스에만
    assert {"norm": "sts", "type": "concept", "code": "Stainless"} in rows["denotes"]
    assert {"class_code": "HexFlangeBolt", "prop": "flangeDiameter"} in rows["distinguished_by"]


# ---------------------------------------------------------------- 보호 확장: selectable true→false(CR-003 E15, 점검 G8)


def test_protection_blocks_used_concept_becoming_unselectable(src: Path) -> None:
    replace_text(src / "vocab" / "concepts.csv", "material,SUS316,SUS316,Stainless,true,false",
                 "material,SUS316,SUS316,Stainless,false,false")
    new = compile_dir(src)
    usage = PartUsage(concepts={"SUS316": ["P-00000000002"]})
    assert protection_violations(BASE, new, usage) == [
        "개념 SUS316이(가) 선택할 수 없게 됨(selectable true→false): 품목 1건(예: P-00000000002)이 쓴다"]
    assert protection_violations(BASE, new, PartUsage()) == []  # 쓰는 품목이 없으면 막지 않는다
    assert protection_violations(new, BASE, usage) == []  # false→true는 고를 수 있는 값을 넓힐 뿐이다


# ---------------------------------------------------------------- 재검증 보고(CR-003 K4)

GOOD = {"threadSize": "M8", "length": 30.0, "material": "SUS304", "surfaceTreatment": "ZincPlated",
        "strengthGrade": "A2-70", "pitch": 1.25}
META = {"part_no": "P-00000000001", "created_at": "2026-01-01T00:00:00Z", "record_origin": "seed",
        "blocking_key": "Bolt|threadSize=M8", "rev": 1}


def test_revalidation_reports_new_pattern_violations(src: Path) -> None:
    edit_yaml(src / "properties.yaml", lambda d: d["properties"]["threadSize"].__setitem__("pattern", "^M1[0-9]$"))
    parts = [("P-00000000001", "HexBolt", {**GOOD, **META}), ("P-00000000002", "HexBolt", {**GOOD, "threadSize": "M12"})]
    assert revalidation_impacts(BASE, compile_dir(src), parts) == [
        "HexBolt.threadSize(format): 기존 품목 1건(예: P-00000000001)이 규칙에 맞지 않게 됨"]


def test_revalidation_reports_values_no_longer_allowed(src: Path) -> None:
    replace_text(src / "vocab" / "concepts.csv", "material,SUS316,SUS316,Stainless,true,false",
                 "material,SUS316,SUS316,Stainless,false,false")
    parts = [("P-00000000002", "HexBolt", {**GOOD, "material": "SUS316"}), ("P-00000000001", "HexBolt", GOOD)]
    assert revalidation_impacts(BASE, compile_dir(src), parts) == [
        "HexBolt.material(not_in_allowed): 기존 품목 1건(예: P-00000000002)이 규칙에 맞지 않게 됨"]


def test_revalidation_reports_rule_that_became_error(src: Path) -> None:
    edit_yaml(src / "rules.yaml", lambda d: d["rules"][0].__setitem__("severity", "error"))
    parts = [("P-00000000001", "HexBolt", {**GOOD, "pitch": 2.0})]
    assert revalidation_impacts(BASE, compile_dir(src), parts) == [
        "HexBolt.pitch(cross_rule, 규칙 m8_pitch): 기존 품목 1건(예: P-00000000001)이 규칙에 맞지 않게 됨"]


def test_revalidation_ignores_violations_that_already_existed(src: Path) -> None:
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 100))
    missing = {k: v for k, v in GOOD.items() if k != "strengthGrade"}  # 옛 버전에서도 필수 누락
    parts = [("P-00000000001", "HexBolt", missing), ("P-00000000003", "HexFlangeBolt", {**GOOD, "length": 150.0})]
    assert revalidation_impacts(BASE, compile_dir(src), parts) == [
        "HexFlangeBolt.length(out_of_range): 기존 품목 1건(예: P-00000000003)이 규칙에 맞지 않게 됨"]
    assert revalidation_impacts(None, BASE, parts) == []  # 처음 sync는 비교할 옛 버전이 없다


def test_revalidation_drops_reserved_keys_before_validate() -> None:
    """:Part 메타 필드는 속성값이 아니다. 같은 이름의 속성이 명세에 있어도 그 값으로 채우지 않는다(loader._usage와 같은 처리)."""
    sample = BASE.properties["strengthGrade"]
    hexbolt = BASE.classes["HexBolt"]
    eff = hexbolt.properties["strengthGrade"]
    new = BASE.model_copy(update={
        "properties": {**BASE.properties, "record_origin": sample.model_copy(update={"terms": []})},
        "classes": {**BASE.classes, "HexBolt": hexbolt.model_copy(
            update={"properties": {**hexbolt.properties, "record_origin": eff}})}})
    impacts = revalidation_impacts(BASE, new, [("P-00000000001", "HexBolt", {**GOOD, **META})])
    assert impacts == ["HexBolt.record_origin(missing_required): 기존 품목 1건(예: P-00000000001)이 규칙에 맞지 않게 됨"]


def test_impacts_do_not_block_sync() -> None:
    report = Report(current_version="0.3.0", new_version="0.4.0", diff=Diff(), required="minor", actual="minor",
                    unchanged=False, impacts=["HexBolt.length(out_of_range)"], warnings=["지워졌던 코드 Class:Washer"])
    assert report.problems == []
    assert {"  영향: HexBolt.length(out_of_range)", "  경고: 지워졌던 코드 Class:Washer"} <= set(report.lines())


# ---------------------------------------------------------------- 코드 이력(CR-003 E18·E19)


def _with_class(snapshot: CompiledOntology, version: str, code: str) -> CompiledOntology:
    classes = {**snapshot.classes, code: snapshot.classes["HexBolt"]}
    return snapshot.model_copy(update={"version": version, "classes": classes})


def test_codes_of() -> None:
    codes = codes_of(BASE)
    assert codes.classes == {"MechanicalPart", "Fastener", "Bolt", "HexBolt", "HexFlangeBolt"}
    assert codes.properties == set(BASE.properties) and len(codes.properties) == 8
    assert codes.concepts == {"Stainless", "SUS304", "SUS316", "SCM435", "ZincPlated", "ZincChromate", "Plain"}
    assert codes.schemes == {"material", "surface_treatment"}
    assert CodeHistory(classes=frozenset({"Nut"}), schemes=frozenset({"finish"})).targets() == ["Class:Nut", "Scheme:finish"]


def test_retired_codes() -> None:
    v4 = _with_class(BASE, "0.4.0", "Washer")
    history = history_of([BASE, v4])
    assert retired_codes(history, v4) == CodeHistory()
    assert retired_codes(history, BASE.model_copy(update={"version": "1.0.0"})).targets() == ["Class:Washer"]
    assert not retired_codes(codes_of(BASE), BASE)


def test_revived_codes() -> None:
    v4, v5 = _with_class(BASE, "0.4.0", "Washer"), BASE.model_copy(update={"version": "1.0.0"})
    history = history_of([BASE, v4, v5])
    assert revived_codes(history, v5, _with_class(BASE, "1.1.0", "Washer")).targets() == ["Class:Washer"]
    assert revived_codes(history, v4, _with_class(BASE, "0.5.0", "Washer")) == CodeHistory()  # 지운 적이 없다
    assert revived_codes(history, v5, _with_class(BASE, "1.1.0", "Nut")) == CodeHistory()  # 처음 쓰는 코드
    assert revived_codes(CodeHistory(), None, BASE) == CodeHistory()  # 처음 sync


class _SnapshotsTx:
    """ALL_VERSION_SNAPSHOTS만 답하는 가짜 트랜잭션(loader._revived 확인용)."""

    def __init__(self, snapshots: list[CompiledOntology]) -> None:
        self.snapshots = snapshots

    def run(self, query: str, **_: Any) -> list[dict[str, str]]:
        assert query == queries.ALL_VERSION_SNAPSHOTS
        return [{"version": s.version, "snapshot": s.to_json()} for s in self.snapshots]


def test_sync_warns_revived_codes() -> None:
    v4, v5 = _with_class(BASE, "0.4.0", "Washer"), BASE.model_copy(update={"version": "1.0.0"})
    tx = _SnapshotsTx([BASE, v4, v5])
    warnings = _revived(tx, v5, _with_class(BASE, "1.1.0", "Washer"))  # type: ignore[arg-type]
    assert len(warnings) == 1 and "Class:Washer" in warnings[0]
    assert _revived(tx, v5, BASE) == []  # type: ignore[arg-type]
