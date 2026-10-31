"""CR-001 U3: 노드 쪽 예약 흐름. InMemoryProductRepo + 메모리 운영 DB + InMemorySaver, Neo4j·LLM 없이.

- T6(R3): 반려 재개면 review 노드가 record_resume보다 먼저 그 검토 건의 active 예약을 void(rejected)로 폐기한다
- T5: register가 part_no_collision으로 롤백되면 그 검토 건의 active 예약을 void(part_no_collision)로 폐기한다
- 연결 실패(link_not_found·link_conflict) 뒤에는 예약이 active로 남고, 이어서 신규 승인하면 같은 번호를 쓴다
- link_to 정규화(Q14): 공백·NFKC·대문자 → 정확 일치 → 없을 때만 형식으로 메시지를 나눈다(format_valid). 0을 채우지 않는다
- 새 예외 셋(PartNoFormatMismatch·PartNoFormatUnrecorded·PartNoExhausted)은 일시 오류가 아니라 재시도하지 않는다

review 노드에는 재시도 정책이 없다(interrupt를 품은 노드. tests/unit/test_retry.py). 그래서 R3의 회복은 노드 재시도가 아니라
같은 thread를 입력 없이 다시 실행하는 registry retry(service.retry_run)다. 다시 실행하면 LangGraph가 체크포인트의 재개 값으로
review를 다시 돌린다(test_graph_paths.test_n).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import Any

import neo4j.exceptions
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime

from registry import service
from registry.context import RegistryContext
from registry.decision import reservation_void_reason
from registry.graph import build_graph
from registry.nodes.register import register
from registry.nodes.reserve_part_no import reserve_part_no
from registry.nodes.review import review
from registry.origin import ORIGIN_REVIEW
from registry.part_no import (
    VOID_PART_NO_COLLISION, VOID_REASONS, VOID_REJECTED, PartNoExhausted, PartNoFormat, PartNoFormatMismatch, PartNoFormatUnrecorded,
)
from registry.retry import TRANSIENT_ERRORS, is_transient
from registry.state import PipelineState
from registry.stores.memory_product_repo import InMemoryProductRepo, _Part
from registry.stores.ops_repo import SqlOpsRepo
from tests import scenarios as sc
from tests.conftest import SAMPLE_SPEC, part_no_format
from tests.ontology_util import BASE

Node = Callable[..., dict[str, Any]]
TRANSIENT = neo4j.exceptions.ServiceUnavailable("Neo4j 일시 장애")
assert isinstance(TRANSIENT, TRANSIENT_ERRORS)


# ---------------------------------------------------------------------------- 도우미


class Products:
    """InMemoryProductRepo에 위임하고 void_active_reservation 호출을 기록한다. failures만큼 먼저 일시 오류를 낸다(-1이면 계속)."""

    def __init__(self, inner: InMemoryProductRepo, log: list[str], failures: int = 0) -> None:
        self.inner, self.log, self.failures = inner, log, failures
        self.voids: list[tuple[str, str, str | None]] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def void_active_reservation(self, review_id: str, reason: str) -> str | None:
        self.log.append(f"void:{reason}")
        if self.failures != 0:
            self.failures -= 1
            raise TRANSIENT
        voided = self.inner.void_active_reservation(review_id, reason)
        self.voids.append((review_id, reason, voided))
        return voided


class Ops:
    """SqlOpsRepo에 위임하고 review_action 기록을 순서 기록에 남긴다."""

    def __init__(self, inner: SqlOpsRepo, log: list[str]) -> None:
        self.inner, self.log = inner, log

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def record_review_action(self, **kwargs: Any) -> None:
        self.log.append(f"review_action:{kwargs['action']}")
        self.inner.record_review_action(**kwargs)


class Flow:
    """검토 건 하나를 service(start_run·resume_run·retry_run)로 돌린다. 실패하면 service가 failed로 기록하고 예외를 다시 낸다."""

    def __init__(self, ctx: RegistryContext, *, failures: int = 0, **overrides: Node) -> None:
        assert isinstance(ctx.products, InMemoryProductRepo) and isinstance(ctx.ops, SqlOpsRepo)
        self.repo = ctx.products
        self.start = ctx.products.next_sequence  # 이 검토 건이 처음 받을 순번(시드 다음)
        self.log: list[str] = []
        self.products = Products(ctx.products, self.log, failures)
        self.ops = Ops(ctx.ops, self.log)
        self.ctx = dataclasses.replace(ctx, products=self.products, ops=self.ops)  # type: ignore[arg-type]
        self.graph = build_graph(overrides).compile(checkpointer=InMemorySaver())
        self.result = service.start_run(self.graph, self.ctx, SAMPLE_SPEC)
        self.review_id = self.result.review_id

    def resume(self, action: str, **fields: Any) -> Flow:
        self.result = service.resume_run(self.graph, self.ctx, self.review_id,
                                         {"action": action, "reviewer": "kim", **fields})
        return self

    def retry(self) -> Flow:
        self.result = service.retry_run(self.graph, self.ctx, self.review_id)
        return self

    def number(self, offset: int = 0) -> str:
        """이 검토 건이 offset+1번째로 받는 품번."""
        return self.repo.fmt.format(self.start + offset)

    def reservations(self) -> list[tuple[str, str, str | None]]:
        return [(r.part_no, r.status, r.void_reason) for r in self.repo.reservations.get(self.review_id, [])]

    def task_status(self) -> str:
        task = self.ops.get_review_task(self.review_id)
        assert task is not None
        return str(task["status"])

    def actions(self) -> list[str]:
        return [a["action"] for a in self.ops.list_review_actions(self.review_id)]

    def issue(self, code: str) -> dict[str, Any]:
        assert self.result.payload is not None, "검토에서 멈추지 않았다"
        found = [i for i in self.result.payload["issues"] if i["code"] == code]
        assert found, (code, [i["code"] for i in self.result.payload["issues"]])
        return found[0]

    def round(self) -> int:
        assert self.result.payload is not None
        return int(self.result.payload["review_round"])


def returned_with_active(ctx: RegistryContext, **kwargs: Any) -> Flow:
    """신규 승인 → 예약(active) → 등록 직전 재검증 실패로 되돌아와 검토에서 멈춘 검토 건. 예약은 active로 남아 있다."""
    flow = Flow(ctx, register=sc.register_revalidates("widthAcrossFlats"), **kwargs)
    flow.resume("approve")
    flow.issue("revalidation_failed")
    assert flow.reservations() == [(flow.number(), "active", None)]
    flow.log.clear()
    return flow


@pytest.fixture
def ctx(clean_ctx: RegistryContext) -> RegistryContext:
    """승인·등록까지 가는 경로(가짜 모델이 오류 없는 추출값을 준다)."""
    return clean_ctx


# ---------------------------------------------------------------------------- T6: 반려


def test_reject_voids_active_reservation_before_recording_resume(ctx: RegistryContext) -> None:
    flow = returned_with_active(ctx)
    flow.resume("reject", reject_reason="OTHER")
    assert flow.result.status == "rejected" and flow.task_status() == "rejected"
    assert flow.reservations() == [(flow.number(), "void", "rejected")]
    assert flow.log == ["void:rejected", "review_action:reject"]  # Neo4j 폐기가 운영 DB 기록보다 먼저(R3)


def test_reject_without_reservation_voids_nothing(ctx: RegistryContext) -> None:
    flow = Flow(ctx).resume("reject", reject_reason="NOT_PART")
    assert flow.task_status() == "rejected" and flow.reservations() == []
    assert flow.products.voids == [(flow.review_id, "rejected", None)]  # active가 없으면 None(아무것도 하지 않음)


@pytest.mark.parametrize("action, fields", [
    ("edit", {"edits": {"length": "30"}}),
    ("set_class", {"class_code": "HexFlangeBolt"}),
    ("reject", {"reject_reason": "OTHER", "review_round": 99}),  # 지난 라운드의 반려는 반영하지 않는다(invalid_decision)
], ids=["edit", "set_class", "stale_reject"])
def test_other_actions_do_not_void(ctx: RegistryContext, action: str, fields: dict[str, Any]) -> None:
    flow = returned_with_active(ctx)
    flow.resume(action, **fields)
    assert flow.result.status == "in_review"
    assert flow.reservations() == [(flow.number(), "active", None)]
    assert not any(entry.startswith("void:") for entry in flow.log)


def test_reject_rerun_after_writes_changes_nothing(ctx: RegistryContext) -> None:
    """반려 쓰기를 마친 뒤 노드가 죽어 다시 실행돼도 폐기는 None(이미 void)이고 review_action은 한 건이다."""
    calls = {"n": 0}

    def crash_once_after_writes(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        out = review(state, runtime)
        if out.get("status") == "rejected":
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("반려 쓰기 뒤 죽음")
        return out

    flow = returned_with_active(ctx, review=crash_once_after_writes)
    with pytest.raises(RuntimeError, match="반려 쓰기 뒤 죽음"):
        flow.resume("reject", reject_reason="OTHER")
    voided_at = flow.repo.reservations[flow.review_id][0].voided_at
    assert flow.task_status() == "failed" and flow.reservations() == [(flow.number(), "void", "rejected")]

    flow.retry()
    assert flow.result.status == "rejected" and flow.task_status() == "rejected"
    assert flow.actions() == ["approve", "reject"]  # 반려 review_action은 한 건(action_id 멱등)
    assert flow.reservations() == [(flow.number(), "void", "rejected")]
    assert flow.repo.reservations[flow.review_id][0].voided_at == voided_at
    assert [v[2] for v in flow.products.voids] == [flow.number(), None]


def test_r3_transient_void_failure_then_retry_records_once(ctx: RegistryContext) -> None:
    """폐기가 첫 호출에 일시 오류를 내면 운영 DB에는 아무것도 쓰지 않는다. registry retry로 다시 돌리면 폐기가 성공하고
    review_action 한 건, review_task rejected로 끝난다."""
    flow = returned_with_active(ctx, failures=1)
    with pytest.raises(neo4j.exceptions.ServiceUnavailable):
        flow.resume("reject", reject_reason="OTHER")
    assert flow.log == ["void:rejected"]  # record_resume까지 가지 않았다
    assert flow.task_status() == "failed" and flow.actions() == ["approve"]
    assert flow.reservations() == [(flow.number(), "active", None)]

    flow.retry()
    assert flow.log == ["void:rejected", "void:rejected", "review_action:reject"]
    assert flow.result.status == "rejected" and flow.task_status() == "rejected"
    assert flow.actions() == ["approve", "reject"]
    assert flow.reservations() == [(flow.number(), "void", "rejected")]


def test_r3_void_keeps_failing_then_not_rejected(ctx: RegistryContext) -> None:
    flow = returned_with_active(ctx, failures=-1)
    with pytest.raises(neo4j.exceptions.ServiceUnavailable):
        flow.resume("reject", reject_reason="OTHER")
    with pytest.raises(neo4j.exceptions.ServiceUnavailable):
        flow.retry()
    assert flow.task_status() == "failed" and flow.actions() == ["approve"]
    assert flow.reservations() == [(flow.number(), "active", None)]
    assert flow.log == ["void:rejected", "void:rejected"]  # 운영 DB에는 반려를 쓰지 않았다


def test_reservation_void_reason_reads_only_the_delta() -> None:
    assert VOID_REJECTED in VOID_REASONS
    assert reservation_void_reason({"status": "rejected"}) == "rejected"
    for delta in ({"status": "needs_review"}, {}, {"issues_by_stage": {"review": []}}):
        assert reservation_void_reason(delta) is None  # auto 보류·계약 오류·수정은 폐기하지 않는다


# ---------------------------------------------------------------------------- T5: 번호 충돌


def test_collision_rollback_voids_and_next_approval_takes_new_number(ctx: RegistryContext) -> None:
    assert isinstance(ctx.products, InMemoryProductRepo)
    repo = ctx.products
    calls = {"n": 0}

    def foreign_part_once(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        """첫 등록 직전에 다른 검토 건의 품목이 같은 번호로 생긴다(순번 손상·다른 DB의 안전망 경로)."""
        calls["n"] += 1
        if calls["n"] == 1:
            repo.master.parts[state["part_no"]] = _Part(state["part_no"], "HexBolt", {}, None, "R-other",
                                                        record_origin=ORIGIN_REVIEW)
        return register(state, runtime)

    flow = Flow(ctx, register=foreign_part_once).resume("approve")
    assert flow.issue("part_no_collision")["data"]["part_no"] == flow.number()
    assert flow.products.voids == [(flow.review_id, "part_no_collision", flow.number())]
    # register 노드는 롤백 이슈 코드를 그대로 폐기 사유로 넘긴다. 이슈 코드와 part_no의 폐기 사유 상수가 같은 문자열이다
    assert flow.issue(VOID_PART_NO_COLLISION)["code"] == flow.products.voids[0][1] == VOID_PART_NO_COLLISION
    assert flow.reservations() == [(flow.number(), "void", "part_no_collision")]
    assert repo.parts[flow.number()].created_by_review == "R-other"  # 다른 검토 건의 품목을 덮어쓰지 않는다

    flow.resume("approve")
    assert flow.result.status == "registered" and flow.result.state["part_no"] == flow.number(1)
    assert flow.reservations() == [(flow.number(), "void", "part_no_collision"),
                                   (flow.number(1), "used", None)]


# ---------------------------------------------------------------------------- 연결 실패 뒤 예약 유지


def test_failed_links_keep_active_then_new_approval_uses_same_number(ctx: RegistryContext) -> None:
    flow = returned_with_active(ctx)
    number = flow.number()
    flow.resume("approve", link_to=flow.repo.fmt.format(999))
    assert flow.issue("link_not_found")["data"]["format_valid"] is True
    assert flow.reservations() == [(number, "active", None)]

    seed = next(d["part_no"] for d in flow.result.payload["duplicates"])  # type: ignore[index]
    flow.resume("approve", link_to=seed)  # 재질이 달라 연결이 막힌다
    assert flow.issue("link_conflict")["data"]["part_no"] == seed
    assert flow.reservations() == [(number, "active", None)]

    flow.resume("edit", edits={"widthAcrossFlats": "13 mm"}).resume("approve")
    assert flow.result.status == "registered" and flow.result.state["part_no"] == number  # 같은 번호(T2)
    assert flow.reservations() == [(number, "used", None)]
    assert flow.repo.next_sequence == flow.start + 1


# ---------------------------------------------------------------------------- link_to 정규화(Q14)


def _reserve(ctx: RegistryContext, link_to: str) -> dict[str, Any]:
    state = {"review_id": "R-link", "doc_id": "D-link", "ontology_version": BASE.version, "class_code": "HexBolt",
             "normalized": {}, "duplicates": [], "supplier": None, "supplier_part_no": None,
             "doc_supplier_part_no": None, "decision": {"action": "approve", "link_to": link_to}}
    return reserve_part_no(state, Runtime(context=ctx))  # type: ignore[arg-type]


def test_link_exact_match_after_normalizing_input(ctx: RegistryContext) -> None:
    assert isinstance(ctx.products, InMemoryProductRepo)
    seed = sorted(ctx.products.parts)[0]
    typed = f"  {seed.lower().replace('-', '\N{FULLWIDTH HYPHEN-MINUS}')}\t"  # 앞뒤 공백, 소문자, 전각 하이픈
    out = _reserve(ctx, typed)
    assert out["part_no"] == seed
    assert [i["code"] for i in out["issues_by_stage"]["reserve"]] == []
    assert ctx.products.reservations == {}  # 연결은 예약하지 않는다


def test_link_bad_format_message(ctx: RegistryContext) -> None:
    fmt = part_no_format()
    out = _reserve(ctx, "x-1")
    [issue] = out["issues_by_stage"]["reserve"]
    assert out["part_no"] is None and issue["code"] == "link_not_found" and issue["level"] == "error"
    assert issue["data"] == {"part_no": "X-1", "format_valid": False}
    assert issue["message"] == f"X-1은(는) 품번 형식({fmt.format(1)})이 아닙니다. 연결할 품번을 다시 확인해 주세요"


def test_link_valid_format_but_missing(ctx: RegistryContext) -> None:
    missing = part_no_format().format(999)
    out = _reserve(ctx, missing.lower())
    [issue] = out["issues_by_stage"]["reserve"]
    assert issue["code"] == "link_not_found"
    assert issue["data"] == {"part_no": missing, "format_valid": True}
    assert issue["message"] == f"연결하려던 품번 {missing}이(가) 부품 마스터에 없습니다. 연결할 품번을 다시 골라 주세요"


def test_link_does_not_pad_zeros(ctx: RegistryContext) -> None:
    assert isinstance(ctx.products, InMemoryProductRepo)
    fmt = part_no_format()
    # 형식에 맞는 품번 하나를 둔다(0을 채우면 이 품번이 된다)
    ctx.products.master.parts[fmt.format(1)] = _Part(fmt.format(1), "HexBolt", {}, None, "R-earlier",
                                                          record_origin=ORIGIN_REVIEW)
    out = _reserve(ctx, f"{fmt.prefix}1")
    [issue] = out["issues_by_stage"]["reserve"]
    assert issue["code"] == "link_not_found"
    assert issue["data"] == {"part_no": f"{fmt.prefix}1", "format_valid": False}


# ---------------------------------------------------------------------------- 새 예외 셋은 재시도하지 않는다


FMT = PartNoFormat(prefix="P-", digits=6)
NEW_ERRORS = [PartNoFormatMismatch(FMT, "Q-", 6), PartNoFormatUnrecorded(FMT), PartNoExhausted(FMT, FMT.max + 1)]


@pytest.mark.parametrize("exc", NEW_ERRORS, ids=lambda e: type(e).__name__)
def test_part_no_errors_are_not_transient(exc: Exception) -> None:
    assert not is_transient(exc)


@pytest.mark.parametrize("exc", NEW_ERRORS, ids=lambda e: type(e).__name__)
def test_reserve_error_fails_without_node_retry(ctx: RegistryContext, exc: Exception) -> None:
    """예약이 새 예외를 내면 노드 재시도 없이(한 번만 불림) 검토 건이 failed가 되고 failed_reason에 메시지가 남는다."""
    calls = {"n": 0}

    def raising(review_id: str) -> str:
        calls["n"] += 1
        raise exc

    flow = Flow(ctx)
    flow.products.reserve_part_no = raising  # type: ignore[method-assign]
    with pytest.raises(type(exc)):
        flow.resume("approve")
    assert calls["n"] == 1
    task = flow.ops.get_review_task(flow.review_id)
    assert task is not None and task["status"] == "failed" and str(exc) in str(task["failed_reason"])
