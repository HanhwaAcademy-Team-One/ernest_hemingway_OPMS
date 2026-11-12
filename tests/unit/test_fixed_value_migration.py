"""registry migrate fixed-values(CR-NEXT H19)의 순수 분류·계획과 CLI 인자. Neo4j판은 tests/integration/test_migrate_fixed_values.py."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from registry import cli, ops_commands
from registry.stores import fixed_value_migration as fvm
from registry.stores.fixed_value_migration import (
    FixedValueRow, blocking_props, classify, plan_fixed_values, specs_of,
)
from tests.ontology_util import BASE, compile_dir, copy_head, edit_yaml, head_snapshot, no_fixed

HEAD = head_snapshot()


def row(current: Any = None, linked: tuple[str, ...] = (), *, exists: bool = True, part_no: str = "P-1",
        class_code: str = "HexBolt", prop: str = "headType", code: str = "Hex") -> FixedValueRow:
    return FixedValueRow(part_no=part_no, class_code=class_code, prop=prop, code=code, current=current, linked=linked,
                         concept_exists=exists)


@pytest.mark.parametrize(("r", "expected"), [
    (row(), "fill"),
    (row("Hex"), "relink"),  # 값은 있는데 연결이 없다
    (row("Hex", ("Hex",)), "same"),
    (row(None, ("Hex",)), "fill"),  # 연결만 있고 값이 없다: 값을 쓴다(연결은 MERGE라 그대로)
    (row("Socket"), "conflict"),
    (row("Socket", ("Socket",)), "conflict"),
    (row("Hex", ("Socket",)), "conflict"),
    (row(None, ("Socket",)), "conflict"),
    (row("Hex", ("Hex", "Socket")), "conflict"),
    (row(""), "conflict"),  # 사람이 비운 값도 덮어쓰지 않는다
    (row(exists=False), "concept_missing"),
    (row("Hex", exists=False), "concept_missing"),
    (row("Hex", ("Hex",), exists=False), "same"),  # 이미 채워졌으면 개념 노드 확인이 필요 없다
    (row("Socket", exists=False), "conflict"),
])
def test_classify(r: FixedValueRow, expected: str) -> None:
    assert classify(r) == expected


def test_from_record_dedupes_links() -> None:
    parsed = FixedValueRow.from_record({"part_no": "P-1", "class_code": "HexBolt", "prop": "headType", "code": "Hex",
                                        "current": "Hex", "concept_exists": True, "linked": ["Hex", "Hex"]})
    assert parsed.linked == ("Hex",) and classify(parsed) == "same"


def test_specs_follow_the_snapshot_not_class_names() -> None:
    specs, classes = specs_of(HEAD)
    assert specs == [{"class_code": c, "prop": p, "code": v} for c in sorted(classes)
                     for p, v in HEAD.fixed_values(c).items()]
    assert {"HexBolt", "HexFlangeBolt", "SocketHeadBolt"} <= set(classes)
    assert "Bolt" not in classes and "HandTightBolt" not in classes  # 고정이 없는 클래스는 대상이 아니다


def test_no_fixed_values_means_no_targets() -> None:
    assert specs_of(no_fixed(BASE)) == ([], [])  # 실제 ontology/(0.20.0)는 머리 모양을 고정하므로 고정 값을 지운 사본으로 본다
    plan = plan_fixed_values(no_fixed(BASE), [], [], [])
    assert plan.changes == 0 and plan.classes == [] and plan.writable == []
    assert "고정 값이 있는 클래스 0개, 대상 품목 0건" in plan.lines()[0]


def test_plan_tallies_and_reports_conflicts() -> None:
    rows = [row(part_no="P-1"), row("Hex", ("Hex",), part_no="P-2"), row("Socket", part_no="P-3"),
            row(part_no="P-4", exists=False),
            row(part_no="P-5", class_code="HexFlangeBolt", code="HexFlange")]
    plan = plan_fixed_values(HEAD, rows, ["HexBolt", "HexFlangeBolt", "SocketHeadBolt"], [])
    assert plan.total == {"fill": 2, "relink": 0, "same": 1, "conflict": 1, "concept_missing": 1}
    assert [w["part_no"] for w in plan.writable] == ["P-1", "P-5"] and plan.changes == 2
    assert plan.conflicts == [{"part_no": "P-3", "class_code": "HexBolt", "prop": "headType", "fixed": "Hex",
                               "current": "Socket", "linked": []}]
    by_class = {t.class_code: t for t in plan.classes}
    assert by_class["HexBolt"].parts == 4 and by_class["SocketHeadBolt"].parts == 0  # 품목이 없는 클래스도 나온다
    text = "\n".join(plan.lines())
    assert text.startswith("dry run(쓰지 않음)") and "P-3 headType='Socket'" in text and "고정 값 Hex" in text


def test_applied_plan_counts_what_was_written() -> None:
    plan = plan_fixed_values(HEAD, [row()], ["HexBolt"], [], applied=True, written=1)
    assert plan.changes == 1 and plan.lines()[0].startswith("적용") and "실제로 쓴 값 1건(계획 1건)" in plan.lines()[1]
    again = plan_fixed_values(HEAD, [row("Hex", ("Hex",))], ["HexBolt"], [], applied=True, written=0)
    assert again.changes == 0


def test_blocking_property_is_skipped_and_reported(tmp_path: Path) -> None:
    """고정 값 속성이 블로킹 속성이면 p.blocking_key가 낡으므로 쓰지 않고 보고만 한다."""
    src = copy_head(tmp_path / "ontology")
    edit_yaml(src / "classes.yaml", lambda d: d["classes"]["Bolt"]["key_properties"].append(
        {"prop": "headType", "blocking": True, "weight": 1}))
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"].__setitem__("headType", {"required": True}))  # L6
    snapshot = compile_dir(src)
    specs, _classes = specs_of(snapshot)
    skipped = blocking_props(snapshot, specs)
    assert {s["class_code"] for s in skipped} >= {"HexBolt", "SocketHeadBolt"} and all(s["prop"] == "headType" for s in skipped)
    assert blocking_props(HEAD, specs_of(HEAD)[0]) == []
    plan = plan_fixed_values(snapshot, [row()], ["HexBolt"], [{"class_code": "HexBolt", "prop": "headType"}])
    assert plan.writable == [] and "블로킹 속성이라 대상에서 뺌" in "\n".join(plan.lines())


def test_cypher_uses_parameters_only() -> None:
    """쿼리는 고정 문자열이고 값은 파라미터다(리터럴 없음). 읽기는 쓰지 않고, 쓰기는 출처·소유 속성을 건드리지 않는다."""
    for query in (fvm.FIXED_VALUE_ROWS, fvm.WRITE_FIXED_VALUES):
        assert "'" not in query and '"' not in query and "$" in query
    assert not any(word in fvm.FIXED_VALUE_ROWS for word in ("SET ", "MERGE", "DELETE", "CREATE", "REMOVE"))
    for protected in ("record_origin", "created_by_review", ".rev", "blocking_key", "updated_at"):
        assert protected not in fvm.WRITE_FIXED_VALUES


def test_command_string_is_not_in_the_fixed_migrate_order() -> None:
    """운영 순서(MIGRATE_ORDER)는 CLAUDE.md 문구와 같아야 하므로 이 명령은 따로 둔다(CR-NEXT U10이 문서를 고친다)."""
    assert ops_commands.MIGRATE_FIXED_VALUES == "registry migrate fixed-values --apply"
    assert "fixed-values" not in ops_commands.MIGRATE_ORDER


def test_cli_registered_and_apply_is_off_by_default() -> None:
    result = CliRunner().invoke(cli.app, ["migrate", "fixed-values", "--help"])
    # CI(GitHub Actions)는 Rich가 색상을 강제해 `--apply`를 `-`와 `-apply`로 나눠 칠한다. 제어 문자를 빼고 본다
    output = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    assert result.exit_code == 0 and "--apply" in output and "--batch-size" in output


def test_cli_rejects_bad_batch_size() -> None:
    result = CliRunner().invoke(cli.app, ["migrate", "fixed-values", "--batch-size", "0"])
    assert result.exit_code == 2
