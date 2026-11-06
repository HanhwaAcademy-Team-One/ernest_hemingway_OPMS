"""CLI 분할 확인(CR-012 4.3절 CLI, 7.1절 'CLI(v1.4)'): run의 확인 대기 출력, split show, split confirm [--run].

test_cli_run과 같은 방식으로 _pipeline을 메모리 체크포인터 + 테스트 context로 바꾼다. 사양서는 tmp 파일이다(data/는 건드리지 않는다).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from typer.testing import CliRunner

from registry import cli, service, split_report
from registry.config import Settings
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.parsing.base import build_parsers
from registry.split import CandidatePlan, SplitProposal
from registry.stores.ops_repo import SqlOpsRepo
from tests.unit.test_planning import CLASS_ROWS, MIXED_TABLE

SPEC_03 = Path(__file__).parents[2] / "data" / "specs" / "spec_03_bom_sts.txt"


@pytest.fixture
def ctx(ctx: RegistryContext, tmp_path: Path, settings: Settings) -> Iterator[RegistryContext]:
    ops = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield dataclasses.replace(ctx, ops=ops, parsers=build_parsers(settings.upload, settings.split))
    ops.close()


@pytest.fixture
def runner(ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    graph = build_graph().compile(checkpointer=InMemorySaver())  # 명령 사이에 체크포인트를 공유한다

    @contextmanager
    def pipeline() -> Iterator[tuple[service.Graph, RegistryContext]]:
        yield graph, ctx

    monkeypatch.setattr(cli, "_pipeline", pipeline)
    return CliRunner()


def write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def run_pending(runner: CliRunner, tmp_path: Path, content: str = MIXED_TABLE, name: str = "mixed.md") -> str:
    """run으로 분할 확인 대기까지 보낸다. 문서 번호(doc_no)."""
    result = runner.invoke(cli.app, ["run", str(write(tmp_path, name, content))])
    assert result.exit_code == 0, result.output
    return "doc-0001"


def tasks(ctx: RegistryContext, doc_no: str = "doc-0001") -> list[dict[str, Any]]:
    ops = require(ctx.ops, "ops")
    doc_id = ops.resolve_doc_id(doc_no)
    assert doc_id is not None
    return [dict(t) for t in ops.tasks_of_doc(doc_id)]


# ---------------------------------------------------------------- run


def test_run_prints_the_proposal_and_the_next_command_and_exits_zero(runner: CliRunner, ctx: RegistryContext,
                                                                    tmp_path: Path) -> None:
    result = runner.invoke(cli.app, ["run", str(write(tmp_path, "mixed.md", MIXED_TABLE))])
    assert result.exit_code == 0, result.output
    out = result.output
    assert "doc-0001" in out and "mixed.md" in out and "분할 확인 대기" in out
    assert "권고: 표의 행마다 나누기" in out and "후보 4개" in out
    for name in ("육각볼트", "육각플랜지볼트", "스프링와셔", "합계"):
        assert name in out
    assert "번호 | 표시 이름 | 자기 블록 수" in out and "registry split confirm doc-0001 --reviewer" in out
    assert '"payload"' not in out  # 그래프를 돌리지 않았으므로 JSON 보고가 아니다
    rows = tasks(ctx)
    assert len(rows) == 1 and rows[0]["status"] == "uploaded"


def test_run_of_an_unambiguous_document_is_unchanged(runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    result = runner.invoke(cli.app, ["run", str(SPEC_03)])
    assert result.exit_code == 0, result.output
    assert '"status": "in_review"' in result.output and "분할 확인" not in result.output


# ---------------------------------------------------------------- split show


def test_split_show_accepts_doc_no_and_doc_id(runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    run_pending(runner, tmp_path)
    by_no = runner.invoke(cli.app, ["split", "show", "doc-0001"])
    assert by_no.exit_code == 0, by_no.output
    doc_id = tasks(ctx)[0]["doc_id"]
    by_id = runner.invoke(cli.app, ["split", "show", doc_id])
    assert by_id.exit_code == 0 and by_id.output == by_no.output
    assert "분할 확인 대기" in by_no.output and "합계" in by_no.output


def test_split_show_for_a_document_without_a_proposal_or_missing(runner: CliRunner, ctx: RegistryContext,
                                                                 tmp_path: Path) -> None:
    assert runner.invoke(cli.app, ["run", str(SPEC_03)]).exit_code == 0  # 확인이 필요 없었다
    none = runner.invoke(cli.app, ["split", "show", "doc-0001"])
    assert none.exit_code == 1 and "분할안이 없습니다" in none.output
    missing = runner.invoke(cli.app, ["split", "show", "doc-9999"])
    assert missing.exit_code == 1 and "찾을 수 없습니다" in missing.output


def test_split_show_after_confirmation_shows_the_decision(runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    run_pending(runner, tmp_path)
    assert runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당", "--exclude", "4"]).exit_code == 0
    shown = runner.invoke(cli.app, ["split", "show", "doc-0001"])
    assert "분할 확인됨" in shown.output and "결정: 나누기(proposal), 뺀 후보 4 - 김담당" in shown.output
    assert "registry split confirm" not in shown.output  # 다음 명령 안내는 확인 대기일 때만


# ---------------------------------------------------------------- split confirm


def test_confirm_creates_siblings_and_prints_the_candidate_table(runner: CliRunner, ctx: RegistryContext,
                                                                 tmp_path: Path) -> None:
    run_pending(runner, tmp_path)
    result = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당", "--exclude", "3,4"])
    assert result.exit_code == 0, result.output
    rows = tasks(ctx)
    assert [(r["candidate_no"], r["status"]) for r in rows] == [(1, "uploaded"), (2, "uploaded")]
    assert "후보 | review_no | 표시 이름 | 상태 | 클래스" in result.output
    assert rows[1]["review_no"] in result.output and "uploaded" in result.output
    doc = require(ctx.ops, "ops").get_source_doc(rows[0]["doc_id"])
    assert doc is not None and doc["plan_decided_by"] == "김담당"


def test_confirm_no_split_and_alternative(runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    run_pending(runner, tmp_path)
    result = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당", "--no-split"])
    assert result.exit_code == 0, result.output
    assert [r["candidate_no"] for r in tasks(ctx)] == [1]
    assert "후보 | review_no" in result.output


def test_confirm_with_alternative(runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    run_pending(runner, tmp_path, CLASS_ROWS, "bom.md")
    bad = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당"])
    assert bad.exit_code == 1 and "고를 수 없는 안" in bad.output  # 권고가 single이라 proposal 안이 없다
    ok = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당", "--use", "alternative"])
    assert ok.exit_code == 0, ok.output
    assert [r["candidate_no"] for r in tasks(ctx)] == [1, 2]


def test_confirm_errors_exit_nonzero_without_writing(runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    run_pending(runner, tmp_path)
    few = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당", "--exclude", "2,3,4"])
    assert few.exit_code == 1 and "--no-split" in few.output
    unknown = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당", "--exclude", "9"])
    assert unknown.exit_code == 1 and "없는 후보 번호" in unknown.output
    bad_list = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당", "--exclude", "a"])
    assert bad_list.exit_code == 2
    bad_use = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당", "--use", "x"])
    assert bad_use.exit_code == 2
    nameless = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", ""])
    assert nameless.exit_code == 2  # _check_reviewer
    assert [r["candidate_no"] for r in tasks(ctx)] == [None]  # 아직 확인 대기(후보 번호 없음)
    missing = runner.invoke(cli.app, ["split", "confirm", "doc-9999", "--reviewer", "김담당"])
    assert missing.exit_code == 1 and "찾을 수 없습니다" in missing.output


def test_second_confirmation_is_refused(runner: CliRunner, ctx: RegistryContext, tmp_path: Path) -> None:
    run_pending(runner, tmp_path)
    assert runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당"]).exit_code == 0
    again = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "박검토", "--no-split"])
    assert again.exit_code == 1 and "분할 확인을 받을 수 있는 상태가 아닙니다" in again.output
    assert len(tasks(ctx)) == 4


# ---------------------------------------------------------------- split confirm --run


def test_confirm_run_processes_the_candidates_in_number_order(runner: CliRunner, ctx: RegistryContext,
                                                              tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_pending(runner, tmp_path)
    started: list[str] = []
    real = service.start_document

    def spy(graph: service.Graph, ctx_: RegistryContext, review_id: str, **kw: Any) -> service.RunResult:
        started.append(review_id)
        return real(graph, ctx_, review_id, **kw)

    monkeypatch.setattr(service, "start_document", spy)
    result = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당", "--run"])
    assert result.exit_code == 0, result.output
    rows = tasks(ctx)
    assert started == [r["review_id"] for r in rows] and len(rows) == 4  # 후보 번호 순
    assert all(r["status"] in {"in_review", "needs_review"} for r in rows)
    lines = [ln for ln in result.output.splitlines() if ln.startswith(("1 |", "2 |", "3 |", "4 |"))]
    assert len(lines) == 4 and all(r["review_no"] in result.output for r in rows)
    assert [ln.rsplit(" | ", 2)[1] for ln in lines] == [r["status"] for r in rows]  # 표의 상태 칸


def test_confirm_run_skips_a_candidate_the_server_took_first(runner: CliRunner, ctx: RegistryContext, tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    run_pending(runner, tmp_path)
    real = service.claim_review
    calls: list[str] = []

    def server_takes_the_second(ctx_: RegistryContext, review_id: str, *, from_: Any) -> None:
        calls.append(review_id)
        if len(calls) == 2:  # 서버 자동 시작이 후보 2를 먼저 잡았다
            assert require(ctx_.ops, "ops").transition_review_task(review_id, from_={"uploaded"}, to="processing")
        real(ctx_, review_id, from_=from_)

    monkeypatch.setattr(service, "claim_review", server_takes_the_second)
    result = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당", "--run"])
    assert result.exit_code == 0, result.output
    rows = tasks(ctx)
    assert "서버가 먼저 처리를 시작했습니다" in result.output and rows[1]["review_no"] in result.output
    assert [r["status"] for r in rows][1] == "processing"  # 건드리지 않았다
    assert all(r["status"] in {"in_review", "needs_review"} for i, r in enumerate(rows) if i != 1)


def test_confirm_run_keeps_going_and_exits_one_when_a_candidate_fails(runner: CliRunner, ctx: RegistryContext, tmp_path: Path,
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    run_pending(runner, tmp_path)
    real = service.start_document
    seen: list[str] = []

    def second_fails(graph: service.Graph, ctx_: RegistryContext, review_id: str, **kw: Any) -> service.RunResult:
        seen.append(review_id)
        if len(seen) == 2:
            require(ctx_.ops, "ops").transition_review_task(review_id, from_={"processing"}, to="failed", failed_reason="x")
            raise RuntimeError("후보 2 처리 실패")
        return real(graph, ctx_, review_id, **kw)

    monkeypatch.setattr(service, "start_document", second_fails)
    result = runner.invoke(cli.app, ["split", "confirm", "doc-0001", "--reviewer", "김담당", "--run"])
    assert result.exit_code == 1 and len(seen) == 4  # 한 후보의 실패가 나머지를 막지 않는다
    assert "처리 실패 RuntimeError" in result.output and "registry retry" in result.output


# ---------------------------------------------------------------- 출력 이스케이프(원칙 16)


def test_report_escapes_text_from_the_document() -> None:
    hostile = "\x1b[31m빨강\u202e뒤집힘\nnewline"
    doc: Any = {"doc_no": "doc-0001", "doc_id": "01JDOC", "filename": hostile, "plan_status": "proposed",
                "plan_proposal": None, "plan_decided_by": None, "plan_decided_at": None}
    option = {"method": "table_rows", "candidates": [CandidatePlan(1, ["r1"], [], hostile).to_dict(),
                                                    CandidatePlan(2, ["r2"], [], "정상").to_dict()]}
    proposal = SplitProposal.from_dict({"version": "v", "recommended": "table_rows", "split": option, "alternative": None,
                                        "reasons": ["multiple_candidates"], "blocks": []})
    text = "\n".join(split_report.proposal_lines(doc, proposal))
    assert "\x1b" not in text and "\u202e" not in text and text.count("\n") == len(split_report.proposal_lines(doc, proposal)) - 1
    assert "빨강" in text and "정상" in text  # 한글은 그대로 보인다
    rows = split_report.candidate_lines([{"candidate_no": 1, "review_no": "rv-0001", "candidate_label": hostile,  # type: ignore[list-item]
                                          "status": "uploaded", "class_code": None}])
    assert "\x1b" not in rows[1] and "\u202e" not in rows[1] and "\n" not in rows[1]
