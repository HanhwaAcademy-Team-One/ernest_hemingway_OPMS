"""gold 비교 함수 자체의 테스트. 묶음 테스트는 아직 xfail일 수 있어, 비교 함수가 늘 실패하는 버그가 있어도 드러나지 않는다.

gold 기대값을 그대로 옮긴 State는 정답지의 모든 묶음을 통과하고, 값 하나만 바꾸면 그 묶음이 실패해야 한다.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from registry.issues import ISSUE_CODES
from registry.llm.gold_llm import GoldLLM
from tests.gold.conftest import GOLD_DIR, MULTI_SPECS, SPECS, GoldRun, gold_candidates, load_gold
from tests.gold.test_gold import check_bundle


def merged(checkpoints: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """묶음을 없애고 체크포인트 이름으로 합친다(extract처럼 두 묶음에 나뉜 것은 키 단위로 합친다)."""
    def merge(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
        out = dict(a)
        for k, v in b.items():
            out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
        return out

    flat: dict[str, Any] = {}
    for bundle in checkpoints.values():
        flat = merge(flat, bundle)
    return flat


def _issue(stage: str, code_prop: str) -> dict[str, Any]:
    code, prop = code_prop.split(":", 1)
    return {"stage": stage, "level": "warning", "prop_key": None if prop == "-" else prop, "code": code,
            "message": "", "data": None}


def gold_shaped_run(gold: dict[str, Any], stem: str, candidate_no: int | None = None) -> GoldRun:
    """gold의 기대값으로 첫 검토 시점 State를 꾸민다(그래프를 돌리지 않는다).
    다중 후보 사양서는 gold에 후보 항목(gold_candidates)을 주고 후보 번호를 준다."""
    cp = merged(gold["checkpoints"])
    extract = cp["extract"]
    llm = GoldLLM.from_file(GOLD_DIR / f"{stem}.llm.json", candidate_no)
    llm.calls = {"class_mapping": 1, "extract": extract.get("llm_calls", 0)}
    spn, supplier = extract.get("doc_supplier_part_no"), extract.get("doc_supplier")
    attempts = extract.get("attempts") or {}
    issues = cp.get("issues_by_stage") or {}
    if not issues:  # 저신뢰 경로는 issues_by_stage 체크포인트가 없다. 정답의 이슈 코드로 단계를 채운다
        for code_prop in gold["expected_issue_codes"]:
            stage = ISSUE_CODES[code_prop.split(":")[0]].stages[0]
            issues.setdefault(stage, []).append(code_prop)
    state: dict[str, Any] = {
        "blocks": [{"block_id": b["block_id"], "kind": "text", "text": b["text_has"], "page": None,
                    "sheet": b.get("sheet"), "cell": None} for b in cp["parse"]["must_contain"]],
        **({"class_code": mapped["class_code"], "class_confidence": mapped["class_confidence"],
            "class_signals": mapped["signals"]} if (mapped := cp.get("map_class")) else {}),  # 실패 건은 State에 없다
        "retry_count": extract.get("retry_count", 0),
        "doc_supplier_part_no": {"value": spn, "raw_text": spn, "block_id": None, "confidence": 1.0} if spn else None,
        "doc_supplier": {"value": supplier, "raw_text": supplier, "block_id": None, "confidence": 1.0} if supplier else None,
        "quote": {k: {"prop_key": k, "presence": "stated", "candidates": None, **v} for k, v in (cp.get("quote") or {}).items()},
        "extraction_attempts": [{"retry_count": i, "props": {k: {"prop_key": k, **v} for k, v in attempts.get(str(i), {}).items()},
                                 "trace_id": None} for i in range(max(map(int, attempts), default=-1) + 1)],
        "normalized": {k: {"prop_key": k, "presence": "stated", "candidates": None, **v}
                       for k, v in (cp.get("normalize") or {}).items()},
        "issues_by_stage": {stage: [_issue(stage, c) for c in codes] for stage, codes in issues.items()},
        "duplicates": [{"class_code": "HexBolt", "matched": {}, "conflicts": {}, "part_values": {}, **d}
                       for d in cp.get("dedupe") or []],
        "overrides": {},
    }
    state["blocks"] += [{"block_id": f"extra{i}", "kind": "text", "text": "", "page": None, "sheet": None, "cell": None}
                        for i in range(cp["parse"]["min_blocks"] - len(state["blocks"]))]
    if (failure := cp.get("failure")) is not None:  # 실패로 끝나는 사양서(KAN-119): payload 없이 예외로 끝났다
        error = type(failure["error"], (Exception,), {})(f"{failure['reason_has']}(부품 값 없음)")
        return GoldRun(gold=gold, llm=llm, state=state, payload=None, path=list(cp["path"]), failure=error,
                       task_status="failed", failed_reason=f"{failure['error']}: {error}")
    return GoldRun(gold=gold, llm=llm, state=state, payload={"allowed_actions": list(cp["allowed_actions"])},
                   path=list(cp["path"]))


@pytest.mark.parametrize("spec", SPECS)
def test_gold_shaped_state_passes_every_bundle(spec: str) -> None:
    gold = load_gold(spec)
    run = gold_shaped_run(gold, spec)
    for bundle in gold["checkpoints"]:
        assert check_bundle(run, bundle) == [], bundle


MULTI_CASES = [pytest.param(spec, item["candidate_no"], id=f"{spec}-c{item['candidate_no']}")
               for spec in MULTI_SPECS for item in gold_candidates(spec)]


@pytest.mark.parametrize(("spec", "candidate_no"), MULTI_CASES)
def test_gold_shaped_state_passes_every_bundle_of_a_candidate(spec: str, candidate_no: int) -> None:
    item = gold_candidates(spec)[candidate_no - 1]
    run = gold_shaped_run(item, spec, candidate_no)
    for bundle in item["checkpoints"]:
        assert check_bundle(run, bundle) == [], bundle


MUTATIONS = {
    "parse": lambda s: s["blocks"].pop(0),
    "llm": lambda s: s.__setitem__("class_confidence", s["class_confidence"] + 0.1),
    "normalize": lambda s: s["issues_by_stage"].setdefault("validate", []).append(_issue("validate", "format:threadSize")),
    "dedupe": lambda s: s["duplicates"].append({"part_no": "X-1", "verdict": "suspected", "score": 0.7, "capped": True}),
}


@pytest.mark.parametrize("bundle", list(MUTATIONS))
def test_mismatch_is_caught(bundle: str) -> None:
    spec = "spec_03_bom_sts"
    run = gold_shaped_run(load_gold(spec), spec)
    run.state = copy.deepcopy(run.state)
    MUTATIONS[bundle](run.state)
    assert check_bundle(run, bundle) != []


FAILURE_SPEC = "spec_07_not_a_part"


@pytest.mark.parametrize("change", ["no_failure", "other_error", "reason_missing", "not_failed_in_db", "reason_without_error_name",
                                    "extra_class_mapping_call"])
def test_failure_mismatch_is_caught(change: str) -> None:
    """실패로 끝나는 사양서(KAN-119)의 failure 체크포인트: 실패하지 않았거나 다른 예외·이유·DB 상태면 잡는다."""
    run = gold_shaped_run(load_gold(FAILURE_SPEC), FAILURE_SPEC)
    assert check_bundle(run, "llm") == []
    if change == "no_failure":
        run.failure = None
    elif change == "other_error":
        run.failure = ValueError(str(run.failure))
    elif change == "reason_missing":
        run.failure = Exception("다른 이유")
    elif change == "not_failed_in_db":
        run.task_status = "in_review"
    elif change == "reason_without_error_name":
        run.failed_reason = str(run.failure)
    else:
        run.llm.calls["class_mapping"] = 2
    assert [e for e in check_bundle(run, "llm") if e.startswith("failure")] != []


@pytest.mark.parametrize("change", ["first_attempt", "retry_count"])
def test_spec01_retry_checks_are_split_between_llm_and_normalize(change: str) -> None:
    """spec_01: 첫 시도 결과는 llm 묶음, 재추출 횟수·두 번째 시도는 normalize 묶음이 본다."""
    spec = "spec_01_hexbolt_clean"
    run = gold_shaped_run(load_gold(spec), spec)
    if change == "first_attempt":
        run.state["extraction_attempts"][0]["props"]["strengthGrade"]["presence"] = "stated"
        assert check_bundle(run, "llm") != [] and check_bundle(run, "normalize") == []
    else:
        run.state["retry_count"] = 0
        assert check_bundle(run, "llm") == [] and check_bundle(run, "normalize") != []


@pytest.mark.parametrize(("stage", "code", "owner"), [("extract", "evidence_mismatch:length", "llm"),
                                                      ("validate", "format:threadSize", "normalize"),
                                                      ("dedupe", "duplicate_confirmed:-", "dedupe")])
def test_stage_issues_are_checked_only_by_their_bundle(stage: str, code: str, owner: str) -> None:
    """단계별 이슈는 그 단계를 맡은 묶음만 본다. Step 6에서 normalize를 켤 때 스텁 dedupe의 결과가 끼어들지 않는다.
    dedupe 묶음은 최종 정답(첫 검토 시점의 모든 이슈)도 보므로 어느 단계의 이슈든 잡는다."""
    spec = "spec_03_bom_sts"
    run = gold_shaped_run(load_gold(spec), spec)
    run.state["issues_by_stage"].setdefault(stage, []).append(_issue(stage, code))
    assert check_bundle(run, owner) != []
    for bundle in sorted({"llm", "normalize"} - {owner}):
        assert check_bundle(run, bundle) == [], bundle


def test_issues_in_an_unlisted_stage_fail() -> None:
    spec = "spec_03_bom_sts"
    run = gold_shaped_run(load_gold(spec), spec)
    run.state["issues_by_stage"]["review"] = [_issue("review", "invalid_decision:-")]
    assert all(check_bundle(run, b) != [] for b in ("llm", "normalize", "dedupe"))


def test_low_confidence_specs_check_final_answers_in_llm_bundle() -> None:
    spec = "spec_06_bolt_generic"
    run = gold_shaped_run(load_gold(spec), spec)
    run.state["class_code"] = "HexFlangeBolt"
    assert any(e.startswith("class_code") for e in check_bundle(run, "llm"))
