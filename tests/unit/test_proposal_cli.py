"""registry ontology proposal list·show·apply·revert·reject·reset·mark-synced(CR-003 4.3~4.5절, E39·E42).

조립(build_backend)은 메모리 운영 DB(임시 SQLite)와 가짜 현재 스냅샷으로 바꾼다. apply는 테스트가 만든 임시 git 저장소의
원본 사본에만 쓴다(실제 ontology/와 개발 DB에는 아무것도 하지 않는다). 실패 메시지에는 운영 DB 경로가 보인다.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
from collections.abc import Iterator
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from registry import cli
from registry.config import Settings
from registry.context import Backend, RegistryContext, memory_ontology_versions
from registry.ontology.compiled import CompiledOntology
from registry.ontology.source import FileOntologyHistory, FileOntologySource
from registry.proposals.apply import LOCK_NAME, git_changes
from registry.proposals.digest import content_digest
from registry.proposals.draft import ProposalDraft
from registry.proposals.records import ERROR_MESSAGES, ProposalStatus
from registry.stores.ops_repo import OntologyProposalRow, SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from registry.stores.registry_audit import InMemoryRegistryAudit
from tests.fakes import FakeGraphBuilder, proposal_deps
from tests.ontology_util import FakeOntologySource
from tests.proposal_util import BASE_DIR as FIXTURE_DIR  # 제안 테스트의 기준(너트 없는 사본, tests/proposal_util)
from tests.proposal_util import compiled, copy_source, nut_draft, snapshot_bytes, stage_proposal

ESC, RLO, NEL = chr(0x1B), chr(0x202E), chr(0x85)  # 터미널 이스케이프·양방향 제어·C1 제어 문자
BS = chr(0x5C)  # 백슬래시(소스에 이스케이프 표기를 겹쳐 쓰지 않는다)


@dataclasses.dataclass
class Cli:
    runner: CliRunner
    store: SqlProposalStore
    ops: SqlOpsRepo
    ontology: FakeOntologySource
    db_url: str
    draft: ProposalDraft
    base: CompiledOntology

    def invoke(self, *args: str) -> Any:
        return self.runner.invoke(cli.app, ["ontology", "proposal", *args])

    def stage(self, status: ProposalStatus = "draft", pid: str = "01JD3A9Z8K7M6N5P4Q3R2S1T0V",
              draft: ProposalDraft | None = None) -> str:
        return stage_proposal(self.store, self.ops, draft or self.draft, self.base, status=status,
                              proposal_id=pid).proposal_id


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, settings: Settings) -> Iterator[Cli]:
    db_url = f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}"
    conf = settings.model_copy(update={"DATABASE_URL": db_url})
    ops = SqlOpsRepo(db_url)
    base = compiled(FIXTURE_DIR, conf)
    ontology = FakeOntologySource(base.version, {base.version: base})
    deps = proposal_deps(ops, history=FileOntologyHistory(FileOntologySource(FIXTURE_DIR)))
    ctx = RegistryContext(settings=conf, ontology=ontology, ops=ops)

    def backend(_settings: Settings) -> Backend:
        return Backend(ctx=ctx, audit=InMemoryRegistryAudit(None),  # type: ignore[arg-type]
                       open_graph=lambda: nullcontext(None), close=lambda: None,  # type: ignore[arg-type, return-value]
                       proposals=deps, ontology_versions=memory_ontology_versions(conf, base),
                       proposal_graphs=FakeGraphBuilder())

    monkeypatch.setattr(cli, "build_backend", backend)
    monkeypatch.setattr(cli, "get_settings", lambda: conf)
    assert isinstance(deps.store, SqlProposalStore)
    yield Cli(CliRunner(), deps.store, ops, ontology, db_url, nut_draft(conf, base), base)
    ops.close()


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false",
                           *args], cwd=repo, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """원본 사본을 커밋한 임시 git 저장소(잠금 파일은 .gitignore)."""
    root = tmp_path / "repo"
    copy_source(root / "ontology")
    (root / ".gitignore").write_text(f"ontology/{LOCK_NAME}\n", encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root


# ---------------------------------------------------------------- list·show


def test_list_groups_by_target_and_codes_and_escapes(env: Cli) -> None:
    first = env.stage(pid="01A")
    env.stage(pid="01B")
    assert env.store.transition("01B", from_={"draft"}, to="rejected", decided_by="admin")
    review_id = env.store.get(first).review_id  # type: ignore[union-attr]
    env.store.request(proposal_id="01C", proposal_key="k-c", review_id=review_id, doc_id="d", review_round=2,
                      base_version="0.3.0", prompt_version="1", requested_by=f"김{ESC}[31m{RLO}")  # 웹에서 받은 이름
    res = env.invoke("list")
    assert res.exit_code == 0, res.output
    lines = res.stdout.splitlines()
    assert lines[0] == "[-] (새 코드 없음)"
    assert "[HexNut] Class:HexNut, Class:Nut, Property:nutHeight" in lines
    assert any(line.startswith(f"  {first} draft rv-") and "r1 기준 0.3.0" in line for line in lines)
    assert ESC not in res.stdout and RLO not in res.stdout
    assert "01C queued" in res.stdout and BS + "uae40" + BS + "x1b[31m" + BS + "u202e" in res.stdout  # 기본 모드 이스케이프
    only = env.invoke("list", "--status", "rejected")
    assert only.exit_code == 0 and "01B rejected" in only.stdout and "01A" not in only.stdout
    bad = env.invoke("list", "--status", "nope")
    assert bad.exit_code == 2 and "알 수 없는 상태" in bad.output
    assert lines[-1] == f"운영 DB: {env.db_url}"  # 성공 출력에도 어느 운영 DB를 봤는지 보인다(U7 R5)


def test_list_empty(env: Cli) -> None:
    res = env.invoke("list")
    assert res.exit_code == 0 and res.stdout.splitlines() == ["제안 없음", f"운영 DB: {env.db_url}"]


def test_show_prints_ascii_json(env: Cli) -> None:
    """show는 json.dumps(ensure_ascii=True): 한글·C1(U+0085)·양방향 제어 문자가 모두 \\u로 나온다(E42)."""
    pid = env.stage()
    record = env.store.get(pid)
    assert record is not None
    poisoned = {**(record.draft or {}), "reason": f"이유{NEL}{RLO}{ESC}[2J"}
    env.store.transition(pid, from_={"draft"}, to="rejected", decided_by="admin", draft=poisoned)
    res = env.invoke("show", pid)
    assert res.exit_code == 0, res.output
    assert res.stdout.isascii() and "\\u0085\\u202e\\u001b[2J" in res.stdout
    shown = json.loads(res.stdout)
    assert shown["proposal_id"] == pid and shown["draft"]["reason"] == poisoned["reason"]
    assert shown["new_codes"] == ["Class:HexNut", "Class:Nut", "Property:nutHeight"]


def test_missing_proposal_shows_ops_db(env: Cli) -> None:
    for command in (["show", "NOPE"], ["reject", "NOPE", "--reason", "x", "--decided-by", "a"], ["reset", "NOPE"]):
        res = env.invoke(*command)
        assert res.exit_code == 1 and "이 운영 DB에 없다" in res.stderr
        assert f"운영 DB: {env.db_url}" in res.stderr  # E39


def test_relative_sqlite_path_is_flagged(settings: Settings) -> None:
    assert "상대 경로" in cli._ops_db(settings.model_copy(update={"DATABASE_URL": "sqlite:///data/ops.sqlite"}))
    shown = cli._ops_db(settings.model_copy(update={"DATABASE_URL": "postgresql://u:secret@db/ops"}))
    assert "secret" not in shown and "상대 경로" not in shown


# ---------------------------------------------------------------- reject·reset


def test_reject_records_decider_and_reason(env: Cli) -> None:
    pid = env.stage()
    res = env.invoke("reject", pid, "--reason", "  부품이 아니다  ", "--decided-by", "admin")
    assert res.exit_code == 0, res.output
    row = env.store.get(pid)
    assert row is not None and (row.status, row.decided_by, row.decision_reason) == ("rejected", "admin", "부품이 아니다")
    assert row.decided_at
    again = env.invoke("reject", pid, "--reason", "x", "--decided-by", "admin")
    assert again.exit_code == 1 and "draft·invalid·accepted·declined만" in again.stderr and "운영 DB:" in again.stderr


def test_reject_needs_reason_and_decider(env: Cli, monkeypatch: pytest.MonkeyPatch) -> None:
    pid = env.stage()
    assert env.invoke("reject", pid, "--reason", "  ", "--decided-by", "admin").exit_code == 2
    blank = env.invoke("reject", pid, "--reason", "x", "--decided-by", "   ")
    assert blank.exit_code == 1 and "승인자" in blank.stderr

    def no_user() -> str:
        raise OSError("사용자 없음")

    monkeypatch.setattr("getpass.getuser", no_user)
    unknown = env.invoke("reject", pid, "--reason", "x")
    assert unknown.exit_code == 1 and "승인자" in unknown.stderr
    for bad in ("a" * 201, f"kim{RLO}", f"kim{ESC}[2J"):  # 200자 이하, 출력 가능, 보이지 않는 문자 없음(U7 R4)
        res = env.invoke("reject", pid, "--reason", "x", "--decided-by", bad)
        assert res.exit_code == 1 and "승인자" in res.stderr and RLO not in res.stderr and ESC not in res.stderr
    assert env.store.get(pid).status == "draft"  # type: ignore[union-attr]


def test_reset_only_in_flight(env: Cli) -> None:
    review_id = env.store.get(env.stage()).review_id  # type: ignore[union-attr]
    record, _ = env.store.request(proposal_id="01Q", proposal_key="k-q", review_id=review_id, doc_id="d", review_round=2,
                                  base_version="0.3.0", prompt_version="1", requested_by="kim")
    res = env.invoke("reset", record.proposal_id)
    assert res.exit_code == 0, res.output
    row = env.store.get(record.proposal_id)
    assert row is not None and (row.status, row.error_code, row.error) == ("failed", "reset", ERROR_MESSAGES["reset"])
    again = env.invoke("reset", record.proposal_id)
    assert again.exit_code == 1 and "queued·running만" in again.stderr and "운영 DB:" in again.stderr


# ---------------------------------------------------------------- apply·revert(임시 git 저장소)


def test_apply_then_revert_in_temp_git_repo(env: Cli, repo: Path) -> None:
    src = repo / "ontology"
    original = snapshot_bytes(src)
    pid = env.stage()
    res = env.invoke("apply", pid, "--src", str(src), "--decided-by", "admin")
    assert res.exit_code == 0, res.output
    out = res.stdout
    assert "원본에 덧붙이고 approved로 기록했다 (0.3.0 → 0.4.0)" in out and f"운영 DB: {env.db_url}" in out
    assert "커밋하지 않았다. 다음: 브랜치에 커밋" in out
    assert out.rstrip().endswith(f"온톨로지: Class:HexNut, Class:Nut, Property:nutHeight 추가 (제안 {pid}, 0.3.0→0.4.0)")
    assert git_changes(src) == {"classes.yaml", "constraints.yaml", "ontology.yaml", "properties.yaml",
                                "vocab/terms.csv"}  # 잠금 파일은 남지 않고 커밋은 하지 않았다
    assert git(repo, "log", "--oneline").count("\n") == 1

    rerun = env.invoke("apply", pid, "--src", str(src), "--decided-by", "admin")
    assert rerun.exit_code == 0 and "이미 approved다(변화 없음)" in rerun.stdout

    reverted = env.invoke("apply", pid, "--revert", "--src", str(src))
    assert reverted.exit_code == 0, reverted.output
    assert snapshot_bytes(src) == original and git_changes(src) == set()
    row = env.store.get(pid)
    assert row is not None and (row.status, row.decided_by, row.target_version) == ("draft", None, None)

    again = env.invoke("apply", pid, "--src", str(src), "--decided-by", "admin")
    assert again.exit_code == 0
    assert env.invoke("revert", pid, "--src", str(src)).exit_code == 0  # 같은 동작의 별칭
    assert snapshot_bytes(src) == original


def test_revert_after_commit_is_refused_with_git_revert_hint(env: Cli, repo: Path) -> None:
    """반영을 커밋한 뒤에는 revert가 거부하고 git revert를 안내한다. 바이트·커밋·상태 모두 그대로다(U7 db F1)."""
    src = repo / "ontology"
    pid = env.stage()
    assert env.invoke("apply", pid, "--src", str(src), "--decided-by", "admin").exit_code == 0
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "반영")
    committed = snapshot_bytes(src)
    res = env.invoke("revert", pid, "--src", str(src))
    assert res.exit_code == 1 and "git revert로 되돌린다" in res.stderr and f"운영 DB: {env.db_url}" in res.stderr
    assert snapshot_bytes(src) == committed and git_changes(src) == set()
    assert env.store.get(pid).status == "approved"  # type: ignore[union-attr]


def test_apply_refuses_dirty_tree_and_shows_ops_db(env: Cli, repo: Path) -> None:
    src = repo / "ontology"
    (src / "units.csv").write_bytes((src / "units.csv").read_bytes() + b"# local\n")
    before = snapshot_bytes(src)
    pid = env.stage()
    res = env.invoke("apply", pid, "--src", str(src), "--decided-by", "admin")
    assert res.exit_code == 1 and "반영하지 않음" in res.stderr and "units.csv" in res.stderr
    assert f"운영 DB: {env.db_url}" in res.stderr and "Traceback" not in res.output
    assert snapshot_bytes(src) == before


def test_apply_outside_git_is_refused(env: Cli, tmp_path: Path) -> None:
    src = copy_source(tmp_path / "loose" / "ontology")
    res = env.invoke("apply", env.stage(), "--src", str(src), "--decided-by", "admin")
    assert res.exit_code == 1 and "git" in res.stderr


def test_apply_edited_json_and_option_rules(env: Cli, repo: Path, tmp_path: Path) -> None:
    src = repo / "ontology"
    pid = env.stage()
    both = env.invoke("apply", pid, "--revert", "--edited", str(tmp_path / "x.json"))
    assert both.exit_code == 2
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    bad = env.invoke("apply", pid, "--src", str(src), "--edited", str(broken), "--decided-by", "admin")
    assert bad.exit_code == 1 and "JSON" in bad.stderr
    edited = env.draft.model_dump(mode="json")
    edited["classes"][1]["code"], edited["target_class"] = "SquareNut", "SquareNut"
    edited["classes"][1]["terms"] = []
    good = tmp_path / "edited.json"
    good.write_text(json.dumps(edited, ensure_ascii=False), encoding="utf-8")
    res = env.invoke("apply", pid, "--src", str(src), "--edited", str(good), "--decided-by", "admin")
    assert res.exit_code == 0, res.output
    assert "Class:Nut, Class:SquareNut, Property:nutHeight 추가" in res.stdout
    row = env.store.get(pid)
    assert row is not None and row.target_class == "SquareNut" and "Class:SquareNut" in row.new_codes


# ---------------------------------------------------------------- mark-synced


def test_mark_synced_command(env: Cli, repo: Path, settings: Settings) -> None:
    src = repo / "ontology"
    pid = env.stage()
    assert env.invoke("apply", pid, "--src", str(src), "--decided-by", "admin").exit_code == 0
    synced = compiled(src, settings)
    env.ontology.current, env.ontology.versions = synced.version, {synced.version: synced}  # sync가 0.4.0을 반영했다
    res = env.invoke("mark-synced")
    assert res.exit_code == 0, res.output
    assert res.stdout.splitlines()[0] == "제안 표시(온톨로지 0.4.0): applied 1건, superseded 0건"
    assert res.stdout.splitlines()[-1] == f"운영 DB: {env.db_url}"  # U7 R5
    row = env.store.get(pid)
    assert row is not None and (row.status, row.applied_version, row.decided_by) == ("applied", "0.4.0", "admin")
    assert "applied 0건" in env.invoke("mark-synced").stdout  # 멱등


# ---------------------------------------------------------------- 웹 판단(CR-010 4.8절)


def web_decide(env: Cli, pid: str, decision: str = "accept", expected: str = "draft", *, reviewer: str = "웹검토",
               comment: str = "") -> None:
    record = env.store.get(pid)
    assert record is not None
    assert env.store.decide(pid, decision=decision, expected=expected, reviewer=reviewer,  # type: ignore[arg-type]
                            comment=comment, expected_digest=content_digest(record), basis_version="0.3.0")


def test_list_accepted_queue_shows_the_last_web_decision(env: Cli) -> None:
    accepted = env.stage(pid="01A")
    env.stage(pid="01B")
    web_decide(env, accepted, reviewer=f"김{ESC}[31m", comment=f"좋음{NEL}")
    res = env.invoke("list", "--status", "accepted")
    assert res.exit_code == 0, res.output
    line = next(line for line in res.stdout.splitlines() if line.startswith("  01A"))
    assert "01A accepted" in line and "판단 accept · " in line and "(본인 확인 안 됨)" in line
    assert ESC not in res.stdout and NEL not in res.stdout and BS + "x1b[31m" in line  # 이름·메모는 이스케이프
    assert "메모 " in line and "01B" not in res.stdout


def test_show_lists_web_decisions_and_digest_match(env: Cli) -> None:
    pid = env.stage()
    web_decide(env, pid, comment=f"보자{RLO}")
    web_decide(env, pid, "decline", "accepted", comment="다시")
    with env.ops.write_session() as s:  # 판단 뒤 내용이 바뀌었다
        row = s.get(OntologyProposalRow, pid)
        assert row is not None
        row.check_result = {"errors": [], "warnings": [], "impacts": ["바뀜"]}
    res = env.invoke("show", pid)
    assert res.exit_code == 0 and res.stdout.isascii()
    shown = json.loads(res.stdout)
    record = env.store.get(pid)
    assert record is not None and shown["content_digest"] == content_digest(record)
    assert [(d["seq"], d["decision"], d["same_digest"], d["reviewer_verified"]) for d in shown["decisions"]] == [
        (2, "decline", False, False), (1, "accept", False, False)]
    assert shown["decisions"][1]["comment"] == f"보자{RLO}" and BS + "u202e" in res.stdout


@pytest.mark.parametrize(("decision", "expected"), [("accept", "draft"), ("decline", "draft")])
def test_reject_closes_web_decisions(env: Cli, decision: str, expected: str) -> None:
    pid = env.stage()
    web_decide(env, pid, decision, expected, comment="x")
    res = env.invoke("reject", pid, "--reason", "중복", "--decided-by", "admin")
    assert res.exit_code == 0, res.output
    row = env.store.get(pid)
    assert row is not None and (row.status, row.decided_by) == ("rejected", "admin")


def test_apply_prints_the_unverified_web_decision(env: Cli, repo: Path) -> None:
    src = repo / "ontology"
    pid = env.stage()
    nothing = env.invoke("apply", pid, "--src", str(src), "--decided-by", "admin")
    assert nothing.exit_code == 0 and "웹 판단(이름은 본인 확인 안 됨): 없음" in nothing.stdout
    assert env.invoke("apply", pid, "--revert", "--src", str(src)).exit_code == 0
    web_decide(env, pid)
    res = env.invoke("apply", pid, "--src", str(src), "--decided-by", "admin")
    assert res.exit_code == 0, res.output
    assert "웹 판단(이름은 본인 확인 안 됨): 판단 accept · " in res.stdout and "(본인 확인 안 됨)" in res.stdout
    assert "경고: 웹 등록 승인" not in res.stdout  # 같은 내용을 보고 한 판단


def test_apply_refuses_declined(env: Cli, repo: Path) -> None:
    src = repo / "ontology"
    original = snapshot_bytes(src)
    pid = env.stage()
    web_decide(env, pid, "decline", comment="아님")
    res = env.invoke("apply", pid, "--src", str(src), "--decided-by", "admin")
    assert res.exit_code == 1 and "declined" in res.stderr and snapshot_bytes(src) == original
