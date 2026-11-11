"""값 표(lookup) — 나사 규격별 피치 표(KAN-104). 픽스처 온톨로지(ontology/와 같은 내용)로 LLM·Neo4j 없이.

표기 관례: 'M10'처럼 피치를 생략하면 보통 나사(Coarse)다. 원문에 피치가 없으면 관례로 채우고(note만),
'세목'처럼 열 이름만 오면 그 열에서 고른다. 숫자 피치가 표에 없으면 validate가 경고(cross_rule)한다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from langgraph.runtime import Runtime

from registry.context import RegistryContext
from registry.normalizing import Result, apply_lookup
from registry.nodes.normalize import normalize
from registry.ontology.compiled import CompiledOntology, content_hash
from registry.state import PropValue
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml

BOLT = {"threadSize": "M10", "length": 40.0, "material": "SUS304", "surfaceTreatment": "ZincPlated",
        "strengthGrade": "8.8", "threadDirection": "RightHand"}  # 나사 방향은 필수(KAN-126)


def lookup(raw: str | None, key_value: str | None, *, blank_by_human: bool = False) -> Result:
    """normalize_decimal을 거친 결과처럼: 숫자면 float, 아니면 원문 문자열, 원문이 없으면 None."""
    value: Any = None if raw is None else (float(raw) if raw.replace(".", "", 1).isdigit() else raw)
    return apply_lookup(Result(value), prop_key="pitch", raw=raw, key_value=key_value,
                        blank_by_human=blank_by_human, snapshot=BASE)


def issue_codes(result: Result) -> list[str]:
    return [code for code, _, _ in result.issues]


# ---------------------------------------------------------------------------- 정규화(apply_lookup)


@pytest.mark.parametrize(("raw", "key_value", "value", "codes"), [
    (None, "M10", 1.5, []),             # 피치 생략 = 보통 나사(관례). 이슈 없음
    (None, "M8", 1.25, []),
    ("1.25", "M10", 1.25, []),          # 숫자는 그대로(표 대조는 validate)
    ("보통나사", "M12", 1.75, []),       # 기본 열 이름은 관례와 같다
    ("세목", "M6", 0.75, ["inferred"]),  # 가는 나사가 하나뿐: 고르되 추정 표시
    ("Fine thread", "M6", 0.75, ["inferred"]),
    ("세목", "M8", None, ["ambiguous"]),   # M8 가는 나사는 1.0·0.75 둘(ISO 261)
    ("세목", "M10", None, ["ambiguous"]),  # 가는 나사가 둘(1.25·1.0): 고르지 않는다
    (None, "M11", None, []),            # 표에 없는 규격: 채우지 않는다
    (None, None, None, []),             # 규격을 모르면 채우지 않는다
    ("세목", "M11", "세목", []),         # 표에 없는 규격의 열 이름은 원문 그대로(validate가 format)
])
def test_apply_lookup_cases(raw: str | None, key_value: str | None, value: Any, codes: list[str]) -> None:
    result = lookup(raw, key_value)
    assert result.value == value
    assert issue_codes(result) == codes


def test_convention_fill_leaves_a_note_with_the_basis() -> None:
    result = lookup(None, "M10")
    assert result.unit == "mm"
    assert result.notes == ["피치 생략: M10의 보통 나사 1.5mm(관례)"]


def test_ambiguous_column_lists_candidates() -> None:
    [(code, message, data)] = lookup("세목", "M10").issues
    assert code == "ambiguous"
    assert data == {"candidates": [1.25, 1.0, 0.75], "column": "Fine", "key": "threadSize", "key_value": "M10"}
    assert "1.25mm, 1mm, 0.75mm" in message


def test_human_blank_is_not_refilled() -> None:
    """검토자가 일부러 비운 값은 관례로 다시 채우지 않는다(원칙 5)."""
    assert lookup(None, "M10", blank_by_human=True).value is None


def test_property_without_lookup_is_untouched() -> None:
    result = apply_lookup(Result(None), prop_key="length", raw=None, key_value="M10", blank_by_human=False, snapshot=BASE)
    assert result.value is None and result.notes == []


# ---------------------------------------------------------------------------- normalize 노드


def pv(key: str, value: str | None, *, presence: str = "stated", method: str = "llm") -> PropValue:
    return {"prop_key": key, "value": value, "unit": None, "raw_value": value, "raw_unit": None, "candidates": None,
            "presence": presence,  # type: ignore[typeddict-item]
            "evidence": {"raw_text": value, "block_id": "b1" if value else None, "methods": [method],  # type: ignore[list-item]
                         "confidence": 0.9 if value else 0.0, "trace_id": None, "note": None}}


def run(ctx: RegistryContext, *props: PropValue, overrides: dict[str, PropValue] | None = None) -> dict[str, Any]:
    state = {"ontology_version": BASE.version, "class_code": "HexBolt", "property_specs": BASE.property_specs("HexBolt"),
             "extracted": {p["prop_key"]: p for p in props}, "overrides": overrides or {}, "blocks": []}
    return normalize(state, Runtime(context=ctx))  # type: ignore[arg-type]


def test_node_fills_pitch_after_thread_size_and_keeps_key_order(ctx: RegistryContext) -> None:
    """pitch가 threadSize보다 앞에 와도 threadSize 정규화 값으로 채운다. 결과 순서는 원래 키 순서다."""
    out = run(ctx, pv("pitch", None, presence="not_found"), pv("threadSize", "m10"))
    pitch = out["normalized"]["pitch"]
    assert list(out["normalized"]) == ["pitch", "threadSize", "headType"]  # 고정 값(headType)은 코드가 맨 끝에 채운다(0.20.0)
    assert (pitch["value"], pitch["unit"], pitch["presence"]) == (1.5, "mm", "not_found")
    assert pitch["evidence"]["raw_text"] is None and pitch["raw_value"] is None  # not_found 불변식(원문 인용 없음)
    assert pitch["evidence"]["methods"] == ["llm", "code"]
    assert "관례" in (pitch["evidence"]["note"] or "")
    assert out["issues_by_stage"]["normalize"] == []


def test_node_respects_stated_none_and_human_blank(ctx: RegistryContext) -> None:
    out = run(ctx, pv("threadSize", "M10"), pv("pitch", "없음", presence="stated_none"))
    assert out["normalized"]["pitch"]["value"] is None
    blank = pv("pitch", None, presence="not_found", method="human")
    out = run(ctx, pv("threadSize", "M10"), pv("pitch", None, presence="not_found"), overrides={"pitch": blank})
    assert out["normalized"]["pitch"]["value"] is None


def test_node_reports_ambiguous_series(ctx: RegistryContext) -> None:
    out = run(ctx, pv("threadSize", "M10"), pv("pitch", "세목"))
    pitch = out["normalized"]["pitch"]
    assert (pitch["value"], pitch["raw_value"]) == (None, "세목")
    assert [(i["code"], i["prop_key"], i["level"]) for i in out["issues_by_stage"]["normalize"]] == [
        ("ambiguous", "pitch", "warning")]


# ---------------------------------------------------------------------------- validate(표 대조)


@pytest.mark.parametrize(("thread", "pitch", "warned"), [
    ("M10", 1.5, False), ("M10", 1.25, False), ("M10", 1.0, False), ("M10", 1.75, True),
    ("M8", 1.5, True),        # 예전 m8_pitch 규칙과 같은 판정
    ("M8", 0.75, False), ("M12", 1.0, False),  # ISO 261 가는 나사(리뷰에서 빠졌다고 짚은 값)
    ("M11", 9.9, False),      # 표에 없는 규격은 검사하지 않는다
    ("M10", None, False),
])
def test_validate_checks_pitch_against_table(thread: str, pitch: float | None, warned: bool) -> None:
    issues = BASE.validate("HexBolt", {**BOLT, "threadSize": thread, "pitch": pitch})
    expected = [("cross_rule", "pitch", "warning")] if warned else []
    if pitch is None:  # 피치는 필수다. 값이 없으면 표 대조 없이 필수 누락만
        expected = [("missing_required", "pitch", "error")]
    assert [(i["code"], i["prop_key"], i["level"]) for i in issues] == expected


def test_off_table_message_and_data() -> None:
    [issue] = BASE.validate("HexBolt", {**BOLT, "pitch": 1.75})
    assert issue["message"] == "피치 1.75mm은(는) M10의 피치 표(1.5mm, 1.25mm, 1mm, 0.75mm)에 없습니다"
    assert issue["data"] == {"lookup": "threadSize", "key_value": "M10", "allowed": [1.5, 1.25, 1.0, 0.75]}


# ---------------------------------------------------------------------------- 컴파일·스냅샷


def test_lookup_is_compiled_with_sorted_values() -> None:
    lk = BASE.properties["pitch"].lookup
    assert lk is not None and (lk.key, lk.scheme, lk.default) == ("threadSize", "thread_series", "Coarse")
    assert lk.table["M12"] == {"Coarse": [1.75], "Fine": [1.5, 1.25, 1.0]}
    assert BASE.properties["length"].lookup is None


def test_snapshot_without_lookup_field_keeps_its_hash() -> None:
    """KAN-104 전에 저장된 스냅샷(lookup 필드 자체가 없음)도 같은 내용 해시로 읽힌다(catalog.verify)."""
    data = json.loads(BASE.to_json())
    for prop in data["properties"].values():
        del prop["lookup"]
    stored = {k: v for k, v in data.items() if k not in ("version", "hash", "warnings")}  # 옛 컴파일러가 해시한 내용
    old = CompiledOntology.model_validate(data)
    assert old.properties["pitch"].lookup is None
    assert old.content() == stored
    assert content_hash(old.content()) == content_hash(stored)


def test_lookup_is_part_of_the_hash() -> None:
    """표가 바뀌면 해시가 바뀐다(sync가 같은 버전·다른 해시를 거부하도록)."""
    data = json.loads(BASE.to_json())
    data["properties"]["pitch"]["lookup"]["table"]["M10"]["Coarse"] = [1.25]
    assert content_hash(CompiledOntology.model_validate(data).content()) != content_hash(BASE.content())


@pytest.mark.parametrize(("change", "message"), [
    (lambda p: p["nutHeight"].update({"lookup": p["pitch"]["lookup"]}), None),  # 다른 decimal 속성도 된다(오류 없음). length는 threadSize가 없는 로봇 부품급 분류(0.16.0)도 쓰므로 너트에만 있는 nutHeight로 본다
    (lambda p: p["material"].update({"lookup": p["pitch"]["lookup"]}), "decimal 속성만"),
    (lambda p: p["pitch"]["lookup"].update({"key": "nope"}), "쓸 수 없다"),
    (lambda p: p["pitch"]["lookup"].update({"key": "length"}), "string·concept"),
    (lambda p: p["pitch"]["lookup"].update({"scheme": "nope"}), "concepts.csv에 없다"),
    (lambda p: p["pitch"]["lookup"].update({"default": "SUS304"}), "체계 thread_series의 개념이 아니다"),
    (lambda p: p["pitch"]["lookup"]["table"].update({"M30": {"Fast": [3.5]}}), "열 'Fast'"),
    (lambda p: p["pitch"]["lookup"]["table"].update({"M30": {"Coarse": [3.5], "Fine": [3.5]}}), "두 열"),
    (lambda p: p["pitch"]["lookup"]["table"].update({"M30": {"Coarse": [0]}}), "양수"),
])
def test_lookup_compile_checks(tmp_path: Path, change: Any, message: str | None) -> None:
    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "properties.yaml", lambda d: change(d["properties"]))
    if message is None:
        compile_dir(src)
        return
    with pytest.raises(Exception, match=message):
        compile_dir(src)
