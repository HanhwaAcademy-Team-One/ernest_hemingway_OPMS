"""재확인 표시의 기록 쪽(CR-004 U1, D1~D4·6.2절, 7.1 ①~⑫): service._drive가 dedupe 노드 시작 때 워터마크를 읽고, payload와 함께
묶음·범위·워터마크를 쓰며, 신규 등록은 사건을 남긴다. 표시는 운영 DB의 recheck_hints(읽기 쪽 U3가 DocumentView.recheck로 감싼다)로 본다.

InMemoryProductRepo(시드) + 메모리 운영 DB + InMemorySaver + 가짜 LLM(clean_sample). Neo4j·LLM 없이. 순서는 테스트가 정한다(sleep 없음).
⑥·⑩은 6.2절 전제 (a)(tasks 모드 시작 이벤트가 노드 함수보다 먼저)의 회귀 방어라 빼거나 skip하지 않는다.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime

from registry import service
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.nodes.dedupe import dedupe
from registry.nodes.stage_review import stage_review
from registry.state import PipelineState
from registry.stores.ops_repo import NewPartEventRow, ReviewTaskRecord, SqlOpsRepo
from tests import scenarios as sc
from tests.conftest import SAMPLE_SPEC

M8, M10 = "Bolt|threadSize=M8", "Bolt|threadSize=M10"
CAP = 5


class Bench:
    """한 운영 DB·제품 저장소·그래프에서 여러 검토 건을 service로 돌린다."""

    def __init__(self, ctx: RegistryContext, **overrides: Callable[..., dict[str, Any]]) -> None:
        assert isinstance(ctx.ops, SqlOpsRepo)
        self.ctx, self.ops = ctx, ctx.ops
        self.graph = build_graph(overrides).compile(checkpointer=InMemorySaver())

    def start(self, on_node: Callable[[str], None] | None = None) -> str:
        review_id, _ = service.register_document(self.ctx, SAMPLE_SPEC, status="uploaded")
        service.start_document(self.graph, self.ctx, review_id, on_node=on_node)
        return review_id

    def resume(self, review_id: str, action: str, **fields: Any) -> service.RunResult:
        return service.resume_run(self.graph, self.ctx, review_id, {"action": action, "reviewer": "kim", **fields})

    def retry(self, review_id: str) -> service.RunResult:
        return service.retry_run(self.graph, self.ctx, review_id)

    def task(self, review_id: str) -> ReviewTaskRecord:
        found = self.ops.get_review_task(review_id)
        assert found is not None
        return found

    def scope(self, review_id: str) -> tuple[Any, ...]:
        t = self.task(review_id)
        return t["queue_group"], t["dedupe_family"], t["dedupe_blocking_key"], t["dedupe_watermark"]

    def hint(self, review_id: str) -> tuple[list[str], int] | None:
        return self.ops.recheck_hints([review_id], CAP).get(review_id)

    def other_registers(self, part_no: str, blocking_key: str | None = M8, family_root: str = "Bolt") -> int:
        """다른 검토 건이 신규 품번을 등록했다(등록 순서 7과 같은 쓰기). 사건 id를 돌려준다."""
        self.ops.record_registration(new_ulid(), part_no, {}, [], new_part={
            "class_code": "HexBolt", "family_root": family_root, "blocking_key": blocking_key,
            "ontology_version": "0.1.0"})
        return self.ops.new_part_watermark()


def raising_once(node: Callable[..., dict[str, Any]], message: str = "일부러 실패") -> Callable[..., dict[str, Any]]:
    calls = {"n": 0}

    def wrapped(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError(message)
        return node(state, runtime)
    return wrapped


# ---------------------------------------------------------------------------- ①②⑨ 첫 기록·사건·자기 자신


def test_1_first_run_records_group_scope_and_zero_watermark(clean_ctx: RegistryContext) -> None:
    bench = Bench(clean_ctx)
    b = bench.start()
    assert bench.task(b)["status"] == "in_review"
    # 표본은 시드와 재질만 다른 의심 중복이라 에이전트 승인 묶음이다(CR-013-2, D39)
    assert bench.scope(b) == ("agent_approved", "Bolt", M8, 0)  # 사건이 없으면 워터마크 0
    assert bench.hint(b) is None


def test_2_new_part_registered_by_another_review_is_shown(clean_ctx: RegistryContext) -> None:
    bench = Bench(clean_ctx)
    b, a = bench.start(), bench.start()
    result = bench.resume(a, "approve")
    assert result.status == "registered"
    assert bench.hint(b) == ([result.state["part_no"]], 1)  # 같은 블로킹 키로 등록된 신규 품번
    assert bench.hint(a) is None  # 등록된 건(in_review 아님)·자기 자신의 사건은 표시하지 않는다


def test_9_own_event_is_not_shown(clean_ctx: RegistryContext) -> None:
    bench = Bench(clean_ctx)
    b = bench.start()
    with bench.ops.write_session() as s:  # B 자신의 review_id로 된 사건(저장소 사이 어긋남 흉내)
        s.add(NewPartEventRow(review_id=b, part_no="P-self", class_code="HexBolt", family_root="Bolt",
                              blocking_key=M8, ontology_version="0.1.0"))
    assert bench.hint(b) is None


# ---------------------------------------------------------------------------- ③④ 재판정 경로는 워터마크를 올린다


def test_3_4_edit_reruns_dedupe_and_clears_the_hint(clean_ctx: RegistryContext) -> None:
    bench = Bench(clean_ctx)
    b, a = bench.start(), bench.start()
    part_no = bench.resume(a, "approve").state["part_no"]
    assert bench.hint(b) == ([part_no], 1)
    result = bench.resume(b, "edit", edits={"widthAcrossFlats": "13 mm"})
    assert result.status == "in_review"
    assert bench.hint(b) is None  # dedupe가 다시 돌아 워터마크가 그 사건 뒤로
    assert bench.scope(b) == ("link_required", "Bolt", M8, bench.ops.new_part_watermark())  # 이제 confirmed 후보
    assert [d["part_no"] for d in result.payload["duplicates"] if d["verdict"] == "confirmed"] == [part_no]  # type: ignore[index]


def test_4_set_class_raises_the_watermark(clean_ctx: RegistryContext) -> None:
    bench = Bench(clean_ctx)
    b = bench.start()
    event = bench.other_registers("P-x")
    assert bench.hint(b) == (["P-x"], 1)
    bench.resume(b, "set_class", class_code="HexBolt")
    assert bench.scope(b)[3] == event and bench.hint(b) is None


def test_4_repin_raises_the_watermark(clean_ctx: RegistryContext) -> None:
    bench = Bench(clean_ctx)
    b = bench.start()
    event = bench.other_registers("P-x")
    clean_ctx.ontology.current = "99.0.0"  # type: ignore[union-attr]  # 검토 중 규칙 버전이 바뀌었다
    result = bench.resume(b, "approve")
    assert result.status == "in_review" and result.state["ontology_version"] == "99.0.0"  # 재고정 → normalize부터
    assert bench.scope(b)[3] == event and bench.hint(b) is None


def test_4_register_stale_reruns_dedupe_and_raises_the_watermark(clean_ctx: RegistryContext) -> None:
    """B의 dedupe 뒤 A가 같은 부품을 신규 등록 → B 승인은 등록 순간 재판정에서 stale → dedupe로 돌아온다."""
    bench = Bench(clean_ctx)
    b, a = bench.start(), bench.start()
    bench.resume(a, "approve")
    assert bench.hint(b) is not None
    result = bench.resume(b, "approve")
    assert result.status == "in_review"
    assert any(i["code"] == "duplicate_appeared" for i in result.payload["issues"])  # type: ignore[index]
    assert bench.scope(b)[3] == bench.ops.new_part_watermark() and bench.hint(b) is None


# ---------------------------------------------------------------------------- ⑤⑦⑪⑫ dedupe가 돌지 않은 실행


def test_5_resume_without_dedupe_keeps_watermark_and_scope(clean_ctx: RegistryContext) -> None:
    """승인 → 예약 → 등록 직전 재검증 실패(rolled_back) → review. dedupe가 돌지 않아 워터마크·범위는 그대로다."""
    bench = Bench(clean_ctx, register=sc.register_revalidates("widthAcrossFlats"))
    b = bench.start()
    bench.other_registers("P-x")
    result = bench.resume(b, "approve")
    assert any(i["code"] == "revalidation_failed" for i in result.payload["issues"])  # type: ignore[index]
    assert bench.scope(b) == ("approvable", "Bolt", M8, 0)
    assert bench.hint(b) == (["P-x"], 1)  # 여전히 재확인이 필요하다


def test_7_failure_after_dedupe_keeps_the_old_watermark(clean_ctx: RegistryContext) -> None:
    bench = Bench(clean_ctx, stage_review=raising_once(stage_review))
    with pytest.raises(ValueError):
        bench.start()
    b = bench.ops.list_documents(status="failed", page=1, size=10)[0][0]["review_id"]
    assert bench.scope(b) == (None, None, None, None)  # 실패한 실행은 아무것도 쓰지 않는다
    bench.other_registers("P-x")
    bench.retry(b)  # stage_review부터 잇는다. 이번 실행에는 dedupe가 없다
    assert bench.scope(b) == ("agent_approved", "Bolt", M8, 0)  # 저장된 값이 없으니 0(보수적)
    assert bench.hint(b) == (["P-x"], 1)


def test_11_retry_records_the_current_scope_with_the_old_watermark(clean_ctx: RegistryContext) -> None:
    """(v2 25 D1) M8로 멈춘 B → M10으로 edit, dedupe(M10)는 돌고 stage_review에서 실패 → 그 사이 다른 건이 M10으로 신규 등록 →
    retry(dedupe 다음부터) → 범위는 M10, 워터마크는 M8 때 값 → 그 품번이 보인다(범위를 dedupe가 돈 실행에서만 쓰면 놓친다)."""
    failing = {"on": False}

    def stage_review_failing(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        if failing["on"]:
            failing["on"] = False
            raise ValueError("일부러 실패")
        return stage_review(state, runtime)

    bench = Bench(clean_ctx, stage_review=stage_review_failing)
    before = bench.other_registers("P-m8-old")  # B가 처음 볼 때 이미 있던 사건
    b = bench.start()
    assert bench.scope(b) == ("agent_approved", "Bolt", M8, before)
    failing["on"] = True
    with pytest.raises(ValueError):
        bench.resume(b, "edit", edits={"threadSize": "M10"})
    assert bench.task(b)["status"] == "failed"
    assert bench.scope(b) == ("agent_approved", "Bolt", M8, before)  # 실패한 실행은 쓰지 않는다
    bench.other_registers("P-m10", M10)
    result = bench.retry(b)
    assert result.status == "in_review" and result.state["normalized"]["threadSize"]["value"] == "M10"
    assert bench.scope(b)[1:] == ("Bolt", M10, before)
    assert bench.hint(b) == (["P-m10"], 1)


def test_12_scope_first_written_without_dedupe_gets_zero(clean_ctx: RegistryContext) -> None:
    """이 CR 전에 멈춘 검토 건(범위·워터마크 없음)이 dedupe 없이 다시 멈추면 범위는 지금 값, 워터마크는 0이다."""
    bench = Bench(clean_ctx, register=sc.register_revalidates("widthAcrossFlats"))
    b = bench.start()
    bench.ops.update_review_task(b, queue_group=None, dedupe_family=None, dedupe_blocking_key=None,
                                 dedupe_watermark=None)
    bench.other_registers("P-x")
    bench.resume(b, "approve")
    assert bench.scope(b) == ("approvable", "Bolt", M8, 0)
    assert bench.hint(b) == (["P-x"], 1)


# ---------------------------------------------------------------------------- ⑥⑩ 6.2 전제 (a): 시작 이벤트가 노드 함수보다 먼저


def test_6_event_added_inside_the_dedupe_node_is_shown(clean_ctx: RegistryContext) -> None:
    """dedupe 노드 함수 안(후보 조회 직전)에서 다른 건이 등록했다 → id > W라 표시된다(봤을 수도 있지만 보수적, 미탐 없음)."""
    holder: dict[str, Bench] = {}

    def dedupe_with_race(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        holder["bench"].other_registers("P-race")
        return dedupe(state, runtime)

    bench = holder["bench"] = Bench(clean_ctx, dedupe=dedupe_with_race)
    b = bench.start()
    assert bench.scope(b)[3] == 0  # 워터마크는 노드 함수가 돌기 전에 읽었다
    assert bench.hint(b) == (["P-race"], 1)


def test_10_watermark_and_on_node_come_before_the_dedupe_body(clean_ctx: RegistryContext) -> None:
    order: list[str] = []

    class Ops:
        def __init__(self, inner: SqlOpsRepo) -> None:
            self.inner = inner

        def __getattr__(self, name: str) -> Any:
            return getattr(self.inner, name)

        def new_part_watermark(self) -> int:
            order.append("watermark")
            return self.inner.new_part_watermark()

    def dedupe_logged(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        order.append("dedupe:body")
        return dedupe(state, runtime)

    assert isinstance(clean_ctx.ops, SqlOpsRepo)
    ctx = dataclasses.replace(clean_ctx, ops=Ops(clean_ctx.ops))  # type: ignore[arg-type]
    bench = Bench(clean_ctx, dedupe=dedupe_logged)
    bench.ctx = ctx
    bench.start(on_node=lambda name: order.append(f"on_node:{name}") if name == "dedupe" else None)
    assert order == ["watermark", "on_node:dedupe", "dedupe:body"]


# ---------------------------------------------------------------------------- ⑧ 저신뢰 경로(dedupe 없음)


def test_8_low_confidence_path_has_no_scope_and_no_hint(clean_ctx: RegistryContext) -> None:
    bench = Bench(clean_ctx, map_class=sc.low_confidence_map_class)
    b = bench.start()
    bench.other_registers("P-x")
    assert bench.scope(b) == ("class_pending", None, None, 0)  # 추출 전이라 범위 없음
    assert bench.hint(b) is None
