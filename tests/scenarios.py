"""node_overrides로 끼우는 시나리오 노드. 운영 코드에 테스트 분기를 두지 않고, 시나리오 동작은 여기서만 만든다."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langgraph.runtime import Runtime

from registry.config import get_settings
from registry.context import RegistryContext, resolve_context
from registry.issues import feedback_message, make_issue
from registry.nodes.map_class import map_class
from registry.nodes.register import register
from registry.nodes.reserve_part_no import reserve_part_no
from registry.state import DupCandidate, PipelineState, PropValue
from tests.ontology_util import FakeOntologySource

Node = Callable[..., dict[str, Any]]
NEW_PART_NO = "P-00000000004"


PART_VALUES = {"threadSize": "M8", "length": 30.0, "material": "SUS304", "surfaceTreatment": "ZincPlated"}


def stub_value(spec: dict[str, Any]) -> PropValue:
    """Step 1 스텁 extract가 주던 값: 개념형은 첫 허용 개념, 그 외는 not_found. decision 테스트의 State 재료."""
    allowed = spec.get("allowed") or []
    value = allowed[0]["code"] if allowed else None
    return {
        "prop_key": spec["prop_key"], "value": value, "unit": None, "raw_value": value, "raw_unit": None,
        "candidates": None, "presence": "stated" if value is not None else "not_found",
        "evidence": {"raw_text": None, "block_id": None, "methods": ["llm"], "confidence": 0.0, "trace_id": None,
                     "note": "스텁 추출"},
    }


def dup(part_no: str, verdict: str = "confirmed", *, via: str = "key_props", source: str | None = None,
        class_code: str = "HexBolt", part_values: dict[str, str | float | None] | None = None) -> DupCandidate:
    values = dict(PART_VALUES if part_values is None else part_values)
    return {"part_no": part_no, "class_code": class_code, "score": 1.0 if verdict == "confirmed" else 0.8,
            "verdict": verdict, "capped": False, "class_capped": False, "via": via, "supplier_part_source": source,
            "matched": {k: True for k in values}, "conflicts": {}, "part_values": values}


def low_confidence_map_class(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    out = map_class(state, runtime)
    out["class_confidence"] = 0.5
    out["issues_by_stage"] = {"map_class": [make_issue("map_class", "low_confidence", None, "매핑 점수 0.5")]}
    return out


def validate_required(state: PipelineState) -> dict[str, Any]:
    """필수 속성 값이 없으면 missing_required(error). 재추출 대상은 PRD 7절 규칙대로(사람 값 전, max_retry 미만)."""
    normalized = state.get("normalized") or {}
    errors = [make_issue("validate", "missing_required", s["prop_key"], f"{s['label']} 없음", level="error")
              for s in state.get("property_specs") or [] if s["required"]
              and (normalized.get(s["prop_key"]) or {}).get("value") is None]
    can_retry = state.get("retry_count", 0) < get_settings().extract.max_retry and not state.get("overrides")
    return {"retry_targets": [i["prop_key"] for i in errors] if can_retry else [],
            "issues_by_stage": {"validate": errors}}


def dedupe_with(*candidates: DupCandidate) -> Node:
    def dedupe(state: PipelineState) -> dict[str, Any]:
        confirmed = [c for c in candidates if c["verdict"] == "confirmed"]
        issues = [make_issue("dedupe", "duplicate_confirmed", None, "확정 중복")] if confirmed else []
        return {"duplicates": list(candidates), "issues_by_stage": {"dedupe": issues}}
    return dedupe


class Reserve:
    """reserve_part_no 1·2·4의 흉내. known에 없는 link_to는 link_not_found, confirmed를 신규로 승인하면 duplicate_unresolved."""

    def __init__(self, known: set[str]) -> None:
        self.known = known
        self.new_reservations = 0

    def _fail(self, code: str, part_no: str) -> dict[str, Any]:
        issue = make_issue("reserve", code, None, feedback_message(code, part_no=part_no), data={"part_no": part_no})
        return {"part_no": None, "issues_by_stage": {"reserve": [issue]}}

    def __call__(self, state: PipelineState) -> dict[str, Any]:
        link_to = (state.get("decision") or {}).get("link_to")
        if link_to:
            return {"part_no": link_to, "issues_by_stage": {"reserve": []}} if link_to in self.known \
                else self._fail("link_not_found", link_to)
        confirmed = [d["part_no"] for d in state.get("duplicates") or [] if d["verdict"] == "confirmed"]
        if confirmed:
            return self._fail("duplicate_unresolved", confirmed[0])
        self.new_reservations += 1
        return {"part_no": NEW_PART_NO, "issues_by_stage": {"reserve": []}}


def rolled_back(code: str, prop_key: str | None, message: str, **data: Any) -> dict[str, Any]:
    level = "warning" if code == "ontology_changed" else "error"
    return {"register_outcome": "rolled_back",
            "issues_by_stage": {"register": [make_issue("register", code, prop_key, message, level=level, data=data)]}}


def register_revalidates(prop_key: str) -> Node:
    """prop_key 값이 없으면 재검증 실패로 롤백한다."""
    def node(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        if ((state.get("normalized") or {}).get(prop_key) or {}).get("value") is None:
            return rolled_back("revalidation_failed", prop_key, feedback_message("revalidation_failed", props=prop_key))
        return register(state, runtime)
    return node


def register_checks_version(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ontology = resolve_context(runtime).ontology
    assert ontology is not None
    if ontology.current_version() != state["ontology_version"]:
        current = ontology.current_version()
        message = feedback_message("ontology_changed", "register", before=state["ontology_version"], after=current)
        return rolled_back("ontology_changed", None, message, current=current)
    return register(state, runtime)


def reserve_bumping_version(source: FakeOntologySource, new_version: str) -> Node:
    """예약 직후 규칙 버전이 바뀐다(검토와 등록 사이에 sync가 돈 경우)."""
    def node(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        source.current = new_version
        return reserve_part_no(state, runtime)
    return node


class AppearingDuplicate:
    """처음 신규 등록할 때 같은 부품이 먼저 등록된다(register stale). 그 뒤의 dedupe는 그 품번을 confirmed로 찾는다."""

    def __init__(self, part_no: str) -> None:
        self.part_no = part_no
        self.appeared = False

    def dedupe(self, state: PipelineState) -> dict[str, Any]:
        return dedupe_with(dup(self.part_no))(state) if self.appeared else dedupe_with()(state)

    def register(self, state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        if not (state.get("decision") or {}).get("link_to") and not self.appeared:
            self.appeared = True
            issue = make_issue("register", "duplicate_appeared", None,
                               feedback_message("duplicate_appeared", part_no=self.part_no),
                               data={"candidates": [self.part_no]})
            return {"register_outcome": "stale", "issues_by_stage": {"register": [issue]}}
        return register(state, runtime)


# ---------------------------------------------------------------------------- CR-001 실행기 동기 모드(서로 다른 검토 건 둘)

SECOND_SPEC_TEXT = "설계팀 BOM 발췌\n\nBOLT, HEX M8-40 STS Zn\n"  # SAMPLE_SPEC과 길이만 다른 사양서


def two_new_parts_llm() -> Any:
    """FakeLLM.clean_sample과 같되 두 번째 추출은 길이 40이다. 먼저 시작한 문서가 첫 출력, 다음 문서가 두 번째 출력을 받는다.
    두 부품은 핵심 속성(길이)이 달라 서로 confirmed 중복이 아니므로 둘 다 신규로 등록된다."""
    from registry.llm.schemas import ExtractionOutput
    from tests.fakes import FakeLLM

    llm = FakeLLM.clean_sample()
    first = llm.responses[ExtractionOutput][0]
    second = first.model_copy(deep=True)
    for prop in second.props:
        if prop.raw_text == "M8-30":
            prop.raw_text = "M8-40"
        if prop.prop_key == "length":
            prop.value = "40"
    llm.responses[ExtractionOutput] = [first, second]
    return llm


def approve_two_in_order(runner: Any, ctx: RegistryContext, first_doc: Any, second_doc: Any) -> list[str]:
    """실행기 동기 모드(sync=True)에서 두 문서를 차례로 시작하고, 승인은 두 번째 문서 → 첫 번째 문서 순서로 넣어
    run_pending()으로 돌린다. 순서는 테스트가 정한다(스레드 타이밍에 기대지 않는다). 승인 순서대로 review_id를 돌려준다."""
    from registry import service
    from registry.api.runner import Job

    assert ctx.ops is not None
    review_ids = [service.register_document(ctx, doc, status="uploaded")[0] for doc in (first_doc, second_doc)]
    for review_id in review_ids:
        with runner.slot() as submit:
            submit(Job(review_id, "start"))
        assert runner.run_pending() == 1
        assert ctx.ops.get_review_task(review_id)["status"] == "in_review"
    order = list(reversed(review_ids))
    for review_id in order:
        decision = {"action": "approve", "reviewer": "kim", "review_round": 1}
        action_id = f"{review_id}-r1"
        ctx.ops.create_action(action_id=action_id, review_id=review_id, review_round=1, kind="approve",
                              request=decision)
        with runner.slot() as submit:
            submit(Job(review_id, "approve", action_id, decision))
    assert runner.run_pending() == 2
    return order
