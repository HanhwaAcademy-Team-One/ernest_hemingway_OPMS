"""reconcile 검사 15(문서 계획, CR-012 4.6절) 연결: service.reconcile → ReconcileReport.doc_plans → CLI 출력.
판단 함수 자체(audit_doc_plans)는 test_plan_audit.py가 본다. 여기서는 실제 계획·확인으로 만든 운영 DB 행을 service.reconcile이 읽는지,
어긋남 수(problems)와 15e(정보)의 구분, 보고만 하고 고치지 않는 것을 본다.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import delete
from typer.testing import CliRunner

from registry import cli, service
from registry.config import Settings
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.parsing.base import build_parsers
from registry.split import SplitDecision
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import ReviewTaskRow, SqlOpsRepo
from registry.stores.registry_audit import InMemoryRegistryAudit
from tests.fakes import proposal_deps
from tests.unit.test_planning import MIXED_TABLE

NOW = datetime.now(UTC)


@pytest.fixture
def ctx(ctx: RegistryContext, tmp_path: Path, settings: Settings) -> Iterator[RegistryContext]:
    ops = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield dataclasses.replace(ctx, ops=ops, parsers=build_parsers(settings.upload, settings.split))
    ops.close()


@pytest.fixture
def graph() -> service.Graph:
    return build_graph().compile(checkpointer=InMemorySaver())


def reconcile(graph: service.Graph, ctx: RegistryContext, *, apply: bool = False,
              now: datetime = NOW) -> service.ReconcileReport:
    assert isinstance(ctx.products, InMemoryProductRepo)
    return service.reconcile(graph, ctx, audit=InMemoryRegistryAudit(ctx.products), proposals=proposal_deps(ctx.ops).store,
                             apply=apply, now=now)


def pending(graph: service.Graph, ctx: RegistryContext) -> tuple[str, str]:
    """분할 확인 대기 문서. (후보 1의 review_id, doc_id)."""
    review_id, doc_id = service.register_upload(ctx, MIXED_TABLE.encode(), ext="md", filename="mixed.md", supplier=None,
                                                supplier_part_no=None, status="uploaded")
    assert service.start_document(graph, ctx, review_id).plan_pending
    return review_id, doc_id


def test_a_waiting_and_a_confirmed_document_are_clean(graph: service.Graph, ctx: RegistryContext) -> None:
    waiting, _ = pending(graph, ctx)
    review_id, doc_id = pending(graph, ctx)
    service.confirm_split(ctx, doc_id, SplitDecision(action="split"), decided_by="김담당")
    report = reconcile(graph, ctx)
    assert report.doc_plans.count == 0 and not report.doc_plans.stale_proposals and report.problems == 0
    assert waiting != review_id


def test_missing_sibling_is_reported_as_15a_and_15b_and_apply_changes_nothing(graph: service.Graph,
                                                                             ctx: RegistryContext) -> None:
    review_id, doc_id = pending(graph, ctx)
    service.confirm_split(ctx, doc_id, SplitDecision(action="split"), decided_by="김담당")
    third = require(ctx.ops, "ops").tasks_of_doc(doc_id)[2]["review_id"]
    with require(ctx.ops, "ops").write_session() as s:  # type: ignore[attr-defined]
        s.execute(delete(ReviewTaskRow).where(ReviewTaskRow.review_id == third))  # 테스트 DB의 형제 한 건을 지운다
    for apply in (False, True):
        report = reconcile(graph, ctx, apply=apply)
        assert [r["doc_id"] for r in report.doc_plans.count_mismatch] == [doc_id]
        assert (report.doc_plans.count_mismatch[0]["candidate_count"], report.doc_plans.count_mismatch[0]["tasks"]) == (4, 3)
        assert [r["candidate_nos"] for r in report.doc_plans.numbering] == [[1, 2, 4]]
        assert report.problems == report.doc_plans.count == 2
        lines = [line for line in cli._reconcile_lines(report, apply) if line.startswith("- 15 ")]
        assert len(lines) == 2 and "doc-0001" in lines[0] and "보고만" in lines[0]
    assert len(require(ctx.ops, "ops").tasks_of_doc(doc_id)) == 3  # 고치지 않는다
    assert review_id


def test_pending_document_with_a_processing_first_candidate_is_15d(graph: service.Graph, ctx: RegistryContext) -> None:
    review_id, _ = pending(graph, ctx)
    service.claim_review(ctx, review_id, from_={"uploaded"})  # 확인 대기인데 후보 1이 처리 중이다(어긋남)
    report = reconcile(graph, ctx)
    assert [r["first_status"] for r in report.doc_plans.proposed_shape] == ["processing"]
    assert report.problems >= 1 and report.doc_plans.count == 1


def test_stale_pending_document_is_info_not_a_problem(graph: service.Graph, ctx: RegistryContext,
                                                     settings: Settings) -> None:
    pending(graph, ctx)
    days = settings.split.confirm_stale_days
    fresh = reconcile(graph, ctx, now=NOW + timedelta(days=days - 1))
    assert not fresh.doc_plans.stale_proposals
    old = reconcile(graph, ctx, now=NOW + timedelta(days=days + 1))
    assert [r["doc_no"] for r in old.doc_plans.stale_proposals] == ["doc-0001"]
    assert old.doc_plans.count == 0 and old.problems == 0  # 15e는 알림이라 어긋남 수에 넣지 않는다
    lines = cli._reconcile_lines(old, False)
    assert lines[0] == "어긋난 건 없음" and any("분할 확인 대기가 오래된 문서 1건(doc-0001" in line for line in lines)


def test_cli_reconcile_prints_check15_json_and_lines(monkeypatch: pytest.MonkeyPatch, graph: service.Graph,
                                                    ctx: RegistryContext) -> None:
    _, doc_id = pending(graph, ctx)
    service.confirm_split(ctx, doc_id, SplitDecision(action="split"), decided_by="김담당")
    with require(ctx.ops, "ops").write_session() as s:  # type: ignore[attr-defined]
        s.execute(delete(ReviewTaskRow).where(ReviewTaskRow.candidate_no == 4))
    real = service.reconcile

    def fake(graph_: Any, ctx_: Any, **kwargs: Any) -> service.ReconcileReport:
        assert isinstance(ctx.products, InMemoryProductRepo)
        return real(graph_, ctx_, audit=InMemoryRegistryAudit(ctx.products), proposals=kwargs["proposals"], now=NOW)

    @contextmanager
    def backend() -> Iterator[tuple[Any, Any]]:
        yield graph, SimpleNamespace(ctx=ctx, audit=None, proposals=proposal_deps(ctx.ops), jobs=None)

    monkeypatch.setattr(cli, "_backend", backend)
    monkeypatch.setattr(service, "reconcile", fake)
    result = CliRunner().invoke(cli.app, ["reconcile"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout[:result.stdout.rindex("}") + 1])
    assert [r["doc_id"] for r in payload["doc_plans"]["count_mismatch"]] == [doc_id]
    assert payload["doc_plans"]["numbering"] == [] and payload["doc_plans"]["stale_proposals"] == []
    assert "- 15 확정 문서의 검토 건 수가 후보 수와 다름 1건(doc-0001)" in result.stdout
