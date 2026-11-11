"""협력사별 연결 부품 수 스킬 supplier_stats의 시험(KAN-130). 개수만 싣고 협력사 품번 값은 읽지도 싣지도 않는다(원칙 16)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from registry.chat.errors import ChatSourceError, SkillArgsInvalid
from registry.chat.skills.registry import SkillRegistry
from registry.chat.skills.supplier_stats import SupplierStatsSkill
from registry.chat.source import SupplierPartCount
from tests.form_util import assert_detail_grounded, check_form, form_text
from tests.chat_fakes import FakeChatReadSource, all_values, check_result, run_skill, skill_ctx

registry = SkillRegistry()
registry.register(SupplierStatsSkill())
SKILLS_DIR = Path(__file__).resolve().parents[2] / "src" / "registry" / "chat" / "skills"

ROWS = [
    SupplierPartCount(supplier="ACME", name="에이스볼트", supplier_part_count=3, part_count=2),
    SupplierPartCount(supplier="NOVA", name="노바파스너", supplier_part_count=5, part_count=5),
    SupplierPartCount(supplier="ZERO", name="제로상사", supplier_part_count=0, part_count=0),
    SupplierPartCount(supplier="MIDI", name="미디", supplier_part_count=2, part_count=2),
]


def run(args: dict[str, Any], rows: list[SupplierPartCount] | None = None, source: FakeChatReadSource | None = None, **ctx: Any) -> Any:
    source = source or FakeChatReadSource(supplier_counts=ROWS if rows is None else rows)
    result = run_skill(registry, "supplier_stats", args, skill_ctx(source, **ctx))
    check_result(result)
    assert {name for name, _ in source.calls} <= {"supplier_part_counts"}  # 협력사 품번을 읽을 수 있는 부품 상세 등은 부르지 않는다
    return result


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def table(result: Any) -> list[list[Any]]:
    t = result.tables[0]
    return [[row[c].value for c in t.columns] for row in t.rows]


def test_spec_is_valid() -> None:
    spec = registry.get("supplier_stats").spec
    assert 1 <= len(spec.suggestion) <= 28 and spec.data_kinds == ("part_master",)
    assert "협력사 품번 값은 말하지 않는다" in spec.description


def test_counts_every_supplier_ordered_by_part_count() -> None:
    result = run({})
    f = facts(result)
    assert result.outcome == "found" and (f["협력사 수"], f["연결된 부품이 있는 협력사 수"], f["연결 부품 수 합계"]) == (4, 3, 9)
    assert f["협력사별 연결 부품 수"] == "노바파스너: 5개 · 에이스볼트: 2개 · 미디: 2개 · 제로상사: 0개"
    assert table(result) == [["NOVA", "노바파스너", 5, 5], ["ACME", "에이스볼트", 3, 2], ["MIDI", "미디", 2, 2], ["ZERO", "제로상사", 0, 0]]
    assert result.headline == "협력사 4곳에 연결된 부품은 협력사별 합계로 9개예요."
    assert [(link.target.screen, link.target.id) for link in result.links] == [("parts", None)]


def test_one_supplier_by_code_or_name_case_insensitive() -> None:
    for text in ("ACME", "acme", "에이스볼트"):
        result = run({"supplier": text})
        assert result.outcome == "found" and result.headline == "에이스볼트(ACME)에 연결된 부품은 2개예요."
        assert table(result) == [["ACME", "에이스볼트", 3, 2]] and facts(result)["협력사 수"] == 1


def test_supplier_names_are_hidden_when_the_setting_is_off() -> None:
    """설정 skills.supplier_names가 꺼지면(기본) 협력사 이름은 사실·표·문장 어디에도 없고 코드만 나온다."""
    result = run({}, supplier_names=False)
    f = facts(result)
    assert f["협력사별 연결 부품 수"] == "NOVA: 5개 · ACME: 2개 · MIDI: 2개 · ZERO: 0개"
    assert result.tables[0].columns == ["협력사 코드", "연결된 협력사 품번 수", "연결 부품 수"]
    assert table(result) == [["NOVA", 5, 5], ["ACME", 3, 2], ["MIDI", 2, 2], ["ZERO", 0, 0]]
    dumped = result.model_dump_json() if hasattr(result, "model_dump_json") else str(result)
    assert not any(row.name in dumped for row in ROWS) and not any(row.name in (result.headline or "") for row in ROWS)
    one = run({"supplier": "ACME"}, supplier_names=False)
    assert one.outcome == "found" and one.headline == "ACME에 연결된 부품은 2개예요." and table(one) == [["ACME", 3, 2]]


def test_a_supplier_name_does_not_match_when_names_are_hidden() -> None:
    """이름을 숨기면 이름으로 협력사 존재를 확인할 수도 없다(코드로만 찾는다)."""
    result = run({"supplier": "에이스볼트"}, supplier_names=False)
    assert result.outcome == "empty" and "에이스볼트" in (result.reason or "")
    assert result.tables[0].columns == ["협력사 코드", "연결된 협력사 품번 수", "연결 부품 수"]
    assert "코드로" in (result.reason or "") and "이름" not in (result.reason or "").replace("에이스볼트", "")


def test_unknown_supplier_is_empty_and_lists_the_known_ones() -> None:
    result = run({"supplier": "없는곳"})
    assert result.outcome == "empty" and "없는곳" in (result.reason or "")
    assert [r[0] for r in table(result)] == ["NOVA", "ACME", "MIDI", "ZERO"] and not result.facts


def test_same_name_for_two_suppliers_is_ambiguous() -> None:
    twin = [SupplierPartCount(supplier="A1", name="같은이름", supplier_part_count=1, part_count=1),
            SupplierPartCount(supplier="A2", name="같은이름", supplier_part_count=2, part_count=2)]
    result = run({"supplier": "같은이름"}, twin)
    assert result.outcome == "ambiguous" and [r[0] for r in table(result)] == ["A2", "A1"]


def test_no_supplier_at_all_is_empty() -> None:
    assert run({}, []).outcome == "empty"


def test_preview_and_table_limits() -> None:
    many = [SupplierPartCount(supplier=f"S{i:02d}", name=f"협력사{i:02d}", supplier_part_count=i, part_count=i) for i in range(1, 8)]
    result = run({}, many, preview_rows=2, max_rows=3)
    assert facts(result)["협력사별 연결 부품 수"] == "협력사07: 7개 · 협력사06: 6개 · 외 5곳"
    assert len(result.tables[0].rows) == 3 and result.tables[0].truncated and [w.code for w in result.warnings] == ["TRUNCATED_RESULT"]


def test_only_counts_and_supplier_identity_are_in_the_result() -> None:
    """협력사 품번 값은 읽을 통로가 없다: 결과의 모든 값이 협력사 코드·이름·개수·고정 문구뿐이다."""
    result = run({})
    text = " ".join(str(v) for v in all_values(result)) + json.dumps([s.model_dump() for s in result.sources], ensure_ascii=False)
    assert "HB-" not in text and "supplier_part_no" not in text
    assert {s.kind for s in result.sources} == {"part_master"} and all(s.verification == "server_authoritative" for s in result.sources)


def test_store_failure_is_error_not_empty() -> None:
    source = FakeChatReadSource(supplier_counts=ROWS, fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다"))
    result = run({}, source=source)
    assert result.outcome == "error" and "SOURCE_UNAVAILABLE" in (result.reason or "") and not result.facts


@pytest.mark.parametrize("bad", [{"supplier": ""}, {"supplier": "x" * 65}, {"unknown": 1}, {"supplier": 3}])
def test_rejects_bad_arguments(bad: dict[str, Any]) -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "supplier_stats", bad, skill_ctx())


def test_skill_module_never_names_suppliers_or_classes_and_never_reads_part_details() -> None:
    text = (SKILLS_DIR / "supplier_stats.py").read_text(encoding="utf-8")
    assert [n for n in ("SupplierA", "SupplierB", "HexBolt", "HB-0830") if n in text] == []  # 원칙 1: 데이터 이름으로 분기하지 않는다
    assert [n for n in ("source.part(", "parts_batch", "supplier_parts") if n in text] == []  # 협력사 품번이 든 부품 상세는 읽지 않는다


# ---------------------------------------------------------------- 상세 양식(KAN-130 S14)


def test_detail_form_lists_each_supplier_with_code_line_and_count_line() -> None:
    result = run({}, supplier_names=True)
    check_form(result, supplier_part_nos=["HB-0830"])
    assert_detail_grounded(result, "협력사별 부품 수 알려줘")
    assert result.detail[0] == ("■ 협력사별 연결 부품 수 (4곳)\nNOVA\n노바파스너 · 연결 부품 5개 · 협력사 품번 5건\nACME\n에이스볼트 · 연결 부품 2개 · 협력사 품번 3건\n"
                                "MIDI\n미디 · 연결 부품 2개 · 협력사 품번 2건\nZERO\n제로상사 · 연결 부품 0개 · 협력사 품번 0건")
    assert result.detail[1] == "■ 알아 둘 점\n• 연결된 부품이 있는 협력사는 3곳이에요.\n• 한 부품이 여러 협력사에 연결되면 협력사마다 겹쳐 세요."


def test_detail_form_hides_names_when_the_setting_is_off() -> None:
    result = run({}, supplier_names=False)
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[0].splitlines()[:3] == ["■ 협력사별 연결 부품 수 (4곳)", "NOVA", "연결 부품 5개 · 협력사 품번 5건"]
    assert not any(row.name in "\n".join(result.detail) for row in ROWS)


def test_detail_form_for_a_single_supplier_and_the_composed_answer() -> None:
    result = run({"supplier": "ACME"})
    check_form(result)
    assert_detail_grounded(result, "ACME 부품 몇 개?")
    assert len(result.detail) == 2 and "겹쳐" not in result.detail[1]
    assert form_text(result).startswith(f"{result.headline}\n\n■ 협력사별 연결 부품 수 (1곳)\nACME\n")


def test_detail_form_cuts_to_table_rows_and_says_how_many_remain() -> None:
    many = [SupplierPartCount(supplier=f"S{i:02d}", name=f"협력사{i:02d}", supplier_part_count=i, part_count=i) for i in range(1, 8)]
    result = run({}, many, max_rows=3)
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[0].splitlines()[-1] == "외 4건"
    assert facts(result)["협력사 수"] == 7 and facts(result)["보인 협력사 수"] == 3  # 외 N건의 N(7-3)이 사실의 두 정수 차다


def test_detail_form_is_absent_when_not_found() -> None:
    assert run({}, []).detail == [] and run({"supplier": "없는곳"}).detail == []
