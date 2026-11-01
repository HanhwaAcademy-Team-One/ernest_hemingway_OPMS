"""CLI run의 --supplier 검사: 웹 업로드(A-01, 422 UNKNOWN_SUPPLIER)와 같은 규칙(service.check_supplier). GoldLLM·메모리 저장소."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from typer.testing import CliRunner

from registry import cli, service
from registry.config import PROJECT_ROOT, load_settings
from registry.context import RegistryContext
from registry.graph import NODES, build_graph
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV, part_no_format

SPEC = PROJECT_ROOT / "data" / "specs" / "spec_05_supplier_known.xlsx"
GOLD = PROJECT_ROOT / "data" / "gold" / "spec_05_supplier_known.llm.json"


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[RegistryContext]:
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    ontology = FileOntologySource(PROJECT_ROOT / "ontology")
    ops = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield RegistryContext(settings=settings, ontology=ontology, ops=ops, parsers=build_parsers(settings.upload),
                          products=InMemoryProductRepo.from_seed(ontology.compiled, PROJECT_ROOT / "data" / "seed",
                                                                 fmt=part_no_format()),
                          llm=GoldLLM.from_file(GOLD), llm_budget=CallBudget(settings.llm.max_calls_per_invocation))
    ops.close()


@pytest.fixture
def runner(ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    """CLI의 _pipeline(SqliteSaver + 운영 context)을 메모리 체크포인터 + 테스트 context로 바꾼다."""

    @contextmanager
    def pipeline() -> Iterator[tuple[service.Graph, RegistryContext]]:
        yield build_graph().compile(checkpointer=InMemorySaver()), ctx

    monkeypatch.setattr(cli, "_pipeline", pipeline)
    return CliRunner()


def recorded(ctx: RegistryContext) -> int:
    assert ctx.ops is not None
    return ctx.ops.list_documents(status=None, page=1, size=10)[1]


def test_check_supplier(ctx: RegistryContext) -> None:
    assert service.check_supplier(ctx, None) is None
    assert service.check_supplier(ctx, "") is None
    assert service.check_supplier(ctx, "SupplierB") == "SupplierB"
    with pytest.raises(service.UnknownSupplier) as exc:
        service.check_supplier(ctx, "NoSuchSupplier")
    assert exc.value.supplier == "NoSuchSupplier"


def test_run_rejects_unknown_supplier_before_recording(runner: CliRunner, ctx: RegistryContext) -> None:
    result = runner.invoke(cli.app, ["run", str(SPEC), "--supplier", "NoSuchSupplier"])
    assert result.exit_code == 2  # typer BadParameter
    assert "협력사 코드 NoSuchSupplier가 목록에 없습니다" in result.output
    assert recorded(ctx) == 0  # source_doc·review_task를 쓰지 않았다


def test_run_with_known_supplier(runner: CliRunner, ctx: RegistryContext) -> None:
    result = runner.invoke(cli.app, ["run", str(SPEC), "--supplier", "SupplierB"])
    assert result.exit_code == 0, result.output
    out = json.loads(result.stdout)
    assert out["status"] == "in_review"
    task = ctx.ops.get_review_task(out["review_id"]) if ctx.ops else None
    assert task is not None and ctx.ops is not None
    assert ctx.ops.get_source_doc(task["doc_id"])["supplier"] == "SupplierB"
    assert recorded(ctx) == 1


# ---------------------------------------------------------------- resume·retry의 '처리 중' 진입(CR-008 P18, U3)


@pytest.fixture
def shared(ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> service.Graph:
    """CLI 호출 사이에 체크포인트가 이어지는 그래프(메모리 체크포인터 하나). 실패를 한 번 내는 dedupe를 끼운다."""
    calls = {"n": 0}

    def flaky_dedupe(state: dict[str, Any], runtime: Any) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("일부러 실패")
        return NODES["dedupe"](state, runtime)

    graph = build_graph({"dedupe": flaky_dedupe}).compile(checkpointer=InMemorySaver())

    @contextmanager
    def pipeline() -> Iterator[tuple[service.Graph, RegistryContext]]:
        yield graph, ctx

    monkeypatch.setattr(cli, "_pipeline", pipeline)
    return graph


def failed_review(graph: service.Graph, ctx: RegistryContext) -> str:
    with pytest.raises(ValueError):
        service.start_run(graph, ctx, SPEC, supplier="SupplierB")
    assert ctx.ops is not None
    review_id = ctx.ops.resolve_review_id("rv-0001")
    assert review_id is not None and status(ctx, review_id) == "failed"
    return review_id


def status(ctx: RegistryContext, review_id: str) -> str:
    task = ctx.ops.get_review_task(review_id) if ctx.ops else None
    assert task is not None
    return task["status"]


def checkpoint_id(graph: service.Graph, review_id: str) -> str:
    return str(graph.get_state({"configurable": {"thread_id": review_id}}).config["configurable"]["checkpoint_id"])


def test_resume_refuses_unless_in_review_and_changes_nothing(shared: service.Graph, ctx: RegistryContext) -> None:
    assert ctx.ops is not None
    review_id = failed_review(shared, ctx)
    assert CliRunner().invoke(cli.app, ["retry", "rv-0001"]).exit_code == 0
    assert status(ctx, review_id) == "in_review"
    ctx.ops.transition_review_task(review_id, from_={"in_review"}, to="processing")  # 서버가 이 건을 돌리는 중
    before = checkpoint_id(shared, review_id)
    result = CliRunner().invoke(cli.app, ["resume", "rv-0001", "--action", "reject", "--reject-reason", "OTHER"])
    assert result.exit_code == 1 and "processing" in result.output
    assert status(ctx, review_id) == "processing" and checkpoint_id(shared, review_id) == before
    assert ctx.ops.list_review_actions(review_id) == []

    ctx.ops.transition_review_task(review_id, from_={"processing"}, to="in_review")
    result = CliRunner().invoke(cli.app, ["resume", "rv-0001", "--action", "reject", "--reject-reason", "OTHER"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "rejected" and status(ctx, review_id) == "rejected"


def test_resume_with_invalid_decision_does_not_enter_processing(shared: service.Graph, ctx: RegistryContext) -> None:
    review_id = failed_review(shared, ctx)
    assert CliRunner().invoke(cli.app, ["retry", review_id]).exit_code == 0
    result = CliRunner().invoke(cli.app, ["resume", review_id, "--action", "bogus"])
    assert result.exit_code != 0 and status(ctx, review_id) == "in_review"


def test_retry_only_from_failed_unless_from_processing(shared: service.Graph, ctx: RegistryContext) -> None:
    assert ctx.ops is not None
    review_id = failed_review(shared, ctx)
    ctx.ops.transition_review_task(review_id, from_={"failed"}, to="processing")  # 서버 재시작으로 processing에 남은 건
    refused = CliRunner().invoke(cli.app, ["retry", "rv-0001"])
    assert refused.exit_code == 1 and "processing" in refused.output and status(ctx, review_id) == "processing"
    result = CliRunner().invoke(cli.app, ["retry", "rv-0001", "--from-processing"])
    assert result.exit_code == 0, result.output
    assert cli.FROM_PROCESSING_WARNING in result.output
    assert status(ctx, review_id) == "in_review"  # 실패한 노드(dedupe)부터 이어 갔다
    again = CliRunner().invoke(cli.app, ["retry", "rv-0001"])  # in_review는 failed가 아니다
    assert again.exit_code == 1 and "in_review" in again.output


def test_unknown_review_exits_1(shared: service.Graph) -> None:
    result = CliRunner().invoke(cli.app, ["retry", "rv-9999"])
    assert result.exit_code == 1 and "rv-9999" in result.output


def test_cli_pipeline_opens_the_graph_through_open_graph_at() -> None:
    """체크포인터를 여는 곳은 context.open_graph_at 하나다(CR-008 P13). cli.py는 SqliteSaver를 직접 쓰지 않는다."""
    source = (PROJECT_ROOT / "src" / "registry" / "cli.py").read_text(encoding="utf-8")
    assert "SqliteSaver" not in source and "open_graph_at(CHECKPOINTS_PATH)" in source
