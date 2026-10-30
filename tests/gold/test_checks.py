"""gold 비교 함수 자체의 테스트. 묶음 테스트는 아직 xfail이라, 비교 함수가 늘 실패하는 버그가 있어도 드러나지 않는다.

gold 기대값을 그대로 옮긴 State는 모든 묶음을 통과하고, 값 하나만 바꾸면 그 묶음이 실패해야 한다.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from registry.llm.gold_llm import GoldLLM
from tests.gold.conftest import GOLD_DIR, SPECS, GoldRun, load_gold
from tests.gold.test_gold import CHECKS


def _issue(stage: str, code_prop: str) -> dict[str, Any]:
    code, prop = code_prop.split(":", 1)
    return {"stage": stage, "level": "warning", "prop_key": None if prop == "-" else prop, "code": code,
            "message": "", "data": None}


def gold_shaped_run(gold: dict[str, Any], stem: str) -> GoldRun:
    """gold의 기대값으로 첫 검토 시점 State를 꾸민다(그래프를 돌리지 않는다)."""
    cp = gold["checkpoints"]
    llm = GoldLLM.from_file(GOLD_DIR / f"{stem}.llm.json")
    llm.calls = {"class_mapping": 1, "extract": cp["extract"]["llm_calls"]}
    spn = cp["extract"]["doc_supplier_part_no"]
    state: dict[str, Any] = {
        "blocks": [{"block_id": b["block_id"], "kind": "text", "text": b["text_has"], "page": None,
                    "sheet": b.get("sheet"), "cell": None} for b in cp["parse"]["must_contain"]],
        "class_code": cp["map_class"]["class_code"],
        "class_confidence": cp["map_class"]["class_confidence"],
        "class_signals": {"distinguishing_ok": False, **cp["map_class"]["signals"]},
        "retry_count": cp["extract"]["retry_count"],
        "doc_supplier_part_no": {"value": spn, "raw_text": spn, "block_id": None, "confidence": 1.0} if spn else None,
        "normalized": {k: {"prop_key": k, "presence": "stated", "candidates": None, **v} for k, v in cp["normalize"].items()},
        "issues_by_stage": {stage: [_issue(stage, c) for c in codes] for stage, codes in cp["issues_by_stage"].items()},
        "duplicates": [{"class_code": "HexBolt", "matched": {}, "conflicts": {}, "part_values": {}, **d} for d in cp["dedupe"]],
        "overrides": {},
    }
    # 블록 수 하한을 채운다(must_contain에 없는 블록)
    state["blocks"] += [{"block_id": f"extra{i}", "kind": "text", "text": "", "page": None, "sheet": None, "cell": None}
                        for i in range(cp["parse"]["min_blocks"] - len(state["blocks"]))]
    return GoldRun(gold=gold, llm=llm, state=state, payload={"allowed_actions": list(cp["allowed_actions"])},
                   path=list(cp["path"]))


@pytest.mark.parametrize("spec", SPECS)
def test_gold_shaped_state_passes_every_bundle(spec: str) -> None:
    run = gold_shaped_run(load_gold(spec), spec)
    for bundle, check in CHECKS.items():
        assert check(run) == [], bundle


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
    assert CHECKS[bundle](run) != []
