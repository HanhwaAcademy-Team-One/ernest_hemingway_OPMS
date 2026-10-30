"""04 normalize. overrides > extracted를 속성별로 병합한 뒤 코드로 정규화한다(PRD 7절, Step 6). LLM을 부르지 않는다.

공통(순서대로): ① stated_none이면 개념형은 그 체계의 '해당 없음' 개념, 그 외는 null ② stated인데 값 전체가 null 표기면 null
자료형별(property_specs의 datatype으로만 판단):
- decimal: 숫자·단위를 읽고 units.csv로 기준 단위에 맞춘 뒤 decimal_places 자리로 반올림. 단위가 없으면 기준 단위로 간주
  (assume_unit이면 note만, 아니면 unit_assumed). 바꿀 수 없으면 unit_unconvertible. 숫자로 못 읽으면 원문을 두고 validate가 format
- concept: resolve_term. 선택 가능한 개념 하나면 코드, 모호하면 value=None·candidates + ambiguous, 못 풀면 value=None(5절 불변식)
- string: NFKC·공백 정리. pattern에 맞지 않으면 value_patterns, 추정 변환이면 inferred
raw_value·raw_unit에는 정규화 전 값(LLM 또는 사람이 준 그대로)을 남기고 methods에 "code"를 더한다. 사람 값도 같은 규칙을 거친다.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from langgraph.runtime import Runtime

from registry.config import NormalizeSettings
from registry.context import RegistryContext, require, resolve_context
from registry.issues import make_issue
from registry.ontology.compiled import CompiledOntology
from registry.state import Issue, PipelineState, PropValue

# "30", "30.0", "30 mm", "L=30mm", "길이: 0.98 inch" — 앞의 이름표(= 또는 :)는 버리고 숫자와 단위만 읽는다
NUMBER_WITH_UNIT = re.compile(r"(?:[^\W\d_][\w ]*?\s*[=:]\s*)?([-+]?\d+(?:\.\d+)?)\s*([^\d\s].*?)?")


class Result:
    """한 속성의 정규화 결과. 노드 함수가 PropValue와 이슈로 바꾼다."""

    def __init__(self, value: str | float | None, unit: str | None = None) -> None:
        self.value, self.unit = value, unit
        self.candidates: list[str] | None = None
        self.notes: list[str] = []
        self.null_token = False  # 원문 값이 null 표기였다(raw_value를 비운다)
        self.issues: list[tuple[str, str, dict[str, Any] | None]] = []  # (code, message, data)


def clean_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def is_null_token(text: str, cfg: NormalizeSettings) -> bool:
    return text.casefold() in {t.casefold() for t in cfg.null_tokens}


def round_value(value: float, places: int) -> float:
    return float(Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def normalize_decimal(text: str, raw_unit: str | None, spec: dict[str, Any], snapshot: CompiledOntology,
                      cfg: NormalizeSettings) -> Result:
    match = NUMBER_WITH_UNIT.fullmatch(text[: cfg.max_value_length])
    if match is None:
        return Result(text)  # 숫자가 아니면 원문 그대로. validate가 format으로 알린다
    number, unit = float(match.group(1)), raw_unit or match.group(2)
    canonical, label = spec["canonical_unit"], spec["label"]
    if canonical is None:
        return Result(round_value(number, cfg.decimal_places), unit)
    if unit is None:
        result = Result(round_value(number, cfg.decimal_places), canonical)
        result.notes.append(f"단위 없음, 기준 단위({canonical})로 간주")
        if not spec["assume_unit"]:
            result.issues.append(("unit_assumed", f"{label} {match.group(1)}에 단위가 없어 {canonical}로 간주했습니다",
                                  {"canonical_unit": canonical}))
        return result
    converted = snapshot.convert_unit(number, unit, canonical)
    if converted is None:
        result = Result(None)
        result.issues.append(("unit_unconvertible", f"{label}의 단위 '{unit}'을(를) {canonical}로 바꿀 수 없습니다",
                              {"unit": unit, "canonical_unit": canonical}))
        return result
    return Result(round_value(converted, cfg.decimal_places), canonical)


def normalize_concept(text: str, spec: dict[str, Any], snapshot: CompiledOntology) -> Result:
    found = snapshot.resolve_term(spec["prop_key"], text)
    if found["code"] is not None:
        return Result(found["code"])
    result = Result(None)
    if found["ambiguous"]:
        result.candidates = list(found["candidates"])
        result.issues.append(("ambiguous", f"{spec['label']} '{text}'은(는) {'·'.join(found['candidates'])} 중 하나입니다",
                              {"candidates": list(found["candidates"])}))
    return result


def normalize_string(text: str, spec: dict[str, Any], snapshot: CompiledOntology) -> Result:
    pattern = spec["pattern"]
    if pattern is None or re.match(pattern, text):
        return Result(text)
    applied = snapshot.apply_value_patterns(spec["prop_key"], text)
    if applied is None:
        return Result(text)  # 형식이 맞지 않으면 원문 그대로. validate가 format으로 알린다
    result = Result(applied["value"])
    if applied["inferred"]:
        result.notes.append(f"'{text}'을(를) {applied['value']}(으)로 추정")
        result.issues.append(("inferred", f"{spec['label']} '{text}'을(를) {applied['value']}(으)로 추정했습니다",
                              {"from": text, "to": applied["value"]}))
    return result


def raw_of(pv: PropValue) -> str | None:
    """정규화 전 값. 추출값은 raw_value = value, 사람 값은 raw_value = str(value)다."""
    if pv.get("raw_value") is not None:
        return pv["raw_value"]
    return None if pv.get("value") is None else str(pv["value"])


def normalize_value(pv: PropValue, spec: dict[str, Any] | None, snapshot: CompiledOntology,
                    cfg: NormalizeSettings) -> Result:
    raw = raw_of(pv)
    if pv["presence"] == "stated_none":
        result = Result(snapshot.none_concept(spec["prop_key"]) if spec and spec["datatype"] == "concept" else None)
        result.notes.append("원문이 해당 없음을 명시")
        return result
    if raw is None:
        return Result(None)
    text = clean_text(raw)
    if is_null_token(text, cfg):
        result = Result(None)
        result.null_token = True
        result.notes.append(f"null 표기 '{text}'을(를) 값 없음으로 읽음")
        return result
    if spec is None:  # 현재 명세에 없는 속성(버전 재고정 등). validate가 unknown_property로 알린다
        return Result(text)
    if spec["datatype"] == "decimal":
        return normalize_decimal(text, pv.get("raw_unit"), spec, snapshot, cfg)
    if spec["datatype"] == "concept":
        return normalize_concept(text, spec, snapshot)
    return normalize_string(text, spec, snapshot)


def to_prop(pv: PropValue, result: Result) -> PropValue:
    evidence = pv["evidence"]
    methods = evidence["methods"] if "code" in evidence["methods"] else [*evidence["methods"], "code"]
    notes = [n for n in [evidence.get("note"), *result.notes] if n]
    # null 표기는 '원문에 값이 없음'이다. raw_value에 남기면 필수값 검사를 비껴간다(원문은 evidence.raw_text에 남는다)
    raw_value = None if result.null_token else raw_of(pv)
    return {"prop_key": pv["prop_key"], "value": result.value, "unit": result.unit, "raw_value": raw_value,
            "raw_unit": pv.get("raw_unit"), "candidates": result.candidates, "presence": pv["presence"],
            "evidence": {**evidence, "methods": methods, "note": "; ".join(notes) or None}}


def normalize(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    cfg = require(ctx.settings, "settings").normalize
    snapshot = require(ctx.ontology, "ontology").load(state["ontology_version"])
    specs = {s["prop_key"]: s for s in state.get("property_specs") or []}
    merged = {**(state.get("extracted") or {}), **(state.get("overrides") or {})}
    normalized: dict[str, PropValue] = {}
    issues: list[Issue] = []
    for key, pv in merged.items():
        result = normalize_value(pv, specs.get(key), snapshot, cfg)
        normalized[key] = to_prop(pv, result)
        issues += [make_issue("normalize", code, key, message, data=data) for code, message, data in result.issues]
    return {"normalized": normalized, "issues_by_stage": {"normalize": issues}}
