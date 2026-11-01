"""온톨로지 제안 apply·revert(CR-003 4.3·4.4절, E25·E34·E38). 임시 폴더의 원본 사본 + 메모리 운영 DB + 가짜 현재 스냅샷.

Neo4j 대신 '현재 스냅샷'은 tests/fixtures/ontology를 컴파일한 것이고, 커밋하지 않은 변경은 주입한 함수가 알려 준다.
실제 ontology/와 개발 DB에는 아무것도 하지 않는다.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from registry.config import Settings
from registry.contract_examples import spec06_low_confidence
from registry.ontology.compiled import CompiledOntology
from registry.ontology.source import FileOntologyHistory, FileOntologySource
from registry.proposals import followup
from registry.proposals.apply import (
    LOCK_MESSAGE, LOCK_NAME, TMP_SUFFIX, ApplyEnv, ApplyError, apply_proposal, build_plan, minor_bump, needed_files,
    revert_proposal,
)
from registry.proposals.draft import ProposalDraft, ProposedClass
from registry.proposals.records import ProposalStatus
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from tests.ontology_util import FIXTURE_DIR
from tests.proposal_util import (
    EXPECTED, PROPOSAL_ID, compiled, copy_source, nut_draft, snapshot_bytes, stage_proposal,
)

EOLS = ("lf", "crlf")


@pytest.fixture
def base(settings: Settings) -> CompiledOntology:
    """Neo4j 현재 스냅샷 대역(0.3.0)."""
    return compiled(FIXTURE_DIR, settings)


@pytest.fixture
def ops() -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo("sqlite://")
    yield repo
    repo.close()


@pytest.fixture
def store(ops: SqlOpsRepo) -> SqlProposalStore:
    return SqlProposalStore(ops)


@pytest.fixture
def draft(settings: Settings, base: CompiledOntology) -> ProposalDraft:
    return nut_draft(settings, base)


class Dirty:
    """커밋하지 않은 변경(git status 대역). 테스트가 값을 바꾼다."""

    def __init__(self) -> None:
        self.paths: set[str] = set()

    def __call__(self) -> set[str]:
        return set(self.paths)


def make_env(src: Path, store: Any, base: CompiledOntology, settings: Settings, dirty: Dirty | None = None,
             replace: Callable[[Path, Path], None] = os.replace) -> ApplyEnv:
    return ApplyEnv(src_dir=src, store=store, history=FileOntologyHistory(FileOntologySource(FIXTURE_DIR)),
                    current=base, settings=settings, changed_files=dirty or Dirty(), replace=replace)


def staged(store: SqlProposalStore, ops: SqlOpsRepo, draft: ProposalDraft, base: CompiledOntology,
           status: ProposalStatus = "draft") -> str:
    return stage_proposal(store, ops, draft, base, status=status).proposal_id


def expected_files(eol: str) -> dict[str, bytes]:
    return snapshot_bytes(EXPECTED / eol)


def assert_untouched(src: Path, before: dict[str, bytes]) -> None:
    assert snapshot_bytes(src) == before
    assert not list(src.rglob(f"*{TMP_SUFFIX}"))


# ---------------------------------------------------------------- 결정성·보존


@pytest.mark.parametrize("eol", EOLS)
def test_nut_apply_matches_expected_bytes(tmp_path: Path, eol: str, store: SqlProposalStore, ops: SqlOpsRepo,
                                          draft: ProposalDraft, base: CompiledOntology, settings: Settings) -> None:
    """LF·CRLF 두 원본 각각 기대 바이트와 같다(1R5). 바뀐 파일만 바뀌고 나머지는 그대로다."""
    src = copy_source(tmp_path / "ontology", crlf=eol == "crlf")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    result = apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin")
    after, expected = snapshot_bytes(src), expected_files(eol)
    assert {rel: after[rel] for rel in expected} == expected
    assert {rel: data for rel, data in after.items() if rel not in expected} == {
        rel: data for rel, data in before.items() if rel not in expected}
    assert set(expected) == set(result.files) == set(needed_files(draft))
    assert (result.mode, result.base_version, result.target_version) == ("applied", "0.3.0", "0.4.0")
    assert result.commit_message == (
        f"온톨로지: Class:HexNut, Class:Nut, Property:nutHeight 추가 (제안 {pid}, 0.3.0→0.4.0)")
    row = store.get(pid)
    assert row is not None and (row.status, row.decided_by, row.target_version) == ("approved", "admin", "0.4.0")
    assert row.decided_at and not (src / LOCK_NAME).exists()


@pytest.mark.parametrize("eol", EOLS)
def test_existing_bytes_and_comments_are_kept(tmp_path: Path, eol: str, store: SqlProposalStore, ops: SqlOpsRepo,
                                              draft: ProposalDraft, base: CompiledOntology,
                                              settings: Settings) -> None:
    """덧붙인 파일은 옛 바이트를 접두로 갖고(주석 그대로), version 파일은 한 줄만 바뀐다(줄 끝 보존)."""
    src = copy_source(tmp_path / "ontology", crlf=eol == "crlf")
    before = snapshot_bytes(src)
    apply_proposal(make_env(src, store, base, settings), staged(store, ops, draft, base), decided_by="admin")
    newline = b"\r\n" if eol == "crlf" else b"\n"
    for rel in ("classes.yaml", "properties.yaml", "constraints.yaml", "vocab/terms.csv"):
        data = (src / rel).read_bytes()
        assert data.startswith(before[rel]) and data != before[rel]
        added = data[len(before[rel]):]
        assert added.endswith(newline) and (eol == "lf") == (b"\r" not in added)
        assert (f"# CR-003 제안 {PROPOSAL_ID}".encode() in added) == rel.endswith(".yaml")  # CSV에는 주석 행이 없다
    old, new = before["ontology.yaml"].split(b"\n"), (src / "ontology.yaml").read_bytes().split(b"\n")
    assert [(a, b) for a, b in zip(old, new, strict=True) if a != b] == [(b"version: 0.3.0" + newline[:-1],
                                                                          b"version: 0.4.0" + newline[:-1])]
    assert compiled(src, settings).version == "0.4.0"


def test_plan_is_deterministic(tmp_path: Path, draft: ProposalDraft, base: CompiledOntology) -> None:
    files = {rel: (FIXTURE_DIR / rel).read_bytes() for rel in needed_files(draft)}
    first = build_plan(files, draft, PROPOSAL_ID, "0.3.0", "0.4.0")
    again = build_plan(dict(reversed(list(files.items()))), draft, PROPOSAL_ID, "0.3.0", "0.4.0")
    assert [(p.rel, p.after) for p in first] == [(p.rel, p.after) for p in again]
    assert {p.rel: p.after for p in first} == expected_files("lf")


def test_minor_bump() -> None:
    assert (minor_bump("0.3.0"), minor_bump("1.9.7"), minor_bump("0.10.2")) == ("0.4.0", "1.10.0", "0.11.0")


# ---------------------------------------------------------------- 형식 전제·중복 키(아무것도 쓰지 않는다)


def _append(rel: str, data: bytes) -> Callable[[Path], None]:
    return lambda src: (src / rel).write_bytes((src / rel).read_bytes() + data)


def _prepend(rel: str, data: bytes) -> Callable[[Path], None]:
    return lambda src: (src / rel).write_bytes(data + (src / rel).read_bytes())


BREAKS: dict[str, tuple[Callable[[Path], None], str]] = {
    "top_key_twice": (_append("classes.yaml", b"extra:\n  X: 1\n"), "0열의 주석 아닌 줄"),
    "tab": (_append("classes.yaml", b"  # \tcomment\n"), "탭"),
    "document_marker": (_prepend("classes.yaml", b"---\n"), "문서 구분"),
    "bom": (_prepend("classes.yaml", b"\xef\xbb\xbf"), "BOM"),
    "bom_csv": (_prepend("vocab/terms.csv", b"\xef\xbb\xbf"), "BOM"),
    "indent_four": (lambda src: (src / "properties.yaml").write_bytes(
        (src / "properties.yaml").read_bytes().replace(b"\n  ", b"\n    ")), "들여쓰기"),
    "version_twice": (_append("ontology.yaml", b"# x\nversion: 0.3.0\n"), "version"),
    "csv_header": (lambda src: (src / "vocab/terms.csv").write_bytes(
        (src / "vocab/terms.csv").read_bytes().replace(b"target_type,target_code,text,lang",
                                                       b'"target_type",target_code,text,lang', 1)), "머리글"),
}


@pytest.mark.parametrize("name", sorted(BREAKS))
def test_format_violation_writes_nothing(tmp_path: Path, name: str, store: SqlProposalStore, ops: SqlOpsRepo,
                                         draft: ProposalDraft, base: CompiledOntology, settings: Settings) -> None:
    """형식 전제를 어기면 거부하고 아무것도 쓰지 않는다. 원본 해시는 같게 두고 그 파일만 바꾸므로 판정은 계획 단계에서 난다."""
    src = copy_source(tmp_path / "ontology")
    breaker, message = BREAKS[name]
    breaker(src)
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    with pytest.raises(ApplyError, match=message):
        apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin")
    assert_untouched(src, before)
    assert store.get(pid).status == "draft"  # type: ignore[union-attr]
    assert not (src / LOCK_NAME).exists()


def test_duplicate_key_refused_before_writing(draft: ProposalDraft) -> None:
    """pyyaml은 중복 키를 조용히 덮어쓰므로 쓰기 전에 거부한다(YAML 키·CSV 행 모두)."""
    files = {rel: (FIXTURE_DIR / rel).read_bytes() for rel in needed_files(draft)}
    classes = {**files, "classes.yaml": files["classes.yaml"] + b"  Nut: {parent: Fastener, label: {ko: x}}\n"}
    with pytest.raises(ApplyError, match="이미 있는 키"):
        build_plan(classes, draft, PROPOSAL_ID, "0.3.0", "0.4.0")
    terms = {**files, "vocab/terms.csv": files["vocab/terms.csv"] + "class,HexNut,6각너트,ko\n".encode()}
    with pytest.raises(ApplyError, match="이미 있는 행"):
        build_plan(terms, draft, PROPOSAL_ID, "0.3.0", "0.4.0")


def test_file_without_trailing_newline_gets_one(draft: ProposalDraft) -> None:
    files = {rel: (FIXTURE_DIR / rel).read_bytes() for rel in needed_files(draft)}
    files["classes.yaml"] = files["classes.yaml"].rstrip(b"\n")
    plan = {p.rel: p for p in build_plan(files, draft, PROPOSAL_ID, "0.3.0", "0.4.0")}
    assert plan["classes.yaml"].after == expected_files("lf")["classes.yaml"]  # 줄바꿈 하나만 더해진다


# ---------------------------------------------------------------- 실패 주입 → 모든 파일 원복


@pytest.mark.parametrize("fail_at", [1, 3, 5])
def test_failure_while_replacing_restores_every_file(tmp_path: Path, fail_at: int, store: SqlProposalStore,
                                                     ops: SqlOpsRepo, draft: ProposalDraft, base: CompiledOntology,
                                                     settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    calls: list[Path] = []

    def flaky(tmp: Path, path: Path) -> None:
        calls.append(path)
        if len(calls) == fail_at:
            raise OSError("디스크 오류(주입)")
        os.replace(tmp, path)

    pid = staged(store, ops, draft, base)
    with pytest.raises(ApplyError, match="원복"):
        apply_proposal(make_env(src, store, base, settings, replace=flaky), pid, decided_by="admin")
    assert_untouched(src, before)
    assert store.get(pid).status == "draft"  # type: ignore[union-attr]


def test_corrupted_write_is_caught_by_verification_and_restored(tmp_path: Path, store: SqlProposalStore,
                                                                ops: SqlOpsRepo, draft: ProposalDraft,
                                                                base: CompiledOntology, settings: Settings) -> None:
    """교체는 됐지만 내용이 계획과 다르면(다른 프로세스가 끼어든 경우 등) 검증 ①②가 잡고 모두 원복한다."""
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)

    def corrupt(tmp: Path, path: Path) -> None:
        os.replace(tmp, path)
        if path.name == "properties.yaml":
            path.write_bytes(path.read_bytes() + b"  injected: {label: {ko: x}, datatype: string}\n")

    pid = staged(store, ops, draft, base)
    with pytest.raises(ApplyError, match="원복"):
        apply_proposal(make_env(src, store, base, settings, replace=corrupt), pid, decided_by="admin")
    assert_untouched(src, before)


class LosingStore:
    """draft → approved 전이 직전에 다른 프로세스가 상태를 바꾼다(rowcount 0, E38)."""

    def __init__(self, store: SqlProposalStore) -> None:
        self.store = store

    def __getattr__(self, name: str) -> Any:
        return getattr(self.store, name)

    def transition(self, proposal_id: str, *, from_: set[ProposalStatus], to: ProposalStatus, **fields: Any) -> bool:
        if to == "approved":
            assert self.store.transition(proposal_id, from_={"draft"}, to="rejected", decided_by="other",
                                         decision_reason="동시에 반려")
        return self.store.transition(proposal_id, from_=from_, to=to, **fields)


def test_transition_lost_restores_files(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                        draft: ProposalDraft, base: CompiledOntology, settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    with pytest.raises(ApplyError, match="rejected"):
        apply_proposal(make_env(src, LosingStore(store), base, settings), pid, decided_by="admin")
    assert_untouched(src, before)
    assert store.get(pid).status == "rejected"  # type: ignore[union-attr]


# ---------------------------------------------------------------- 전제(잠금·승인자·상태·원본 상태)


def test_existing_lock_refuses_and_is_left_alone(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                 draft: ProposalDraft, base: CompiledOntology,
                                                 settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology")
    (src / LOCK_NAME).write_text("pid 1\n", encoding="utf-8")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    with pytest.raises(ApplyError, match=LOCK_MESSAGE):
        apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin")
    with pytest.raises(ApplyError, match=LOCK_MESSAGE):
        revert_proposal(make_env(src, store, base, settings), pid)
    assert snapshot_bytes(src) == before  # 남의 잠금은 지우지 않는다


@pytest.mark.parametrize("operator", [None, "", "   "])
def test_blank_approver_is_refused(tmp_path: Path, operator: str | None, store: SqlProposalStore, ops: SqlOpsRepo,
                                   draft: ProposalDraft, base: CompiledOntology, settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    with pytest.raises(ApplyError, match="승인자"):
        apply_proposal(make_env(src, store, base, settings), pid, decided_by=operator)
    assert_untouched(src, before)


@pytest.mark.parametrize("status", ["invalid", "rejected", "applied"])
def test_only_draft_or_approved_is_applied(tmp_path: Path, status: ProposalStatus, store: SqlProposalStore,
                                           ops: SqlOpsRepo, draft: ProposalDraft, base: CompiledOntology,
                                           settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base, status)
    with pytest.raises(ApplyError, match=status):
        apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin")
    assert_untouched(src, before)


def test_dirty_tree_or_other_current_is_refused(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                draft: ProposalDraft, base: CompiledOntology,
                                                settings: Settings) -> None:
    """3(a)도 3(b)도 아니면 거부: 조각 밖 커밋하지 않은 변경, Neo4j 현재와 다른 원본."""
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    dirty = Dirty()
    dirty.paths = {"units.csv"}
    with pytest.raises(ApplyError, match="배포된 원본"):
        apply_proposal(make_env(src, store, base, settings, dirty), pid, decided_by="admin")
    other = base.model_copy(update={"hash": "sha256:other"})
    with pytest.raises(ApplyError, match="배포된 원본"):
        apply_proposal(make_env(src, store, other, settings), pid, decided_by="admin")
    assert_untouched(src, before)


def test_check_errors_stop_apply(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo, draft: ProposalDraft,
                                 base: CompiledOntology, settings: Settings) -> None:
    """원본·이력으로 제안 검사를 다시 돌리고 오류가 있으면 멈춘다(상태 그대로). 여기서는 반영된 적 있는 코드(retired_code)."""
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    env = make_env(src, store, base, settings)
    from registry.ontology.diff import CodeHistory, codes_of

    from tests.fakes import StaticHistory

    retired = StaticHistory(codes_of(base) | CodeHistory(classes=frozenset({"HexNut"})))
    with pytest.raises(ApplyError, match="retired_code"):
        apply_proposal(ApplyEnv(**{**env.__dict__, "history": retired}), pid, decided_by="admin")
    assert_untouched(src, before)
    assert store.get(pid).status == "draft"  # type: ignore[union-attr]


# ---------------------------------------------------------------- 재실행(3(b))과 멱등


def test_rerun_after_db_failure_records_only(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                             draft: ProposalDraft, base: CompiledOntology, settings: Settings) -> None:
    """파일은 썼는데 운영 DB 기록이 빠진 상태(3(b))면 파일은 그대로 두고 기록만 한다. 그다음은 변화 없음."""
    src = copy_source(tmp_path / "ontology", crlf=True)
    pid = staged(store, ops, draft, base)
    dirty = Dirty()
    env = make_env(src, store, base, settings, dirty)
    first = apply_proposal(env, pid, decided_by="admin")
    applied = snapshot_bytes(src)
    dirty.paths = set(first.files)  # git이 보는 커밋하지 않은 변경 = 조각
    assert store.transition(pid, from_={"approved"}, to="draft", decided_by=None, decided_at=None, target_version=None)

    again = apply_proposal(env, pid, decided_by="admin2")
    assert again.mode == "recorded" and snapshot_bytes(src) == applied
    row = store.get(pid)
    assert row is not None and (row.status, row.decided_by, row.target_version) == ("approved", "admin2", "0.4.0")
    third = apply_proposal(env, pid, decided_by="admin3")
    assert third.mode == "unchanged" and snapshot_bytes(src) == applied
    assert store.get(pid).decided_by == "admin2"  # type: ignore[union-attr]
    assert third.commit_message == first.commit_message


def test_approved_without_fragment_is_refused(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                              draft: ProposalDraft, base: CompiledOntology,
                                              settings: Settings) -> None:
    """운영 DB는 approved인데 원본에 조각이 없으면(git으로 되돌림) 다시 쓰지 않고 멈춘다."""
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base, "approved")
    with pytest.raises(ApplyError, match="조각이 없다"):
        apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin")
    assert_untouched(src, before)


# ---------------------------------------------------------------- --revert


@pytest.mark.parametrize("eol", EOLS)
def test_revert_restores_original_bytes_and_clears_decision(tmp_path: Path, eol: str, store: SqlProposalStore,
                                                            ops: SqlOpsRepo, draft: ProposalDraft,
                                                            base: CompiledOntology, settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology", crlf=eol == "crlf")
    original = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    dirty = Dirty()
    env = make_env(src, store, base, settings, dirty)
    applied = apply_proposal(env, pid, decided_by="admin")
    dirty.paths = set(applied.files)
    result = revert_proposal(env, pid)
    assert result.mode == "reverted" and snapshot_bytes(src) == original
    row = store.get(pid)
    assert row is not None and (row.status, row.decided_by, row.decided_at, row.target_version) == (
        "draft", None, None, None)
    assert row.new_codes == applied.new_codes  # 새 코드·목표 클래스는 남는다
    assert not (src / LOCK_NAME).exists()
    dirty.paths = set()  # git이 보기에도 깨끗하다
    again = apply_proposal(env, pid, decided_by="admin")  # 되돌린 뒤 다시 반영할 수 있다
    assert again.mode == "applied" and snapshot_bytes(src) != original


def test_revert_refused_when_other_changes_exist(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                 draft: ProposalDraft, base: CompiledOntology,
                                                 settings: Settings) -> None:
    """조각 밖 변경(다른 파일, 조각 뒤에 덧붙인 줄)이 있으면 되돌리지 않는다(2R13)."""
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    dirty = Dirty()
    env = make_env(src, store, base, settings, dirty)
    applied = apply_proposal(env, pid, decided_by="admin")
    dirty.paths = {*applied.files, "units.csv"}
    with pytest.raises(ApplyError, match="조각 밖"):
        revert_proposal(env, pid)
    dirty.paths = set(applied.files)
    (src / "classes.yaml").write_bytes((src / "classes.yaml").read_bytes() + b"  # \xec\x86\x90\xec\x9c\xbc\xeb\xa1\x9c\n")
    touched = snapshot_bytes(src)
    with pytest.raises(ApplyError, match="적용한 결과가 아니다"):
        revert_proposal(env, pid)
    assert snapshot_bytes(src) == touched
    assert store.get(pid).status == "approved"  # type: ignore[union-attr]


def test_revert_only_approved(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo, draft: ProposalDraft,
                              base: CompiledOntology, settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    with pytest.raises(ApplyError, match="approved만"):
        revert_proposal(make_env(src, store, base, settings), pid)


def test_revert_transition_lost_puts_fragment_back(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                   draft: ProposalDraft, base: CompiledOntology,
                                                   settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    dirty = Dirty()
    applied = apply_proposal(make_env(src, store, base, settings, dirty), pid, decided_by="admin")
    dirty.paths = set(applied.files)
    with_fragment = snapshot_bytes(src)

    class Lost(LosingStore):
        def transition(self, proposal_id: str, *, from_: set[ProposalStatus], to: ProposalStatus,
                       **fields: Any) -> bool:
            if to == "draft":
                assert self.store.transition(proposal_id, from_={"approved"}, to="applied", applied_version="0.4.0")
            return self.store.transition(proposal_id, from_=from_, to=to, **fields)

    with pytest.raises(ApplyError, match="approved → draft"):
        revert_proposal(make_env(src, Lost(store), base, settings, dirty), pid)
    assert snapshot_bytes(src) == with_fragment


# ---------------------------------------------------------------- --edited


def edited_nut(draft: ProposalDraft) -> dict[str, Any]:
    """관리자 수정본: 목표 리프의 코드를 FlangeNut으로, 너트 높이에 허용 오차를 정한다."""
    classes: list[ProposedClass] = []
    for c in draft.classes:
        if c.code == "HexNut":
            c = c.model_copy(update={"code": "FlangeNut", "label_ko": "플랜지너트", "label_en": "Flange nut", "terms": []})
        elif c.code == "Nut":
            keys = [k.model_copy(update={"tolerance": 0.1, "tolerance_type": "absolute"}) if k.prop == "nutHeight" else k
                    for k in c.key_properties]
            c = c.model_copy(update={"key_properties": keys})
        classes.append(c)
    return draft.model_copy(update={"classes": classes, "target_class": "FlangeNut"}).model_dump(mode="json")


def test_edited_rewrites_codes_target_and_check(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                draft: ProposalDraft, base: CompiledOntology,
                                                settings: Settings) -> None:
    """--edited면 검사를 다시 돌리고 edited·new_codes·target_class·check_result를 수정본 기준으로 쓴다(R2).
    그래서 sync 뒤 class_suggestion이 수정본의 목표를 권한다."""
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    edited = edited_nut(draft)
    result = apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin", edited=edited)
    assert result.new_codes == ("Class:FlangeNut", "Class:Nut", "Property:nutHeight")
    row = store.get(pid)
    assert row is not None and row.edited == edited and row.target_class == "FlangeNut"
    assert row.new_codes == result.new_codes and row.check_result is not None
    assert not [w for w in row.check_result["warnings"] if w["code"] == "tolerance_missing"]  # 허용 오차를 정했다
    classes = yaml.safe_load((src / "classes.yaml").read_text(encoding="utf-8"))["classes"]
    assert "FlangeNut" in classes and "HexNut" not in classes
    assert {"prop": "nutHeight", "blocking": False, "tolerance": 0.1, "tolerance_type": "absolute"} in (
        classes["Nut"]["key_properties"])
    synced = compiled(src, settings)
    suggestion = followup.class_suggestion({"status": "in_review"}, spec06_low_confidence(),
                                           [row.__class__(**{**row.__dict__, "status": "applied"})], synced)
    assert suggestion is not None and suggestion.class_code == "FlangeNut"


def test_edited_must_be_a_valid_draft(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                      draft: ProposalDraft, base: CompiledOntology, settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    env = make_env(src, store, base, settings)
    with pytest.raises(ApplyError, match="정규형"):
        apply_proposal(env, pid, decided_by="admin", edited={**edited_nut(draft), "unknown": 1})
    broken = edited_nut(draft)
    broken["classes"][0]["parent"] = "NoSuchParent"
    with pytest.raises(ApplyError, match="검사 오류"):
        apply_proposal(env, pid, decided_by="admin", edited=broken)
    assert_untouched(src, before)
    row = store.get(pid)
    assert row is not None and row.status == "draft" and row.edited is None
