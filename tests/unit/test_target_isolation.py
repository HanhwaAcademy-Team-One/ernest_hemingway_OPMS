"""평가 target 격리(PRD Step 9 6번). 가짜 모델(gold 출력) + InMemoryProductRepo, Neo4j·네트워크 없이."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from eval.build_dataset import gold_examples
from eval.target import TargetDeps, first_review_values, run_target
from registry.config import PROJECT_ROOT, load_settings
from registry.llm.client import LLM
from registry.ontology.source import FileOntologySource
from registry.stores.memory_product_repo import InMemoryProductRepo
from tests.conftest import TEST_ENV, part_no_format
from tests.fakes import FakeLLM

EXAMPLES = {e["metadata"]["spec"]: e for e in gold_examples()}
ONTOLOGY = FileOntologySource(PROJECT_ROOT / "ontology")


def deps(work_dir: Path) -> TargetDeps:
    def llm(inputs: Mapping[str, Any]) -> LLM:
        stem = next(s for s, e in EXAMPLES.items() if e["inputs"]["source_path"] == inputs["source_path"])
        return FakeLLM.from_gold(stem)

    return TargetDeps(settings=load_settings(environ=TEST_ENV, dotenv_path=None), ontology=ONTOLOGY,
                      products=lambda: InMemoryProductRepo.from_seed(ONTOLOGY.compiled, PROJECT_ROOT / "data" / "seed",
                                                                     fmt=part_no_format()),
                      llm=llm, work_dir=work_dir)


def answer(out: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in out.items() if k not in {"review_id", "ops_db", "status"}}


def test_two_concurrent_calls_are_isolated_and_equal(tmp_path: Path) -> None:
    inputs = EXAMPLES["spec_03_bom_sts"]["inputs"]
    d = deps(tmp_path)
    start = threading.Event()
    results: list[dict[str, Any]] = []
    errors: list[BaseException] = []

    def call() -> None:
        start.wait()
        try:
            results.append(run_target(inputs, d))
        except BaseException as exc:  # noqa: BLE001  # 스레드 예외를 본 스레드로 옮긴다
            errors.append(exc)

    threads = [threading.Thread(target=call) for _ in range(2)]
    for t in threads:
        t.start()
    start.set()
    for t in threads:
        t.join()
    assert errors == [] and len(results) == 2
    a, b = results
    assert a["ops_db"] != b["ops_db"] and Path(a["ops_db"]).exists() and Path(b["ops_db"]).exists()
    assert a["review_id"] != b["review_id"]
    assert answer(a) == answer(b)
    for out in results:  # target이 파일을 닫았다(Windows에서 열린 SQLite 파일은 지울 수 없어 임시 폴더 정리가 실패했다)
        Path(out["ops_db"]).unlink()


@pytest.mark.parametrize("spec", sorted(EXAMPLES))
def test_first_review_values_match_gold_answers(tmp_path: Path, spec: str) -> None:
    """gold LLM 출력으로 돌리면 첫 검토 시점의 값이 gold 정답과 같다(auto 모드가 뒤에 승인·보류해도 첫 검토 값은 그대로)."""
    e = EXAMPLES[spec]
    out = run_target(e["inputs"], deps(tmp_path))
    ref = e["outputs"]
    assert out["class_code"] == ref["class_code"]
    assert out["props"] == ref["props"]
    assert out["issue_codes"] == sorted(ref["expected_issue_codes"])
    assert (out["duplicate_of"], out["duplicate_verdict"]) == (ref["duplicate_of"], ref["duplicate_verdict"])


def test_non_spec_document_is_an_evaluated_failure_not_a_crash(tmp_path: Path) -> None:
    """KAN-119: 사양서가 아닌 문서는 target이 MappingFailed로 끝난 결과(status=failed, 이유)를 돌려준다. 값은 정답과 같이 비어 있다."""
    out = run_target(EXAMPLES["spec_07_not_a_part"]["inputs"], deps(tmp_path))
    assert out["status"] == "failed" and out["failed_reason"].startswith("MappingFailed: 사양서가 아닙니다")
    assert (out["class_code"], out["props"], out["issue_codes"]) == (None, {}, [])


def test_first_review_value_is_the_full_state_not_the_update() -> None:
    stream = [
        ("values", {"blocks": ["b1"], "status": "processing"}),
        ("updates", {"parse": {"blocks": ["b1"]}}),
        ("values", {"blocks": ["b1"], "normalized": {"length": {"value": 30.0}}, "status": "in_review"}),
        ("updates", {"stage_review": {"status": "in_review"}}),
        ("updates", {"review": {"review_round": 1}}),
        ("values", {"blocks": ["b1"], "normalized": {"length": {"value": 30.0}}, "status": "needs_review",
                    "review_round": 1}),
    ]
    first, final = first_review_values(stream)
    assert first == {"blocks": ["b1"], "normalized": {"length": {"value": 30.0}}, "status": "in_review"}
    assert final["status"] == "needs_review"
