"""gold test(PRD 13.1절): 사양서 × 체크포인트 묶음. 기대값은 data/gold/<spec>.json, LLM 출력은 <spec>.llm.json.

비교 규칙
- 객체는 gold에 적은 키만 비교한다(부분 일치). 목록은 길이와 순서까지 같아야 한다
- normalize는 속성 키 집합이 같아야 하고, issues_by_stage는 gold에 없는 단계에 이슈가 있으면 실패한다
- 이슈는 "<code>:<prop_key>"(prop_key가 없으면 "<code>:-")로 정렬해 비교한다
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from registry.lifecycle import active_issues
from registry.state import Issue
from tests.gold.conftest import BUNDLES, GOLD_STAGES, SPECS, GoldRun

FLOAT_TOLERANCE = 1e-9  # gold의 숫자는 규칙대로 반올림한 값이다. 부동소수 표현 차이만 허용한다


def issue_codes(issues: list[Issue]) -> list[str]:
    return sorted(f"{i['code']}:{i['prop_key'] or '-'}" for i in issues)


def diff(expected: Any, actual: Any, where: str) -> list[str]:
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{where}: 기대 {expected!r}, 실제 {actual!r}"]
        return [e for key, value in expected.items()
                for e in (diff(value, actual[key], f"{where}.{key}") if key in actual else [f"{where}.{key}: 실제에 없음"])]
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return [f"{where}: 기대 {expected!r}, 실제 {actual!r}"]
        return [e for i, (x, y) in enumerate(zip(expected, actual, strict=True)) for e in diff(x, y, f"{where}[{i}]")]
    if isinstance(expected, float) and isinstance(actual, int | float) and not isinstance(actual, bool):
        return [] if abs(expected - actual) <= FLOAT_TOLERANCE else [f"{where}: 기대 {expected!r}, 실제 {actual!r}"]
    same = type(expected) is type(actual) and expected == actual  # True와 1, "1"과 1을 같다고 보지 않는다
    return [] if same else [f"{where}: 기대 {expected!r}, 실제 {actual!r}"]


def check_parse(run: GoldRun) -> list[str]:
    cp = run.gold["checkpoints"]["parse"]
    blocks = run.state.get("blocks") or []
    errors = [] if len(blocks) >= cp["min_blocks"] else [f"parse: 블록 {len(blocks)}개 < {cp['min_blocks']}"]
    by_id = {b["block_id"]: b for b in blocks}
    for want in cp["must_contain"]:
        block = by_id.get(want["block_id"])
        if block is None:
            errors.append(f"parse: 블록 {want['block_id']} 없음")
            continue
        if want["text_has"] not in block["text"]:
            errors.append(f"parse.{want['block_id']}: {want['text_has']!r}이(가) {block['text']!r}에 없음")
        if "sheet" in want and block.get("sheet") != want["sheet"]:
            errors.append(f"parse.{want['block_id']}: 시트 기대 {want['sheet']!r}, 실제 {block.get('sheet')!r}")
    return errors


def check_llm(run: GoldRun) -> list[str]:
    cp = run.gold["checkpoints"]
    state = run.state
    mapped = {"class_code": state.get("class_code"), "class_confidence": state.get("class_confidence"),
              "signals": state.get("class_signals")}
    doc_spn = state.get("doc_supplier_part_no")
    extracted = {"llm_calls": run.llm.calls["extract"], "retry_count": state.get("retry_count", 0),
                 "doc_supplier_part_no": doc_spn["value"] if doc_spn else None}
    errors = diff(cp["map_class"], mapped, "map_class") + diff(cp["extract"], extracted, "extract")
    if run.llm.calls["class_mapping"] != 1:
        errors.append(f"map_class: LLM 호출 {run.llm.calls['class_mapping']}회(기대 1회)")
    return errors


def check_normalize(run: GoldRun) -> list[str]:
    cp = run.gold["checkpoints"]
    normalized = run.state.get("normalized") or {}
    errors = [] if set(normalized) == set(cp["normalize"]) else [
        f"normalize: 속성 기대 {sorted(cp['normalize'])}, 실제 {sorted(normalized)}"]
    errors += [e for key, want in cp["normalize"].items() if key in normalized
               for e in diff(want, normalized[key], f"normalize.{key}")]
    by_stage = run.state.get("issues_by_stage") or {}
    for stage in sorted(set(cp["issues_by_stage"]) | {s for s, issues in by_stage.items() if issues}):
        want, got = sorted(cp["issues_by_stage"].get(stage, [])), issue_codes(by_stage.get(stage) or [])
        if want != got:
            errors.append(f"issues_by_stage.{stage}: 기대 {want}, 실제 {got}")
    return errors


def check_dedupe(run: GoldRun) -> list[str]:
    gold, cp, state = run.gold, run.gold["checkpoints"], run.state
    duplicates = state.get("duplicates") or []
    errors = diff(cp["dedupe"], duplicates, "dedupe") + diff(cp["path"], run.path, "path")
    errors += diff(cp["allowed_actions"], (run.payload or {}).get("allowed_actions"), "allowed_actions")
    final = {
        "class_code": state.get("class_code"),
        "props": {k: v["value"] for k, v in (state.get("normalized") or {}).items()},
        "expected_issue_codes": issue_codes(active_issues(state)),
        "duplicate_of": duplicates[0]["part_no"] if duplicates else None,
        "duplicate_verdict": duplicates[0]["verdict"] if duplicates else None,
    }
    for key, actual in final.items():
        want = sorted(gold[key]) if key == "expected_issue_codes" else gold[key]
        if key == "props" and set(want) != set(actual):
            errors.append(f"props: 속성 기대 {sorted(want)}, 실제 {sorted(actual)}")
        errors += diff(want, actual, key)
    return errors


CHECKS: dict[str, Callable[[GoldRun], list[str]]] = {
    "parse": check_parse, "llm": check_llm, "normalize": check_normalize, "dedupe": check_dedupe,
}
assert set(CHECKS) == set(BUNDLES)


def bundle_params() -> list[Any]:
    xfail = pytest.mark.xfail(strict=True, reason="아직 이 묶음을 맡은 Step 전(GOLD_STAGES에 없음)")
    return [pytest.param(spec, bundle, id=f"{spec}-{bundle}", marks=() if bundle in GOLD_STAGES else xfail)
            for spec in SPECS for bundle in BUNDLES]


def test_gold_files_exist() -> None:
    assert len(SPECS) == 8


@pytest.mark.parametrize("spec", SPECS)
def test_runs_to_first_review(spec: str, gold_run: Callable[[str], GoldRun]) -> None:
    """묶음과 상관없이 실행 환경 자체는 항상 동작해야 한다(xfail이 환경 고장을 가리지 않게)."""
    run = gold_run(spec)
    assert run.payload is not None, "첫 검토 interrupt에서 멈추지 않았다"
    assert run.path[-1] == "review"
    assert run.state["status"] == "in_review"


@pytest.mark.parametrize(("spec", "bundle"), bundle_params())
def test_gold(spec: str, bundle: str, gold_run: Callable[[str], GoldRun]) -> None:
    errors = CHECKS[bundle](gold_run(spec))
    assert not errors, f"{spec} · {bundle}\n" + "\n".join(errors)
