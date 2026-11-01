"""보관소 첫 쓰기의 경로 확인 순서(CR-008 U5 부하 확인에서 찾은 결함). 파일 시스템은 tmp_path만 쓴다.

Windows의 Path.resolve()(ntpath.realpath, 비엄격)는 경로를 살피는 사이 다른 스레드가 상위 폴더를 만들면 '\\\\?\\' 접두어가 붙은
값을 돌려줄 수 있다. 그래서 put은 키 형식을 확인한 뒤 키의 폴더를 먼저 만들고 나서 루트 안인지 확인한다. 스레드 경합 자체는
tests/load(동시 A-01)가 보고, 여기서는 순서를 결정적으로 고정한다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from registry.ids import new_ulid
from registry.sources.local import BACKSLASH, LONG_PREFIX, UNC_LONG_PREFIX, LocalSourceStore, is_within, plain_path
from registry.sources.store import InvalidSourceKey, SourceMissing, archive_key, doc_key


@pytest.mark.parametrize("make_key", [lambda: doc_key(new_ulid(), "md"), lambda: archive_key(new_ulid())])
def test_put_creates_the_key_folder_before_checking_the_path(tmp_path: Path, make_key: object,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    store = LocalSourceStore(tmp_path / "sources")
    key = make_key()  # type: ignore[operator]
    seen: list[bool] = []
    original = store._path

    def spy(k: str) -> Path:
        seen.append(store.root.joinpath(*k.split("/")).parent.is_dir())
        return original(k)

    monkeypatch.setattr(store, "_path", spy)
    stored = store.put(key, b"data")
    assert stored.key == key and seen and all(seen)


def test_put_with_bad_key_creates_no_folder(tmp_path: Path) -> None:
    store = LocalSourceStore(tmp_path / "sources")
    with pytest.raises(InvalidSourceKey):
        store.put("../outside.md", b"data")
    assert not store.root.exists()


def _prefixing_resolve(monkeypatch: pytest.MonkeyPatch, marker: str, prefix: str) -> None:
    """경합을 결정적으로 흉내 낸다: marker가 든 경로의 resolve() 결과에만 Windows 확장 경로 접두어를 붙인다."""
    real = Path.resolve

    def resolve(self: Path, strict: bool = False) -> Path:
        found = real(self, strict=strict)
        return Path(prefix + str(found)) if marker in str(found) else found

    monkeypatch.setattr(Path, "resolve", resolve)


@pytest.mark.parametrize("marker", ["key", "root"])
def test_reads_before_the_first_write_are_missing_not_invalid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              marker: str) -> None:
    """후속: 보관 폴더가 아직 없을 때 읽기가 첫 쓰기와 겹치면 resolve()가 루트와 키 경로에 다른 꼴(접두어 유무)을 줄 수 있다.
    그때도 InvalidSourceKey가 아니라 '없음'(SourceMissing·None)이어야 한다."""
    store = LocalSourceStore(tmp_path / "sources")
    key = doc_key(new_ulid(), "md")
    _prefixing_resolve(monkeypatch, key if marker == "key" else "sources", LONG_PREFIX)
    path = store.local_path(key)
    assert path.name == key and not str(path).startswith(LONG_PREFIX)
    with pytest.raises(SourceMissing):
        store.open(key)
    assert store.stat(key) is None


def test_prefixed_paths_still_refuse_keys_outside_the_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = LocalSourceStore(tmp_path / "sources")
    key = doc_key(new_ulid(), "md")
    real = Path.resolve
    outside = tmp_path / "elsewhere" / key

    def resolve(self: Path, strict: bool = False) -> Path:  # 키 경로가 루트 밖(링크 등)으로 풀린다
        return Path(LONG_PREFIX + str(outside)) if key in str(self) else real(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", resolve)
    with pytest.raises(InvalidSourceKey):
        store.local_path(key)


def test_plain_path_and_is_within() -> None:
    root = Path("/srv/sources")
    assert plain_path(Path(LONG_PREFIX + str(root))) == root
    assert plain_path(Path(UNC_LONG_PREFIX + "host" + BACKSLASH + "share")) == Path(BACKSLASH * 2 + "host" + BACKSLASH
                                                                                     + "share")
    assert plain_path(root) == root
    assert is_within(root / "a.md", root) and is_within(root, root)
    assert not is_within(Path("/srv/sources2/a.md"), root)  # 이름 앞부분만 같은 형제 폴더는 아니다
