"""그래프 경로(PRD Step 1의 a~n). InMemorySaver, stream_mode="updates", node_overrides로 시나리오를 만든다."""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime
from langgraph.types import Command

from registry.context import RegistryContext
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.nodes import NODE_WRITES
from registry.nodes.review import review
from registry.state import PipelineState
from tests import scenarios as sc
from tests.conftest import SAMPLE_SPEC
from tests.fakes import FakeLLM
from tests.ontology_util import BASE, FakeOntologySource, with_property
from tests.unit.test_decision import NEW_CLASS, NEW_VERSION, with_class_like

FIRST_PASS = ["parse", "map_class", "extract", "normalize", "validate", "dedupe", "stage_review"]
TO_REVIEW = ["normalize", "validate", "dedupe", "stage_review"]
REGISTER = ["reserve_part_no", "register"]


@pytest.fixture
def ctx(clean_ctx: RegistryContext) -> RegistryContext:
    """이 모듈의 경로는 승인·등록까지 간다. 추출값이 normalize·validate를 오류 없이 지나야 한다."""
    return clean_ctx


@pytest.fixture
def gold_sample_ctx(ctx: RegistryContext) -> RegistryContext:
    """SAMPLE_SPEC(spec_03)의 gold 출력 그대로: 재질 STS(모호), 강도 등급 없음. 필수값 오류가 나는 경로용."""
    return dataclasses.replace(ctx, llm=FakeLLM.from_gold(SAMPLE_SPEC.stem))


class Runner:
    """한 검토 건(thread)을 돌린다. 매 업데이트가 NODE_WRITES 안의 키만 쓰는지도 확인한다."""

    def __init__(self, ctx: RegistryContext, **overrides: sc.Node) -> None:
        self.ctx = ctx
        self.graph = build_graph(overrides).compile(checkpointer=InMemorySaver())
        self.review_id = new_ulid()
        self.config: Any = {"configurable": {"thread_id": self.review_id}}
        self.payload: dict[str, Any] | None = None
        self.updates: list[tuple[str, dict[str, Any]]] = []

    def _stream(self, graph_input: Any) -> list[str]:
        self.payload, self.updates = None, []
        config = {**self.config, "run_id": uuid.uuid4()}  # 실행마다 새 run_id(LLM 호출 상한의 단위)
        for chunk in self.graph.stream(graph_input, config, context=self.ctx, stream_mode="updates"):
            for name, update in chunk.items():
                if name == "__interrupt__":
                    self.payload = update[0].value
                    continue
                assert set(update or {}) <= NODE_WRITES[name], (name, sorted(set(update) - NODE_WRITES[name]))
                self.updates.append((name, update or {}))
        return [name for name, _ in self.updates]

    def start(self) -> list[str]:
        return self._stream({"review_id": self.review_id, "doc_id": new_ulid(), "source_path": str(SAMPLE_SPEC),
                             "supplier": None, "supplier_part_no": None, "status": "processing"})

    def resume(self, action: str, **fields: Any) -> list[str]:
        return self._stream(Command(resume={"action": action, "reviewer": "kim", **fields}))

    def retry(self) -> list[str]:
        return self._stream(None)

    @property
    def state(self) -> dict[str, Any]:
        return dict(self.graph.get_state(self.config).values)

    @property
    def waiting(self) -> bool:
        return self.payload is not None

    def issue_codes(self) -> list[str]:
        assert self.payload is not None
        return [i["code"] for i in self.payload["issues"]]


def test_a_happy_path(ctx: RegistryContext) -> None:
    run = Runner(ctx)
    assert run.start() == FIRST_PASS
    assert run.waiting and run.payload["review_round"] == 1
    assert run.resume("approve") == ["review", *REGISTER]
    assert not run.waiting
    assert run.state["status"] == "registered"
    assert run.state["register_outcome"] == "committed"


def test_a_dry_run_keeps_status(ctx: RegistryContext) -> None:
    run = Runner(dataclasses.replace(ctx, register_mode="dry_run"))
    run.start()
    run.resume("approve")
    assert run.state["register_outcome"] == "dry_run"
    assert run.state["status"] == "in_review"


def test_b_low_confidence_mapping(ctx: RegistryContext) -> None:
    run = Runner(ctx, map_class=sc.low_confidence_map_class)
    assert run.start() == ["parse", "map_class", "stage_review"]
    assert run.payload["allowed_actions"] == ["set_class", "reject"]
    assert run.payload["properties"] == []

    before = run.payload["approve_blockers"]
    assert run.resume("approve") == ["review"]
    assert run.waiting and "invalid_decision" in run.issue_codes()
    assert run.payload["approve_blockers"] == before  # invalid_decision(feedback)은 승인을 막지 않는다

    assert run.resume("set_class", class_code="HexBolt") == ["review", "extract", *TO_REVIEW]
    assert run.payload["allowed_actions"] == ["approve", "edit", "set_class", "reject"]
    assert run.payload["review_round"] == 3
    assert run.resume("approve") == ["review", *REGISTER]
    assert run.state["status"] == "registered"


def test_b_set_class_repins_to_current_version(ctx: RegistryContext) -> None:
    """CR-003 E5: 저신뢰로 멈춘 사이 규칙 버전이 바뀌면, 새 버전에만 있는 클래스로 set_class할 수 있고
    현재 버전으로 다시 고정해 새 명세로 추출한다."""
    source = FakeOntologySource()
    run = Runner(dataclasses.replace(ctx, ontology=source), map_class=sc.low_confidence_map_class)
    assert run.start() == ["parse", "map_class", "stage_review"]
    assert run.payload["ontology_version"] == BASE.version

    added = with_property(with_class_like(BASE, NEW_VERSION, NEW_CLASS, "HexBolt"), NEW_VERSION, NEW_CLASS,
                          "flangeDiameter")
    source.versions[NEW_VERSION] = added
    source.current = NEW_VERSION
    assert run.resume("set_class", class_code=NEW_CLASS) == ["review", "extract", *TO_REVIEW]
    assert run.state["ontology_version"] == NEW_VERSION and run.state["repinned"] is False
    assert run.payload["ontology_version"] == NEW_VERSION
    assert run.payload["class"]["code"] == NEW_CLASS
    assert "ontology_changed" in run.issue_codes() and "low_confidence" not in run.issue_codes()
    assert [p["prop_key"] for p in run.payload["properties"]] == [s["prop_key"] for s in
                                                                    added.property_specs(NEW_CLASS)]
    assert "flangeDiameter" in [p["prop_key"] for p in run.payload["properties"]]  # 새 버전 명세로 추출했다

    assert run.resume("approve") == ["review", *REGISTER]  # 이미 현재 버전이라 다시 고정하지 않는다
    assert run.state["status"] == "registered"


def test_c_reextract_once(gold_sample_ctx: RegistryContext) -> None:
    run = Runner(gold_sample_ctx, validate=sc.validate_required)
    assert run.start() == ["parse", "map_class", "extract", "normalize", "validate", "extract", "normalize",
                           "validate", "dedupe", "stage_review"]
    assert run.state["retry_count"] == 1
    assert [a["retry_count"] for a in run.state["extraction_attempts"]] == [0, 1]
    assert "missing_required" in run.issue_codes()  # 두 번째도 오류면 그대로 dedupe


def test_d_edit_then_approve(ctx: RegistryContext) -> None:
    run = Runner(ctx)
    run.start()
    assert run.resume("edit", edits={"length": "30"}) == ["review", *TO_REVIEW]
    assert run.payload["review_round"] == 2
    assert {p["prop_key"]: p["source"] for p in run.payload["properties"]}["length"] == "override"
    assert run.resume("approve") == ["review", *REGISTER]
    assert run.state["status"] == "registered"


def test_e_no_reextract_after_human_value_but_after_set_class(gold_sample_ctx: RegistryContext) -> None:
    run = Runner(gold_sample_ctx, validate=sc.validate_required)
    run.start()
    # 사람이 값을 준 뒤에는 오류가 남아도 재추출하지 않는다
    assert run.resume("edit", edits={"threadSize": "M8"}) == ["review", *TO_REVIEW]
    assert "missing_required" in run.issue_codes()
    # set_class 직후 첫 추출은 사람 값이 아니므로 회복 가능한 오류면 재추출한다
    path = run.resume("set_class", class_code="HexFlangeBolt")
    assert path == ["review", "extract", "normalize", "validate", "extract", "normalize", "validate", "dedupe",
                    "stage_review"]
    assert run.state["overrides"] == {}


def test_f_approve_with_errors_stops_again(gold_sample_ctx: RegistryContext) -> None:
    run = Runner(gold_sample_ctx, validate=sc.validate_required)
    run.start()
    assert run.payload["approve_blockers"]
    assert run.resume("approve") == ["review"]
    assert run.waiting and run.payload["approve_blockers"]
    assert "part_no" not in run.state


def test_g_reject(ctx: RegistryContext) -> None:
    run = Runner(ctx)
    run.start()
    assert run.resume("reject", reject_reason="NOT_PART") == ["review"]
    assert not run.waiting
    assert run.state["status"] == "rejected"


def test_h_auto_mode_with_errors_ends_needs_review(gold_sample_ctx: RegistryContext) -> None:
    run = Runner(dataclasses.replace(gold_sample_ctx, review_mode="auto"), validate=sc.validate_required)
    path = run.start()
    assert path[-1] == "review" and "reserve_part_no" not in path
    assert run.state["status"] == "needs_review"


def test_h_auto_mode_returned_from_reserve_does_not_repeat(ctx: RegistryContext) -> None:
    reserve = sc.Reserve(known=set())
    run = Runner(dataclasses.replace(ctx, review_mode="auto"), dedupe=sc.dedupe_with(sc.dup("B-404")),
                 reserve_part_no=reserve)
    path = run.start()
    assert path == [*FIRST_PASS, "review", "reserve_part_no", "review"]
    assert run.state["decision"]["action"] == "auto_hold"
    assert run.state["status"] == "needs_review"


# 신규 경로는 후보 없는 dedupe로 본다. 사람 검토 경로는 같은지 모르는 의심 후보(상한이 걸림)로 본다(CR-013-2, D39)
NO_CANDIDATES = sc.dedupe_with()
UNKNOWN_SUSPECTED = sc.dedupe_with({**sc.dup("P-00000000001", "suspected"), "capped": True})


def test_k_agent_mode_waits_for_a_human_on_suspected(ctx: RegistryContext) -> None:
    run = Runner(dataclasses.replace(ctx, review_mode="agent"), dedupe=UNKNOWN_SUSPECTED)
    assert run.start() == FIRST_PASS and run.waiting


def test_k_agent_mode_registers_new_when_the_suspected_seed_part_differs(ctx: RegistryContext) -> None:
    """CR-013-2(D39): 깨끗한 표본(재질 SUS316)은 시드 P-00000000001(SUS304)과 재질만 다른 의심 중복이다.
    다른 부품이라는 증거가 있으므로 멈추지 않고 신규로 등록한다."""
    run = Runner(dataclasses.replace(ctx, review_mode="agent"))
    assert run.start() == [*FIRST_PASS, "review", *REGISTER]
    assert [(d["part_no"], d["verdict"], sorted(d["conflicts"])) for d in run.state["duplicates"]] == [
        ("P-00000000001", "suspected", ["material"])]
    assert not run.waiting and run.state["status"] == "registered"
    assert run.state["part_no"] != "P-00000000001"
    assert run.state["decision"]["reviewer"] == "agent" and run.state["decision"]["link_to"] is None
    assert "의심 후보 1건 모두 핵심 속성이 다름" in run.state["decision"]["comment"]


def test_k_agent_mode_registers_a_clean_new_part_without_waiting(ctx: RegistryContext) -> None:
    """CR-013 8단계: '에이전트 승인 · 신규'면 멈추지 않고 등록한다. 결정(승인자 agent)을 먼저, 그 라운드 payload를 뒤에 남긴다."""
    run = Runner(dataclasses.replace(ctx, review_mode="agent"), dedupe=NO_CANDIDATES)
    assert run.start() == [*FIRST_PASS, "review", *REGISTER]
    assert not run.waiting
    assert run.state["status"] == "registered" and run.state["register_outcome"] == "committed"
    assert run.state["decision"]["reviewer"] == "agent" and run.state["decision"]["link_to"] is None
    ops = ctx.ops
    assert ops is not None
    [action] = ops.list_review_actions(run.review_id)
    assert (action["review_round"], action["reviewer"], action["action"]) == (1, "agent", "approve")
    stored = ops.current_payload(run.review_id)
    assert stored is not None and stored["review_round"] == 1  # 감사 기록: 에이전트가 판정한 그 화면


def test_k_agent_mode_links_to_the_confirmed_duplicate_without_waiting(ctx: RegistryContext) -> None:
    """11/09 범위 확장: 연결 조건을 지키는 확정 중복이면 멈추지 않고 그 품번에 연결 등록한다."""
    run = Runner(dataclasses.replace(ctx, review_mode="agent"), dedupe=sc.dedupe_with(sc.dup("P-00000000001")),
                 reserve_part_no=sc.Reserve(known={"P-00000000001"}))
    assert run.start() == [*FIRST_PASS, "review", *REGISTER]
    assert not run.waiting
    assert run.state["status"] == "registered" and run.state["part_no"] == "P-00000000001"
    assert run.state["decision"]["reviewer"] == "agent" and run.state["decision"]["link_to"] == "P-00000000001"


def test_k_agent_mode_hands_a_failed_link_to_a_human(ctx: RegistryContext) -> None:
    """예약 단계가 연결을 막으면(품번 없음) 라운드 2라 다시 자동으로 하지 않고 사람을 기다린다."""
    run = Runner(dataclasses.replace(ctx, review_mode="agent"), dedupe=sc.dedupe_with(sc.dup("B-404")),
                 reserve_part_no=sc.Reserve(known=set()))
    assert run.start() == [*FIRST_PASS, "review", "reserve_part_no", "stage_review"]  # 검토 대기로 바꾼 뒤 멈춘다
    assert run.waiting and run.payload["review_round"] == 2 and "link_not_found" in run.issue_codes()
    assert run.state["status"] == "in_review"


def test_k_agent_mode_hands_a_register_rollback_to_a_human(ctx: RegistryContext) -> None:
    """등록 순간 되돌아오면 라운드 2라 다시 자동으로 하지 않고 사람을 기다린다."""
    run = Runner(dataclasses.replace(ctx, review_mode="agent"), dedupe=NO_CANDIDATES,
                 register=sc.register_revalidates("widthAcrossFlats"))
    assert run.start() == [*FIRST_PASS, "review", *REGISTER, "stage_review"]  # 검토 대기로 바꾼 뒤 멈춘다
    assert run.waiting and run.payload["review_round"] == 2 and "revalidation_failed" in run.issue_codes()
    assert run.state["status"] == "in_review"
    assert run.resume("edit", edits={"widthAcrossFlats": "13 mm"}) == ["review", *TO_REVIEW]
    assert run.waiting  # 사람이 고친 값이 있으니 계속 사람이 결정한다
    assert run.resume("approve") == ["review", *REGISTER]
    assert run.state["status"] == "registered"


class StatusLog:
    """운영 DB에 쓰인 review_task 상태를 차례로 남긴다(나머지 메서드는 그대로 넘긴다)."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.statuses = inner, []

    def update_review_task(self, review_id: str, **fields: Any) -> None:
        self.inner.update_review_task(review_id, **fields)
        if "status" in fields:
            self.statuses.append(fields["status"])

    def record_registration(self, review_id: str, *args: Any, **kwargs: Any) -> None:
        self.inner.record_registration(review_id, *args, **kwargs)
        self.statuses.append("registered")

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def logged_run(ctx: RegistryContext, **overrides: sc.Node) -> tuple[Runner, StatusLog]:
    """운영 DB에 검토 건이 있는 실행(웹·CLI와 같이 stage_review가 상태를 쓴다)."""
    assert ctx.ops is not None
    log = StatusLog(ctx.ops)
    run = Runner(dataclasses.replace(ctx, review_mode="agent", ops=log), **overrides)  # type: ignore[arg-type]
    doc_id = new_ulid()
    ctx.ops.add_source_doc(doc_id=doc_id, doc_no=ctx.ops.next_display_no("doc"), filename="s.md", path="s.md",
                           sha256="0" * 64, size_bytes=1, supplier=None)
    ctx.ops.create_review_task(review_id=run.review_id, review_no=ctx.ops.next_display_no("rv"), doc_id=doc_id,
                               status="processing")
    return run, log


def test_k_agent_auto_approval_never_shows_in_review(ctx: RegistryContext) -> None:
    """CR-013 B안: 자동 승인 건은 운영 DB 상태가 검토 대기(in_review)를 거치지 않고 처리 중에서 바로 등록됨이 된다."""
    run, log = logged_run(ctx, dedupe=NO_CANDIDATES)
    run.start()
    assert not run.waiting and run.state["status"] == "registered"
    assert log.statuses == ["registered"]


def test_k_agent_human_case_shows_in_review_as_before(ctx: RegistryContext) -> None:
    run, log = logged_run(ctx, dedupe=UNKNOWN_SUSPECTED)  # 같은지 모르는 의심 중복이라 사람 검토
    run.start()
    assert run.waiting and log.statuses == ["in_review"]


def test_k_agent_failed_auto_approval_becomes_in_review_before_waiting(ctx: RegistryContext) -> None:
    """자동 승인 뒤 등록 순간 되돌아오면 그때 검토 대기로 바꾸고 멈춘다(멈춘 건은 늘 in_review, settle_paused 전제)."""
    run, log = logged_run(ctx, dedupe=NO_CANDIDATES, register=sc.register_revalidates("widthAcrossFlats"))
    run.start()
    assert run.waiting and run.state["status"] == "in_review" and log.statuses == ["in_review"]


def test_i_recover_from_reserve_error(ctx: RegistryContext) -> None:
    run = Runner(ctx, dedupe=sc.dedupe_with(sc.dup("P-00000000001", "suspected")),
                 reserve_part_no=sc.Reserve(known={"P-00000000001"}))
    run.start()
    assert run.resume("approve", link_to="B-99999") == ["review", "reserve_part_no"]
    assert "link_not_found" in run.issue_codes()  # 되돌아온 이유는 보이고
    assert run.payload["approve_blockers"] == []  # 승인은 막지 않는다(feedback, D11)
    assert "approve" in run.payload["allowed_actions"]
    assert run.resume("approve", link_to="P-00000000001") == ["review", *REGISTER]
    assert run.state["status"] == "registered" and run.state["part_no"] == "P-00000000001"


def test_i_recover_from_register_rollback(ctx: RegistryContext) -> None:
    # 이면폭은 선택 속성이라 validate는 통과하고, 등록 순간의 재검증만 막는다(spec_03에는 이면폭이 없다)
    run = Runner(ctx, register=sc.register_revalidates("widthAcrossFlats"))
    run.start()
    assert run.resume("approve") == ["review", *REGISTER]
    assert run.waiting and "revalidation_failed" in run.issue_codes()
    assert run.payload["approve_blockers"] == []
    assert run.resume("edit", edits={"widthAcrossFlats": "13 mm"}) == ["review", *TO_REVIEW]
    assert "revalidation_failed" not in run.issue_codes()  # 재개 때 비워졌다
    assert run.resume("approve") == ["review", *REGISTER]
    assert run.state["status"] == "registered"


def test_j_ontology_changed_repins_once(ctx: RegistryContext) -> None:
    source = FakeOntologySource()
    run = Runner(dataclasses.replace(ctx, ontology=source),
                 reserve_part_no=sc.reserve_bumping_version(source, "0.4.0"), register=sc.register_checks_version)
    run.start()
    assert run.resume("approve") == ["review", *REGISTER]
    assert "ontology_changed" in run.issue_codes() and run.payload["ontology_version"] == BASE.version

    assert run.resume("approve") == ["review", *TO_REVIEW]  # 재고정 → 정규화부터 다시
    assert run.payload["ontology_version"] == "0.4.0"
    assert run.state["repinned"] is True

    assert run.resume("approve") == ["review", *REGISTER]  # 두 번째 approve는 normalize로 가지 않는다
    assert run.state["repinned"] is False
    assert run.state["status"] == "registered"


def test_k_unknown_edit_key_is_not_applied(gold_sample_ctx: RegistryContext) -> None:
    run = Runner(gold_sample_ctx, validate=sc.validate_required)
    run.start()
    before = run.payload["approve_blockers"]
    assert before  # 필수값 오류(state)가 막고 있다
    assert run.resume("edit", edits={"nope": "1"}) == ["review"]
    assert run.waiting and "invalid_decision" in run.issue_codes()
    assert run.payload["approve_blockers"] == before  # invalid_decision이 더해지지 않는다
    assert run.state.get("overrides", {}) == {}


def test_l_confirmed_duplicate_requires_link(ctx: RegistryContext) -> None:
    reserve = sc.Reserve(known={"P-00000000001"})
    run = Runner(ctx, dedupe=sc.dedupe_with(sc.dup("P-00000000001")), reserve_part_no=reserve)
    run.start()
    assert run.resume("approve") == ["review", "reserve_part_no"]
    assert "duplicate_unresolved" in run.issue_codes()
    assert run.payload["approve_blockers"] == []  # 되돌아온 직후에도 승인을 막지 않는다(D11)
    assert "approve" in run.payload["allowed_actions"]
    assert run.resume("approve", link_to="P-00000000001") == ["review", *REGISTER]
    assert run.state["status"] == "registered" and run.state["part_no"] == "P-00000000001"
    assert reserve.new_reservations == 0


def test_m_duplicate_appears_at_register(ctx: RegistryContext) -> None:
    appearing = sc.AppearingDuplicate("P-00000000001")
    run = Runner(ctx, dedupe=appearing.dedupe, register=appearing.register)
    run.start()
    assert run.payload["duplicates"] == []
    assert run.resume("approve") == ["review", *REGISTER, "dedupe", "stage_review"]
    assert "duplicate_appeared" in run.issue_codes()
    assert [dup["part_no"] for dup in run.payload["duplicates"]] == ["P-00000000001"]

    # 가짜 추출값의 재질(SUS316)이 P-00000000001(SUS304)와 달라 충돌을 확인하고 연결한다
    path = run.resume("approve", link_to="P-00000000001", accept_conflicts=True)
    assert path == ["review", *REGISTER]
    review_update = run.updates[0][1]
    assert review_update["issues_by_stage"]["register"] == []  # 재개하면 duplicate_appeared는 비워진다
    assert run.state["status"] == "registered"


def test_n_failure_after_resume_continues_without_new_interrupt(ctx: RegistryContext) -> None:
    """설치한 LangGraph의 동작 고정: 재개 값을 받은 review가 쓰기 도중 죽으면, 같은 thread를 입력 없이 다시 실행할 때
    다시 interrupt하지 않고 체크포인트에 남은 재개 값으로 노드를 다시 실행하며, 결정은 한 번만 반영된다."""
    calls = {"after_resume": 0}

    def flaky_review(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        out = review(state, runtime)  # 첫 실행은 여기서 interrupt로 멈춘다
        calls["after_resume"] += 1
        if calls["after_resume"] == 1:
            raise RuntimeError("재개 후 쓰기 실패")
        return out

    run = Runner(ctx, review=flaky_review)
    run.start()
    with pytest.raises(RuntimeError, match="재개 후 쓰기 실패"):
        run.resume("edit", edits={"threadSize": "M8"})
    assert run.state.get("review_round", 0) == 0  # 실패한 노드의 결과는 반영되지 않았다

    assert run.retry() == ["review", *TO_REVIEW]  # 다시 interrupt하지 않고 같은 결정으로 잇는다
    assert calls["after_resume"] == 2
    assert run.updates[0][1]["review_round"] == 1
    assert run.state["overrides"]["threadSize"]["raw_value"] == "M8"
    assert run.payload["review_round"] == 2  # 라운드는 한 번만 넘어갔다


class ChangingMaster:
    """다른 검토 건이 신규 등록하기 전(registered=False)에는 후보가 없고, 그 뒤 dedupe는 그 품번을 suspected로 찾는다."""

    def __init__(self, part_no: str) -> None:
        self.part_no = part_no
        self.registered = False
        self.calls = 0

    def dedupe(self, state: PipelineState) -> dict[str, Any]:
        self.calls += 1
        return sc.dedupe_with(*([sc.dup(self.part_no, "suspected")] if self.registered else []))(state)


def llm_calls(ctx: RegistryContext) -> int:
    assert isinstance(ctx.llm, FakeLLM)
    return sum(ctx.llm.calls.values())


def test_o_recheck_reruns_only_dedupe(ctx: RegistryContext) -> None:
    """CR-004 D6: 중복 다시 확인은 dedupe → stage_review → review만 다시 돈다. LLM·추출·정규화 없음, 사람 수정값 유지."""
    master = ChangingMaster("P-00000000777")
    run = Runner(ctx, dedupe=master.dedupe)
    run.start()
    run.resume("edit", edits={"length": "30"})
    assert run.payload["duplicates"] == [] and run.payload["review_round"] == 2
    overrides, calls, dedupes = run.state["overrides"], llm_calls(ctx), master.calls

    master.registered = True  # 그 사이 다른 검토 건이 같은 범위로 신규 등록했다
    assert run.resume("recheck") == ["review", "dedupe", "stage_review"]
    assert master.calls == dedupes + 1
    assert run.waiting and run.payload["review_round"] == 3
    assert [dup["part_no"] for dup in run.payload["duplicates"]] == ["P-00000000777"]  # 바뀐 마스터를 반영
    assert run.payload["allowed_actions"] == ["approve", "edit", "set_class", "reject"]  # payload 값은 그대로(D7)
    assert run.state["overrides"] == overrides and llm_calls(ctx) == calls
    assert run.state["decision"]["action"] == "recheck" and run.state["repinned"] is False


def test_o_recheck_before_extract_is_not_applied(ctx: RegistryContext) -> None:
    run = Runner(ctx, map_class=sc.low_confidence_map_class)
    run.start()
    assert run.resume("recheck") == ["review"]  # 추출 전에는 resume_actions에 없어 다시 멈춘다(6.4절)
    assert run.waiting and "invalid_decision" in run.issue_codes()
    assert run.payload["allowed_actions"] == ["set_class", "reject"]
