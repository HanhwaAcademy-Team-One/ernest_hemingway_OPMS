"""normalize·validate와 재추출 루프를 그래프로 돈다(PRD Step 6 테스트). 사양서는 data/specs, LLM은 가짜 모델."""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from registry.config import PROJECT_ROOT
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.lifecycle import active_issues, approve_blockers
from registry.llm.schemas import ExtractionOutput
from tests.fakes import FakeLLM

SPECS = PROJECT_ROOT / "data" / "specs"
TO_REVIEW = ["normalize", "validate", "dedupe", "stage_review"]


class Run:
    """사양서 한 건을 첫 검토까지 돌리고 재개한다. path는 매 실행의 노드 순서다."""

    def __init__(self, ctx: RegistryContext, spec: str, llm: FakeLLM | None = None) -> None:
        self.llm = llm or FakeLLM.from_gold(spec.rsplit(".", 1)[0])
        self.ctx = dataclasses.replace(ctx, llm=self.llm)
        self.graph = build_graph().compile(checkpointer=InMemorySaver())
        self.review_id = new_ulid()
        self.config: Any = {"configurable": {"thread_id": self.review_id}}
        self.path = self._stream({"review_id": self.review_id, "doc_id": new_ulid(), "source_path": str(SPECS / spec),
                                  "supplier": None, "supplier_part_no": None, "status": "processing"})

    def _stream(self, graph_input: Any) -> list[str]:
        config = {**self.config, "run_id": uuid.uuid4()}
        return [name for chunk in self.graph.stream(graph_input, config, context=self.ctx, stream_mode="updates")
                for name in chunk if name != "__interrupt__"]

    def resume(self, action: str, **fields: Any) -> list[str]:
        self.path = self._stream(Command(resume={"action": action, "reviewer": "kim", **fields}))
        return self.path

    @property
    def state(self) -> dict[str, Any]:
        return dict(self.graph.get_state(self.config).values)

    def active(self) -> list[str]:
        return sorted(f"{i['code']}:{i['prop_key'] or '-'}" for i in active_issues(self.state))

    def extract_calls(self) -> int:
        return self.llm.calls[ExtractionOutput]


def test_spec01_missing_grade_is_reextracted_once(ctx: RegistryContext) -> None:
    run = Run(ctx, "spec_01_hexbolt_clean.md")
    assert run.path == ["parse", "map_class", "extract", *TO_REVIEW[:2], "extract", *TO_REVIEW]
    assert run.extract_calls() == 2 and run.state["retry_count"] == 1
    assert [a["retry_count"] for a in run.state["extraction_attempts"]] == [0, 1]
    assert run.state["normalized"]["strengthGrade"]["value"] == "A4-80"
    assert approve_blockers(run.state) == [] and run.active() == []


def test_spec03_ambiguous_material_and_absent_grade_are_not_reextracted(ctx: RegistryContext) -> None:
    run = Run(ctx, "spec_03_bom_sts.txt")
    assert run.extract_calls() == 1 and "dedupe" in run.path
    material = run.state["normalized"]["material"]
    assert (material["value"], material["raw_value"], material["candidates"]) == (None, "STS", ["SUS304", "SUS316"])
    assert run.active() == ["ambiguous:material", "missing_required:strengthGrade", "unresolved_concept:material"]


def test_spec08_rule_violations(ctx: RegistryContext) -> None:
    run = Run(ctx, "spec_08_rule_violations.md")
    assert run.active() == ["cross_rule:pitch", "out_of_range:length", "unit_assumed:widthAcrossFlats"]
    assert run.state["retry_targets"] == [] and run.extract_calls() == 1


def test_human_out_of_range_value_is_kept_without_reextraction(ctx: RegistryContext) -> None:
    run = Run(ctx, "spec_01_hexbolt_clean.md")
    calls = run.extract_calls()
    assert run.resume("edit", edits={"length": 400}) == ["review", *TO_REVIEW]
    assert run.extract_calls() == calls
    assert run.state["overrides"]["length"]["raw_value"] == "400"
    assert run.state["normalized"]["length"]["value"] == 400.0
    assert "out_of_range:length" in approve_blockers(run.state)


def test_human_material_clears_ambiguity(ctx: RegistryContext) -> None:
    run = Run(ctx, "spec_03_bom_sts.txt")
    run.resume("edit", edits={"material": "SUS304"})
    assert not [code for code in run.active() if code.endswith(":material")]
    assert run.state["normalized"]["material"]["value"] == "SUS304"


def test_human_stainless_is_not_a_value(ctx: RegistryContext) -> None:
    """원문이 개념 코드와 같아도 선택 불가 개념은 value가 되지 않는다(5절 불변식)."""
    run = Run(ctx, "spec_03_bom_sts.txt")
    run.resume("edit", edits={"material": "Stainless"})
    material = run.state["normalized"]["material"]
    assert material["value"] is None and material["candidates"] == ["SUS304", "SUS316"]
    assert "unresolved_concept:material" in approve_blockers(run.state)


def test_human_unconvertible_unit_blocks_approval(ctx: RegistryContext) -> None:
    run = Run(ctx, "spec_03_bom_sts.txt")
    run.resume("edit", edits={"length": "30 furlong"})
    assert "unit_unconvertible:length" in run.active()
    assert "unit_unconvertible:length" in approve_blockers(run.state)


def test_first_extraction_after_set_class_can_be_retried(ctx: RegistryContext) -> None:
    """spec_06(저신뢰)에서 set_class 뒤 첫 추출이 원문에 있는 강도 등급을 놓치면 재추출한다(사람 값이 아니다)."""
    llm = FakeLLM.from_gold("spec_06_bolt_generic")
    found = llm.responses[ExtractionOutput][0]
    missed = found.model_copy(deep=True)
    for prop in missed.props:
        if prop.prop_key == "strengthGrade":
            prop.presence, prop.value, prop.raw_text, prop.block_id, prop.confidence = "not_found", None, None, None, 0.0
    llm.responses[ExtractionOutput] = [missed, found]
    run = Run(ctx, "spec_06_bolt_generic.md", llm)
    assert run.path[-1] == "stage_review" and run.extract_calls() == 0
    path = run.resume("set_class", class_code="HexBolt")
    assert path == ["review", "extract", *TO_REVIEW[:2], "extract", *TO_REVIEW]
    assert run.state["retry_count"] == 1 and run.state["normalized"]["strengthGrade"]["value"] == "A2-70"
