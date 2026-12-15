"""평가 데이터셋 생성(eval/build_dataset.py): 한 문서에 부품이 여럿인 사양서의 gold는 데이터셋에 넣지 않는다(CR-012 4.9절)."""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

import pytest

from eval.build_dataset import gold_examples
from registry.config import PROJECT_ROOT

GOLD = PROJECT_ROOT / "data" / "gold"
MULTI = ("spec_09_mixed_table", "spec_10_mixed_sections")


def test_multi_candidate_specs_are_not_in_the_dataset() -> None:
    specs = {e["metadata"]["spec"] for e in gold_examples()}
    assert not specs & set(MULTI)
    assert len(specs) == 12 + 7  # 단일 형식 사양서는 그대로 모두 들어간다(spec_11은 KAN-115, spec_12~14는 KAN-121, quote_01~07은 협력사·단가)


def test_skipped_files_are_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="eval.build_dataset"):
        gold_examples()
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert all(f"{stem}.json" in logged for stem in MULTI)


def test_a_multi_candidate_gold_in_any_folder_is_skipped(tmp_path: Path) -> None:
    shutil.copy(GOLD / "spec_03_bom_sts.json", tmp_path / "spec_03_bom_sts.json")
    shutil.copy(GOLD / "spec_09_mixed_table.json", tmp_path / "spec_09_mixed_table.json")
    (tmp_path / "spec_09_mixed_table.llm.json").write_text(json.dumps({"candidates": []}), encoding="utf-8")
    assert [e["metadata"]["spec"] for e in gold_examples(tmp_path)] == ["spec_03_bom_sts"]
