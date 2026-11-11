"""CR-NEXT U4: 고정 값(fixed)이 노드에 미치는 영향(H10 extract 요청 목록, H11 normalize 채움, H12 validate 위반).

규칙은 tests/fixtures/ontology_head(HexBolt = Hex 등). 고정 값이 없는 기준 스냅샷의 회귀는 기존 시험이 본다.
"""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any, Literal

import pytest
from langgraph.runtime import ExecutionInfo, Runtime

from registry.context import RegistryContext
from registry.llm.schemas import ExtractedProp, ExtractionOutput
from registry.nodes.extract import extract
from registry.nodes.normalize import normalize
from registry.nodes.validate import validate
from registry.state import PropValue
from tests.fakes import FakeLLM
from tests.ontology_util import BASE, FakeOntologySource, head_snapshot, no_fixed

HEAD = head_snapshot()
HEAD_NOTE = "클래스 육각볼트의 고정 값"


@pytest.fixture
def hctx(ctx: RegistryContext) -> RegistryContext:
    return dataclasses.replace(ctx, ontology=FakeOntologySource(current=HEAD.version, versions={HEAD.version: HEAD}))


def pv(key: str, value: str | None, *, method: Literal["llm", "human"] = "llm", presence: str | None = None) -> PropValue:
    raw = None if value is None else str(value)
    return {"prop_key": key, "value": value, "unit": None, "raw_value": raw, "raw_unit": None, "candidates": None,
            "presence": presence or ("stated" if value is not None else "not_found"),  # type: ignore[typeddict-item]
            "evidence": {"raw_text": raw, "block_id": "b1" if value else None, "methods": [method], "confidence": 0.9,
                         "trace_id": None, "note": None}}


def state_of(class_code: str = "HexBolt", *, extracted: dict[str, PropValue] | None = None,
             overrides: dict[str, PropValue] | None = None) -> dict[str, Any]:
    return {"ontology_version": HEAD.version, "class_code": class_code, "property_specs": HEAD.property_specs(class_code),
            "extracted": extracted or {}, "overrides": overrides or {}, "blocks": []}


def run_normalize(hctx: RegistryContext, state: dict[str, Any]) -> dict[str, Any]:
    out = normalize(state, Runtime(context=hctx))
    return {**state, **out, "issues_by_stage": {**state.get("issues_by_stage", {}), **out["issues_by_stage"]}}


def head_issues(hctx: RegistryContext, state: dict[str, Any]) -> list[dict[str, Any]]:
    issues = validate(state, Runtime(context=hctx))["issues_by_stage"]["validate"]
    return [i for i in issues if i["prop_key"] == "headType"]


# ---------------------------------------------------------------------------- H11 normalize


def test_fixed_value_is_filled_when_extract_did_not_ask(hctx: RegistryContext) -> None:
    out = run_normalize(hctx, state_of(extracted={"threadSize": pv("threadSize", "M8")}))
    head = out["normalized"]["headType"]
    assert (head["value"], head["raw_value"], head["presence"]) == ("Hex", "Hex", "stated")
    assert head["evidence"] == {"raw_text": None, "block_id": None, "methods": ["code"], "confidence": 1.0, "trace_id": None,
                                "note": HEAD_NOTE}
    assert out["issues_by_stage"]["normalize"] == []
    assert out["normalized"]["threadSize"]["value"] == "M8"


def test_fixed_value_replaces_not_found_from_extract_and_keeps_position(hctx: RegistryContext) -> None:
    extracted = {"threadSize": pv("threadSize", "M8"), "headType": pv("headType", None), "length": pv("length", "30")}
    out = run_normalize(hctx, state_of(extracted=extracted))
    assert list(out["normalized"]) == ["threadSize", "headType", "length"]
    assert out["normalized"]["headType"]["value"] == "Hex"


def test_each_class_fills_its_own_fixed_value(hctx: RegistryContext) -> None:
    for class_code, expected in (("SocketHeadBolt", "Socket"), ("HexFlangeBolt", "HexFlange")):
        out = run_normalize(hctx, state_of(class_code))
        label = (HEAD.class_info(class_code) or {})["label"]
        assert out["normalized"]["headType"]["value"] == expected
        assert out["normalized"]["headType"]["evidence"]["note"] == f"클래스 {label}의 고정 값"


def test_class_without_fixed_value_gets_no_fill(hctx: RegistryContext) -> None:
    out = run_normalize(hctx, state_of("HandTightBolt", extracted={"threadSize": pv("threadSize", "M8")}))
    assert HEAD.fixed_values("HandTightBolt") == {}
    assert "headType" not in out["normalized"]


def test_human_blank_is_not_filled(hctx: RegistryContext) -> None:
    out = run_normalize(hctx, state_of(overrides={"headType": pv("headType", None, method="human")}))
    head = out["normalized"]["headType"]
    assert head["value"] is None and head["evidence"]["methods"] == ["human", "code"]
    assert head_issues(hctx, out) == []


def test_stated_none_is_not_filled(hctx: RegistryContext) -> None:
    out = run_normalize(hctx, state_of(extracted={"headType": pv("headType", None, presence="stated_none")}))
    assert out["normalized"]["headType"]["evidence"]["methods"] == ["llm", "code"]


def test_human_value_is_kept_and_validated_not_filled(hctx: RegistryContext) -> None:
    out = run_normalize(hctx, state_of(overrides={"headType": pv("headType", "Socket", method="human")}))
    head = out["normalized"]["headType"]
    assert head["value"] == "Socket" and head["evidence"]["methods"] == ["human", "code"]
    assert [i["code"] for i in head_issues(hctx, out)] == ["not_in_allowed"]


def test_human_value_equal_to_fixed_passes(hctx: RegistryContext) -> None:
    out = run_normalize(hctx, state_of(overrides={"headType": pv("headType", "Hex", method="human")}))
    assert out["normalized"]["headType"]["evidence"]["methods"] == ["human", "code"]
    assert head_issues(hctx, out) == []


def test_fill_is_idempotent(hctx: RegistryContext) -> None:
    state = state_of(extracted={"threadSize": pv("threadSize", "M8")})
    first = run_normalize(hctx, state)
    second = run_normalize(hctx, {**state, **first})
    assert first["normalized"] == second["normalized"]
    assert first["issues_by_stage"] == second["issues_by_stage"]


def test_only_normalized_and_own_stage_issues_are_returned(hctx: RegistryContext) -> None:
    out = normalize(state_of(), Runtime(context=hctx))
    assert set(out) == {"normalized", "issues_by_stage"} and set(out["issues_by_stage"]) == {"normalize"}


# ---------------------------------------------------------------------------- H12 validate


def test_validate_fixed_mismatch_is_not_in_allowed_with_fixed_data(hctx: RegistryContext) -> None:
    out = run_normalize(hctx, state_of(overrides={"headType": pv("headType", "Socket", method="human")}))
    [issue] = head_issues(hctx, out)
    assert issue["code"] == "not_in_allowed" and issue["level"] == "error" and issue["stage"] == "validate"
    assert issue["data"] == {"allowed": ["Hex"], "fixed": "Hex"}
    assert issue["message"] == "머리 모양 'Socket'은(는) 육각볼트의 고정 값 'Hex'와 다릅니다. 클래스를 확인해 주세요"


def test_validate_fixed_mismatch_follows_snapshot_severity(hctx: RegistryContext) -> None:
    cls = HEAD.classes["HexBolt"]
    eff = cls.properties["headType"]
    warned_eff = eff.model_copy(update={"severity": {**eff.severity, "not_in_allowed": "warning"}})
    warned_cls = cls.model_copy(update={"properties": {**cls.properties, "headType": warned_eff}})
    warned = HEAD.model_copy(update={"classes": {**HEAD.classes, "HexBolt": warned_cls}})
    ctx2 = dataclasses.replace(hctx, ontology=FakeOntologySource(current=HEAD.version, versions={HEAD.version: warned}))
    out = run_normalize(ctx2, state_of(overrides={"headType": pv("headType", "Socket", method="human")}))
    [issue] = head_issues(ctx2, out)
    assert issue["level"] == "warning"


def test_validate_does_not_flag_a_filled_value(hctx: RegistryContext) -> None:
    assert head_issues(hctx, run_normalize(hctx, state_of())) == []


def test_set_class_revalidates_against_the_new_fixed_value(hctx: RegistryContext) -> None:
    """HexBolt로 채운 값(Hex)이 사람이 고른 SocketHeadBolt 아래에 남으면 위반이다. 정규화부터 다시 하면 새 클래스 값이 채워진다."""
    out = run_normalize(hctx, state_of())
    stale = {**out, "class_code": "SocketHeadBolt", "property_specs": HEAD.property_specs("SocketHeadBolt")}
    [issue] = head_issues(hctx, stale)
    assert issue["code"] == "not_in_allowed" and issue["data"] == {"allowed": ["Socket"], "fixed": "Socket"}
    again = run_normalize(hctx, state_of("SocketHeadBolt"))
    assert again["normalized"]["headType"]["value"] == "Socket"
    assert head_issues(hctx, again) == []


def test_no_fixed_value_keeps_the_old_not_in_allowed(ctx: RegistryContext) -> None:
    props = {"material": pv("material", "Unobtainium")}
    state = {"ontology_version": BASE.version, "class_code": "HexBolt", "property_specs": BASE.property_specs("HexBolt"),
             "extracted": props, "overrides": {}, "blocks": []}
    out = run_normalize(ctx, state)
    issues = validate(out, Runtime(context=ctx))["issues_by_stage"]["validate"]
    assert all("fixed" not in (i["data"] or {}) for i in issues)


# ---------------------------------------------------------------------------- H10 extract


def llm_out(*keys: str) -> ExtractionOutput:
    props = [ExtractedProp(prop_key=k, presence="not_found", value=None, unit=None, raw_text=None, block_id=None,
                           confidence=0.0, ambiguous=False, note=None) for k in keys]
    return ExtractionOutput(props=props, supplier_part_no=None)


def run_extract(ctx: RegistryContext, version: str, state: dict[str, Any], out: ExtractionOutput) -> dict[str, Any]:
    runtime = Runtime(context=dataclasses.replace(ctx, llm=FakeLLM({ExtractionOutput: [out]})),
                      execution_info=ExecutionInfo(checkpoint_id="c", checkpoint_ns="", task_id="t", thread_id="th",
                                                   run_id=str(uuid.uuid4())))
    return extract({"ontology_version": version, "class_code": "HexBolt", "blocks": [], **state}, runtime)


def test_extract_leaves_fixed_property_out_of_the_request_list(hctx: RegistryContext) -> None:
    specs = HEAD.property_specs("HexBolt")
    keys = [s["prop_key"] for s in specs]
    result = run_extract(hctx, HEAD.version, {}, llm_out(*keys))  # LLM이 headType을 답해도 요청 밖이라 버린다
    assert "headType" in keys
    assert list(result["extracted"]) == [k for k in keys if k != "headType"]
    assert result["property_specs"] == specs
    assert result["retry_count"] == 0 and len(result["extraction_attempts"]) == 1


def test_extract_prompt_does_not_list_fixed_property(hctx: RegistryContext) -> None:
    keys = [s["prop_key"] for s in HEAD.property_specs("HexBolt")]
    llm = FakeLLM({ExtractionOutput: [llm_out(*keys)]})
    runtime = Runtime(context=dataclasses.replace(hctx, llm=llm),
                      execution_info=ExecutionInfo(checkpoint_id="c", checkpoint_ns="", task_id="t", thread_id="th",
                                                   run_id=str(uuid.uuid4())))
    extract({"ontology_version": HEAD.version, "class_code": "HexBolt", "blocks": []}, runtime)
    prompt = "\n".join(str(m.content) for m in llm.prompts[0])
    assert "threadSize" in prompt and "headType" not in prompt


def test_extract_retry_target_on_fixed_property_is_ignored(hctx: RegistryContext) -> None:
    keys = [s["prop_key"] for s in HEAD.property_specs("HexBolt")]
    result = run_extract(hctx, HEAD.version, {"retry_targets": ["headType"], "retry_count": 0}, llm_out(*keys))
    assert result["retry_count"] == 0 and "headType" not in result["extracted"]
    assert list(result["extracted"]) == [k for k in keys if k != "headType"]


def test_extract_without_fixed_asks_everything(ctx: RegistryContext) -> None:
    legacy = no_fixed(BASE)  # 실제 ontology/(0.20.0)는 머리 모양을 고정하므로 고정 값을 지운 사본으로 본다
    legacy_ctx = dataclasses.replace(ctx, ontology=FakeOntologySource(current=legacy.version, versions={legacy.version: legacy}))
    keys = [s["prop_key"] for s in legacy.property_specs("HexBolt")]
    result = run_extract(legacy_ctx, legacy.version, {}, llm_out(*keys))
    assert list(result["extracted"]) == keys
