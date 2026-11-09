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
from registry.ops_commands import PROPOSAL_MARK_SYNCED
from registry.proposals import followup
from registry.proposals.apply import (
    LOCK_MESSAGE, LOCK_NAME, OPERATOR_MAX_CHARS, TMP_SUFFIX, ApplyEnv, ApplyError, apply_proposal, build_plan,
    minor_bump, needed_files, proposal_lock, require_operator, revert_proposal,
)
from registry.proposals.draft import ProposalDraft, ProposalQuote, ProposedClass, ProposedConcept
from registry.proposals.digest import content_digest
from registry.proposals.records import ProposalStatus
from registry.stores.ops_repo import OntologyProposalRow, SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from tests.proposal_util import BASE_DIR as FIXTURE_DIR  # 제안 테스트의 기준(너트 없는 사본, tests/proposal_util)
from tests.proposal_util import (
    EXPECTED, PROPOSAL_ID, compiled, copy_source, nut_draft, snapshot_bytes, stage_proposal,
)

EOLS = ("lf", "crlf")
RLO, HANGUL_FILLER, ZWSP = chr(0x202E), chr(0x3164), chr(0x200B)  # 양방향 제어·한글 채움·제로폭 공백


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
             replace: Callable[[Path, Path], None] = os.replace,
             current_version: Callable[[], str] | None = None) -> ApplyEnv:
    """current_version은 기록 직전 Neo4j 현재 버전 재조회의 대역(기본: 시작할 때와 같다)."""
    return ApplyEnv(src_dir=src, store=store, history=FileOntologyHistory(FileOntologySource(FIXTURE_DIR)),
                    current=base, current_version=current_version or (lambda: base.version), settings=settings,
                    changed_files=dirty or Dirty(), replace=replace)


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
    # 파일은 줄바꿈으로 끝난다(U7 25 F1). 기존 바이트에 줄바꿈을 더하지 않고 거부한다
    "no_final_newline_yaml": (lambda src: (src / "classes.yaml").write_bytes(
        (src / "classes.yaml").read_bytes().rstrip(b"\n")), "줄바꿈으로 끝나지 않는다"),
    "no_final_newline_csv": (lambda src: (src / "vocab/terms.csv").write_bytes(
        (src / "vocab/terms.csv").read_bytes().rstrip(b"\n")), "줄바꿈으로 끝나지 않는다"),
    "no_final_newline_version": (lambda src: (src / "ontology.yaml").write_bytes(
        (src / "ontology.yaml").read_bytes().rstrip(b"\n")), "줄바꿈으로 끝나지 않는다"),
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


@pytest.mark.parametrize("rel", ["classes.yaml", "vocab/terms.csv", "ontology.yaml"])
@pytest.mark.parametrize("ending", [b"\n", b"\r\n"])
def test_file_without_trailing_newline_is_refused(draft: ProposalDraft, rel: str, ending: bytes) -> None:
    """형식 전제 '파일은 줄바꿈으로 끝난다'(U7 25 F1). 예전에는 줄바꿈을 하나 더했지만 기존 바이트를 바꾸지 않는 원칙대로 거부한다."""
    files = {r: (FIXTURE_DIR / r).read_bytes().replace(b"\n", ending) for r in needed_files(draft)}
    files[rel] = files[rel].removesuffix(ending)
    with pytest.raises(ApplyError, match=f"{rel}: 파일이 줄바꿈으로 끝나지 않는다"):
        build_plan(files, draft, PROPOSAL_ID, "0.3.0", "0.4.0")
    files[rel] = b""
    with pytest.raises(ApplyError, match="줄바꿈으로 끝나지 않는다"):  # 빈 파일도 같다
        build_plan(files, draft, PROPOSAL_ID, "0.3.0", "0.4.0")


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


FOREIGN_PROPERTY = b"  injected: {label: {ko: x}, datatype: string}\n"  # 다른 프로세스·사람이 끼워 넣은 줄(해시가 바뀐다)


def test_corrupted_write_is_caught_by_verification_and_restored(tmp_path: Path, store: SqlProposalStore,
                                                                ops: SqlOpsRepo, draft: ProposalDraft,
                                                                base: CompiledOntology, settings: Settings) -> None:
    """교체는 됐지만 내용이 계획과 다르면(다른 프로세스가 끼어든 경우 등) 검증 ①②가 잡는다. 원복은 이번에 쓴 바이트 그대로인
    파일만 하고, 남이 바꾼 파일은 그 바이트를 두고 목록으로 알린다(U7 db F2)."""
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    meddled: dict[str, bytes] = {}

    def corrupt(tmp: Path, path: Path) -> None:
        os.replace(tmp, path)
        if path.name == "properties.yaml":
            path.write_bytes(path.read_bytes() + FOREIGN_PROPERTY)
            meddled["properties.yaml"] = path.read_bytes()

    pid = staged(store, ops, draft, base)
    with pytest.raises(ApplyError, match=r"원복.*\['properties.yaml'\].*git으로 확인"):
        apply_proposal(make_env(src, store, base, settings, replace=corrupt), pid, decided_by="admin")
    assert snapshot_bytes(src) == {**before, **meddled}  # 남의 바이트는 그대로, 나머지는 원래 바이트
    assert not list(src.rglob(f"*{TMP_SUFFIX}"))
    assert store.get(pid).status == "draft"  # type: ignore[union-attr]


def test_change_between_write_and_record_keeps_foreign_bytes(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                             draft: ProposalDraft, base: CompiledOntology,
                                                             settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    """쓰기·검증이 끝난 뒤 기록 전에 다른 변경이 파일 하나에 끼어들면(해시 재확인 직전 주입) 기록하지 않는다. 그 파일은 남의
    바이트를 두고, 나머지 대상 파일만 원래 바이트로 되돌린다. 상태는 draft 그대로다(U7 db F2)."""
    from registry.proposals import apply as apply_mod

    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    original = apply_mod._hash_now

    def meddle(env: ApplyEnv) -> str | None:
        path = src / "properties.yaml"
        path.write_bytes(path.read_bytes() + FOREIGN_PROPERTY)
        return original(env)

    monkeypatch.setattr(apply_mod, "_hash_now", meddle)
    pid = staged(store, ops, draft, base)
    with pytest.raises(ApplyError, match=r"해시가 달라졌다.*\['properties.yaml'\].*git으로 확인"):
        apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin")
    after = snapshot_bytes(src)
    assert after["properties.yaml"].endswith(FOREIGN_PROPERTY)  # 남의 바이트(우리 조각 + 끼워 넣은 줄)
    assert {rel: data for rel, data in after.items() if rel != "properties.yaml"} == {
        rel: data for rel, data in before.items() if rel != "properties.yaml"}
    row = store.get(pid)
    assert row is not None and (row.status, row.decided_by) == ("draft", None)


def test_neo4j_moved_before_record_refuses_and_restores(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                        draft: ProposalDraft, base: CompiledOntology,
                                                        settings: Settings) -> None:
    """기록 직전에 Neo4j 현재 버전을 다시 읽어 시작할 때와 다르면(다른 작업 폴더에서 sync) 기록하지 않고 이번에 쓴 파일을
    되돌린다(U7 R2b)."""
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    reads: list[str] = []

    def moved() -> str:
        reads.append("0.4.0")
        return "0.4.0"

    with pytest.raises(ApplyError, match="Neo4j 현재 버전이 0.3.0에서 0.4.0로 바뀌었다"):
        apply_proposal(make_env(src, store, base, settings, current_version=moved), pid, decided_by="admin")
    assert reads == ["0.4.0"]  # 쓰기·해시 재확인 뒤 한 번
    assert_untouched(src, before)
    assert store.get(pid).status == "draft"  # type: ignore[union-attr]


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


def test_transition_lost_keeps_files_someone_else_changed(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                          draft: ProposalDraft, base: CompiledOntology,
                                                          settings: Settings) -> None:
    """전이에 졌을 때도 걷어 내는 것은 조각을 붙인 바이트 그대로인 파일뿐이다. 그사이 사람이 고친 파일은 둔다(U7 db F2)."""
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    edited: dict[str, bytes] = {}

    class Meddling(LosingStore):
        def transition(self, proposal_id: str, *, from_: set[ProposalStatus], to: ProposalStatus,
                       **fields: Any) -> bool:
            path = src / "classes.yaml"
            path.write_bytes(path.read_bytes() + "  # 사람이 고침\n".encode())
            edited["classes.yaml"] = path.read_bytes()
            return False  # 다른 프로세스에 졌다(상태는 draft 그대로)

    with pytest.raises(ApplyError, match=r"지금 상태 draft.*\['classes.yaml'\].*git으로 확인"):
        apply_proposal(make_env(src, Meddling(store), base, settings), pid, decided_by="admin")
    assert snapshot_bytes(src) == {**before, **edited}
    assert store.get(pid).status == "draft"  # type: ignore[union-attr]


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


def test_lock_is_removed_when_writing_its_content_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """잠금 파일을 만든 뒤 내용 쓰기가 실패해도 잠금 파일을 남기지 않는다(U7 R6)."""
    from registry.proposals import apply as apply_mod

    def broken(_fd: int, _data: bytes) -> int:
        raise OSError("디스크 가득(주입)")

    monkeypatch.setattr(apply_mod.os, "write", broken)
    with pytest.raises(OSError, match="주입"), proposal_lock(tmp_path):
        pytest.fail("잠금 안으로 들어오지 않는다")
    assert not (tmp_path / LOCK_NAME).exists()


@pytest.mark.parametrize("operator", [None, "", "   ", "a" * (OPERATOR_MAX_CHARS + 1), "kim\nlee", f"kim{RLO}lee",
                                      f"kim{HANGUL_FILLER}", f"kim{ZWSP}"])
def test_bad_approver_is_refused(tmp_path: Path, operator: str | None, store: SqlProposalStore, ops: SqlOpsRepo,
                                 draft: ProposalDraft, base: CompiledOntology, settings: Settings) -> None:
    """승인자는 공백 아닌 OPERATOR_MAX_CHARS자 이하이고, 출력 가능하며 보이지 않는 문자가 없어야 한다(U7 R4)."""
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    with pytest.raises(ApplyError, match="승인자"):
        apply_proposal(make_env(src, store, base, settings), pid, decided_by=operator)
    assert_untouched(src, before)
    assert RLO not in str(pytest.raises(ApplyError, require_operator, operator).value)  # 메시지는 이스케이프


def test_approver_rules() -> None:
    assert require_operator("  김검토 ") == "김검토"
    assert require_operator("a" * OPERATOR_MAX_CHARS) == "a" * OPERATOR_MAX_CHARS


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


def test_rerun_refused_when_changes_outside_target_files(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                         draft: ProposalDraft, base: CompiledOntology,
                                                         settings: Settings) -> None:
    """3(b)도 커밋하지 않은 변경이 이 제안의 대상 파일 안에만 있어야 한다(revert와 같은 조건, U7 25 A4)."""
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    dirty = Dirty()
    env = make_env(src, store, base, settings, dirty)
    first = apply_proposal(env, pid, decided_by="admin")
    assert store.transition(pid, from_={"approved"}, to="draft")
    (src / "units.csv").write_bytes((src / "units.csv").read_bytes() + b"# local\n")  # 해시는 그대로인 조각 밖 변경
    dirty.paths = {*first.files, "units.csv"}
    applied = snapshot_bytes(src)
    with pytest.raises(ApplyError, match=r"대상 파일 밖 \['units.csv'\]"):
        apply_proposal(env, pid, decided_by="admin")
    assert snapshot_bytes(src) == applied and store.get(pid).status == "draft"  # type: ignore[union-attr]


def test_rerun_without_edited_hints_to_pass_it_again(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                     draft: ProposalDraft, base: CompiledOntology,
                                                     settings: Settings) -> None:
    """--edited로 반영한 뒤 기록만 실패해 다시 실행할 때 --edited를 빠뜨리면 거부하고, 같은 수정본을 다시 넘기라고 안내한다
    (U7 25 사소). 같은 수정본을 넘기면 기록만 한다."""
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    dirty = Dirty()
    env = make_env(src, store, base, settings, dirty)
    edited = edited_nut(draft)
    first = apply_proposal(env, pid, decided_by="admin", edited=edited)
    dirty.paths = set(first.files)
    assert store.transition(pid, from_={"approved"}, to="draft", edited=None)  # 기록이 빠진 상태를 흉내 낸다
    with pytest.raises(ApplyError, match="--edited로 반영했다면 같은 수정본을 다시 넘긴다"):
        apply_proposal(env, pid, decided_by="admin")
    assert apply_proposal(env, pid, decided_by="admin", edited=edited).mode == "recorded"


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


@pytest.mark.parametrize("committed", [True, False], ids=["committed", "uncommitted"])
def test_approved_already_synced_hints_mark_synced(tmp_path: Path, committed: bool, store: SqlProposalStore,
                                                   ops: SqlOpsRepo, draft: ProposalDraft, base: CompiledOntology,
                                                   settings: Settings) -> None:
    """BUG-002: sync는 끝났는데 mark-synced를 하지 않은(예: --allow-dirty) approved를 다시 apply하면 '조각이 없다'나 일반 원본
    오류 대신 mark-synced를 안내한다. 커밋 여부와 상관없고, 아무것도 쓰지 않는다."""
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    applied = apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin")
    synced = compiled(src, settings)  # sync 뒤 Neo4j 현재(0.4.0, 이 제안의 코드가 있다)
    assert synced.version == "0.4.0"
    dirty = Dirty()
    dirty.paths = set() if committed else set(applied.files)
    before, row_before = snapshot_bytes(src), store.get(pid)
    with pytest.raises(ApplyError, match="mark-synced") as caught:
        apply_proposal(make_env(src, store, synced, settings, dirty), pid, decided_by="admin")
    assert PROPOSAL_MARK_SYNCED in str(caught.value) and "조각이 없다" not in str(caught.value)
    assert_untouched(src, before)
    assert store.get(pid) == row_before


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
    assert result.warnings == []  # git 대역이 아직 대상 파일을 변경으로 보여도 되돌린 파일은 '남은 변경'에 넣지 않는다(U7 db F1)
    row = store.get(pid)
    assert row is not None and (row.status, row.decided_by, row.decided_at, row.target_version) == (
        "draft", None, None, None)
    assert row.new_codes == applied.new_codes  # 새 코드·목표 클래스는 남는다
    assert not (src / LOCK_NAME).exists()
    dirty.paths = set()  # git이 보기에도 깨끗하다
    again = apply_proposal(env, pid, decided_by="admin")  # 되돌린 뒤 다시 반영할 수 있다
    assert again.mode == "applied" and snapshot_bytes(src) != original


@pytest.mark.parametrize("uncommitted", [set(), {"classes.yaml", "properties.yaml"}])
def test_revert_refused_when_already_committed(tmp_path: Path, uncommitted: set[str], store: SqlProposalStore,
                                               ops: SqlOpsRepo, draft: ProposalDraft, base: CompiledOntology,
                                               settings: Settings) -> None:
    """조각은 있는데 대상 파일(조각 파일과 ontology.yaml)이 모두 커밋하지 않은 변경은 아니면(이미 커밋했다) git revert로
    되돌리라고 안내하고 거부한다. 바이트는 그대로, 상태는 approved 그대로다(U7 db F1)."""
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    dirty = Dirty()
    env = make_env(src, store, base, settings, dirty)
    apply_proposal(env, pid, decided_by="admin")
    dirty.paths = set(uncommitted)
    applied = snapshot_bytes(src)
    with pytest.raises(ApplyError, match="git revert로 되돌린다"):
        revert_proposal(env, pid)
    assert snapshot_bytes(src) == applied
    row = store.get(pid)
    assert row is not None and (row.status, row.decided_by) == ("approved", "admin")


def test_revert_neo4j_moved_puts_fragment_back(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                               draft: ProposalDraft, base: CompiledOntology, settings: Settings) -> None:
    """revert도 기록 직전에 Neo4j 현재 버전을 다시 읽는다. 바뀌었으면 조각을 되살리고 approved로 둔다."""
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    dirty = Dirty()
    applied = apply_proposal(make_env(src, store, base, settings, dirty), pid, decided_by="admin")
    dirty.paths = set(applied.files)
    with_fragment = snapshot_bytes(src)
    with pytest.raises(ApplyError, match="Neo4j 현재 버전"):
        revert_proposal(make_env(src, store, base, settings, dirty, current_version=lambda: "0.4.0"), pid)
    assert snapshot_bytes(src) == with_fragment and store.get(pid).status == "approved"  # type: ignore[union-attr]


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


def _duplicated(draft: ProposalDraft, what: str) -> dict[str, Any]:
    data = draft.model_dump(mode="json")
    if what == "class":
        data["classes"].append({**data["classes"][1], "label_ko": "또 육각너트"})
    elif what == "property":
        data["properties"].append({**data["properties"][0], "label_ko": "또 높이"})
    elif what == "concept":
        data["concepts"] = [dict(SUS410), {**SUS410, "pref_label": "또"}]
    elif what == "constraint":
        data["constraints"].append({**data["constraints"][0], "required": True})
    else:  # 같은 클래스의 표기가 normalize_term 기준으로 겹친다
        data["classes"][1]["terms"] = ["6각너트", "6각 너트"]
    return data


@pytest.mark.parametrize("what", ["class", "property", "concept", "constraint", "terms"])
def test_edited_with_overlaps_is_not_canonical(tmp_path: Path, what: str, store: SqlProposalStore, ops: SqlOpsRepo,
                                               draft: ProposalDraft, base: CompiledOntology,
                                               settings: Settings) -> None:
    """--edited 정규형 검증은 겹침을 거부한다: 클래스 code, 속성 key, 개념 code, (class_code, prop), 클래스별 표기(U7 25 A1)."""
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    with pytest.raises(ApplyError, match=r"정규형\(ProposalDraft\)이 아니다: 겹치는 항목"):
        apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin", edited=_duplicated(draft, what))
    assert_untouched(src, before)
    assert store.get(pid).status == "draft"  # type: ignore[union-attr]


@pytest.mark.parametrize("field", ["label_ko", "definition", "terms"])
def test_edited_text_with_surrounding_spaces_is_rejected(tmp_path: Path, field: str, store: SqlProposalStore,
                                                         ops: SqlOpsRepo, draft: ProposalDraft, base: CompiledOntology,
                                                         settings: Settings) -> None:
    """--edited 문장의 앞뒤 공백은 말없이 고치지 않고 제안 검사 text_rejected로 거부한다(U7 25 A2)."""
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    edited = draft.model_dump(mode="json")
    hex_nut = edited["classes"][1]
    if field == "terms":
        hex_nut["terms"] = [" 6각너트"]
    else:
        hex_nut[field] = hex_nut[field] + " "
    with pytest.raises(ApplyError, match="text_rejected Class:HexNut: .*앞뒤에 공백이 있다"):
        apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin", edited=edited)
    assert_untouched(src, before)


# ---------------------------------------------------------------- concepts.csv(U7 25 A3)

# 기존 체계에 개념 하나. pref_label에 쉼표가 있어 CSV 인용이 필요하다
SUS410: dict[str, Any] = {"scheme": "material", "code": "SUS410", "pref_label": "SUS410, 마르텐사이트계",
                          "broader": "Stainless", "quote": {"block_id": "b6", "quote": "재질 SUS410"}}


@pytest.mark.parametrize("eol", EOLS)
def test_concept_row_bytes(tmp_path: Path, eol: str, store: SqlProposalStore, ops: SqlOpsRepo, draft: ProposalDraft,
                           base: CompiledOntology, settings: Settings) -> None:
    """개념 1개를 더한 제안: concepts.csv에는 옛 바이트 뒤에 정해진 열 순서의 행 하나만 붙는다(인용·줄 끝 보존)."""
    src = copy_source(tmp_path / "ontology", crlf=eol == "crlf")
    before = snapshot_bytes(src)
    with_concept = draft.model_copy(update={"concepts": [ProposedConcept(
        **{**SUS410, "quote": ProposalQuote(**SUS410["quote"])})]})
    pid = staged(store, ops, with_concept, base)
    result = apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin")
    newline = b"\r\n" if eol == "crlf" else b"\n"
    row = 'material,SUS410,"SUS410, 마르텐사이트계",Stainless,true,false'.encode()
    assert (src / "vocab/concepts.csv").read_bytes() == before["vocab/concepts.csv"] + row + newline
    assert "vocab/concepts.csv" in result.files and "Concept:SUS410" in result.new_codes
    concept = compiled(src, settings).concepts["SUS410"]
    assert (concept.pref_label, concept.broader, concept.selectable, concept.is_none) == (
        "SUS410, 마르텐사이트계", "Stainless", True, False)


# ---------------------------------------------------------------- 웹 판단과 apply(CR-010 J2·J5·J11)


def web_decide(store: SqlProposalStore, pid: str, decision: str = "accept", expected: str = "draft",
               comment: str = "") -> None:
    record = store.get(pid)
    assert record is not None
    assert store.decide(pid, decision=decision, expected=expected, reviewer="웹검토",  # type: ignore[arg-type]
                        comment=comment, expected_digest=content_digest(record), basis_version="0.3.0") is not None


def test_accepted_is_applied_and_reports_the_web_decision(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                         draft: ProposalDraft, base: CompiledOntology,
                                                         settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    web_decide(store, pid, comment="좋음")
    result = apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin")
    assert result.mode == "applied" and result.web_warnings == []
    assert result.web_decision is not None and (result.web_decision.decision, result.web_decision.reviewer) == (
        "accept", "웹검토")
    row = store.get(pid)
    assert row is not None and (row.status, row.decided_by) == ("approved", "admin")


def test_draft_without_web_decision_is_still_applied(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                     draft: ProposalDraft, base: CompiledOntology,
                                                     settings: Settings) -> None:
    """웹 판단은 반영 게이트가 아니다(J5)."""
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    result = apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin")
    assert result.mode == "applied" and result.web_decision is None and result.web_warnings == []


def test_declined_is_refused_before_writing(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                            draft: ProposalDraft, base: CompiledOntology, settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    web_decide(store, pid, "decline", comment="중복")
    with pytest.raises(ApplyError, match="declined"):
        apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin")
    assert_untouched(src, before)
    assert store.get(pid).status == "declined"  # type: ignore[union-attr]


def test_accepted_with_changed_content_or_edited_warns_and_continues(tmp_path: Path, store: SqlProposalStore,
                                                                    ops: SqlOpsRepo, draft: ProposalDraft,
                                                                    base: CompiledOntology,
                                                                    settings: Settings) -> None:
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    web_decide(store, pid)
    with ops.write_session() as s:  # 판단 뒤 검사 결과가 바뀌었다(지문이 달라진다)
        row = s.get(OntologyProposalRow, pid)
        assert row is not None
        row.check_result = {"errors": [], "warnings": [], "impacts": ["바뀜"]}
    result = apply_proposal(make_env(src, store, base, settings), pid, decided_by="admin", edited=edited_nut(draft))
    assert result.mode == "applied"
    assert [w.split("(")[0] for w in result.web_warnings] == [
        "웹 등록 승인", "웹 등록 승인"] and "지문" in result.web_warnings[0] and "--edited" in result.web_warnings[1]
    assert store.get(pid).status == "approved"  # type: ignore[union-attr]


def test_web_decline_after_the_write_restores_files(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                    draft: ProposalDraft, base: CompiledOntology,
                                                    settings: Settings) -> None:
    """apply가 파일을 쓴 뒤 웹이 accepted → declined로 바꾸면 마지막 전이가 실패하고 조각을 걷어 낸다(J11, E38)."""
    src = copy_source(tmp_path / "ontology")
    before = snapshot_bytes(src)
    pid = staged(store, ops, draft, base)
    web_decide(store, pid)

    class WebDeclines(LosingStore):
        def transition(self, proposal_id: str, *, from_: set[ProposalStatus], to: ProposalStatus,
                       **fields: Any) -> bool:
            if to == "approved":
                web_decide(self.store, proposal_id, "decline", "accepted", comment="다시 보자")
            return self.store.transition(proposal_id, from_=from_, to=to, **fields)

    with pytest.raises(ApplyError, match=r"draft·accepted → approved.*declined"):
        apply_proposal(make_env(src, WebDeclines(store), base, settings), pid, decided_by="admin")
    assert_untouched(src, before)
    assert store.get(pid).status == "declined"  # type: ignore[union-attr]


def test_aba_during_apply_succeeds_and_keeps_every_decision(tmp_path: Path, store: SqlProposalStore, ops: SqlOpsRepo,
                                                            draft: ProposalDraft, base: CompiledOntology,
                                                            settings: Settings) -> None:
    """apply 도중 accepted → declined → accepted(ABA)면 apply는 성공하고 판단 행 셋이 과정을 남긴다(J11, 25 S5)."""
    src = copy_source(tmp_path / "ontology")
    pid = staged(store, ops, draft, base)
    web_decide(store, pid)

    class Aba(LosingStore):
        def transition(self, proposal_id: str, *, from_: set[ProposalStatus], to: ProposalStatus,
                       **fields: Any) -> bool:
            if to == "approved":
                web_decide(self.store, proposal_id, "decline", "accepted", comment="잠깐")
                web_decide(self.store, proposal_id, "accept", "declined")
            return self.store.transition(proposal_id, from_=from_, to=to, **fields)

    assert apply_proposal(make_env(src, Aba(store), base, settings), pid, decided_by="admin").mode == "applied"
    assert store.get(pid).status == "approved"  # type: ignore[union-attr]
    assert [d.seq for d in store.decisions(pid, 10)] == [3, 2, 1]
