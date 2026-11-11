"""평가 데이터셋 생성(eval/build_dataset.py): 한 문서에 부품이 여럿인 사양서의 gold는 데이터셋에 넣지 않는다(CR-012 4.9절)."""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any

import pytest

from eval.build_dataset import gold_examples
from registry.config import PROJECT_ROOT

GOLD = PROJECT_ROOT / "data" / "gold"
MULTI = ("spec_09_mixed_table", "spec_10_mixed_sections")


def test_multi_candidate_specs_are_not_in_the_dataset() -> None:
    specs = {e["metadata"]["spec"] for e in gold_examples()}
    assert not specs & set(MULTI)
    assert len(specs) == 12  # 단일 형식 사양서는 그대로 모두 들어간다(spec_11은 KAN-115, spec_12~14는 KAN-121)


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


# ---------------------------------------------------------------- --dataset와 .env(KAN-113)


def test_dataset_name_defaults_to_v0_and_can_be_given() -> None:
    from eval import build_dataset

    assert build_dataset.parse_args([]).dataset == build_dataset.DATASET
    assert build_dataset.parse_args(["--dataset", "spec-extraction-kan113"]).dataset == "spec-extraction-kan113"


class _FakeLangSmith:
    """has_dataset·create_dataset·list_examples·create_examples만 흉내 낸다(네트워크 없이)."""

    def __init__(self, calls: list[str]) -> None:
        self.calls = calls
        self.created: list[Any] = []

    def has_dataset(self, *, dataset_name: str) -> bool:
        self.calls.append(f"has:{dataset_name}")
        return False

    def create_dataset(self, name: str, **_: Any) -> Any:
        self.calls.append(f"create:{name}")
        return type("Dataset", (), {"id": "ds-1"})()

    def list_examples(self, **_: Any) -> list[Any]:
        return []

    def create_examples(self, *, dataset_id: str, examples: list[Any]) -> None:
        self.created.extend(examples)


def test_main_loads_settings_before_langsmith_and_uses_the_given_dataset(monkeypatch: pytest.MonkeyPatch) -> None:
    import langsmith

    from eval import build_dataset

    calls: list[str] = []
    fake = _FakeLangSmith(calls)
    monkeypatch.setattr(build_dataset, "get_settings", lambda: calls.append("settings"))
    monkeypatch.setattr(langsmith, "Client", lambda: calls.append("client") or fake)
    assert build_dataset.main(["--dataset", "spec-extraction-kan113"]) == 0
    assert calls[:4] == ["settings", "client", "has:spec-extraction-kan113", "create:spec-extraction-kan113"]
    assert len(fake.created) == len(build_dataset.gold_examples())  # data/gold의 단일 부품 gold 전부(건수는 gold가 늘면 바뀐다)


# ---------------------------------------------------------------- data/gold_kan113(KAN-113 비교 실험)

KAN113 = PROJECT_ROOT / "data" / "gold_kan113"


def test_source_path_keeps_old_gold_under_specs_and_reads_folders_under_data() -> None:
    from eval.build_dataset import source_path

    assert source_path("spec_01_hexbolt_clean.md") == "data/specs/spec_01_hexbolt_clean.md"
    assert source_path("samples/sample_01_new_hexbolt_table.md") == "data/samples/sample_01_new_hexbolt_table.md"


def test_old_gold_answers_are_unchanged() -> None:
    """기존 gold는 전과 같은 정답 필드 5개만 올린다(same_part_as 없음)."""
    for e in gold_examples():
        assert set(e["outputs"]) == {"class_code", "props", "expected_issue_codes", "duplicate_of", "duplicate_verdict"}


def test_kan113_gold_points_to_existing_specs_and_only_has_ground_truth() -> None:
    examples = gold_examples(KAN113)
    assert len(examples) == 29
    for e in examples:
        assert (PROJECT_ROOT / e["inputs"]["source_path"]).is_file(), e["inputs"]["source_path"]
        assert set(e["outputs"]) == {"class_code", "props", "same_part_as"}
        assert e["metadata"]["note"]


def test_kan113_same_part_answers_are_seed_parts_with_the_same_class() -> None:
    import yaml

    seed = {p["part_no"]: p for p in yaml.safe_load(
        (PROJECT_ROOT / "data" / "seed_kan113" / "parts.yaml").read_text(encoding="utf-8"))["parts"]}
    linked = [e for e in gold_examples(KAN113) if e["outputs"]["same_part_as"]]
    assert len(linked) == 12  # samples 10건 + DIN·ISO 2건
    for e in linked:
        assert seed[e["outputs"]["same_part_as"]]["class"] == e["outputs"]["class_code"]
