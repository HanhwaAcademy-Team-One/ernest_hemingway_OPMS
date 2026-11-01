"""원본 보관 키 채우기(registry migrate sources, CR-006 H39). 임시 SQLite 운영 DB와 tmp_path 보관소로 본다."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from registry import cli, ops_commands
from registry.config import Settings
from registry.ids import new_ulid
from registry.sources.local import LocalSourceStore
from registry.sources.store import doc_key
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.source_migration import SourceMigration, migrate_sources


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


@pytest.fixture
def store(tmp_path: Path) -> LocalSourceStore:
    return LocalSourceStore(tmp_path / "uploads")


def add_doc(ops: SqlOpsRepo, path: str, data: bytes, *, doc_id: str | None = None) -> str:
    doc_id = doc_id or new_ulid()
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename=Path(path).name, path=path,
                       sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data), supplier=None)
    return doc_id


def key_of(ops: SqlOpsRepo, doc_id: str) -> str | None:
    doc = ops.get_source_doc(doc_id)
    assert doc is not None
    return doc["storage_key"]


@pytest.fixture
def mixed(ops: SqlOpsRepo, store: LocalSourceStore, tmp_path: Path) -> dict[str, str]:
    """keyed(보관소 위치에 이미 있음)·copied(다른 위치)·missing·changed·unsupported 하나씩과 이미 키가 있는 행."""
    in_store = new_ulid()
    store.put(doc_key(in_store, "md"), b"# in store\n")
    outside = tmp_path / "cli" / "spec.txt"
    outside.parent.mkdir()
    outside.write_bytes(b"spec\n")
    changed = tmp_path / "cli" / "changed.md"
    changed.write_bytes(b"now\n")
    done = new_ulid()
    stored = store.put(doc_key(done, "md"), b"done")
    ops.add_source_doc(doc_id=done, doc_no=ops.next_display_no("doc"), filename="d.md", path="d.md",
                       sha256=stored.sha256, size_bytes=stored.size_bytes, supplier=None, storage_key=stored.key)
    return {
        "keyed": add_doc(ops, str(store.local_path(doc_key(in_store, "md"))), b"# in store\n", doc_id=in_store),
        "copied": add_doc(ops, str(outside), b"spec\n"),
        "missing": add_doc(ops, str(tmp_path / "gone.md"), b"gone"),
        "changed": add_doc(ops, str(changed), b"before\n"),
        "unsupported": add_doc(ops, str(tmp_path / "x.pdf"), b"%PDF"),
        "done": done,
    }


def ids(report: SourceMigration, group: str) -> list[str]:
    return [row["doc_id"] for row in report.as_dict()[group]]


def test_dry_run_classifies_and_writes_nothing(ops: SqlOpsRepo, store: LocalSourceStore,
                                               mixed: dict[str, str]) -> None:
    before = sorted(store.keys())
    report = migrate_sources(ops, store, apply=False)
    for group in ("keyed", "copied", "missing", "changed", "unsupported"):
        assert ids(report, group) == [mixed[group]], group
    assert report.skipped == [] and not report.applied
    assert sorted(store.keys()) == before
    assert all(key_of(ops, mixed[g]) is None for g in ("keyed", "copied", "missing", "changed", "unsupported"))
    assert report.lines()[0].startswith("dry run(쓰지 않음): 원본 보관 키를 채울 문서 2건(키만 1건, 복사 1건)")


def test_apply_keys_and_copies_then_is_idempotent(ops: SqlOpsRepo, store: LocalSourceStore,
                                                  mixed: dict[str, str]) -> None:
    paths = {g: ops.get_source_doc(mixed[g])["path"] for g in mixed}  # type: ignore[index]
    report = migrate_sources(ops, store, apply=True)
    assert ids(report, "keyed") == [mixed["keyed"]] and ids(report, "copied") == [mixed["copied"]]
    assert key_of(ops, mixed["keyed"]) == doc_key(mixed["keyed"], "md")
    copied_key = doc_key(mixed["copied"], "txt")
    assert key_of(ops, mixed["copied"]) == copied_key and store.local_path(copied_key).read_bytes() == b"spec\n"
    assert all(key_of(ops, mixed[g]) is None for g in ("missing", "changed", "unsupported"))  # 보고만
    assert {g: ops.get_source_doc(mixed[g])["path"] for g in mixed} == paths  # type: ignore[index]  # path 그대로
    again = migrate_sources(ops, store, apply=True)
    assert again.keyed == [] and again.copied == []  # 다시 돌리면 대상 없음
    assert ids(again, "missing") == [mixed["missing"]]


def test_relative_path_is_found_under_the_project_root(ops: SqlOpsRepo, store: LocalSourceStore,
                                                       tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "project"
    (root / "data" / "specs").mkdir(parents=True)
    (root / "data" / "specs" / "a.md").write_bytes(b"# a\n")
    monkeypatch.chdir(tmp_path)  # 그대로(현재 폴더 기준)는 없고 프로젝트 루트 기준에만 있다
    doc_id = add_doc(ops, "data/specs/a.md", b"# a\n")
    report = migrate_sources(ops, store, apply=True, project_root=root)
    assert ids(report, "copied") == [doc_id] and store.local_path(doc_key(doc_id, "md")).read_bytes() == b"# a\n"


def test_store_file_with_other_content_is_reported_not_overwritten(ops: SqlOpsRepo, store: LocalSourceStore,
                                                                   tmp_path: Path) -> None:
    doc_id = new_ulid()
    store.put(doc_key(doc_id, "md"), b"other")
    source = tmp_path / "a.md"
    source.write_bytes(b"mine")
    add_doc(ops, str(source), b"mine", doc_id=doc_id)
    report = migrate_sources(ops, store, apply=True)
    assert ids(report, "changed") == [doc_id] and key_of(ops, doc_id) is None
    assert store.local_path(doc_key(doc_id, "md")).read_bytes() == b"other"


def test_row_filled_by_another_run_meanwhile_is_skipped(ops: SqlOpsRepo, store: LocalSourceStore,
                                                        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "a.md"
    source.write_bytes(b"a")
    doc_id = add_doc(ops, str(source), b"a")
    real = ops.set_storage_key

    def raced(target: str, key: str) -> bool:
        assert real(target, key)  # 다른 실행이 먼저 채운다
        return real(target, key)  # 조건부라 두 번째는 False

    monkeypatch.setattr(ops, "set_storage_key", raced)
    report = migrate_sources(ops, store, apply=True)
    assert ids(report, "skipped") == [doc_id] and report.copied == []
    assert key_of(ops, doc_id) == doc_key(doc_id, "md")


def test_file_changed_after_planning_is_not_stored(ops: SqlOpsRepo, store: LocalSourceStore, tmp_path: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    from registry.stores import source_migration

    source = tmp_path / "a.md"
    source.write_bytes(b"a")
    doc_id = add_doc(ops, str(source), b"a")
    real_plan = source_migration.plan_row

    def plan_then_edit(*args: object, **kwargs: object) -> source_migration.SourcePlan:
        plan = real_plan(*args, **kwargs)  # type: ignore[arg-type]
        source.write_bytes(b"edited")
        return plan

    monkeypatch.setattr(source_migration, "plan_row", plan_then_edit)
    report = migrate_sources(ops, store, apply=True)
    assert ids(report, "changed") == [doc_id] and list(store.keys()) == [] and key_of(ops, doc_id) is None


@pytest.mark.parametrize(("args", "hint"), [
    ([], "쓰려면 --apply. 순서: " + ops_commands.MIGRATE_ORDER),
    (["--apply"], f"다음: `{ops_commands.RECONCILE}`"),
])
def test_cli_migrate_sources(monkeypatch: pytest.MonkeyPatch, settings: Settings, tmp_path: Path,
                             args: list[str], hint: str) -> None:
    url = f"sqlite:///{(tmp_path / 'cli-ops.sqlite').as_posix()}"
    seeded = SqlOpsRepo(url)
    source = tmp_path / "old.md"
    source.write_bytes(b"# old\n")
    doc_id = add_doc(seeded, str(source), b"# old\n")
    seeded.close()
    uploads = tmp_path / "uploads"
    monkeypatch.setattr(cli, "get_settings", lambda: settings.model_copy(
        update={"DATABASE_URL": url, "SOURCE_STORE_DIR": str(uploads)}))
    result = CliRunner().invoke(cli.app, ["migrate", "sources", *args])
    assert result.exit_code == 0, result.output
    assert "복사 doc-" in result.stdout and doc_id in result.stdout and hint in result.stdout
    check = SqlOpsRepo(url)
    try:
        assert key_of(check, doc_id) == (doc_key(doc_id, "md") if args else None)
    finally:
        check.close()
    assert (uploads / f"{doc_id}.md").exists() is bool(args)


def test_cli_migrate_sources_refuses_a_bad_store_dir(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings.model_copy(update={"SOURCE_STORE_DIR": "."}))
    result = CliRunner().invoke(cli.app, ["migrate", "sources"])
    assert result.exit_code != 0 and isinstance(result.exception, ValueError)


def test_migrate_sources_is_in_the_order_before_reconcile() -> None:
    order = ops_commands.MIGRATE_ORDER.split(" → ")
    assert order.index(ops_commands.MIGRATE_SOURCES) == order.index(ops_commands.MIGRATE_REVIEW_QUEUE) + 1
    assert order[-1] == ops_commands.RECONCILE
    assert ops_commands.MIGRATE_SOURCES.split()[2] in {c.name for c in cli.migrate_app.registered_commands}
