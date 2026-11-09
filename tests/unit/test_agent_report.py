"""registry agent report(CR-012 8단계): 에이전트 판정과 담당자 첫 결정 비교. 운영 DB는 임시 SQLite, Neo4j·LLM 없이."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from registry import cli
from registry.agent_report import (AUTO, HUMAN, HUMAN_OK, LINK, MATCH, MISSED, NEW, NOTE, PENDING, SERIOUS,
                                   compare)
from registry.config import Settings
from registry.ids import new_ulid
from registry.stores.agent_report_rows import first_round_rows
from registry.stores.ops_repo import SqlOpsRepo
from tests.unit.test_agent_review import dup, issue, payload

NEW_PAYLOAD = payload()
LINK_PAYLOAD = payload(issues=[issue("duplicate_confirmed")], duplicates=[dup("P-1")])
HUMAN_PAYLOAD = payload(issues=[issue("unit_assumed")])


def act(action: str, *, rnd: int = 1, reviewer: str = "kim", link_to: str | None = None) -> dict[str, Any]:
    return {"review_round": rnd, "reviewer": reviewer, "action": action, "payload": {"action": action, "link_to": link_to}}


def row(given: dict[str, Any], *actions: dict[str, Any], status: str = "registered") -> dict[str, Any]:
    return {"review_no": "rv-0001", "filename": "a.md", "status": status, "payload": given, "actions": list(actions)}


@pytest.mark.parametrize(("given", "expected"), [
    (row(NEW_PAYLOAD, act("approve")), (NEW, MATCH)),
    (row(NEW_PAYLOAD, act("edit"), act("approve", rnd=2)), (NEW, SERIOUS)),  # 값을 고쳤다
    (row(NEW_PAYLOAD, act("approve", link_to="P-9")), (NEW, SERIOUS)),  # 중복을 놓쳤다
    (row(NEW_PAYLOAD, act("set_class")), (NEW, SERIOUS)),
    (row(NEW_PAYLOAD, act("reject"), status="rejected"), (NEW, SERIOUS)),
    (row(NEW_PAYLOAD, act("approve"), status="in_review"), (NEW, NOTE)),  # 등록 단계에서 되돌아옴
    (row(NEW_PAYLOAD, act("recheck"), act("approve", rnd=2)), (NEW, NOTE)),  # 중복 다시 확인은 결정이 아니다
    # 다시 확인 뒤 새 후보에 연결: 첫 라운드 화면과 다른 화면을 보고 한 결정이라 심각한 불일치로 세지 않는다
    (row(NEW_PAYLOAD, act("recheck"), act("approve", rnd=2, link_to="P-9")), (NEW, NOTE)),
    (row(NEW_PAYLOAD, act("edit"), act("approve", rnd=2)), (NEW, SERIOUS)),  # 첫 결정이 라운드 1의 수정이면 심각
    (row(NEW_PAYLOAD, act("approve", reviewer="agent")), (NEW, AUTO)),
    (row(NEW_PAYLOAD, status="in_review"), (NEW, PENDING)),
    (row(LINK_PAYLOAD, act("approve", link_to="P-1")), (LINK, MATCH)),
    (row(LINK_PAYLOAD, act("approve", link_to="P-2")), (LINK, SERIOUS)),
    (row(HUMAN_PAYLOAD, act("approve")), (HUMAN, MISSED)),  # 사람 검토 판정인데 수정 없이 승인
    (row(HUMAN_PAYLOAD, act("edit"), act("approve", rnd=2)), (HUMAN, HUMAN_OK)),
])
def test_compare(given: dict[str, Any], expected: tuple[str, str]) -> None:
    [found] = compare([given]).rows
    assert (found.judged, found.outcome) == expected


def test_lines_count_by_judgment_and_list_only_serious_and_missed() -> None:
    report = compare([row(NEW_PAYLOAD, act("approve")), row(NEW_PAYLOAD, act("edit")),
                      {**row(HUMAN_PAYLOAD, act("approve")), "review_no": "rv-0003", "filename": "\u202ec.md"}])
    lines = report.lines()
    assert lines[1] == f"  {NEW} 2건: {MATCH} 1, {SERIOUS} 1"
    assert lines[3] == f"  {HUMAN} 1건: {MISSED} 1"
    assert lines[-1].startswith("  rv-0003 \\u202ec.md: ")  # 파일 이름은 이스케이프해서 보인다(원칙 16)
    assert len(report.lines(show_all=True)) == len(lines) + 1  # --all은 일치한 건도 보인다


# ---------------------------------------------------------------------------- 운영 DB 읽기와 CLI


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


def put(ops: SqlOpsRepo, given: dict[str, Any], *actions: dict[str, Any], status: str = "registered") -> str:
    review_id, doc_id = new_ulid(), new_ulid()
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename="x.md", path="x.md",
                       sha256="0" * 64, size_bytes=1, supplier=None)
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id,
                           status=status)  # type: ignore[arg-type]
    ops.record_payload(review_id, 1, given)
    ops.record_payload(review_id, 2, HUMAN_PAYLOAD)  # 둘째 라운드는 보지 않는다
    for i, a in enumerate(actions):
        ops.record_review_action(action_id=f"{review_id}-r{a['review_round']}-{i}", review_id=review_id,
                                 review_round=a["review_round"], reviewer=a["reviewer"], action=a["action"],
                                 payload=a["payload"])
    return review_id


def test_first_round_rows_reads_round_one_payload_and_actions_in_order(ops: SqlOpsRepo) -> None:
    put(ops, NEW_PAYLOAD, act("recheck"), act("approve", rnd=2))
    [found] = first_round_rows(ops)
    assert found["payload"] == NEW_PAYLOAD and found["status"] == "registered" and found["filename"] == "x.md"
    assert [(a["review_round"], a["action"]) for a in found["actions"]] == [(1, "recheck"), (2, "approve")]


def test_cli_agent_report(monkeypatch: pytest.MonkeyPatch, settings: Settings, tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'cli-ops.sqlite').as_posix()}"
    seeded = SqlOpsRepo(url)
    put(seeded, NEW_PAYLOAD, act("approve"))
    put(seeded, NEW_PAYLOAD, act("edit"))
    seeded.close()
    monkeypatch.setattr(cli, "get_settings", lambda: settings.model_copy(update={"DATABASE_URL": url}))
    result = CliRunner().invoke(cli.app, ["agent", "report"])
    assert result.exit_code == 0, result.output
    assert f"{NEW} 2건: {MATCH} 1, {SERIOUS} 1" in result.stdout
    assert "rv-0002 x.md: 신규 판정 → 심각한 불일치(값 수정)" in result.stdout
