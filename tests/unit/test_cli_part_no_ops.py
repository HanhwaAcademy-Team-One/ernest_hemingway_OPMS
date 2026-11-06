"""CLI의 CR-001 운영 도구 출력: 품번 형식 오류는 traceback 대신 안내 메시지와 종료 코드 1, reconcile 요약.

run·resume·retry와 reconcile은 메모리 체크포인터 + 테스트 context(GoldLLM·InMemoryProductRepo), seed load는 가짜 Neo4j로 본다.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from typer.testing import CliRunner

from registry import cli, service
from registry.config import PROJECT_ROOT, Settings, load_settings
from registry.context import Backend, RegistryContext, memory_ontology_versions
from registry.graph import build_graph
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.ontology.source import FileOntologyHistory, FileOntologySource
from registry.parsing.base import build_parsers
from registry.sources.local import LocalSourceStore
from registry.proposals.records import ProposalDeps
from registry.part_no import PartNoFormat, PartNoFormatMismatch, PartNoFormatUnrecorded
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from registry.stores.registry_audit import InMemoryRegistryAudit
from tests.conftest import TEST_ENV, part_no_format
from tests.fakes import FakeGraphBuilder, no_generate

SPEC = PROJECT_ROOT / "data" / "specs" / "spec_01_hexbolt_clean.md"
GOLD = PROJECT_ROOT / "data" / "gold" / "spec_01_hexbolt_clean.llm.json"


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[RegistryContext]:
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    ontology = FileOntologySource(PROJECT_ROOT / "ontology")
    ops = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield RegistryContext(settings=settings, ontology=ontology, ops=ops, parsers=build_parsers(settings.upload, settings.split),
                          products=InMemoryProductRepo.from_seed(ontology.compiled, PROJECT_ROOT / "data" / "seed",
                                                                 fmt=part_no_format()),
                          llm=GoldLLM.from_file(GOLD), llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
                          sources=LocalSourceStore(tmp_path / "sources"))  # CLI run은 원본을 보관한다(CR-006 H9)
    ops.close()


@pytest.fixture
def runner(ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> CliRunner:
    """CLI의 _pipeline(SqliteSaver + 운영 context)과 reconcile의 build_backend를 메모리 체크포인터 + 테스트 context로 바꾼다.
    reconcile의 예약 검사는 조립(context._demo_backend)처럼 같은 메모리 저장소를 읽는다."""
    graph = build_graph().compile(checkpointer=InMemorySaver())

    @contextmanager
    def pipeline() -> Iterator[tuple[service.Graph, RegistryContext]]:
        yield graph, ctx

    def backend(_settings: Settings) -> Backend:
        assert isinstance(ctx.ops, SqlOpsRepo) and isinstance(ctx.ontology, FileOntologySource)
        proposals = ProposalDeps(store=SqlProposalStore(ctx.ops), history=FileOntologyHistory(ctx.ontology),  # 조립과 같은 짝
                                 generate=no_generate)
        return Backend(ctx=ctx, audit=InMemoryRegistryAudit(repo(ctx)),
                       open_graph=lambda: nullcontext(graph), close=lambda: None,  # ctx는 픽스처가 닫는다
                       proposals=proposals, ontology_versions=memory_ontology_versions(_settings, ctx.ontology.compiled),
                       proposal_graphs=FakeGraphBuilder())

    monkeypatch.setattr(cli, "_pipeline", pipeline)
    monkeypatch.setattr(cli, "build_backend", backend)
    return CliRunner()


def repo(ctx: RegistryContext) -> InMemoryProductRepo:
    assert isinstance(ctx.products, InMemoryProductRepo)
    return ctx.products


def task_status(ctx: RegistryContext, review_id: str) -> str:
    assert ctx.ops is not None
    task = ctx.ops.get_review_task(review_id)
    assert task is not None
    return task["status"]


def start(runner: CliRunner) -> str:
    result = runner.invoke(cli.app, ["run", str(SPEC)])
    assert result.exit_code == 0, result.output
    out = json.loads(result.stdout)
    assert out["status"] == "in_review"
    return str(out["review_id"])


# ---------------------------------------------------------------------------- run·resume·retry


def test_resume_and_retry_end_with_message_on_format_mismatch(runner: CliRunner, ctx: RegistryContext) -> None:
    review_id = start(runner)
    repo(ctx).sequence_prefix = "Q-"  # :Sequence에 다른 형식이 기록돼 있다

    resumed = runner.invoke(cli.app, ["resume", review_id, "--action", "approve"])
    assert resumed.exit_code == 1
    assert isinstance(resumed.exception, SystemExit)  # traceback이 아니라 typer.Exit
    assert "Traceback" not in resumed.output
    assert "첫 발급 뒤에는 형식을 바꿀 수 없다" in resumed.stderr and "registry retry" in resumed.stderr
    assert task_status(ctx, review_id) == "failed"

    retried = runner.invoke(cli.app, ["retry", review_id])
    assert retried.exit_code == 1 and isinstance(retried.exception, SystemExit)
    assert task_status(ctx, review_id) == "failed"

    repo(ctx).sequence_prefix = "P-"  # 원인을 고치면 retry로 이어 간다
    fixed = runner.invoke(cli.app, ["retry", review_id])
    assert fixed.exit_code == 0, fixed.output
    assert json.loads(fixed.stdout)["status"] == "registered"


def test_resume_ends_with_message_on_unrecorded_format(runner: CliRunner, ctx: RegistryContext) -> None:
    review_id = start(runner)
    other = repo(ctx)
    other.reserve_part_no("someone-else")  # 발급 이력
    other.sequence_prefix = other.sequence_digits = None  # 형식 기록이 없다
    result = runner.invoke(cli.app, ["resume", review_id, "--action", "approve"])
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)
    assert "registry eval prepare" in result.stderr


# ---------------------------------------------------------------------------- seed load


class FakeClient:
    @classmethod
    def from_conn(cls, conn: Any) -> FakeClient:
        return cls()

    def __enter__(self) -> FakeClient:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class FakeSource:
    def __init__(self, client: Any) -> None:
        pass

    def current_version(self) -> str:
        return "0.0.0"

    def load(self, version: str) -> Any:
        return None


@pytest.mark.parametrize("error", [
    PartNoFormatMismatch(PartNoFormat("P-", 6), "P-", 11),
    PartNoFormatUnrecorded(PartNoFormat("P-", 6)),
])
def test_seed_load_ends_with_message_on_format_error(monkeypatch: pytest.MonkeyPatch, settings: Settings,
                                                     error: Exception) -> None:
    from registry.ontology import loader, source

    seen: dict[str, Any] = {}

    def seed_load(client: Any, snapshot: Any, seed_dir: Path, *, fmt: PartNoFormat) -> Any:
        seen["fmt"] = fmt
        raise error

    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "Neo4jClient", FakeClient)
    monkeypatch.setattr(source, "Neo4jOntologySource", FakeSource)
    monkeypatch.setattr(loader, "seed_load", seed_load)
    result = CliRunner().invoke(cli.app, ["seed", "load"])
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)
    assert str(error) in result.stderr and "Traceback" not in result.output
    assert seen["fmt"] == settings.part_no.to_format()  # 형식은 settings에서 넘긴다


# ---------------------------------------------------------------------------- reconcile 요약


def test_reconcile_summary_and_apply(runner: CliRunner, ctx: RegistryContext) -> None:
    assert ctx.ops is not None
    other = start(runner)
    assert runner.invoke(cli.app, ["reconcile"]).stdout.rstrip().endswith("어긋난 건 없음")
    part_no = repo(ctx).reserve_part_no(other)  # 예약 뒤 운영 DB만 반려로 끝난 건(검사 1)
    ctx.ops.set_reserved_part_no(other, part_no)
    ctx.ops.update_review_task(other, status="rejected")

    report = runner.invoke(cli.app, ["reconcile"])
    assert report.exit_code == 0, report.output
    assert "어긋난 건 1건" in report.stdout and "--apply로 폐기" in report.stdout

    applied = runner.invoke(cli.app, ["reconcile", "--apply"])
    assert "폐기 1건" in applied.stdout
    payload = json.loads(applied.stdout[:applied.stdout.rindex("}") + 1])
    assert payload["reservations"]["voided"] == [{"review_id": other, "part_no": part_no, "reason": "rejected"}]

    again = runner.invoke(cli.app, ["reconcile", "--apply"])
    assert again.stdout.rstrip().endswith("어긋난 건 없음")
