"""'처리 중' 진입의 조건부 전이(CR-008 P18·U3)와 실행의 실패 기록(P19, U2 검토 R1·R2).

- service.claim_review: 이긴 쪽만 processing, 진 쪽은 ReviewBusy(다시 읽은 상태)
- OpsRepo.create_action·take_draft_edits_into_action(claim=…): 전이와 작업 행이 한 트랜잭션(작업 없는 processing이 없다)
- service._drive: KeyboardInterrupt 같은 BaseException에서도 자기가 쥔 상태를 failed로. 기록이 실패해도 원래 예외가 올라간다
- _OwnStatuses: 마지막으로 쓴 상태 하나만 기억하고, 나머지 OpsRepo 메서드는 안쪽 구현으로 넘긴다
- 정적 검사: 노드가 상태를 쓰는 OpsRepo 메서드는 update_review_task뿐이다

insert_or_ignore·롤백을 보는 테스트라 운영 DB는 파일 SQLite(tmp_path)다(8.4절 규칙 2).
"""

from __future__ import annotations

import ast
import logging
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry import service
from registry.config import PROJECT_ROOT, load_settings
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import NoDraftEdits, OpsRepo, SqlOpsRepo
from tests.conftest import TEST_ENV, part_no_format

SPECS = PROJECT_ROOT / "data" / "specs"
GOLD = PROJECT_ROOT / "data" / "gold"
NODES_DIR = PROJECT_ROOT / "src" / "registry" / "nodes"


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


@pytest.fixture
def ctx(ops: SqlOpsRepo) -> RegistryContext:
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    ontology = FileOntologySource(PROJECT_ROOT / "ontology")
    return RegistryContext(settings=settings, ontology=ontology, ops=ops, parsers=build_parsers(settings.upload),
                           products=InMemoryProductRepo.from_seed(ontology.compiled, PROJECT_ROOT / "data" / "seed",
                                                                  fmt=part_no_format()),
                           llm=GoldLLM.from_file(GOLD / "spec_03_bom_sts.llm.json"),
                           llm_budget=CallBudget(settings.llm.max_calls_per_invocation))


def uploaded(ctx: RegistryContext, status: str = "uploaded") -> str:
    review_id, _ = service.register_document(ctx, SPECS / "spec_03_bom_sts.txt", status=status)  # type: ignore[arg-type]
    return review_id


def status_of(ops: OpsRepo, review_id: str) -> str:
    task = ops.get_review_task(review_id)
    assert task is not None
    return task["status"]


# ---------------------------------------------------------------- claim_review


def test_claim_review_wins_once_and_loser_sees_current_status(ctx: RegistryContext, ops: SqlOpsRepo) -> None:
    review_id = uploaded(ctx, "failed")
    ops.update_review_task(review_id, failed_reason="이전 실패")
    service.claim_review(ctx, review_id, from_={"failed"})
    task = ops.get_review_task(review_id)
    assert task is not None and task["status"] == "processing" and task["failed_reason"] is None
    with pytest.raises(service.ReviewBusy) as lost:  # 같은 진입을 두 번째로(다른 프로세스) 시도하면 진다
        service.claim_review(ctx, review_id, from_={"failed"})
    assert (lost.value.review_id, lost.value.status) == (review_id, "processing")
    with pytest.raises(service.ReviewBusy) as missing:
        service.claim_review(ctx, "NO-SUCH-REVIEW", from_={"failed"})
    assert missing.value.status is None


def test_claim_review_from_processing_is_allowed_only_when_asked(ctx: RegistryContext, ops: SqlOpsRepo) -> None:
    """retry --from-processing은 from_에 processing을 넣는다(processing → processing은 이긴다)."""
    review_id = uploaded(ctx, "processing")
    with pytest.raises(service.ReviewBusy):
        service.claim_review(ctx, review_id, from_={"failed"})
    service.claim_review(ctx, review_id, from_={"failed", "processing"})
    assert status_of(ops, review_id) == "processing"


# ---------------------------------------------------------------- 작업 행과 한 트랜잭션


def _action(ops: SqlOpsRepo, review_id: str, kind: str = "approve", **extra: Any) -> tuple[Any, bool]:
    return ops.create_action(action_id=f"{review_id}-r1", review_id=review_id, review_round=1, kind=kind,
                             request={"action": kind, "reviewer": "kim", "review_round": 1}, **extra)


def test_create_action_with_claim_moves_to_processing_in_the_same_write(ctx: RegistryContext, ops: SqlOpsRepo) -> None:
    review_id = uploaded(ctx, "in_review")
    record, created = _action(ops, review_id, claim={"in_review"})
    assert created and record["status"] == "queued" and status_of(ops, review_id) == "processing"
    again, created_again = _action(ops, review_id, claim={"in_review"})  # 같은 action_id: 전이 없이 기존 작업
    assert not created_again and again["action_id"] == record["action_id"]
    assert status_of(ops, review_id) == "processing"


def test_create_action_loses_the_claim_and_writes_nothing(ctx: RegistryContext, ops: SqlOpsRepo) -> None:
    review_id = uploaded(ctx, "in_review")
    ops.transition_review_task(review_id, from_={"in_review"}, to="processing")  # CLI가 먼저 진입했다
    with pytest.raises(service.ReviewBusy) as lost:
        _action(ops, review_id, claim={"in_review"})
    assert lost.value.status == "processing"
    assert ops.get_action(f"{review_id}-r1") is None  # 작업 행 없음(롤백)


def test_take_drafts_without_drafts_rolls_the_claim_back(ctx: RegistryContext, ops: SqlOpsRepo) -> None:
    review_id = uploaded(ctx, "in_review")
    with pytest.raises(NoDraftEdits):
        ops.take_draft_edits_into_action(review_id, action_id=f"{review_id}-r1", review_round=1,
                                         request={"action": "edit"}, claim={"in_review"})
    assert status_of(ops, review_id) == "in_review"  # 되돌리는 쓰기 없이 그대로다
    assert ops.get_action(f"{review_id}-r1") is None


def test_take_drafts_losing_the_claim_keeps_the_drafts(ctx: RegistryContext, ops: SqlOpsRepo) -> None:
    review_id = uploaded(ctx, "in_review")
    ops.save_draft_edits(review_id, 1, {"material": "SUS316"}, "kim")
    ops.transition_review_task(review_id, from_={"in_review"}, to="processing")
    with pytest.raises(service.ReviewBusy):
        ops.take_draft_edits_into_action(review_id, action_id=f"{review_id}-r1", review_round=1,
                                         request={"action": "edit"}, claim={"in_review"})
    assert set(ops.list_draft_edits(review_id)) == {"material"} and ops.get_action(f"{review_id}-r1") is None
    ops.transition_review_task(review_id, from_={"processing"}, to="in_review")
    record, created = ops.take_draft_edits_into_action(review_id, action_id=f"{review_id}-r1", review_round=1,
                                                       request={"action": "edit"}, claim={"in_review"})
    assert created and record["request"]["edits"] == {"material": "SUS316"}
    assert status_of(ops, review_id) == "processing" and ops.list_draft_edits(review_id) == {}


# ---------------------------------------------------------------- 실패 기록(U2 검토 R2)


def test_keyboard_interrupt_during_the_run_leaves_failed_not_processing(ctx: RegistryContext,
                                                                         ops: SqlOpsRepo) -> None:
    review_id = uploaded(ctx)
    graph = build_graph().compile(checkpointer=InMemorySaver())

    def interrupt_at_extract(name: str) -> None:
        if name == "extract":
            raise KeyboardInterrupt  # Ctrl-C가 그래프 실행 중에 들어온 것과 같다

    with pytest.raises(KeyboardInterrupt):
        service.start_document(graph, ctx, review_id, on_node=interrupt_at_extract)
    task = ops.get_review_task(review_id)
    assert task is not None and task["status"] == "failed" and task["failed_reason"].startswith("KeyboardInterrupt")


def test_failure_before_the_stream_is_recorded(ctx: RegistryContext, ops: SqlOpsRepo,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """실행 준비(규칙 버전 읽기 등)의 실패도 processing을 남기지 않는다."""
    review_id = uploaded(ctx)
    graph = build_graph().compile(checkpointer=InMemorySaver())
    assert ctx.ontology is not None

    def down() -> str:
        raise ConnectionError("Neo4j 끊김")

    monkeypatch.setattr(ctx.ontology, "current_version", down)
    with pytest.raises(ConnectionError):
        service.start_document(graph, ctx, review_id)
    assert status_of(ops, review_id) == "failed"


def test_failure_record_error_does_not_hide_the_original(ctx: RegistryContext, ops: SqlOpsRepo,
                                                         monkeypatch: pytest.MonkeyPatch,
                                                         caplog: pytest.LogCaptureFixture) -> None:
    review_id = uploaded(ctx)
    graph = build_graph({"dedupe": _broken_dedupe}).compile(checkpointer=InMemorySaver())
    real = ops.transition_review_task

    def flaky(review_id: str, **kwargs: Any) -> bool:
        if kwargs.get("to") == "failed":
            raise RuntimeError("운영 DB 잠김")
        return real(review_id, **kwargs)

    monkeypatch.setattr(ops, "transition_review_task", flaky)
    with caplog.at_level(logging.ERROR, logger="registry.service"), pytest.raises(ValueError, match="일부러 실패"):
        service.start_document(graph, ctx, review_id)
    assert "실행 실패를 운영 DB에 쓰지 못함" in caplog.text
    assert status_of(ops, review_id) == "processing"  # 남은 것은 registry retry --from-processing으로 잇는다


def _broken_dedupe(state: dict[str, Any]) -> dict[str, Any]:
    raise ValueError("일부러 실패")


# ---------------------------------------------------------------- _OwnStatuses(U2 검토 R1)


def test_own_statuses_remember_only_the_last_written_status(ctx: RegistryContext, ops: SqlOpsRepo) -> None:
    review_id = uploaded(ctx, "processing")
    own = service._OwnStatuses(ops)
    assert own.held == {"processing"}
    own.update_review_task(review_id, status="in_review")
    own.update_review_task(review_id, current_stage="review")  # 상태가 없는 쓰기는 기억을 바꾸지 않는다
    own.update_review_task(review_id, status="rejected")
    assert own.last == "rejected" and own.held == {"rejected"}  # 상태를 쓴 뒤의 processing은 다른 쪽의 진입이다
    own.record_registration(review_id, "P-00000000009", {}, [])
    assert own.held == {"registered"} and status_of(ops, review_id) == "registered"


def test_own_statuses_forward_every_ops_repo_method(ops: SqlOpsRepo) -> None:
    """Protocol 메서드를 하나씩 옮겨 적지 않으므로(다른 CR이 메서드를 더해도 노드가 죽지 않게) 모두 안쪽으로 넘어가는지 본다."""
    own = service._OwnStatuses(ops)
    names = [n for n, v in vars(OpsRepo).items() if callable(v) and not n.startswith("_")]
    assert "update_review_task" in names and "create_action" in names
    for name in names:
        if name in WRAPPED:
            assert getattr(own, name).__func__ is getattr(service._OwnStatuses, name)
        else:
            assert getattr(own, name) == getattr(ops, name), name


WRAPPED = ("update_review_task", "record_registration")  # 상태를 쓰는 메서드(_OwnStatuses가 감싼다)


def _calls(path: Path) -> Iterator[ast.Call]:
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            yield node


def test_nodes_write_status_only_through_update_review_task() -> None:
    """_OwnStatuses는 update_review_task만 감싼다. 노드가 다른 메서드로 상태를 쓰면 그 상태를 '자기가 쥔 것'으로 모른다.
    노드는 '처리 중' 진입(transition_review_task·claim_review)을 하지 않는다(진입은 실행을 시작하는 쪽의 일)."""
    ops_methods = {n for n, v in vars(OpsRepo).items() if callable(v) and not n.startswith("_")}
    files = sorted(NODES_DIR.glob("*.py"))
    assert files
    bad: list[str] = []
    for path in files:
        for call in _calls(path):
            name = call.func.attr  # type: ignore[attr-defined]
            if name in ("transition_review_task", "claim_review"):
                bad.append(f"{path.name}:{call.lineno} {name}")
            elif name in ops_methods and name not in WRAPPED and any(k.arg == "status" for k in call.keywords):
                bad.append(f"{path.name}:{call.lineno} {name}(status=…)")
    assert bad == []


def test_only_known_ops_methods_assign_review_task_status() -> None:
    """운영 DB 구현에서 status를 대입하는 메서드는 정해져 있다. 노드가 부르는 메서드 중 상태를 쓰는 것이 늘면
    _OwnStatuses가 그것도 감싸야 한다(감싸지 않으면 결과 쓰기·실패 기록이 그 상태를 '자기가 쥔 것'으로 모른다)."""
    tree = ast.parse((PROJECT_ROOT / "src" / "registry" / "stores" / "ops_repo.py").read_text(encoding="utf-8"))
    assigning: set[str] = set()
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef):
            continue
        for node in ast.walk(fn):
            targets = node.targets if isinstance(node, ast.Assign) else []
            flat = [e for t in targets for e in (t.elts if isinstance(t, ast.Tuple) else [t])]
            if any(isinstance(t, ast.Attribute) and t.attr == "status" for t in flat):
                assigning.add(fn.name)
    # __init__은 ReviewBusy.status, finish_upload_batch는 upload_batch 행의 status(CR-006, review_task 아님)
    assert assigning == {"__init__", "record_registration", "finish_upload_batch"}


# ---------------------------------------------------------------- 결과 쓰기도 자기가 쥔 상태일 때만(슈퍼바이저 U3 지시)


def test_result_does_not_overwrite_a_claim_won_after_stage_review(ctx: RegistryContext, ops: SqlOpsRepo,
                                                                   caplog: pytest.LogCaptureFixture) -> None:
    """stage_review가 in_review를 쓴 뒤 실행이 결과를 쓰기 전에 CLI resume(claim_review)이 진입을 이기면, 실행은 그
    processing을 in_review로 되돌리지 않는다. 순서는 Event로 고정한다(review 노드 시작에서 실행 스레드를 붙잡는다)."""
    review_id = uploaded(ctx)
    graph = build_graph().compile(checkpointer=InMemorySaver())
    at_review, go = threading.Event(), threading.Event()
    outcome: list[Any] = []

    def hold_at_review(name: str) -> None:
        if name == "review":  # stage_review는 이미 in_review를 썼다
            at_review.set()
            assert go.wait(timeout=30)

    def run() -> None:
        outcome.append(service.start_document(graph, ctx, review_id, on_node=hold_at_review))

    worker = threading.Thread(target=run)
    with caplog.at_level(logging.WARNING, logger="registry.service"):
        worker.start()
        assert at_review.wait(timeout=30)
        assert status_of(ops, review_id) == "in_review"
        service.claim_review(ctx, review_id, from_={"in_review"})  # 다른 프로세스(CLI resume)가 이겼다
        go.set()
        worker.join(timeout=60)
    assert not worker.is_alive() and outcome and outcome[0].status == "in_review"  # 그래프 결과는 그대로
    assert status_of(ops, review_id) == "processing"  # 덮지 않았다
    assert ops.current_payload(review_id) is not None
    assert "실행 결과 상태를 쓰지 않음" in caplog.text


def test_result_is_written_when_the_run_still_holds_the_status(ctx: RegistryContext, ops: SqlOpsRepo) -> None:
    review_id = uploaded(ctx)
    graph = build_graph().compile(checkpointer=InMemorySaver())
    result = service.start_document(graph, ctx, review_id)
    task = ops.get_review_task(review_id)
    assert task is not None and result.status == task["status"] == "in_review"
    assert task["ontology_version"] == result.state["ontology_version"] is not None  # 결과 값까지 썼다
