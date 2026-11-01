"""CLI run의 --supplier 검사: 웹 업로드(A-01, 422 UNKNOWN_SUPPLIER)와 같은 규칙(service.check_supplier). GoldLLM·메모리 저장소."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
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
from registry.sources.local import LocalSourceStore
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
                          llm=GoldLLM.from_file(GOLD), llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
                          sources=LocalSourceStore(tmp_path / "sources"))  # CLI run은 원본을 보관한다(CR-006 H9)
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


# ---------------------------------------------------------------- CR-006 H9: run은 원본을 보관하고 웹과 같은 길(start_document)로 간다


def stored_keys(ctx: RegistryContext) -> list[str]:
    assert ctx.sources is not None
    return list(ctx.sources.keys())


def test_run_stores_the_original_and_reads_the_stored_copy(runner: CliRunner, ctx: RegistryContext,
                                                           tmp_path: Path) -> None:
    original = tmp_path / "in" / SPEC.name
    original.parent.mkdir()
    original.write_bytes(SPEC.read_bytes())
    result = runner.invoke(cli.app, ["run", str(original), "--supplier", "SupplierB"])
    assert result.exit_code == 0, result.output
    out = json.loads(result.stdout)
    assert ctx.ops is not None and ctx.sources is not None
    task = ctx.ops.get_review_task(out["review_id"])
    assert task is not None
    doc = ctx.ops.get_source_doc(task["doc_id"])
    assert doc is not None and doc["storage_key"] == f"{task['doc_id']}.xlsx" and doc["filename"] == SPEC.name
    assert stored_keys(ctx) == [doc["storage_key"]]
    stored = ctx.sources.local_path(doc["storage_key"])
    assert stored.read_bytes() == SPEC.read_bytes() and doc["path"] == str(stored)
    assert doc["sha256"] == service.sha256_of(SPEC) and doc["size_bytes"] == SPEC.stat().st_size
    original.write_bytes(b"changed after run")  # 원본을 고쳐도 보관본은 그대로다(retry도 보관본을 읽는다)
    assert stored.read_bytes() == SPEC.read_bytes()


@pytest.mark.parametrize("name, data", [
    ("spec.pdf", b"%PDF-1.7"),  # 지원하지 않는 확장자
    ("fake.xlsx", b"not a zip"),  # 확장자만 바꾼 파일
])
def test_run_rejects_policy_violations_before_recording(runner: CliRunner, ctx: RegistryContext, tmp_path: Path,
                                                        name: str, data: bytes) -> None:
    path = tmp_path / name
    path.write_bytes(data)
    result = runner.invoke(cli.app, ["run", str(path)])
    assert result.exit_code == 2, result.output  # typer BadParameter
    assert recorded(ctx) == 0 and stored_keys(ctx) == []


def test_run_rejects_long_name_before_recording(ctx: RegistryContext, tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """이름 길이 상한(max_name_chars). Windows 경로 길이 제한 때문에 상한을 줄인 설정으로 경계를 본다."""
    assert ctx.settings is not None
    upload = ctx.settings.upload.model_copy(update={"max_name_chars": 10})
    short = replace(ctx, settings=ctx.settings.model_copy(update={"upload": upload}))

    @contextmanager
    def pipeline() -> Iterator[tuple[service.Graph, RegistryContext]]:
        yield build_graph().compile(checkpointer=InMemorySaver()), short

    monkeypatch.setattr(cli, "_pipeline", pipeline)
    path = tmp_path / "abcdefg.txt"  # 11자
    path.write_bytes(b"Item: bolt")
    result = CliRunner().invoke(cli.app, ["run", str(path)])
    assert result.exit_code == 2 and "10자를 넘습니다" in result.output
    assert recorded(ctx) == 0 and stored_keys(ctx) == []


def test_run_rejects_oversize_before_recording(runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    assert ctx.settings is not None
    path = tmp_path / "big.txt"
    path.write_bytes(b"a" * (ctx.settings.upload.max_bytes + 1))
    result = runner.invoke(cli.app, ["run", str(path)])
    assert result.exit_code == 2 and "MB를 넘습니다" in result.output
    assert recorded(ctx) == 0 and stored_keys(ctx) == []
