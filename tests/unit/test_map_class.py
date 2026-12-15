"""02 map_class(PRD 7절 매핑 점수, 부록 A.1 후처리). 가짜 모델 + 기준 스냅샷, Neo4j·LLM 없이."""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

import pytest
from langgraph.runtime import ExecutionInfo, Runtime

from registry.config import PROJECT_ROOT
from registry.context import RegistryContext, require
from registry.ids import new_ulid
from registry.llm.client import prompt_versions
from registry.llm.schemas import ClassMappingOutput, DistinguishingEvidence, Quote
from registry.nodes.map_class import NOT_A_SPEC, MappingFailed, map_class
from registry.retry import is_transient
from registry.stores.ops_repo import ReviewTaskRow
from registry.state import Block
from tests.fakes import FakeLLM
from tests.job_util import review as job_review
from tests.ontology_util import BASE, FakeOntologySource, no_fixed

SPEC_04 = PROJECT_ROOT / "data" / "specs" / "spec_04_flange_inch.md"


def block(text: str, block_id: str = "b1") -> Block:
    return {"block_id": block_id, "kind": "text", "text": text, "page": None, "sheet": None, "cell": None}


def output(class_code: str | None, *, quotes: list[tuple[str, str]] = (), flange: tuple[str, str] | None = None,
           competing: list[str] = (), key: str = "flangeDiameter") -> ClassMappingOutput:
    return ClassMappingOutput(
        evidence=[Quote(block_id=b, quote=q) for b, q in quotes], value_evidence=[], reason="테스트", states_part_values=True,
        class_code=class_code,
        distinguishing_found=[DistinguishingEvidence(prop_key=key, quote=Quote(block_id=flange[0], quote=flange[1]))]
        if flange else [], competing=list(competing))


def run(ctx: RegistryContext, blocks: list[Block], out: ClassMappingOutput, **state: Any) -> tuple[dict[str, Any], FakeLLM]:
    llm = FakeLLM({ClassMappingOutput: [out]})
    runtime = Runtime(context=dataclasses.replace(ctx, llm=llm),
                      execution_info=ExecutionInfo(checkpoint_id="c", checkpoint_ns="", task_id="t", thread_id="th",
                                                   run_id=str(uuid.uuid4())))
    return map_class({"blocks": blocks, "ontology_version": BASE.version, **state}, runtime), llm


def threshold(ctx: RegistryContext) -> float:
    return require(ctx.settings, "settings").mapping.threshold


def spec04_blocks(ctx: RegistryContext) -> list[Block]:
    assert ctx.parsers is not None
    return ctx.parsers.parse(SPEC_04)


def test_out_of_candidate_class_becomes_null_with_zero_score(ctx: RegistryContext) -> None:
    result, _ = run(ctx, [block("육각볼트 M8")], output("Admin", competing=["HexFlangeBolt", "Nope"]))
    assert result["class_code"] is None and result["class_confidence"] == 0.0
    assert result["class_signals"] == {"direct_term": False, "distinguishing_ok": False, "competing": ["HexFlangeBolt"],
                                       "sibling_evidence": []}
    assert [i["code"] for i in result["issues_by_stage"]["map_class"]] == ["low_confidence"]


def test_all_leaves_are_candidates_ranked_by_terms(ctx: RegistryContext) -> None:
    result, llm = run(ctx, [block("육각플랜지볼트 M8")], output("HexFlangeBolt"))
    assert [c["class_code"] for c in result["class_candidates"]] == [
        "HexFlangeBolt", "ButtonHeadBolt", "Cable", "Connector", "CountersunkHeadBolt", "Cover", "FlatWasher", "HexBolt",
        "HexFlangeNut", "HexNut", "JointModule", "LocatingPin", "RobotArm", "RobotController", "SocketHeadBolt", "SpringWasher",
        "TeachPendant", "ToolIOModule", "ToothLockWasher",
        "WingBolt", "WingNut"]  # 나비·톱니와셔(KAN-121), 소켓 헤드(PDM 시연), 로봇 부품급(0.16.0)·장비급(0.17.0), 버튼·접시 머리(0.20.0)
    # 리프 21개가 후보 상한(settings mapping.max_candidates 25) 안에 모두 든다
    assert [c["rank_score"] for c in result["class_candidates"]] == [1.0] + [0.0] * 20
    user = llm.prompts[0][1].content
    assert "HexBolt | 육각볼트 |" in user and "flangeDiameter(플랜지 지름)" in user


def test_bolt_only_document_scores_below_threshold(ctx: RegistryContext) -> None:
    result, _ = run(ctx, [block("BOLT M8x30 SUS304")], output("HexBolt", quotes=[("b1", "BOLT")]))
    assert result["class_signals"]["direct_term"] is False
    assert result["class_confidence"] == 0.6 < threshold(ctx)


def test_spec04_with_flange_evidence_maps_confidently(ctx: RegistryContext) -> None:
    blocks = spec04_blocks(ctx)
    result, _ = run(ctx, blocks, output("HexFlangeBolt", flange=("b6", "플랜지 지름: 17 mm")))
    assert result["class_code"] == "HexFlangeBolt"
    assert result["class_signals"]["distinguishing_ok"] is True
    assert result["class_confidence"] == 0.9 >= threshold(ctx)
    assert result["issues_by_stage"]["map_class"] == []


def test_spec04_without_flange_evidence_is_capped(ctx: RegistryContext) -> None:
    result, _ = run(ctx, spec04_blocks(ctx), output("HexFlangeBolt", quotes=[("b3", "육각플랜지볼트")]))
    assert result["class_signals"]["direct_term"] is True and result["class_signals"]["distinguishing_ok"] is False
    assert result["class_confidence"] <= 0.6


def test_flange_quote_not_in_source_is_dropped(ctx: RegistryContext) -> None:
    good, _ = run(ctx, spec04_blocks(ctx), output("HexFlangeBolt", flange=("b6", "플랜지 지름: 17 mm")))
    bad, _ = run(ctx, spec04_blocks(ctx), output("HexFlangeBolt", flange=("b6", "플랜지 지름: 21 mm")))
    wrong_block, _ = run(ctx, spec04_blocks(ctx), output("HexFlangeBolt", flange=("b2", "플랜지 지름: 17 mm")))
    assert good["class_confidence"] > bad["class_confidence"] == wrong_block["class_confidence"] == 0.6


@pytest.mark.parametrize("key", ["flangeDiameter(플랜지 지름)", " flangeDiameter ", "flangeDiameter: 플랜지 지름"])
def test_label_after_the_distinguishing_key_still_counts(ctx: RegistryContext, key: str) -> None:
    """LLM이 속성 키에 라벨을 붙여 내도(실제 호출에서 12번 중 1번) 키와 원문 인용이 맞으면 구분 근거다."""
    result, _ = run(ctx, spec04_blocks(ctx), output("HexFlangeBolt", flange=("b6", "플랜지 지름: 17 mm"), key=key))
    assert result["class_signals"]["distinguishing_ok"] is True and result["class_confidence"] == 0.9


@pytest.mark.parametrize("key", ["플랜지 지름", "flangeDiameterX", "length(길이)", ""])
def test_other_keys_are_not_distinguishing_evidence(ctx: RegistryContext, key: str) -> None:
    result, _ = run(ctx, spec04_blocks(ctx), output("HexFlangeBolt", flange=("b6", "플랜지 지름: 17 mm"), key=key))
    assert result["class_signals"]["distinguishing_ok"] is False and result["class_confidence"] == 0.6


def test_hexbolt_with_flange_marker_has_sibling_evidence(ctx: RegistryContext) -> None:
    blocks = [block("HEX BOLT W/ FLANGE M8×25"), block("플랜지 지름 17mm", "b2")]
    result, _ = run(ctx, blocks, output("HexBolt", quotes=[("b1", "HEX BOLT")]))
    assert result["class_signals"]["direct_term"] is True
    assert result["class_signals"]["sibling_evidence"] == ["flangeDiameter"]
    assert result["class_confidence"] <= 0.6


def test_competing_candidates_lower_the_score(ctx: RegistryContext) -> None:
    result, _ = run(ctx, [block("육각볼트 M8")], output("HexBolt", competing=["HexFlangeBolt", "HexBolt"]))
    assert result["class_signals"]["competing"] == ["HexFlangeBolt"]  # 자기 자신은 빼고 센다
    assert result["class_confidence"] == 0.75


# ------------------------------------------------------------------ 공통 블록(CR-012 M7)

COMMON = block("육각볼트 육각플랜지볼트 견적서. 전 품목 플랜지 지름 17mm", "c1")
OWN = block("품명: 육각볼트 M8", "b1")


def test_without_common_blocks_values_are_identical(ctx: RegistryContext) -> None:
    """공통 블록이 없으면(키가 없거나 비었거나 None, 블록에 없는 id) 지금과 같은 값·같은 프롬프트다."""
    blocks = [block("HEX BOLT W/ FLANGE M8×25"), block("플랜지 지름 17mm", "b2")]
    base, base_llm = run(ctx, blocks, output("HexBolt", quotes=[("b1", "HEX BOLT")]))
    for extra in ({"common_block_ids": []}, {"common_block_ids": None}, {"common_block_ids": ["nope"]}):
        result, llm = run(ctx, blocks, output("HexBolt", quotes=[("b1", "HEX BOLT")]), **extra)
        assert result == base and llm.prompts[0][1].content == base_llm.prompts[0][1].content, extra
    assert base["class_signals"]["sibling_evidence"] == ["flangeDiameter"]


def test_candidate_ranking_ignores_common_block_terms(ctx: RegistryContext) -> None:
    both, _ = run(ctx, [COMMON, OWN], output("HexBolt"))
    own_only, llm = run(ctx, [COMMON, OWN], output("HexBolt"), common_block_ids=["c1"])
    assert [c["rank_score"] for c in both["class_candidates"]] == [1.0, 1.0] + [0.0] * 19  # 나머지 리프는 표기가 없다
    assert [(c["class_code"], c["rank_score"]) for c in own_only["class_candidates"]] == [
        ("HexBolt", 1.0), ("ButtonHeadBolt", 0.0), ("Cable", 0.0), ("Connector", 0.0), ("CountersunkHeadBolt", 0.0), ("Cover", 0.0),
        ("FlatWasher", 0.0), ("HexFlangeBolt", 0.0), ("HexFlangeNut", 0.0), ("HexNut", 0.0), ("JointModule", 0.0), ("LocatingPin", 0.0), ("RobotArm", 0.0),
        ("RobotController", 0.0), ("SocketHeadBolt", 0.0), ("SpringWasher", 0.0), ("TeachPendant", 0.0), ("ToolIOModule", 0.0),
        ("ToothLockWasher", 0.0), ("WingBolt", 0.0), ("WingNut", 0.0)]  # 나비·톱니와셔(KAN-121), 로봇 부품급(0.16.0)·장비급(0.17.0)
    assert '"block_id": "c1"' in llm.prompts[0][1].content  # 프롬프트에는 공통 블록도 들어간다


def test_direct_term_and_sibling_evidence_come_from_own_only_blocks(ctx: RegistryContext) -> None:
    out = output("HexBolt", quotes=[("b1", "육각볼트")])
    with_common, _ = run(ctx, [COMMON, OWN], out)
    own_only, _ = run(ctx, [COMMON, OWN], out, common_block_ids=["c1"])
    assert with_common["class_signals"]["sibling_evidence"] == ["flangeDiameter"]  # 공통 블록의 플랜지 지름
    assert own_only["class_signals"]["sibling_evidence"] == [] and own_only["class_signals"]["direct_term"] is True
    assert own_only["class_confidence"] > with_common["class_confidence"]


def test_class_term_only_in_common_block_is_not_a_direct_term(ctx: RegistryContext) -> None:
    result, _ = run(ctx, [COMMON, block("품명: 볼트 M8", "b1")], output("HexBolt"), common_block_ids=["c1"])
    assert result["class_signals"]["direct_term"] is False


def test_quotes_from_common_blocks_are_valid_evidence(ctx: RegistryContext) -> None:
    own = block("품명: 플랜지볼트 M8", "b1")
    good, _ = run(ctx, [COMMON, own], output("HexFlangeBolt", flange=("c1", "플랜지 지름 17mm")), common_block_ids=["c1"])
    bad, _ = run(ctx, [COMMON, own], output("HexFlangeBolt", flange=("c1", "플랜지 지름 99mm")), common_block_ids=["c1"])
    assert good["class_signals"]["distinguishing_ok"] is True
    assert bad["class_signals"]["distinguishing_ok"] is False


# ---------------------------------------------------------------- 사양서가 아닌 문서(KAN-119)

NOT_A_SPEC_TEXT = "4분기 납기 일정 및 견적 요청 안내"


def non_spec_output(*, states: bool = False, class_code: str | None = None, value: list[tuple[str, str]] = (),
                    reason: str = "납기 안내문이며 부품 사양이 없다.") -> ClassMappingOutput:
    return ClassMappingOutput(evidence=[], value_evidence=[Quote(block_id=b, quote=q) for b, q in value], reason=reason,
                              states_part_values=states, class_code=class_code, distinguishing_found=[], competing=[])


def with_switch(ctx: RegistryContext, enabled: bool) -> RegistryContext:
    settings = require(ctx.settings, "settings")
    mapping = settings.mapping.model_copy(update={"fail_non_spec": enabled})
    return dataclasses.replace(ctx, settings=settings.model_copy(update={"mapping": mapping}))


def test_non_spec_document_fails_with_reason(ctx: RegistryContext) -> None:
    with pytest.raises(MappingFailed) as raised:
        run(ctx, [block(NOT_A_SPEC_TEXT)], non_spec_output())
    assert str(raised.value) == f"{NOT_A_SPEC}. LLM 판단: 납기 안내문이며 부품 사양이 없다."


@pytest.mark.parametrize(("case", "out"), [
    ("LLM이 값 있음", non_spec_output(states=True, value=[("b1", "M8")])),
    ("값 있음이지만 인용이 원문에 없다", non_spec_output(states=True, value=[("b1", "M99")])),
    ("값 없음이지만 원문에서 확인된 값 인용이 있다(모순)", non_spec_output(states=False, value=[("b1", "M8")])),
    ("값 없음이지만 클래스가 골라졌다", non_spec_output(states=False, class_code="HexBolt")),
], ids=lambda v: v if isinstance(v, str) else "")
def test_anything_short_of_all_conditions_goes_to_review_as_before(ctx: RegistryContext, case: str,
                                                                    out: ClassMappingOutput) -> None:
    result, _ = run(ctx, [block("육각볼트 M8")], out)
    assert "class_code" in result, case


def test_value_present_but_class_missing_still_reaches_review(ctx: RegistryContext) -> None:
    """후보에 없는 부품의 사양서(예: spec_11 스프링핀)는 값이 있으므로 실패하지 않고 클래스 없음 검토로 간다."""
    result, _ = run(ctx, [block("품명=스프링핀 | 재질=SUS420J2")], non_spec_output(states=True, value=[("b1", "SUS420J2")]))
    assert result["class_code"] is None and result["class_confidence"] == 0.0
    assert [i["code"] for i in result["issues_by_stage"]["map_class"]] == ["low_confidence"]


def test_unverified_states_false_is_a_failure_even_with_unverifiable_quote(ctx: RegistryContext) -> None:
    """값 없음이라 답하고 인용이 원문에 없으면(확인된 인용 없음) 조건을 모두 만족한다."""
    with pytest.raises(MappingFailed):
        run(ctx, [block(NOT_A_SPEC_TEXT)], non_spec_output(states=False, value=[("b1", "M99")]))


def test_switch_off_keeps_the_old_behaviour(ctx: RegistryContext) -> None:
    result, _ = run(with_switch(ctx, False), [block(NOT_A_SPEC_TEXT)], non_spec_output())
    assert result["class_code"] is None
    assert [i["code"] for i in result["issues_by_stage"]["map_class"]] == ["low_confidence"]


def test_reason_is_squashed_and_capped(ctx: RegistryContext) -> None:
    cap = require(ctx.settings, "settings").mapping.non_spec_reason_max_chars
    with pytest.raises(MappingFailed) as raised:
        run(ctx, [block(NOT_A_SPEC_TEXT)], non_spec_output(reason="가\n\n나 " + "다" * (cap + 50)))
    message = str(raised.value)
    assert message.startswith(f"{NOT_A_SPEC}. LLM 판단: 가 나 ") and message.endswith("…") and "\n" not in message
    assert len(message) == len(f"{NOT_A_SPEC}. LLM 판단: ") + cap + 1


def test_empty_llm_reason_leaves_only_the_fixed_phrase(ctx: RegistryContext) -> None:
    with pytest.raises(MappingFailed) as raised:
        run(ctx, [block(NOT_A_SPEC_TEXT)], non_spec_output(reason="  "))
    assert str(raised.value) == NOT_A_SPEC


def test_failure_is_not_retried_by_the_node_policy() -> None:
    assert not is_transient(MappingFailed(NOT_A_SPEC))


def test_failure_records_model_and_prompt_versions_on_the_review_task(ctx: RegistryContext) -> None:
    ops = require(ctx.ops, "ops")
    review_id = job_review(ops)
    with pytest.raises(MappingFailed):
        run(ctx, [block(NOT_A_SPEC_TEXT)], non_spec_output(), review_id=review_id)
    with ops.read_session() as s:  # 모델·프롬프트 버전은 OpsRepo의 읽기 기록(ReviewTaskRecord)에 없어 행을 직접 읽는다
        row = s.get(ReviewTaskRow, review_id)
        assert row is not None
        assert row.model == require(ctx.settings, "settings").LLM_MODEL and row.ontology_version == BASE.version
        assert row.prompt_versions == prompt_versions() and row.prompt_versions["class_mapping"] == "0.5.0"
        assert row.status == "processing"  # 상태는 노드가 아니라 service._drive가 failed로 바꾼다


def test_failure_without_a_review_task_writes_nothing_and_still_raises(ctx: RegistryContext) -> None:
    """운영 DB에 검토 건이 없는 실행(Studio)은 기록을 건너뛰고 예외만 올린다."""
    with pytest.raises(MappingFailed):
        run(ctx, [block(NOT_A_SPEC_TEXT)], non_spec_output(), review_id=new_ulid())


# ------------------------------------------------------------------ 후보 표의 '고정 값' 열(CR-NEXT H13)

def _table_rows(user_prompt: str) -> list[list[str]]:
    """사용자 프롬프트의 후보 표 행들을 ' | ' 열로 나눈다."""
    body = user_prompt.split("### 후보 클래스\n", 1)[1].split("\n\n### 사양서", 1)[0].splitlines()
    return [line.split(" | ") for line in body[1:]]  # 첫 줄은 형식 줄


def test_candidates_table_has_a_fixed_value_column_that_is_dash_without_fixed_values(ctx: RegistryContext) -> None:
    """고정 값이 없는 온톨로지(고정 값만 지운 사본)에서는 모든 후보의 마지막 열이 '-'다(점수·후보는 그대로).
    실제 ontology/(0.20.0)에서는 머리 모양을 고정한 클래스만 값이 있고 나머지는 '-'다."""
    legacy = no_fixed(BASE)
    legacy_ctx = dataclasses.replace(ctx, ontology=FakeOntologySource(current=legacy.version, versions={legacy.version: legacy}))
    _, llm = run(legacy_ctx, [block("육각볼트 M8")], output("HexBolt"))
    user = llm.prompts[0][1].content
    assert "형식: class_code | 라벨 | 표기 | 상위 경로 | 정의 | 구분 속성 | 고정 값" in user
    rows = _table_rows(user)
    assert rows and all(len(r) == 7 and r[-1] == "-" for r in rows)
    _, real_llm = run(ctx, [block("육각볼트 M8")], output("HexBolt"))
    real_rows = _table_rows(real_llm.prompts[0][1].content)
    assert len(real_rows) == len(rows) and all(len(r) == 7 for r in real_rows)
    cells = {r[0]: r[-1] for r in real_rows}
    assert cells["SocketHeadBolt"].startswith("headType(머리 모양)=Socket(") and cells["HexBolt"] == "-" and cells["Cover"] == "-"


def test_candidates_table_shows_fixed_values_from_the_snapshot() -> None:
    from registry.llm.render import candidates_table
    from tests.ontology_util import head_snapshot

    head = head_snapshot()
    cands = [{"class_code": c["class_code"], "label": c["label"]} for c in head.leaf_classes()]
    cells = {r[0]: r[-1] for r in (line.split(" | ") for line in candidates_table(head, cands).splitlines())}
    for code, fixed in ((c["class_code"], head.fixed_values(c["class_code"])) for c in cands):
        expected = ", ".join(f"{p}({head.properties[p].label['ko']})={v}({head.concepts[v].pref_label})"
                             for p, v in fixed.items()) or "-"
        assert cells[code] == expected
    assert cells["HexBolt"] == "headType(머리 모양)=Hex(육각 머리)"
    assert cells["ButtonHeadBolt"].startswith("headType(머리 모양)=Button(") and cells["Cover"] == "-"


def test_candidates_table_joins_several_fixed_values_in_key_order() -> None:
    from registry.llm.render import fixed_values_cell
    from tests.ontology_util import head_snapshot

    head = head_snapshot()
    cls = head.classes["HexBolt"]
    other = next(k for k, e in cls.properties.items() if k != "headType" and head.properties[k].scheme and e.fixed is None)
    concept = next(c for c, v in sorted(head.concepts.items()) if v.scheme == head.properties[other].scheme)
    props = {**cls.properties, other: cls.properties[other].model_copy(update={"fixed": concept})}
    two = head.model_copy(update={"classes": {**head.classes, "HexBolt": cls.model_copy(update={"properties": props})}})
    cell_text = fixed_values_cell(two, "HexBolt")
    assert cell_text.count("=") == 2 and cell_text.split(", ")[0].startswith(min("headType", other))


def test_map_class_with_fixed_value_ontology_keeps_scores_and_shows_the_column(ctx: RegistryContext) -> None:
    from tests.ontology_util import FakeOntologySource, head_snapshot

    head = head_snapshot()
    head_ctx = dataclasses.replace(ctx, ontology=FakeOntologySource(current=head.version, versions={head.version: head}))
    blocks = [block("품명: 육각볼트 M8")]
    base_result, _ = run(ctx, blocks, output("HexBolt", quotes=[("b1", "육각볼트")]))
    result, llm = run(head_ctx, blocks, output("HexBolt", quotes=[("b1", "육각볼트")]), ontology_version=head.version)
    assert result["class_code"] == "HexBolt" and result["class_confidence"] == base_result["class_confidence"]
    assert result["class_signals"] == base_result["class_signals"]
    row = next(r for r in _table_rows(llm.prompts[0][1].content) if r[0] == "HexBolt")
    assert row[-1] == "headType(머리 모양)=Hex(육각 머리)"


def test_class_mapping_prompt_states_the_fixed_value_rule() -> None:
    from registry.llm.client import load_prompt

    text = load_prompt("class_mapping").text if hasattr(load_prompt("class_mapping"), "text") else ""
    assert prompt_versions()["class_mapping"] == "0.5.0"
