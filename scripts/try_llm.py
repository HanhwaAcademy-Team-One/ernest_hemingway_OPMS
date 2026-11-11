"""실제 모델로 사양서 8건을 여러 번 돌려 gold의 고정 LLM 출력(data/gold/<spec>.llm.json)과 나란히 본다(PRD Step 5).

uv run python scripts/try_llm.py [--rounds 3] [--spec spec_03_bom_sts]   (.env의 LLM_MODEL·OPENAI_API_KEY를 쓴다. API 비용이 든다)

반복 통과 기준(회마다)
- class_code가 gold와 같다(spec_06은 HexBolt 또는 null). spec_07은 사양서가 아니라 map_class가 MappingFailed로 끝나야 한다(KAN-119)
- 첫 추출의 속성마다 presence·ambiguous가 gold와 같고, stated 값의 raw_text가 그 블록 원문에 있다.
  ambiguous는 양쪽 모두 부록 A.4 안전장치(어휘표 해소 포함)를 거친 extract 이슈로 비교한다
- 완료 기준이 이름을 들어 확인하는 값(VALUE_CHECKS)이 gold와 같다(띄어쓰기 차이는 허용)
confidence 숫자는 판정에 쓰지 않는다. spec_01의 강도 등급은 첫 시도에서 찾는지 결과만 보고한다(REPORT_ONLY).
첫 추출에서 gold의 재추출 대상을 찾지 못하면 재추출도 실제 모델로 돌려 gold의 두 번째 응답과 비교한다.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from typing import Any

from langchain_core.tracers.langchain import wait_for_all_tracers
from langgraph.runtime import ExecutionInfo, Runtime

from registry.config import PROJECT_ROOT, get_settings
from registry.context import RegistryContext, require
from registry.evidence import in_block, squash
from registry.issues import make_issue
from registry.llm.client import CallBudget, SettingsChatModel, get_chat_model
from registry.llm.gold_llm import single_form_stems
from registry.llm.schemas import ExtractionOutput
from registry.nodes.extract import extract, safeguard
from registry.nodes.map_class import MappingFailed, map_class
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.state import Block

GOLD_DIR = PROJECT_ROOT / "data" / "gold"
SPEC_DIR = PROJECT_ROOT / "data" / "specs"
ACCEPTED_CLASSES = {"spec_06_bolt_generic": {"HexBolt", None}}  # 표기만으로 확정할 수 없는 문서(PRD Step 5 완료 기준)
VALUE_CHECKS = {("spec_03_bom_sts", "material"), ("spec_02_hexbolt_variant", "threadSize")}  # 변환하지 않았는지 본다
REPORT_ONLY = {("spec_01_hexbolt_clean", "strengthGrade")}  # 첫 시도에서 찾든 못 찾든 정답에 닿는다
SCRIPT_CALL_LIMIT = 10_000  # 스크립트는 노드를 직접 부른다. 실행당 상한은 그래프 테스트가 본다


def make_context() -> RegistryContext:
    settings = get_settings()
    return RegistryContext(settings=settings, ontology=FileOntologySource(PROJECT_ROOT / "ontology"),
                           parsers=build_parsers(settings.upload, settings.split), llm=get_chat_model(settings),
                           llm_budget=CallBudget(SCRIPT_CALL_LIMIT))


def runtime(ctx: RegistryContext) -> Runtime[RegistryContext]:
    return Runtime(context=ctx, execution_info=ExecutionInfo(checkpoint_id="try", checkpoint_ns="", task_id="try",
                                                             thread_id="try_llm", run_id=str(uuid.uuid4())))


def compare_props(stem: str, gold: list[dict[str, Any]], got: dict[str, Any],
                  blocks: dict[str, Block]) -> tuple[list[str], list[str]]:
    """(실패 이유, 보고만 할 차이). ambiguous는 이슈로 따로 본다."""
    failures: list[str] = []
    notes: list[str] = []
    for want in gold:
        key = want["prop_key"]
        pv = got[key]
        diffs = []
        if pv["presence"] != want["presence"]:
            diffs.append(f"presence {want['presence']} → {pv['presence']}")
        if pv["presence"] == "stated" and not in_block(blocks, pv["evidence"]["block_id"], pv["evidence"]["raw_text"]):
            diffs.append(f"raw_text {pv['evidence']['raw_text']!r}이(가) 블록 {pv['evidence']['block_id']}에 없음")
        if (stem, key) in VALUE_CHECKS and squash(str(pv["value"])) != squash(str(want["value"])):
            diffs.append(f"value {want['value']!r} → {pv['value']!r}")
        (notes if (stem, key) in REPORT_ONLY else failures).extend(f"{key}: {d}" for d in diffs)
    return failures, notes


def ambiguous_keys(result: dict[str, Any]) -> set[str]:
    return {i["prop_key"] for i in result["issues_by_stage"]["extract"] if i["code"] == "ambiguous"}


def shown(pv: dict[str, Any]) -> tuple[Any, ...]:
    return pv["presence"], pv["value"], pv["unit"], pv["evidence"]["raw_text"]


def run_spec(ctx: RegistryContext, stem: str) -> dict[str, Any]:
    gold = json.loads((GOLD_DIR / f"{stem}.json").read_text(encoding="utf-8"))
    llm_gold = json.loads((GOLD_DIR / f"{stem}.llm.json").read_text(encoding="utf-8"))
    blocks = require(ctx.parsers, "parsers").parse(SPEC_DIR / gold["source"])
    state: Any = {"blocks": blocks, "ontology_version": require(ctx.ontology, "ontology").current_version()}
    gold_class = llm_gold["class_mapping"]["class_code"]
    expects_failure = "failure" in gold["checkpoints"]["llm"]  # 사양서가 아닌 문서: map_class가 MappingFailed로 끝나야 한다
    try:
        mapped = map_class(state, runtime(ctx))
    except MappingFailed as exc:
        return {"class_code": None, "gold_class_code": gold_class, "confidence": 0.0, "props": {}, "notes": [str(exc)],
                "failures": [] if expects_failure else [f"사양서인데 MappingFailed: {exc}"]}
    if expects_failure:
        return {"class_code": mapped["class_code"], "gold_class_code": gold_class, "confidence": mapped["class_confidence"],
                "props": {}, "notes": [], "failures": ["사양서가 아니므로 MappingFailed여야 하는데 실패하지 않았다"]}
    accepted = ACCEPTED_CLASSES.get(stem, {gold_class})
    report: dict[str, Any] = {"class_code": mapped["class_code"], "gold_class_code": gold_class,
                              "confidence": mapped["class_confidence"], "failures": [], "notes": [], "props": {}}
    if mapped["class_code"] not in accepted:
        report["failures"].append(f"class_code {mapped['class_code']} (기대 {sorted(map(str, accepted))})")
    if not llm_gold["extract"]:
        return report
    by_id = {b["block_id"]: b for b in blocks}
    state = {**state, "class_code": gold["class_code"], "retry_count": 0}  # 추출은 gold 클래스로(spec_06은 set_class 이후)
    first = extract(state, runtime(ctx))
    gold_first = llm_gold["extract"][0]
    failures, notes = compare_props(stem, gold_first["props"], first["extracted"], by_id)
    want_ambiguous = gold_ambiguous(ctx, gold["class_code"], gold_first, by_id)
    if ambiguous_keys(first) != want_ambiguous:
        failures.append(f"ambiguous {sorted(want_ambiguous)} → {sorted(ambiguous_keys(first))}")
    want_spn = (gold_first["supplier_part_no"] or {}).get("value")
    got_spn = (first["doc_supplier_part_no"] or {}).get("value")
    if want_spn != got_spn:
        failures.append(f"supplier_part_no {want_spn!r} → {got_spn!r}")
    report["props"] = {k: shown(v) for k, v in first["extracted"].items()}
    if len(llm_gold["extract"]) > 1:  # gold가 재추출 경로다. 첫 시도에서 못 찾은 대상만 다시 묻는다
        targets = [p["prop_key"] for p in llm_gold["extract"][1]["props"]
                   if first["extracted"][p["prop_key"]]["presence"] == "not_found"]
        notes.append(f"첫 시도에서 못 찾은 재추출 대상: {targets or '없음(재추출 안 함)'}")
        if targets:
            issues = [make_issue("validate", "missing_required", k, f"필수 속성 {k}의 값이 없습니다", level="error")
                      for k in targets]
            second = extract({**state, **first, "retry_targets": targets, "issues_by_stage": {"validate": issues}},
                             runtime(ctx))
            gold_second = [p for p in llm_gold["extract"][1]["props"] if p["prop_key"] in targets]
            retry_failures, _ = compare_props(stem, gold_second, second["extracted"], by_id)
            failures += [f"재추출 {f}" for f in retry_failures]
            report["props"].update({k: shown(second["extracted"][k]) for k in targets})
    report["failures"] += failures
    report["notes"] += notes
    return report


def gold_ambiguous(ctx: RegistryContext, class_code: str, gold_out: dict[str, Any], blocks: dict[str, Block]) -> set[str]:
    """gold의 추출 응답을 같은 안전장치에 넣었을 때 남는 ambiguous 속성."""
    ontology = require(ctx.ontology, "ontology")
    snapshot = ontology.load(ontology.current_version())
    specs = {s["prop_key"]: s for s in snapshot.property_specs(class_code)}
    _, issues = safeguard(ExtractionOutput.model_validate(gold_out), snapshot, specs, list(specs), blocks,
                          require(ctx.settings, "settings").extract, None)
    return {i["prop_key"] for i in issues if i["code"] == "ambiguous"}


def gold_props(stem: str) -> dict[str, tuple[Any, ...]]:
    """gold의 추출 응답(재추출 반영)을 속성별로 한 줄씩."""
    llm_gold = json.loads((GOLD_DIR / f"{stem}.llm.json").read_text(encoding="utf-8"))
    merged: dict[str, tuple[Any, ...]] = {}
    for out in llm_gold["extract"][:2]:
        for p in out["props"]:
            if p["presence"] != "not_found" or p["prop_key"] not in merged:
                merged[p["prop_key"]] = (p["presence"], p["value"], p["unit"], p["raw_text"])
    return merged


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--spec", action="append", help="특정 사양서만(파일 이름에서 확장자를 뺀 것)")
    args = parser.parse_args()
    ctx = make_context()
    model = ctx.llm
    assert isinstance(model, SettingsChatModel)
    stems = single_form_stems(args.spec or sorted(p.name.removesuffix(".json") for p in GOLD_DIR.glob("*.json")
                                                  if ".llm." not in p.name), GOLD_DIR, print)
    print(f"모델 {model.model}, 설정 {model.params}, {len(stems)}건 × {args.rounds}회")
    passed: dict[str, int] = {}
    try:
        for stem in stems:
            print(f"\n=== {stem}")
            for key, value in gold_props(stem).items():
                print(f"  gold  {key:18} {value}")
            passed[stem] = 0
            for rnd in range(1, args.rounds + 1):
                report = run_spec(ctx, stem)
                ok = not report["failures"]
                passed[stem] += ok
                print(f"  [{rnd}] {'통과' if ok else '실패'}  class={report['class_code']} (gold {report['gold_class_code']}) "
                      f"점수={report['confidence']}")
                for key, value in report["props"].items():
                    print(f"      {key:18} {value}")
                for line in report["failures"]:
                    print(f"      ✗ {line}")
                for line in report["notes"]:
                    print(f"      · {line}")
    finally:
        wait_for_all_tracers()
    print(f"\n모델이 거부해 뺀 설정: {model.dropped or '없음'}")
    print("요약: " + ", ".join(f"{s} {n}/{args.rounds}" for s, n in passed.items()))
    return 0 if all(n == args.rounds for n in passed.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
