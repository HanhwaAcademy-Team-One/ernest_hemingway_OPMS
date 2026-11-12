"""04 normalize. overrides > extracted를 속성별로 병합한 뒤 코드로 정규화한다(PRD 7절, Step 6). LLM을 부르지 않는다.

공통(순서대로): ① stated_none이면 개념형은 그 체계의 '해당 없음' 개념, 그 외는 null ② stated인데 값 전체가 null 표기면 null
자료형별(property_specs의 datatype으로만 판단):
- decimal: 숫자·단위를 읽고 units.csv로 기준 단위에 맞춘 뒤 decimal_places 자리로 반올림. 단위가 없으면 기준 단위로 간주
  (assume_unit이면 note만, 아니면 unit_assumed). 바꿀 수 없으면 unit_unconvertible. 숫자로 못 읽으면 원문을 두고 validate가 format
- concept: resolve_term. 선택 가능한 개념 하나면 코드, 모호하면 value=None·candidates + ambiguous, 못 풀면 value=None(5절 불변식)
- string: NFKC·공백 정리. pattern에 맞지 않으면 value_patterns, 추정 변환이면 inferred
값 표(lookup, KAN-104)가 있는 속성은 key 속성 다음에 처리한다. 원문에 값이 없으면 default 열의 값을 관례로 채우고(note만),
원문이 열 이름('세목')이면 그 열에서 고른다(하나면 값, default 열이 아니면 inferred, 여럿이면 ambiguous). 규칙은 normalizing.apply_lookup.
생략 관례값(omitted_default, KAN-126)이 있는 개념 속성은 원문에 값이 없으면 그 개념을 관례로 채운다(note만). 규칙은 normalizing.apply_omitted_default.
클래스의 고정 값(CR-NEXT H11)은 extract가 묻지 않으므로 병합·정규화 뒤에 코드가 채운다(methods ["code"], note만, 이슈 없음).
사람이 그 속성에 값을 줬거나 비웠으면 채우지 않는다(준 값은 validate가 고정 값과 비교한다). 고정 값은 온톨로지 데이터(fixed_values)로만 읽는다.
raw_value·raw_unit에는 정규화 전 값(LLM 또는 사람이 준 그대로)을 남기고 methods에 "code"를 더한다. 사람 값도 같은 규칙을 거친다.
자료형별 순수 함수는 registry.normalizing에 있다(검색과 같은 규칙, CR-005 PS4). 이 노드는 병합·PropValue·이슈 변환만 한다.
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from registry.config import NormalizeSettings
from registry.context import RegistryContext, require, resolve_context
from registry.issues import make_issue
from registry.normalizing import (Result, apply_lookup, apply_omitted_default, clean_text, is_null_token,
                                  normalize_concept, normalize_decimal, normalize_string)
from registry.ontology.compiled import CompiledOntology
from registry.state import Issue, PipelineState, PropValue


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


def has_lookup(snapshot: CompiledOntology, key: str) -> bool:
    spec = snapshot.properties.get(key)
    return spec is not None and spec.lookup is not None


def lookup_value(pv: PropValue, result: Result, key: str, normalized: dict[str, PropValue],
                 snapshot: CompiledOntology) -> Result:
    """값 표 적용. '해당 없음' 명시와 null 표기는 원문의 판단이라 건드리지 않는다."""
    if pv["presence"] == "stated_none" or result.null_token:
        return result
    lookup = snapshot.properties[key].lookup
    assert lookup is not None
    key_pv = normalized.get(lookup.key)
    blank_by_human = pv["presence"] == "not_found" and "human" in pv["evidence"]["methods"]
    return apply_lookup(result, prop_key=key, raw=raw_of(pv), key_value=key_pv["value"] if key_pv else None,
                        blank_by_human=blank_by_human, snapshot=snapshot)


def omitted_value(pv: PropValue, result: Result, key: str, snapshot: CompiledOntology) -> Result:
    """생략 관례값 적용(KAN-126). '해당 없음' 명시와 null 표기는 원문의 판단이라 건드리지 않는다."""
    if pv["presence"] == "stated_none" or result.null_token:
        return result
    blank_by_human = pv["presence"] == "not_found" and "human" in pv["evidence"]["methods"]
    return apply_omitted_default(result, prop_key=key, raw=raw_of(pv), blank_by_human=blank_by_human, snapshot=snapshot)


def to_prop(pv: PropValue, result: Result) -> PropValue:
    evidence = pv["evidence"]
    methods = evidence["methods"] if "code" in evidence["methods"] else [*evidence["methods"], "code"]
    notes = [n for n in [evidence.get("note"), *result.notes] if n]
    # null 표기는 '원문에 값이 없음'이다. raw_value에 남기면 필수값 검사를 비껴간다(원문은 evidence.raw_text에 남는다)
    raw_value = None if result.null_token else raw_of(pv)
    return {"prop_key": pv["prop_key"], "value": result.value, "unit": result.unit, "raw_value": raw_value,
            "raw_unit": pv.get("raw_unit"), "candidates": result.candidates, "presence": pv["presence"],
            "evidence": {**evidence, "methods": methods, "note": "; ".join(notes) or None}}


def fixed_prop(key: str, code: str, class_label: str) -> PropValue:
    """클래스 고정 값으로 채운 값. 문서에서 읽은 값이 아니므로 raw_text·block_id가 없고 근거는 note에 남긴다(원칙 4)."""
    return {"prop_key": key, "value": code, "unit": None, "raw_value": code, "raw_unit": None, "candidates": None,
            "presence": "stated",
            "evidence": {"raw_text": None, "block_id": None, "methods": ["code"], "confidence": 1.0, "trace_id": None,
                         "note": f"클래스 {class_label}의 고정 값"}}


def needs_fixed_fill(pv: PropValue | None) -> bool:
    """고정 값을 채울 자리인가. extract가 묻지 않아 값이 없거나, 값·원문이 모두 비어 있고 사람이 정한 값이 아닐 때.
    '해당 없음' 명시와 사람이 비운 값은 채우지 않는다."""
    if pv is None:
        return True
    if "human" in pv["evidence"]["methods"] or pv["presence"] == "stated_none":
        return False
    return pv["value"] is None and pv["raw_value"] is None


def fill_fixed(snapshot: CompiledOntology, class_code: str, merged: dict[str, PropValue]) -> dict[str, PropValue]:
    label = (snapshot.class_info(class_code) or {}).get("label", class_code)
    return {key: fixed_prop(key, code, label) for key, code in snapshot.fixed_values(class_code).items()
            if needs_fixed_fill(merged.get(key))}


def normalize(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    cfg = require(ctx.settings, "settings").normalize
    snapshot = require(ctx.ontology, "ontology").load(state["ontology_version"])
    specs = {s["prop_key"]: s for s in state.get("property_specs") or []}
    merged = {**(state.get("extracted") or {}), **(state.get("overrides") or {})}
    done: dict[str, PropValue] = {}
    found: dict[str, list[Issue]] = {}
    # 값 표(lookup)가 있는 속성은 key 속성의 정규화 값을 보므로 나중에 처리한다(KAN-104). 결과 순서는 원래 키 순서다
    for key in sorted(merged, key=lambda k: has_lookup(snapshot, k)):
        pv = merged[key]
        result = normalize_value(pv, specs.get(key), snapshot, cfg)
        if key in specs and has_lookup(snapshot, key):
            result = lookup_value(pv, result, key, done, snapshot)
        if key in specs:
            result = omitted_value(pv, result, key, snapshot)
        done[key] = to_prop(pv, result)
        found[key] = [make_issue("normalize", code, key, message, data=data) for code, message, data in result.issues]
    filled = fill_fixed(snapshot, state.get("class_code") or "", merged)
    normalized = {key: filled.get(key) or done[key] for key in merged}  # 채운 값이 원래 자리의 빈 값을 대신한다
    normalized.update({key: pv for key, pv in filled.items() if key not in merged})
    issues = [issue for key in merged if key not in filled for issue in found[key]]
    return {"normalized": normalized, "issues_by_stage": {"normalize": issues}}
