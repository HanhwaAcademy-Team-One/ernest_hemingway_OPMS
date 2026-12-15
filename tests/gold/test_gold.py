"""gold test(PRD 13.1절): 정답지에 있는 (사양서, 묶음) 쌍마다 검사한다. 기대값은 data/gold/<spec>.json, LLM 출력은 <spec>.llm.json.

정답지의 checkpoints는 묶음(parse·llm·normalize·dedupe) → 체크포인트 이름 → 기대값이다. 각 체크포인트는 그 기대값이
처음 참이 되는 Step의 묶음에 둔다(예: 재추출 루프는 normalize 묶음, 단계별 이슈는 그 단계의 묶음, 저신뢰 경로는
normalize·dedupe 묶음이 없다).
final_answers는 정답 필드(class_code, props …)를 그 묶음에서 검사하라는 표시다.

여러 부품 사양서(spec_09·10, CR-012 4.9절)는 후보마다 같은 검사를 하고(id `spec_09-c3-dedupe`), 문서 단위 plan 묶음이 확인 전
분할안(방법·후보 수·블록 id·reasons·확인 필요·표시 이름)을 gold plan과 비교한다. 표시 이름은 표 행 후보가 첫 블록 텍스트, 제목 섹션
후보가 제목 글자(마크다운 `#` 표시 없이)다.

비교 규칙
- 객체는 gold에 적은 키만 비교한다(부분 일치). 목록은 길이와 순서까지 같아야 한다
- normalize는 속성 키 집합이 같아야 한다
- issues_by_stage는 그 묶음에 적은 단계만 비교하고, 어느 묶음에도 적지 않은 단계에 이슈가 있으면 실패한다
- 이슈는 "<code>:<prop_key>"(prop_key가 없으면 "<code>:-")로 정렬해 비교한다
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from registry.config import load_settings
from registry.lifecycle import active_issues
from registry.llm.gold_llm import GoldLLM
from registry.parsing.base import build_parsers
from registry.split import needs_confirmation
from registry.state import Issue
from tests.conftest import TEST_ENV
from tests.gold.conftest import (
    BUNDLES,
    GOLD_STAGES,
    MULTI_SPECS,
    PLAN_BUNDLE,
    SPEC_DIR,
    SPECS,
    GoldRun,
    MultiGoldRun,
    gold_candidates,
    load_gold,
)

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


def check_parse(run: GoldRun, cp: dict[str, Any]) -> list[str]:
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


def check_map_class(run: GoldRun, cp: dict[str, Any]) -> list[str]:
    state = run.state
    mapped = {"class_code": state.get("class_code"), "class_confidence": state.get("class_confidence"),
              "signals": state.get("class_signals")}
    errors = diff(cp, mapped, "map_class")
    if run.llm.calls["class_mapping"] != 1:
        errors.append(f"map_class: LLM 호출 {run.llm.calls['class_mapping']}회(기대 1회)")
    return errors


def check_extract(run: GoldRun, cp: dict[str, Any]) -> list[str]:
    """있는 키만 본다: llm_calls(추출 LLM 호출 수), retry_count, doc_supplier_part_no, doc_supplier(문서에서 읽은 협력사 이름),
    attempts(시도 번호 → 속성별 기대)."""
    state = run.state
    doc_spn, doc_supplier = state.get("doc_supplier_part_no"), state.get("doc_supplier")
    actual = {"llm_calls": run.llm.calls["extract"], "retry_count": state.get("retry_count", 0),
              "doc_supplier_part_no": doc_spn["value"] if doc_spn else None,
              "doc_supplier": doc_supplier["value"] if doc_supplier else None}
    errors = diff({k: v for k, v in cp.items() if k != "attempts"}, actual, "extract")
    attempts = state.get("extraction_attempts") or []
    for index, props in (cp.get("attempts") or {}).items():
        i = int(index)
        if i >= len(attempts):
            errors.append(f"extract.attempts[{i}]: 시도가 {len(attempts)}번뿐")
            continue
        errors += diff(props, attempts[i]["props"], f"extract.attempts[{i}]")
    return errors


def check_normalize(run: GoldRun, cp: dict[str, Any]) -> list[str]:
    normalized = run.state.get("normalized") or {}
    errors = [] if set(normalized) == set(cp) else [f"normalize: 속성 기대 {sorted(cp)}, 실제 {sorted(normalized)}"]
    return errors + [e for key, want in cp.items() if key in normalized for e in diff(want, normalized[key], f"normalize.{key}")]


def check_quote(run: GoldRun, cp: dict[str, Any]) -> list[str]:
    """견적(협력사·단가) 정규화 결과. normalize와 같은 규칙: 키 집합이 같아야 하고, 키마다 gold에 적은 필드(value·raw_value 등)만 본다."""
    quote = run.state.get("quote") or {}
    errors = [] if set(quote) == set(cp) else [f"quote: 키 기대 {sorted(cp)}, 실제 {sorted(quote)}"]
    return errors + [e for key, want in cp.items() if key in quote for e in diff(want, quote[key], f"quote.{key}")]


def check_issues_by_stage(run: GoldRun, cp: dict[str, Any]) -> list[str]:
    by_stage = run.state.get("issues_by_stage") or {}
    listed = {s for bundle in run.gold["checkpoints"].values() for s in bundle.get("issues_by_stage", {})}
    unlisted = {s for s, issues in by_stage.items() if issues and s not in listed}
    errors = []
    for stage in sorted(set(cp) | unlisted):
        want, got = sorted(cp.get(stage, [])), issue_codes(by_stage.get(stage) or [])
        if want != got:
            errors.append(f"issues_by_stage.{stage}: 기대 {want}, 실제 {got}")
    return errors


def check_dedupe(run: GoldRun, cp: list[dict[str, Any]]) -> list[str]:
    return diff(cp, run.state.get("duplicates") or [], "dedupe")


def check_path(run: GoldRun, cp: list[str]) -> list[str]:
    return diff(cp, run.path, "path")


def check_allowed_actions(run: GoldRun, cp: list[str]) -> list[str]:
    return diff(cp, (run.payload or {}).get("allowed_actions"), "allowed_actions")


def check_failure(run: GoldRun, cp: dict[str, Any]) -> list[str]:
    """실패로 끝나는 사양서(KAN-119): 기대한 예외로 기대한 단계에서 멈추고, 운영 DB에 failed와 이유가 남는다."""
    if run.failure is None:
        return [f"failure: 실패하지 않았다(기대 {cp['error']}, 단계 {cp['stage']})"]
    errors = []
    if type(run.failure).__name__ != cp["error"] or cp["reason_has"] not in str(run.failure):
        errors.append(f"failure: 기대 {cp['error']}({cp['reason_has']!r} 포함), 실제 {type(run.failure).__name__}({run.failure})")
    if run.task_status != "failed" or not (run.failed_reason or "").startswith(f"{cp['error']}: "):
        errors.append(f"failure: 운영 DB 기대 failed·'{cp['error']}: …', 실제 {run.task_status}·{run.failed_reason!r}")
    if run.llm.calls["class_mapping"] != 1:
        errors.append(f"failure: map_class LLM 호출 {run.llm.calls['class_mapping']}회(기대 1회)")
    return errors


def check_final_answers(run: GoldRun, fields: list[str]) -> list[str]:
    gold, state = run.gold, run.state
    duplicates = state.get("duplicates") or []
    actual = {
        "class_code": state.get("class_code"),
        "props": {k: v["value"] for k, v in (state.get("normalized") or {}).items()},
        "expected_issue_codes": issue_codes(active_issues(state)),
        "duplicate_of": duplicates[0]["part_no"] if duplicates else None,
        "duplicate_verdict": duplicates[0]["verdict"] if duplicates else None,
    }
    errors = []
    for key in fields:
        want = sorted(gold[key]) if key == "expected_issue_codes" else gold[key]
        if key == "props" and set(want) != set(actual["props"]):
            errors.append(f"props: 속성 기대 {sorted(want)}, 실제 {sorted(actual['props'])}")
        errors += diff(want, actual[key], key)
    return errors


CHECKS: dict[str, Callable[[GoldRun, Any], list[str]]] = {
    "parse": check_parse, "map_class": check_map_class, "extract": check_extract, "normalize": check_normalize,
    "quote": check_quote, "issues_by_stage": check_issues_by_stage, "dedupe": check_dedupe, "path": check_path,
    "allowed_actions": check_allowed_actions, "final_answers": check_final_answers, "failure": check_failure,
}


def check_bundle(run: GoldRun, bundle: str) -> list[str]:
    return [e for name, expected in run.gold["checkpoints"][bundle].items() for e in CHECKS[name](run, expected)]


def bundle_label(spec: str, bundle: str, candidate_no: int | None = None) -> str:
    """실패·XPASS 메시지에 쓰는 '사양서(후보) · 묶음(체크포인트 목록)'."""
    item = gold_candidates(spec)[0 if candidate_no is None else candidate_no - 1]
    who = spec if candidate_no is None else f"{spec} 후보 {candidate_no}"
    return f"{who} · {bundle} 묶음({', '.join(item['checkpoints'][bundle])})"


def bundle_params() -> list[Any]:
    """정답지에 있는 (사양서, 묶음)만. 여러 부품 사양서는 후보마다(id `spec_09-c3-dedupe`). GOLD_STAGES에 없는 묶음은 xfail(strict=True).
    XPASS(아직 켜지 않은 묶음이 통과)면 어느 체크포인트가 미리 맞았는지 사유에 보인다."""
    def xfail(spec: str, bundle: str, number: int | None) -> Any:
        return pytest.mark.xfail(
            strict=True, reason=f"{bundle_label(spec, bundle, number)}: 아직 이 묶음을 맡은 Step 전(GOLD_STAGES에 없음)")

    return [pytest.param(spec, bundle, number, id=f"{spec}-{bundle}" if number is None else f"{spec}-c{number}-{bundle}",
                         marks=() if bundle in GOLD_STAGES else xfail(spec, bundle, number))
            for spec, number in candidate_params() for bundle in gold_candidates(spec)[0 if number is None else number - 1]["checkpoints"]]


def candidate_params() -> list[tuple[str, int | None]]:
    """(사양서, 후보 번호). 단일 형식 사양서의 후보 번호는 None이다."""
    return [*((spec, None) for spec in SPECS),
            *((spec, int(item["candidate_no"])) for spec in MULTI_SPECS for item in gold_candidates(spec))]


def plan_actual(run: MultiGoldRun) -> dict[str, Any]:
    """운영 DB에 기록된 분할안(확인 전)을 gold plan과 같은 모양으로 꾸민다. method·후보는 권고한 안(split)이다."""
    option = run.proposal.split
    assert option is not None, "분할안에 나눌 안(split)이 없다"
    return {"method": option.method, "candidate_count": len(option.candidates), "recommended": run.proposal.recommended,
            "reasons": list(run.proposal.reasons), "needs_confirmation": needs_confirmation(run.proposal),
            "candidates": [{"candidate_no": c.candidate_no, "block_ids": c.block_ids, "common_block_ids": c.common_block_ids,
                            "label": c.label} for c in option.candidates]}


def test_gold_files_exist() -> None:
    assert (len(SPECS), len(MULTI_SPECS)) == (12 + 7, 2)  # 단일 형식 12(spec_11은 KAN-115, spec_12~14는 KAN-121) + 견적서 7(quote_01~07, 협력사·단가) + 다중 후보 형식 2


@pytest.mark.parametrize("spec", [*SPECS, *MULTI_SPECS])
def test_bundles_and_checkpoints_are_known(spec: str) -> None:
    """다중 후보 사양서는 후보마다 같은 검사를 한다."""
    for item in gold_candidates(spec):
        checkpoints = item["checkpoints"]
        assert list(checkpoints) == [b for b in BUNDLES if b in checkpoints]
        names = [name for bundle in checkpoints.values() for name in bundle]
        assert set(names) <= set(CHECKS)
        # 실패로 끝나는 사양서(failure)는 map_class 결과·허용 조치가 없다(KAN-119)
        for once in ("parse", "failure", "path", "final_answers") if "failure" in names else (
                "parse", "map_class", "path", "allowed_actions", "final_answers"):
            assert names.count(once) == 1, once


@pytest.mark.parametrize("spec", MULTI_SPECS)
def test_multi_plan_matches_the_parsed_document(spec: str) -> None:
    """서비스 없이 본다: gold plan의 블록 id가 실제 파서가 내는 id이고, 자기 블록과 공통 블록이 문서 전체를 나누며,
    후보가 보는 블록(자기 + 공통, 원문 순서)이 그 후보의 parse 기대값을 만족한다."""
    gold = load_gold(spec)
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    blocks = build_parsers(settings.upload, settings.split).parse(SPEC_DIR / gold["source"])
    ids = [b["block_id"] for b in blocks]
    rows = gold["plan"]["candidates"]
    common = rows[0]["common_block_ids"]
    assert all(row["common_block_ids"] == common for row in rows)
    assert sorted([*(b for row in rows for b in row["block_ids"]), *common], key=ids.index) == ids
    for row, item in zip(rows, gold_candidates(spec), strict=True):
        visible = [b for b in blocks if b["block_id"] in {*row["block_ids"], *row["common_block_ids"]}]
        run = GoldRun(gold=item, llm=GoldLLM({}), state={"blocks": visible}, payload=None, path=[])
        assert check_bundle(run, "parse") == []
        first = next(b for b in blocks if b["block_id"] == row["block_ids"][0])
        if gold["plan"]["method"] == "table_rows":  # 표 행 후보의 표시 이름은 첫 블록 텍스트. 제목 섹션 후보는 제목 글자(test_gold_plan이 본다)
            assert row["label"] == first["text"][:settings.split.label_max_chars]
        else:
            assert row["label"] in first["text"]


@pytest.mark.parametrize(("spec", "number"), candidate_params(),
                         ids=[spec if n is None else f"{spec}-c{n}" for spec, n in candidate_params()])
def test_runs_to_first_review(spec: str, number: int | None, gold_run: Callable[..., GoldRun]) -> None:
    """묶음과 상관없이 실행 환경 자체는 항상 동작해야 한다(xfail이 환경 고장을 가리지 않게). 여러 부품 사양서는 후보마다.
    분할 확인(spec_01~08은 확인 없이 처리됨)도 여기서 본다: 그래프를 돌린 실행이 분할 확인 대기로 끝나지 않았다."""
    run = gold_run(spec, number)
    failure = run.gold["checkpoints"]["llm"].get("failure")
    if failure is not None:  # 실패로 끝나는 사양서(KAN-119): 검토에 닿지 않고 그 단계에서 멈춘다
        assert run.failure is not None and run.payload is None, "실패하지 않았다"
        assert run.path[-1] == failure["stage"] and not run.plan_pending and run.candidate_no == number
        return
    assert run.payload is not None, "첫 검토 interrupt에서 멈추지 않았다"
    assert run.path[-1] == "review"
    assert run.state["status"] == "in_review"
    assert not run.plan_pending
    assert run.candidate_no == number


@pytest.mark.parametrize(("spec", "bundle", "number"), bundle_params())
def test_gold(spec: str, bundle: str, number: int | None, gold_run: Callable[..., GoldRun]) -> None:
    errors = check_bundle(gold_run(spec, number), bundle)
    assert not errors, f"{bundle_label(spec, bundle, number)}\n" + "\n".join(errors)


# ---------------------------------------------------------------- 여러 부품 사양서: plan 묶음과 분할 확인(CR-012 4.9절·v1.4)


@pytest.mark.parametrize("spec", MULTI_SPECS)
def test_multi_spec_waits_for_confirmation_before_anything_is_created(
        spec: str, gold_multi_run: Callable[[str], MultiGoldRun]) -> None:
    """spec_09·10은 확인 없이 진행하지 않는다: 첫 시작은 확인 대기(uploaded)로 끝나고, 형제 검토 건도 체크포인트도 없다."""
    run = gold_multi_run(spec)
    assert (run.first.status, run.first.plan_pending, run.first.payload) == ("uploaded", True, None)
    assert run.tasks_before_confirm == 1 and not run.thread_before_confirm


@pytest.mark.parametrize("spec", [pytest.param(spec, id=spec, marks=() if PLAN_BUNDLE in GOLD_STAGES else pytest.mark.xfail(
    strict=True, reason=f"{spec} · plan 묶음: 아직 이 묶음을 맡은 Step 전(GOLD_STAGES에 없음)")) for spec in MULTI_SPECS])
def test_gold_plan(spec: str, gold_multi_run: Callable[[str], MultiGoldRun]) -> None:
    """plan 묶음: 실제 분할안(방법·후보 수·블록 id·reasons·확인 필요·표시 이름)이 gold plan과 같고, 확정 계획의 후보가 분할안의 안과 같다."""
    run = gold_multi_run(spec)
    errors = diff(run.gold["plan"], plan_actual(run), "plan")
    assert run.proposal.split is not None and run.plan.candidates == run.proposal.split.candidates
    assert (run.plan.method, len(run.plan.candidates)) == (run.gold["plan"]["method"], run.gold["plan"]["candidate_count"])
    assert not errors, f"{spec} · plan 묶음\n" + "\n".join(errors)
