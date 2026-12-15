"""scripts/check_gold.py가 레포의 gold를 통과시키고, 틀린 gold는 잡는지."""

from __future__ import annotations

import importlib.util
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any, get_args

import pytest

from registry.config import PROJECT_ROOT
from registry.split.model import OptionMethod


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_gold", PROJECT_ROOT / "scripts" / "check_gold.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_gold = _load_script()


def test_plan_methods_come_from_the_split_model() -> None:
    assert check_gold.PLAN_METHODS == set(get_args(OptionMethod))


def test_repository_gold_passes() -> None:
    stems, errors = check_gold.check()
    assert errors == []
    assert len(stems) == 14 + 7  # 단일 형식 12(spec_11은 KAN-115, spec_12~14는 KAN-121) + 다중 후보 형식 2(spec_09·spec_10) + 견적서 7(quote_01~07)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for sub in ("ontology", "data/seed", "data/specs", "data/gold"):
        shutil.copytree(PROJECT_ROOT / sub, tmp_path / sub)
    return tmp_path


def _edit(path: Path, change: Callable[[Any], None]) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _set_first_extract(field: str, value: Any) -> Callable[[Any], None]:
    def change(d: Any) -> None:
        d["extract"][0]["props"][0][field] = value
    return change


FAILING = "data/gold/spec_07_not_a_part.json"  # 실패로 끝나는 사양서(KAN-119)
FAILING_LLM = "data/gold/spec_07_not_a_part.llm.json"
CLASSLESS_LLM = "data/gold/spec_11_spring_pin.llm.json"  # 클래스는 없지만 값이 있는 사양서
GOLD = "data/gold/spec_03_bom_sts.json"
LLM = "data/gold/spec_03_bom_sts.llm.json"
BROKEN: dict[str, tuple[str, Callable[[Any], None], str]] = {
    "개념 코드가 선택 불가": (GOLD, lambda d: d["props"].update(material="Stainless"), "선택 가능한 개념이 아니다"),
    "없는 이슈 코드": (GOLD, lambda d: d["checkpoints"]["normalize"]["issues_by_stage"]["validate"].append("typo:length"),
                     "expected_issue_codes"),
    "정답 검사 묶음이 두 개": (GOLD, lambda d: d["checkpoints"]["llm"].update(final_answers=d["checkpoints"]["dedupe"]["final_answers"]),
                       "final_answers이(가) 2번"),
    "모르는 묶음": (GOLD, lambda d: d["checkpoints"].update(review={}), "묶음"),
    "이슈 단계가 다른 묶음에": (GOLD, lambda d: d["checkpoints"]["normalize"]["issues_by_stage"].update(
        dedupe=d["checkpoints"]["dedupe"].pop("issues_by_stage")["dedupe"]), "dedupe 묶음에 있어야"),
    "정답과 체크포인트 불일치": (GOLD, lambda d: d.update(duplicate_of="P-00000000003"), "duplicate_of"),
    "원문에 없는 인용": (LLM, _set_first_extract("raw_text", "M8x30"), "원문에 없다"),
    "변환된 value": (LLM, _set_first_extract("value", "SUS304"), "원문 그대로가 아니다"),
    "스키마 밖 키": (LLM, lambda d: d["class_mapping"].update(confidence=0.9), "없는 키"),
    "명세 밖 속성": (LLM, _set_first_extract("prop_key", "headHeight"), "명세에 없는 속성"),
    "원문에 없는 값 인용": (LLM, lambda d: d["class_mapping"]["value_evidence"][0].update(quote="M99x99"), "원문에 없다"),
    "값 있음인데 값 인용 없음": (LLM, lambda d: d["class_mapping"].update(value_evidence=[]), "states_part_values"),
    "값 없음인데 값 인용 있음": (LLM, lambda d: d["class_mapping"].update(states_part_values=False), "states_part_values"),
    "실패 사양서의 path가 failure 단계로 끝나지 않음": (FAILING, lambda d: d["checkpoints"]["llm"].update(path=["parse"]),
                                      "failure.stage"),
    "실패 사양서에 허용 조치": (FAILING, lambda d: d["checkpoints"]["llm"].update(allowed_actions=["reject"]), "allowed_actions"),
    "실패 사양서의 failure 키": (FAILING, lambda d: d["checkpoints"]["llm"]["failure"].pop("error"), "failure의 키"),
    "실패 사양서의 llm이 값 있음": (FAILING_LLM, lambda d: d["class_mapping"].update(
        states_part_values=True, value_evidence=[{"block_id": "b1", "quote": "4분기 납기 일정 및 견적 요청 안내"}]),
                              "states_part_values=false여야"),
    "클래스 없음·값 없음인데 failure 없음": (CLASSLESS_LLM, lambda d: d["class_mapping"].update(
        states_part_values=False, value_evidence=[]), "failure 체크포인트가 필요"),
}

MULTI ="data/gold/spec_09_mixed_table.json"
MULTI_LLM = "data/gold/spec_09_mixed_table.llm.json"


def _plan_row(index: int, change: Callable[[dict[str, Any]], None]) -> Callable[[Any], None]:
    def edit(d: Any) -> None:
        change(d["plan"]["candidates"][index])
    return edit


def _candidate_extract(index: int, field: str, value: Any) -> Callable[[Any], None]:
    def edit(d: Any) -> None:
        d["candidates"][index]["extract"][0]["props"][0][field] = value
    return edit


BROKEN_MULTI: dict[str, tuple[str, Callable[[Any], None], str]] = {
    "다중 형식에 단일 형식 키가 섞임": (MULTI, lambda d: d.update(class_code="HexBolt"), "섞여 있다"),
    "단일 형식에 candidates가 섞임": (GOLD, lambda d: d.update(candidates=[]), "섞여 있다"),
    "단일 gold에 다중 llm": (LLM, lambda d: (d.clear(), d.update(candidates=[])), "맞지 않는다"),
    "다중 gold에 단일 llm": (MULTI_LLM, lambda d: (d.clear(), d.update(class_mapping=None, extract=[])), "맞지 않는다"),
    "llm 후보 수 불일치": (MULTI_LLM, lambda d: d["candidates"].pop(), "gold candidates 5개와 다르다"),
    "plan 후보 수 불일치": (MULTI, lambda d: d["plan"].update(candidate_count=4), "plan.candidate_count"),
    "gold 후보 수가 plan과 다름": (MULTI, lambda d: d["candidates"].pop(), "plan.candidates(5개)와 다르다"),
    "plan 후보 번호가 1..N이 아님": (MULTI, _plan_row(0, lambda row: row.update(candidate_no=7)), "1..N"),
    "plan 자기 블록이 겹침": (MULTI, _plan_row(1, lambda row: row["block_ids"].append("r4")), "여러 후보에 겹친다"),
    "plan 공통 블록이 다른 후보의 자기 블록": (MULTI, _plan_row(0, lambda row: row["common_block_ids"].append("r5")),
                                 "다른 후보의 자기 블록"),
    "plan 키가 다름": (MULTI, lambda d: d["plan"].pop("reasons"), "plan 키"),
    "후보 항목 키가 다름": (MULTI, lambda d: d["candidates"][2].pop("traps"), "후보 항목의 키"),
    "must_contain이 plan 밖 블록": (MULTI, lambda d: d["candidates"][0]["checkpoints"]["parse"]["parse"]["must_contain"].append(
        {"block_id": "r5", "text_has": "육각볼트"}), "plan의 자기·공통 블록에 없다"),
    "후보의 원문에 없는 인용": (MULTI_LLM, _candidate_extract(2, "raw_text", "M99x99"), "spec_09_mixed_table#3"),
}


@pytest.mark.parametrize("case", [*BROKEN, *BROKEN_MULTI])
def test_broken_gold_is_reported(root: Path, case: str) -> None:
    rel, change, expected = (BROKEN | BROKEN_MULTI)[case]
    _edit(root / rel, change)
    _, errors = check_gold.check(root)
    assert any(expected in e for e in errors), errors


def test_missing_pair_is_reported(root: Path) -> None:
    (root / LLM).unlink()
    stems, errors = check_gold.check(root)
    assert "spec_03_bom_sts" not in stems
    assert any("짝이 없다" in e for e in errors)


def test_multi_candidate_gold_is_checked_per_candidate(root: Path) -> None:
    """다중 형식은 후보마다 단일 형식과 같은 검사를 돈다: 후보 하나의 정답이 틀리면 그 후보만 지목한다."""
    _edit(root / MULTI, lambda d: d["candidates"][3]["props"].update(material="Stainless"))
    _, errors = check_gold.check(root)
    assert errors and all("spec_09_mixed_table#4" in e for e in errors), errors


def test_missing_multi_pair_is_reported(root: Path) -> None:
    (root / MULTI_LLM).unlink()
    stems, errors = check_gold.check(root)
    assert "spec_09_mixed_table" not in stems and "spec_10_mixed_sections" in stems
    assert any("짝이 없다" in e for e in errors)
