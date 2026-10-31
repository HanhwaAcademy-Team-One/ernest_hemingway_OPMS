"""scripts/check_gold.py가 레포의 gold를 통과시키고, 틀린 gold는 잡는지."""

from __future__ import annotations

import importlib.util
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from registry.config import PROJECT_ROOT


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_gold", PROJECT_ROOT / "scripts" / "check_gold.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_gold = _load_script()


def test_repository_gold_passes() -> None:
    stems, errors = check_gold.check()
    assert errors == []
    assert len(stems) == 8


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
}


@pytest.mark.parametrize("case", list(BROKEN))
def test_broken_gold_is_reported(root: Path, case: str) -> None:
    rel, change, expected = BROKEN[case]
    _edit(root / rel, change)
    _, errors = check_gold.check(root)
    assert any(expected in e for e in errors), errors


def test_missing_pair_is_reported(root: Path) -> None:
    (root / LLM).unlink()
    stems, errors = check_gold.check(root)
    assert "spec_03_bom_sts" not in stems
    assert any("짝이 없다" in e for e in errors)
