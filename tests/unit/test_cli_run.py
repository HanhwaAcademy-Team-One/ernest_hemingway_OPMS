"""CLI run의 --supplier 검사: 웹 업로드(A-01, 422 UNKNOWN_SUPPLIER)와 같은 규칙(service.check_supplier). GoldLLM·메모리 저장소."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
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
    yield RegistryContext(settings=settings, ontology=ontology, ops=ops, parsers=build_parsers(settings.upload, settings.split),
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


def test_run_records_the_same_display_name_as_the_web_upload(runner: CliRunner, ctx: RegistryContext,
                                                             tmp_path: Path) -> None:
    """CR-006 H10: CLI run도 A-01과 같은 표시 이름 정리(policy.display_name)를 거친다. 양방향 제어 문자로 확장자를 위장한
    이름('spec' + U+202E + 'txt.xlsx', 화면에는 'specxslx.txt'처럼 보인다)이 그대로 기록되면 안 된다."""
    path = tmp_path / f"spec{chr(0x202E)}txt.xlsx"
    path.write_bytes(SPEC.read_bytes())
    result = runner.invoke(cli.app, ["run", str(path), "--supplier", "SupplierB"])
    assert result.exit_code == 0, result.output
    assert ctx.ops is not None
    assert [doc["filename"] for doc in ctx.ops.list_source_docs()] == ["spectxt.xlsx"]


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


def test_resume_refuses_in_review_without_a_recorded_payload(shared: service.Graph, ctx: RegistryContext) -> None:
    """in_review인데 이번 라운드 payload가 아직 없다(그래프가 interrupt에서 멈추기 전, B2-FIX R1) → 종료 코드 1, 쓰기 없음."""
    review_id, _ = service.register_document(ctx, SPEC, status="in_review")
    result = CliRunner().invoke(cli.app, ["resume", review_id, "--action", "reject", "--reject-reason", "OTHER"])
    assert result.exit_code == 1 and "검토 화면을 기록하는 중" in result.output
    assert status(ctx, review_id) == "in_review"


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


def test_retry_from_processing_starts_a_review_whose_graph_never_started(runner: CliRunner,
                                                                       ctx: RegistryContext) -> None:
    """처리 시작(uploaded → processing)이 그래프를 시작하기 전에 사라졌다(서버 재시작 등, 이을 thread가 없다).
    retry --from-processing은 문서를 처음부터 처리해 검토 대기로 간다."""
    review_id, _ = service.register_upload(ctx, SPEC.read_bytes(), ext="xlsx", filename=SPEC.name, supplier=None,
                                           supplier_part_no=None, status="uploaded")
    service.claim_review(ctx, review_id, from_={"uploaded"})
    result = runner.invoke(cli.app, ["retry", review_id, "--from-processing"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "in_review" and status(ctx, review_id) == "in_review"


def test_unknown_review_exits_1(shared: service.Graph) -> None:
    result = CliRunner().invoke(cli.app, ["retry", "rv-9999"])
    assert result.exit_code == 1 and "rv-9999" in result.output


def test_cli_pipeline_opens_the_graph_through_open_graph_at() -> None:
    """체크포인터를 여는 곳은 context.open_graph_at 하나다(CR-008 P13). cli.py는 저장기를 직접 쓰지 않고, _pipeline은 위치를
    정하지 않고 context.open_graph(settings)를 쓴다(CR-009 G18: 위치는 checkpoint_location이 운영 DB로 정한다)."""
    source = (PROJECT_ROOT / "src" / "registry" / "cli.py").read_text(encoding="utf-8")
    assert "SqliteSaver" not in source and "PostgresSaver" not in source and "CHECKPOINTS_PATH" not in source
    assert "open_graph(settings)" in source


# ---------------------------------------------------------------- 영속 작업 큐의 넘겨받기(CR-009 G27 ③, 25 D5 = db D3)


def server_holding(ctx: RegistryContext, graph: service.Graph, *, seconds_ago: float) -> tuple[str, Any]:
    """서버(영속 큐)가 실패했던 건을 다시 처리하려고 작업을 running으로 쥔 채 멈췄다. 하트비트는 seconds_ago초 전."""
    from datetime import UTC, datetime, timedelta

    from registry.jobs import Job
    from tests.job_util import Clock, make_queue, put

    assert isinstance(ctx.ops, SqlOpsRepo)
    review_id = failed_review(graph, ctx)
    service.claim_review(ctx, review_id, from_={"failed"})
    queue = make_queue(ctx.ops, Clock(wall_now=datetime.now(UTC) - timedelta(seconds=seconds_ago)))
    put(queue, Job(review_id, "retry"))
    assert queue.take(block=False) is not None
    return review_id, queue


def test_retry_from_processing_supersedes_an_expired_server_job(shared: service.Graph, ctx: RegistryContext,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.job_util import Clock, jobs_of, make_queue

    monkeypatch.setattr(cli, "_uses_durable_queue", lambda _ctx: True)
    review_id, _old = server_holding(ctx, shared, seconds_ago=400)  # 서버가 죽고 임대가 끝났다
    result = CliRunner().invoke(cli.app, ["retry", "rv-0001", "--from-processing"])
    assert result.exit_code == 0, result.output
    assert "서버 작업 1건을 넘겨받았다" in result.output and cli.FROM_PROCESSING_DURABLE_NOTE in result.output
    assert status(ctx, review_id) == "in_review"
    assert isinstance(ctx.ops, SqlOpsRepo)
    assert [(r["status"], r["error"]) for r in jobs_of(ctx.ops, review_id)] == [("failed", "superseded_by_cli")]
    assert make_queue(ctx.ops, Clock()).take(block=False) is None  # 서버를 다시 켜도 그 건을 꺼내지 않는다


def test_retry_from_processing_refuses_while_the_server_holds_a_fresh_lease(shared: service.Graph,
                                                                          ctx: RegistryContext,
                                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.job_util import jobs_of

    monkeypatch.setattr(cli, "_uses_durable_queue", lambda _ctx: True)
    review_id, _server = server_holding(ctx, shared, seconds_ago=20)
    before = checkpoint_id(shared, review_id)
    result = CliRunner().invoke(cli.app, ["retry", "rv-0001", "--from-processing"])
    assert result.exit_code == 1 and "서버가 이 건을 처리 중(마지막 하트비트" in result.output
    assert status(ctx, review_id) == "processing" and checkpoint_id(shared, review_id) == before
    assert isinstance(ctx.ops, SqlOpsRepo)
    assert [r["status"] for r in jobs_of(ctx.ops, review_id)] == ["running"]


def test_retry_without_a_durable_queue_does_not_read_job_rows(shared: service.Graph, ctx: RegistryContext,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """메모리 큐(SQLite 운영 DB)면 retry는 지금 그대로(failed일 때만 claim)다. 작업 행을 보지 않는다."""
    from registry.stores import job_store

    monkeypatch.setattr(cli, "_uses_durable_queue", lambda _ctx: False)
    monkeypatch.setattr(job_store, "supersede_for_cli", lambda *a, **k: pytest.fail("영속 큐가 아니다"))
    review_id = failed_review(shared, ctx)
    assert CliRunner().invoke(cli.app, ["retry", "rv-0001"]).exit_code == 0
    assert status(ctx, review_id) == "in_review"


# ---------------------------------------------------------------- B3-FIX-B: CLI의 모든 파이프라인 진입이 넘겨받기 규칙(25 D1)


def leftover_row(ctx: RegistryContext, review_id: str, kind: str, *, seconds_ago: float) -> None:
    """서버가 이 건의 작업을 꺼낸 뒤 결과는 썼지만 done을 쓰지 못하고 죽어 행이 running으로 남았다. 하트비트는 seconds_ago초 전."""
    from datetime import UTC, datetime, timedelta

    from registry.jobs import Job
    from tests.job_util import Clock, make_queue, put

    assert isinstance(ctx.ops, SqlOpsRepo)
    queue = make_queue(ctx.ops, Clock(wall_now=datetime.now(UTC) - timedelta(seconds=seconds_ago)))
    put(queue, Job(review_id, kind))  # type: ignore[arg-type]
    assert queue.take(block=False) is not None


def test_resume_refuses_while_a_leftover_server_row_is_fresh(shared: service.Graph, ctx: RegistryContext,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    """25 D1: 남은 running 행의 임대 안이면 CLI resume은 ServerBusy로 거부하고 아무것도 바꾸지 않는다."""
    from tests.job_util import jobs_of

    monkeypatch.setattr(cli, "_uses_durable_queue", lambda _ctx: True)
    review_id = failed_review(shared, ctx)
    assert CliRunner().invoke(cli.app, ["retry", "rv-0001"]).exit_code == 0  # 작업 행 없음: 그대로 claim
    leftover_row(ctx, review_id, "retry", seconds_ago=20)
    before = checkpoint_id(shared, review_id)
    result = CliRunner().invoke(cli.app, ["resume", "rv-0001", "--action", "reject", "--reject-reason", "OTHER"])
    assert result.exit_code == 1 and "서버가 이 건을 처리 중(마지막 하트비트" in result.output
    assert status(ctx, review_id) == "in_review" and checkpoint_id(shared, review_id) == before
    assert isinstance(ctx.ops, SqlOpsRepo)
    assert [r["status"] for r in jobs_of(ctx.ops, review_id)] == ["running"]


def test_resume_takes_over_an_expired_leftover_row_so_a_restart_cannot_recover_it(
        shared: service.Graph, ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """25 D1: 임대가 끝난 남은 행은 CLI resume이 넘겨받은 뒤(failed(superseded_by_cli)) claim한다. 다시 켠 서버가 회수할 행이 없다."""
    from tests.job_util import Clock, jobs_of, make_queue

    monkeypatch.setattr(cli, "_uses_durable_queue", lambda _ctx: True)
    review_id = failed_review(shared, ctx)
    assert CliRunner().invoke(cli.app, ["retry", "rv-0001"]).exit_code == 0
    leftover_row(ctx, review_id, "retry", seconds_ago=400)
    result = CliRunner().invoke(cli.app, ["resume", "rv-0001", "--action", "reject", "--reject-reason", "OTHER"])
    assert result.exit_code == 0, result.output
    assert "서버 작업 1건을 넘겨받았다" in result.output and status(ctx, review_id) == "rejected"
    assert isinstance(ctx.ops, SqlOpsRepo)
    assert [(r["status"], r["error"]) for r in jobs_of(ctx.ops, review_id)] == [("failed", "superseded_by_cli")]
    assert make_queue(ctx.ops, Clock()).take(block=False) is None


def test_resume_not_paused_is_refused_before_touching_job_rows(shared: service.Graph, ctx: RegistryContext,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """영속 큐여도 claim_resume의 '이번 라운드 payload 기록됨' 확인이 먼저다(작업 행을 넘겨받지 않는다)."""
    from tests.job_util import jobs_of

    monkeypatch.setattr(cli, "_uses_durable_queue", lambda _ctx: True)
    review_id, _ = service.register_document(ctx, SPEC, status="in_review")
    leftover_row(ctx, review_id, "start", seconds_ago=400)
    result = CliRunner().invoke(cli.app, ["resume", review_id, "--action", "reject", "--reject-reason", "OTHER"])
    assert result.exit_code == 1 and "검토 화면을 기록하는 중" in result.output
    assert isinstance(ctx.ops, SqlOpsRepo)
    assert [r["status"] for r in jobs_of(ctx.ops, review_id)] == ["running"]


def test_retry_from_failed_also_follows_the_takeover_rules(shared: service.Graph, ctx: RegistryContext,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """영속 큐면 --from-processing 없는 retry(failed → processing)도 같은 규칙이다: 신선한 행이면 거부, 만료 행이면 넘겨받는다."""
    from tests.job_util import jobs_of

    monkeypatch.setattr(cli, "_uses_durable_queue", lambda _ctx: True)
    review_id = failed_review(shared, ctx)
    leftover_row(ctx, review_id, "start", seconds_ago=20)
    refused = CliRunner().invoke(cli.app, ["retry", "rv-0001"])
    assert refused.exit_code == 1 and "서버가 이 건을 처리 중" in refused.output and status(ctx, review_id) == "failed"
    assert isinstance(ctx.ops, SqlOpsRepo)
    with ctx.ops.write_session() as s:  # 임대가 끝났다
        from sqlalchemy import update

        from registry.stores.ops_repo import JobRow
        s.execute(update(JobRow).values(heartbeat_at="2000-01-01T00:00:00.000000+00:00"))
    result = CliRunner().invoke(cli.app, ["retry", "rv-0001"])
    assert result.exit_code == 0, result.output
    assert status(ctx, review_id) == "in_review"
    assert [(r["status"], r["error"]) for r in jobs_of(ctx.ops, review_id)] == [("failed", "superseded_by_cli")]


def test_server_busy_messages_tell_the_reason(shared: service.Graph, ctx: RegistryContext,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """25 S2: 펜스 패배(None)는 '방금 서버가 다시 꺼냈다', 살아 있는 프로세스는 '서버를 끈 뒤'로 나눠 보인다."""
    from registry.stores import job_store

    monkeypatch.setattr(cli, "_uses_durable_queue", lambda _ctx: True)
    failed_review(shared, ctx)
    for reason, words in (("retaken", "방금 서버가 이 건을 다시 꺼냈"), ("alive", "서버 프로세스가 살아 있")):
        def busy(*_a: Any, _reason: str = reason, **_k: Any) -> int:
            raise job_store.ServerBusy("R", None if _reason == "retaken" else 400.0, reason=_reason)  # type: ignore[arg-type]

        monkeypatch.setattr(job_store, "supersede_for_cli", busy)
        result = CliRunner().invoke(cli.app, ["retry", "rv-0001"])
        assert result.exit_code == 1 and words in result.output, result.output


# ---------------------------------------------------------------- KAN-96: 서버 자동 시작과 같은 조건부 전이로 진입한다


def test_run_stops_when_the_server_started_the_document_first(runner: CliRunner, ctx: RegistryContext,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """기록과 진입 사이에 서버 자동 시작이 먼저 processing을 잡으면 CLI는 그래프를 돌리지 않고 끝난다(같은 thread가 둘이 되지 않게)."""
    assert ctx.ops is not None
    ops = ctx.ops
    real = service.register_upload

    def server_wins(*args: Any, **kwargs: Any) -> tuple[str, str]:
        review_id, doc_id = real(*args, **kwargs)
        assert ops.transition_review_task(review_id, from_={"uploaded"}, to="processing")
        return review_id, doc_id

    monkeypatch.setattr(service, "register_upload", server_wins)
    result = runner.invoke(cli.app, ["run", str(SPEC), "--supplier", "SupplierB"])
    assert result.exit_code == 1, result.output
    assert "서버가 먼저 처리를 시작했습니다(지금 processing)" in result.output
    [task] = ops.list_documents(status=None, page=1, size=10)[0]
    assert task["status"] == "processing"  # 서버 것이다. CLI는 덮지 않았다
    assert ops.current_payload(task["review_id"]) is None  # 그래프를 돌리지 않았다
