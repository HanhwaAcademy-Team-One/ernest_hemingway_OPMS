"""원본 보관소(CR-006 H1·H2·H5·H6, 후속 결정의 os.link 대체 경로). 파일 시스템은 tmp_path만 쓴다."""

from __future__ import annotations

import errno
import hashlib
import os
from pathlib import Path

import pytest

from registry.ids import new_ulid
from registry.sources import local as local_module
from registry.sources.local import LocalSourceStore, link_unsupported
from registry.sources.store import (
    DOC_EXTENSIONS, InvalidSourceKey, SourceKeyConflict, SourceMissing, archive_key, doc_key, ext_of_key, sha256_stream,
)
from registry.uploads.policy import ALLOWED_EXTENSIONS


@pytest.fixture
def store(tmp_path: Path) -> LocalSourceStore:
    return LocalSourceStore(tmp_path / "sources")


def test_doc_extensions_match_upload_policy() -> None:
    assert DOC_EXTENSIONS == ALLOWED_EXTENSIONS


def test_csv_originals_get_a_key_and_are_listed(store: LocalSourceStore) -> None:
    """KEY_PATTERN이 csv를 빠뜨리면 doc_key가 InvalidSourceKey라 모든 csv 업로드가 보관 단계에서 실패한다(CR-012 4.4절)."""
    key = doc_key(new_ulid(), "CSV")
    assert key.endswith(".csv") and ext_of_key(key) == "csv"
    store.put(key, "품명,규격\n".encode())
    assert list(store.keys()) == [key]
    assert "csv" in DOC_EXTENSIONS


def test_pdf_originals_get_a_key(store: LocalSourceStore) -> None:
    key = doc_key(new_ulid(), "PDF")
    store.put(key, b"%PDF-1.7")
    assert key.endswith(".pdf") and ext_of_key(key) == "pdf" and list(store.keys()) == [key]


def test_constructor_does_not_create_the_folder(tmp_path: Path) -> None:
    LocalSourceStore(tmp_path / "nested" / "sources")
    assert not (tmp_path / "nested").exists()


def test_put_open_stat_keys_round_trip(store: LocalSourceStore) -> None:
    key, zkey = doc_key(new_ulid(), "MD"), archive_key(new_ulid())
    stored = store.put(key, b"# spec\n")
    assert key.endswith(".md") and stored.key == key
    assert (stored.sha256, stored.size_bytes) == (hashlib.sha256(b"# spec\n").hexdigest(), 7)
    store.put(zkey, b"PK\x05\x06" + b"\x00" * 18)
    with store.open(key) as fh:
        assert fh.read() == b"# spec\n"
    assert store.stat(key) == 7 and store.stat(zkey) == 22
    assert list(store.keys()) == [key, zkey]
    assert ext_of_key(key) == "md" and ext_of_key(zkey) == "zip"


def test_same_content_again_is_idempotent_and_does_not_rewrite(store: LocalSourceStore) -> None:
    key = doc_key(new_ulid(), "txt")
    first = store.put(key, b"abc")
    path = store.local_path(key)
    before = path.stat().st_mtime_ns
    os.utime(path, ns=(before - 10_000_000_000, before - 10_000_000_000))  # 다시 쓰면 바뀌는 것이 보이게 시각을 당긴다
    pinned = path.stat().st_mtime_ns
    assert store.put(key, b"abc") == first
    assert path.stat().st_mtime_ns == pinned


def test_different_content_is_a_conflict_and_keeps_the_original(store: LocalSourceStore) -> None:
    key = doc_key(new_ulid(), "txt")
    store.put(key, b"abc")
    with pytest.raises(SourceKeyConflict):
        store.put(key, b"xyz")
    assert store.local_path(key).read_bytes() == b"abc"


def test_preexisting_final_goes_through_link_file_exists_path(store: LocalSourceStore) -> None:
    key = doc_key(new_ulid(), "md")
    path = store.local_path(key)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"same")
    assert store.put(key, b"same").size_bytes == 4
    with pytest.raises(SourceKeyConflict):
        store.put(key, b"other")
    assert sorted(p.name for p in path.parent.iterdir()) == [path.name]  # 임시 파일이 남지 않는다


def _unsupported_link(src: object, dst: object) -> None:
    err = OSError(errno.EXDEV, "hard links are not supported")
    raise err


def test_link_unsupported_falls_back_to_exclusive_create_and_is_remembered(
        store: LocalSourceStore, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def no_link(src: object, dst: object) -> None:
        calls.append(1)
        _unsupported_link(src, dst)

    monkeypatch.setattr(local_module.os, "link", no_link)
    key = doc_key(new_ulid(), "txt")
    assert store.put(key, b"abc").size_bytes == 3
    assert store.local_path(key).read_bytes() == b"abc"
    assert store.put(doc_key(new_ulid(), "txt"), b"def").size_bytes == 3
    assert calls == [1]  # 지원 여부는 보관소마다 한 번 확인해 기억한다
    assert store.put(key, b"abc").key == key  # 배타 생성 경로의 멱등
    with pytest.raises(SourceKeyConflict):
        store.put(key, b"zzz")
    assert sorted(p.name for p in store.local_path(key).parent.iterdir()) == sorted(store.keys())


def test_other_link_errors_fail_without_fallback(store: LocalSourceStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """백신(PermissionError)·디스크 가득(ENOSPC)은 대체 경로로 가지 않고 그대로 실패한다. 키 이름의 파일도 임시 파일도 남지 않는다."""
    for exc in (PermissionError(errno.EACCES, "denied"), OSError(errno.ENOSPC, "no space")):
        def failing(src: object, dst: object, exc: OSError = exc) -> None:
            raise exc

        monkeypatch.setattr(local_module.os, "link", failing)
        key = doc_key(new_ulid(), "txt")
        with pytest.raises(OSError):
            store.put(key, b"abc")
        assert store.stat(key) is None
        assert store._link_supported is None  # 지원 여부를 정하지 않았다
    assert [p for p in store.root.iterdir()] == []


def test_link_unsupported_errnos() -> None:
    assert link_unsupported(OSError(errno.EXDEV, "x")) and link_unsupported(OSError(errno.EPERM, "x"))
    assert not link_unsupported(PermissionError(errno.EACCES, "x"))
    assert not link_unsupported(OSError(errno.ENOSPC, "x"))
    if os.name == "nt":
        for winerror, expected in ((1, True), (50, True), (5, False), (32, False)):
            assert link_unsupported(OSError(None, "x", None, winerror)) is expected


def test_exclusive_write_failure_removes_the_key_file(store: LocalSourceStore, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_module.os, "link", _unsupported_link)
    store.put(doc_key(new_ulid(), "md"), b"first")  # 링크 미지원을 기억시킨다(다음 put은 바로 배타 생성)
    assert store._link_supported is False

    def broken_fsync(fd: int) -> None:
        raise OSError(errno.EIO, "disk error")

    key = doc_key(new_ulid(), "md")
    monkeypatch.setattr(local_module.os, "fsync", broken_fsync)
    with pytest.raises(OSError):
        store.put(key, b"abc")
    assert store.stat(key) is None  # 반쪽 파일이 키 이름으로 남지 않는다


def test_failure_while_writing_temp_leaves_no_temp_file(store: LocalSourceStore,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_fsync(fd: int) -> None:
        raise OSError(errno.EIO, "disk error")

    monkeypatch.setattr(local_module.os, "fsync", broken_fsync)
    key = doc_key(new_ulid(), "md")
    with pytest.raises(OSError):
        store.put(key, b"abc")
    assert list(store.root.iterdir()) == []


@pytest.mark.parametrize("key", [
    "../x.md", "/abs.md", "C:x.md", "a\\b.md", "01arz3ndektsv4rrffq69g5fav.md", f"{'0' * 26}.docx",
    f"{'0' * 26}.md\n", f"archives/{'0' * 26}.md", f"other/{'0' * 26}.zip", f"{'0' * 26}.zip", "",
    f"archives/../{'0' * 26}.md",
])
def test_invalid_keys_are_rejected(store: LocalSourceStore, key: str) -> None:
    for call in (lambda: store.put(key, b"x"), lambda: store.open(key), lambda: store.stat(key),
                 lambda: store.local_path(key)):
        with pytest.raises(InvalidSourceKey):
            call()


def test_missing_key(store: LocalSourceStore) -> None:
    key = doc_key(new_ulid(), "md")
    with pytest.raises(SourceMissing):
        store.open(key)
    assert store.stat(key) is None


def test_keys_skip_temp_files_other_names_and_deeper_levels(store: LocalSourceStore) -> None:
    key = doc_key(new_ulid(), "md")
    store.put(key, b"x")
    root = store.root
    (root / f"{key}.tmp-{new_ulid()}").write_bytes(b"half")
    (root / "notes.txt").write_bytes(b"x")
    (root / "archives" / "deep").mkdir(parents=True)
    (root / "archives" / "deep" / f"{new_ulid()}.zip").write_bytes(b"x")
    (root / "sub").mkdir()
    (root / "sub" / f"{new_ulid()}.md").write_bytes(b"x")
    (root / f"{new_ulid()}.md").mkdir()  # 키 이름의 폴더는 파일이 아니다
    assert list(store.keys()) == [key]


def test_keys_of_a_missing_root_is_empty(tmp_path: Path) -> None:
    assert list(LocalSourceStore(tmp_path / "none").keys()) == []


def test_local_path_is_under_the_root_and_absolute(tmp_path: Path) -> None:
    store = LocalSourceStore(tmp_path)
    key = doc_key(new_ulid(), "xlsx")
    path = store.local_path(key)
    assert path.is_absolute() and path.parent == tmp_path.resolve() and path.name == key
    assert store.local_path(archive_key(new_ulid())).parent == tmp_path.resolve() / "archives"


def test_sha256_stream(tmp_path: Path) -> None:
    data = os.urandom(200_000)
    path = tmp_path / "blob"
    path.write_bytes(data)
    with path.open("rb") as fh:
        assert sha256_stream(fh) == (hashlib.sha256(data).hexdigest(), len(data))


def test_temp_cleanup_failure_after_link_does_not_fail_put(store: LocalSourceStore,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """후속 R1: os.link 성공 뒤 임시 파일을 지우지 못해도(WinError 32 등) put은 성공하고, 남은 파일은 leftovers()가 보고한다."""
    real_unlink = Path.unlink

    def locked(self: Path, missing_ok: bool = False) -> None:
        if local_module.TEMP_SUFFIX in self.name:
            raise PermissionError(errno.EACCES, "다른 프로세스가 파일을 사용 중")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", locked)
    key = doc_key(new_ulid(), "md")
    stored = store.put(key, b"abc")
    assert stored.size_bytes == 3 and store.local_path(key).read_bytes() == b"abc"
    assert list(store.keys()) == [key]  # 임시 파일은 키로 나오지 않는다
    [left] = store.leftovers()
    assert left.name.startswith(f"{key}{local_module.TEMP_SUFFIX}") and left.size_bytes == 3
    assert left.modified_at.endswith("+00:00")


def test_temp_cleanup_failure_does_not_hide_the_original_error(store: LocalSourceStore,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_fsync(fd: int) -> None:
        raise OSError(errno.EIO, "disk error")

    def locked(self: Path, missing_ok: bool = False) -> None:
        raise PermissionError(errno.EACCES, "잠김")

    monkeypatch.setattr(local_module.os, "fsync", broken_fsync)
    monkeypatch.setattr(Path, "unlink", locked)
    with pytest.raises(OSError) as info:
        store.put(doc_key(new_ulid(), "md"), b"abc")
    assert info.value.errno == errno.EIO


def test_leftovers_list_only_temp_names_in_the_two_folders(store: LocalSourceStore) -> None:
    key, zkey = doc_key(new_ulid(), "txt"), archive_key(new_ulid())
    store.put(key, b"x")
    (store.root / f"{key}{local_module.TEMP_SUFFIX}{new_ulid()}").write_bytes(b"half")
    (store.root / "archives").mkdir(exist_ok=True)
    (store.root / f"{zkey}{local_module.TEMP_SUFFIX}{new_ulid()}").write_bytes(b"zz")
    (store.root / f"{key}{local_module.TEMP_SUFFIX}not-a-ulid").write_bytes(b"?")
    (store.root / "notes.tmp-x").write_bytes(b"?")
    deeper = store.root / "archives" / "deep"
    deeper.mkdir()
    (deeper / f"{key}{local_module.TEMP_SUFFIX}{new_ulid()}").write_bytes(b"?")
    names = [item.name for item in store.leftovers()]
    assert len(names) == 2 and names == sorted(names)
    assert any(n.startswith(f"{key}.tmp-") for n in names) and any(n.startswith(f"{zkey}.tmp-") for n in names)
    assert list(store.keys()) == [key]


def test_leftovers_of_a_missing_root_is_empty(tmp_path: Path) -> None:
    assert LocalSourceStore(tmp_path / "none").leftovers() == []
