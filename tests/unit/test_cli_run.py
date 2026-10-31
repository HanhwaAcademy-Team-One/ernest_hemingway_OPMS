"""CLI run의 --supplier 검사: 웹 업로드(A-01, 422 UNKNOWN_SUPPLIER)와 같은 규칙(service.check_supplier). GoldLLM·메모리 저장소."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from typer.testing import CliRunner

from registry import cli, service
from registry.config import PROJECT_ROOT, load_settings
from registry.context import RegistryContext
from registry.graph import build_graph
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
