"""sync 뒤 제안 표시(CR-003 4.5절, E40): applied·superseded 판정과 멱등, decided_by 보존, class_suggestion과의 연결,
그리고 부르는 곳(registry ontology sync CLI 성공 뒤만. --allow-dirty·eval prepare·loader.sync는 부르지 않는다)."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from registry import cli
from registry.config import PROJECT_ROOT, Settings
from registry.context import Backend, RegistryContext, memory_ontology_versions
from registry.contract_examples import spec06_low_confidence
from registry.ontology import loader
from registry.ontology.compile import compile_source
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import Diff
from registry.proposals import followup, synced
from registry.proposals.check import apply_draft, source_of
from registry.proposals.digest import content_digest
from registry.proposals.draft import ProposalDraft, ProposalQuote, ProposedClass, ProposedConcept
from registry.proposals.records import ProposalRecord, ProposalStatus
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from registry.stores.registry_audit import InMemoryRegistryAudit
from tests.fakes import FakeGraphBuilder, proposal_deps
from tests.ontology_util import FakeOntologySource
from tests.proposal_util import BASE_DIR as FIXTURE_DIR  # 제안 테스트의 기준(너트 없는 사본, tests/proposal_util)
from tests.proposal_util import compiled, nut_draft, stage_proposal, stage_review

IN_REVIEW: dict[str, Any] = {"status": "in_review"}
LOW = spec06_low_confidence()  # 추출 전, 저신뢰


@pytest.fixture
def base(settings: Settings) -> CompiledOntology:
    return compiled(FIXTURE_DIR, settings)


@pytest.fixture
def draft(settings: Settings, base: CompiledOntology) -> ProposalDraft:
    return nut_draft(settings, base)


@pytest.fixture
def synced_v4(draft: ProposalDraft, base: CompiledOntology, settings: Settings) -> CompiledOntology:
    """너트 제안이 반영된 0.4.0 스냅샷(sync가 방금 반영한 현재 버전)."""
    src = apply_draft(source_of(base), draft)
    return compile_source(src.model_copy(update={"meta": src.meta.model_copy(update={"version": "0.4.0"})}),
                          issue_levels=settings.issue_levels)


@pytest.fixture
def ops() -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo("sqlite://")
    yield repo
    repo.close()


@pytest.fixture
def store(ops: SqlOpsRepo) -> SqlProposalStore:
    return SqlProposalStore(ops)


def row(store: SqlProposalStore, ops: SqlOpsRepo, draft: ProposalDraft, base: CompiledOntology, pid: str,
        status: ProposalStatus, **kw: Any) -> ProposalRecord:
    return stage_proposal(store, ops, draft, base, status=status, proposal_id=pid, **kw)


def status_of(store: SqlProposalStore, pid: str) -> tuple[str, str | None, str | None, str | None]:
    found = store.get(pid)
    assert found is not None
    return found.status, found.applied_version, found.superseded_by, found.decided_by


def test_applied_and_superseded_then_idempotent(store: SqlProposalStore, ops: SqlOpsRepo, draft: ProposalDraft,
                                               base: CompiledOntology, synced_v4: CompiledOntology) -> None:
    approved = row(store, ops, draft, base, "01A", "approved")
    other_draft = row(store, ops, draft, base, "01B", "draft")
    other_invalid = row(store, ops, draft, base, "01C", "invalid")
    rejected = row(store, ops, draft, base, "01D", "rejected")
    unrelated = row(store, ops, draft.model_copy(update={"classes": [], "properties": [], "constraints": []}), base,
                    "01E", "draft")
    assert unrelated.new_codes == ()

    report = synced.mark_synced(store, synced_v4)
    assert (report.version, report.applied) == ("0.4.0", [approved.proposal_id])
    assert report.superseded == [(other_draft.proposal_id, approved.proposal_id),
                                 (other_invalid.proposal_id, approved.proposal_id)]
    assert status_of(store, approved.proposal_id) == ("applied", "0.4.0", None, "admin")  # decided_by를 지우지 않는다
    assert status_of(store, other_draft.proposal_id) == ("superseded", None, approved.proposal_id, None)
    assert status_of(store, other_invalid.proposal_id)[0] == "superseded"
    assert status_of(store, rejected.proposal_id) == ("rejected", None, None, "admin")  # 종결 상태는 그대로
    assert status_of(store, unrelated.proposal_id)[0] == "draft"  # 겹치는 코드가 없다

    again = synced.mark_synced(store, synced_v4)
    assert (again.applied, again.superseded) == ([], [])
    assert again.lines()[0] == "제안 표시(온톨로지 0.4.0): applied 0건, superseded 0건"


def test_superseded_from_approval_keeps_decider_and_suggestion(store: SqlProposalStore, ops: SqlOpsRepo,
                                                               draft: ProposalDraft, base: CompiledOntology,
                                                               synced_v4: CompiledOntology) -> None:
    """approved → superseded는 decided_by가 남아 class_suggestion이 값이다(승인에서 온 superseded)."""
    record = row(store, ops, draft, base, "01A", "approved")
    assert store.transition(record.proposal_id, from_={"approved"}, to="superseded")
    superseded = store.get(record.proposal_id)
    assert superseded is not None and superseded.decided_by == "admin"
    found = followup.class_suggestion(IN_REVIEW, LOW, [superseded], synced_v4)
    assert found is not None and found.class_code == "HexNut"


def test_partial_codes_approved_is_superseded_without_applier(store: SqlProposalStore, ops: SqlOpsRepo,
                                                              draft: ProposalDraft, base: CompiledOntology,
                                                              synced_v4: CompiledOntology) -> None:
    record = row(store, ops, draft, base, "01A", "draft")
    assert store.transition(record.proposal_id, from_={"draft"}, to="approved", decided_by="admin",
                            target_version="0.4.0", new_codes=[*record.new_codes, "Class:Washer"])
    report = synced.mark_synced(store, synced_v4)
    assert (report.applied, report.superseded) == ([], [(record.proposal_id, None)])
    assert status_of(store, record.proposal_id) == ("superseded", None, None, "admin")


def test_revert_then_other_proposal_synced_gives_no_suggestion(store: SqlProposalStore, ops: SqlOpsRepo,
                                                               draft: ProposalDraft, base: CompiledOntology,
                                                               synced_v4: CompiledOntology) -> None:
    """승인 → revert(decided_by를 비운다) → 다른 제안이 같은 코드로 반영·sync → 되돌린 제안은 superseded지만 승인이 아니므로
    class_suggestion은 None이다. 반영한 제안의 검토 건은 값이다(db 보강 1)."""
    first_review, _ = stage_review(ops)
    reverted = row(store, ops, draft, base, "01A", "approved", review_id=first_review)
    assert store.transition(reverted.proposal_id, from_={"approved"}, to="draft", decided_by=None, decided_at=None,
                            target_version=None)
    second_review, _ = stage_review(ops)
    winner = row(store, ops, draft, base, "01B", "approved", review_id=second_review)
    report = synced.mark_synced(store, synced_v4)
    assert report.applied == [winner.proposal_id] and report.superseded == [(reverted.proposal_id, winner.proposal_id)]
    loser = store.for_review(first_review)
    assert [r.status for r in loser] == ["superseded"] and loser[0].decided_by is None
    assert followup.class_suggestion(IN_REVIEW, LOW, loser, synced_v4) is None
    found = followup.class_suggestion(IN_REVIEW, LOW, store.for_review(second_review), synced_v4)
    assert found is not None and (found.class_code, found.proposal_id) == ("HexNut", winner.proposal_id)


def test_nothing_happens_before_the_codes_exist(store: SqlProposalStore, ops: SqlOpsRepo, draft: ProposalDraft,
                                                base: CompiledOntology) -> None:
    approved = row(store, ops, draft, base, "01A", "approved")
    report = synced.mark_synced(store, base)  # 아직 sync 전(0.3.0)
    assert (report.applied, report.superseded) == ([], [])
    assert status_of(store, approved.proposal_id)[0] == "approved"


def test_overlapping_approved_are_left_for_a_person(store: SqlProposalStore, ops: SqlOpsRepo, draft: ProposalDraft,
                                                    base: CompiledOntology, synced_v4: CompiledOntology) -> None:
    """새 코드가 서로 겹치는 approved가 둘 이상이면 어느 쪽도 applied·superseded로 자동 표시하지 않는다(U7 R2a).
    겹치지 않는 approved와 draft는 평소대로 표시하고, 보고에 충돌 id를 남긴다."""
    first = row(store, ops, draft, base, "01A", "approved")
    second = row(store, ops, draft, base, "01B", "approved")
    waiting = row(store, ops, draft, base, "01C", "draft")
    report = synced.mark_synced(store, synced_v4)
    assert report.conflicts == [first.proposal_id, second.proposal_id]
    assert (report.applied, report.superseded) == ([], [(waiting.proposal_id, None)])
    assert status_of(store, first.proposal_id)[0] == status_of(store, second.proposal_id)[0] == "approved"
    assert any("코드가 겹치는 approved 2건은 표시하지 않았다" in line for line in report.lines())
    assert [r.proposal_id for r in synced.approved_conflicts(store.list({"approved"}))] == ["01A", "01B"]
    assert synced.applied_candidates(store.list({"approved"}), synced.current_codes(synced_v4)) == []


# ---------------------------------------------------------------- 새 체계만 겹치는 제안(maint-1 B1)

QUOTE = ProposalQuote(block_id="b1", quote="xxxxxxxxxxxx")


def nut_with_nickel(draft: ProposalDraft) -> ProposalDraft:
    """너트 제안 + 새 체계 coating의 개념 Nickel."""
    return draft.model_copy(update={"concepts": [
        ProposedConcept(scheme="coating", code="Nickel", pref_label="니켈도금", broader=None, quote=QUOTE)]})


def carriage_with_zinc() -> ProposalDraft:
    """다른 클래스(CarriageBolt) + 같은 새 체계 coating의 다른 개념 Zinc."""
    return ProposalDraft(target_class="CarriageBolt", reason="r", classes=[ProposedClass(
        code="CarriageBolt", parent="Bolt", label_ko="캐리지볼트", label_en=None, definition="둥근 머리 볼트", terms=[],
        key_properties=[], distinguishing=["pitch"], quote=QUOTE)], properties=[], constraints=[],
        concepts=[ProposedConcept(scheme="coating", code="Zinc", pref_label="아연", broader=None, quote=QUOTE)])


def synced_with(base: CompiledOntology, settings: Settings, *drafts: ProposalDraft) -> CompiledOntology:
    src = source_of(base)
    for d in drafts:
        src = apply_draft(src, d)
    return compile_source(src.model_copy(update={"meta": src.meta.model_copy(update={"version": "0.4.0"})}),
                          issue_levels=settings.issue_levels)


def test_sharing_only_a_new_scheme_does_not_supersede(store: SqlProposalStore, ops: SqlOpsRepo, draft: ProposalDraft,
                                                      base: CompiledOntology, settings: Settings) -> None:
    """같은 새 체계를 쓰는 다른 제안이 반영돼도 이 제안의 클래스·속성·개념은 아직 없다. 제안 검사도 체계 재사용을 막지
    않으므로(not_additive는 체계를 뺀다) 아직 반영할 수 있는 draft로 남는다."""
    waiting = row(store, ops, nut_with_nickel(draft), base, "01A", "draft")
    winner = row(store, ops, carriage_with_zinc(), base, "01B", "approved")
    assert "Scheme:coating" in waiting.new_codes and "Scheme:coating" in winner.new_codes
    report = synced.mark_synced(store, synced_with(base, settings, carriage_with_zinc()))
    assert (report.applied, report.superseded) == ([winner.proposal_id], [])
    assert status_of(store, waiting.proposal_id)[0] == "draft"


def test_approved_sharing_only_a_new_scheme_are_both_applied(store: SqlProposalStore, ops: SqlOpsRepo,
                                                              draft: ProposalDraft, base: CompiledOntology,
                                                              settings: Settings) -> None:
    """둘 다 반영됐고 겹치는 것이 새 체계뿐이면 충돌이 아니다. 둘 다 applied다."""
    first = row(store, ops, nut_with_nickel(draft), base, "01A", "approved")
    second = row(store, ops, carriage_with_zinc(), base, "01B", "approved")
    report = synced.mark_synced(store, synced_with(base, settings, carriage_with_zinc(), nut_with_nickel(draft)))
    assert (sorted(report.applied), report.superseded, report.conflicts) == (
        [first.proposal_id, second.proposal_id], [], [])


# ---------------------------------------------------------------- 부르는 곳(E40)


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.update({node.module, *(f"{node.module}.{a.name}" for a in node.names)})
    return names


@pytest.mark.parametrize("module", ["ontology/loader.py", "eval_db.py"])
def test_loader_sync_and_eval_prepare_do_not_mark(module: str) -> None:
    """loader.sync 안에서 표시하지 않는다(eval prepare·Studio도 loader.sync를 부른다)."""
    names = _imports(PROJECT_ROOT / "src" / "registry" / module)
    assert not [n for n in names if n.startswith("registry.proposals")]


class Calls:
    def __init__(self) -> None:
        self.marked: list[str] = []


@pytest.fixture
def sync_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, settings: Settings, ops: SqlOpsRepo,
             synced_v4: CompiledOntology) -> Calls:
    """loader.sync·git_state·eval_db.prepare와 조립(build_backend)을 바꾼다. Neo4j에 접속하지 않는다."""
    calls = Calls()
    report = loader.Report(current_version="0.3.0", new_version="0.4.0", diff=Diff(), required="minor", actual="minor",
                           unchanged=False)
    monkeypatch.setattr(loader, "sync", lambda *_a, **_k: report)
    monkeypatch.setattr(loader, "git_state", lambda *_a, **_k: loader.GitState(commit="abc", dirty=False))
    from registry import eval_db

    monkeypatch.setattr(eval_db, "prepare", lambda *_a, **_k: report)
    ctx = RegistryContext(settings=settings, ontology=FakeOntologySource("0.4.0", {"0.4.0": synced_v4}), ops=ops)

    def backend(_settings: Settings) -> Backend:
        return Backend(ctx=ctx, audit=InMemoryRegistryAudit(None),  # type: ignore[arg-type]
                       open_graph=lambda: nullcontext(None), close=lambda: None,  # type: ignore[arg-type, return-value]
                       proposals=proposal_deps(ops), ontology_versions=memory_ontology_versions(settings, synced_v4),
                       proposal_graphs=FakeGraphBuilder())

    def mark(store: Any, current: CompiledOntology) -> synced.SyncedReport:
        calls.marked.append(current.version)
        return synced.SyncedReport(version=current.version)

    monkeypatch.setattr(cli, "build_backend", backend)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(synced, "mark_synced", mark)
    return calls


def test_sync_cli_marks_after_success(sync_cli: Calls, tmp_path: Path) -> None:
    res = CliRunner().invoke(cli.app, ["ontology", "sync", "--src", str(FIXTURE_DIR)])
    assert res.exit_code == 0, res.output
    assert sync_cli.marked == ["0.4.0"] and "제안 표시(온톨로지 0.4.0)" in res.stdout


def test_sync_cli_allow_dirty_does_not_mark(sync_cli: Calls) -> None:
    res = CliRunner().invoke(cli.app, ["ontology", "sync", "--src", str(FIXTURE_DIR), "--allow-dirty"])
    assert res.exit_code == 0, res.output
    assert sync_cli.marked == [] and "applied로 표시하지 않았다" in res.stderr


def test_sync_cli_mark_failure_only_warns(sync_cli: Calls, monkeypatch: pytest.MonkeyPatch,
                                          settings: Settings) -> None:
    def broken(*_a: Any) -> Any:
        raise RuntimeError("운영 DB 잠김")

    monkeypatch.setattr(synced, "mark_synced", broken)
    res = CliRunner().invoke(cli.app, ["ontology", "sync", "--src", str(FIXTURE_DIR)])
    assert res.exit_code == 0  # sync는 이미 끝났다
    assert "mark-synced" in res.stderr and "운영 DB:" in res.stderr


def test_eval_prepare_does_not_mark(sync_cli: Calls) -> None:
    res = CliRunner().invoke(cli.app, ["eval", "prepare", "--src", str(FIXTURE_DIR)])
    assert res.exit_code == 0, res.output
    assert sync_cli.marked == []


# ---------------------------------------------------------------- 웹 판단 상태(CR-010 J2·J11·J13)


def judged(store: SqlProposalStore, ops: SqlOpsRepo, draft: ProposalDraft, base: CompiledOntology, pid: str,
           decision: str) -> ProposalRecord:
    record = row(store, ops, draft, base, pid, "draft")
    assert store.decide(pid, decision=decision, expected="draft", reviewer="웹검토",  # type: ignore[arg-type]
                        comment="x", expected_digest=content_digest(record), basis_version="0.3.0") is not None
    found = store.get(pid)
    assert found is not None
    return found


def test_accepted_and_declined_are_superseded_and_not_human_approved(store: SqlProposalStore, ops: SqlOpsRepo,
                                                                    draft: ProposalDraft, base: CompiledOntology,
                                                                    synced_v4: CompiledOntology) -> None:
    approved = row(store, ops, draft, base, "01A", "approved")
    accepted = judged(store, ops, draft, base, "01B", "accept")
    declined = judged(store, ops, draft, base, "01C", "decline")
    report = synced.mark_synced(store, synced_v4)
    assert report.superseded == [(accepted.proposal_id, approved.proposal_id),
                                 (declined.proposal_id, approved.proposal_id)] and report.skipped == []
    after = store.get(accepted.proposal_id)
    assert after is not None and after.status == "superseded" and not followup.human_approved(after)  # J13
    assert followup.class_suggestion(IN_REVIEW, LOW, [after], synced_v4) is None
    assert [d.to_status for d in store.decisions(accepted.proposal_id, 5)] == ["accepted"]  # 판단 기록은 남는다


def test_rows_changed_by_a_web_decision_meanwhile_are_reported_as_skipped(store: SqlProposalStore, ops: SqlOpsRepo,
                                                                          draft: ProposalDraft,
                                                                          base: CompiledOntology,
                                                                          synced_v4: CompiledOntology) -> None:
    """표시하는 사이 웹 판단이 상태를 바꾸면 조건부 전이에 지고 '건너뜀'으로 남는다. 다시 돌리면 처리한다(J11)."""
    accepted = judged(store, ops, draft, base, "01B", "accept")

    class WebMeanwhile:
        def __init__(self) -> None:
            self.done = False

        def __getattr__(self, name: str) -> Any:
            return getattr(store, name)

        def transition(self, proposal_id: str, **kwargs: Any) -> bool:
            if not self.done and kwargs.get("to") == "superseded":
                self.done = True
                record = store.get(proposal_id)
                assert record is not None and store.decide(
                    proposal_id, decision="decline", expected="accepted", reviewer="이검토", comment="잠깐",
                    expected_digest=content_digest(record), basis_version=None) is not None
            return store.transition(proposal_id, **kwargs)

    report = synced.mark_synced(WebMeanwhile(), synced_v4)  # type: ignore[arg-type]
    assert report.superseded == [] and report.skipped == [accepted.proposal_id]
    assert any("건너뜀 1건" in line for line in report.lines())
    again = synced.mark_synced(store, synced_v4)
    assert again.superseded == [(accepted.proposal_id, None)] and again.skipped == []
