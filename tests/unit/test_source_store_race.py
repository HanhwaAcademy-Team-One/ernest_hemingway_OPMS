"""보관소 첫 쓰기의 경로 확인 순서(CR-008 U5 부하 확인에서 찾은 결함). 파일 시스템은 tmp_path만 쓴다.

Windows의 Path.resolve()(ntpath.realpath, 비엄격)는 경로를 살피는 사이 다른 스레드가 상위 폴더를 만들면 '\\\\?\\' 접두어가 붙은
값을 돌려줄 수 있다. 그래서 put은 키 형식을 확인한 뒤 키의 폴더를 먼저 만들고 나서 루트 안인지 확인한다. 스레드 경합 자체는
tests/load(동시 A-01)가 보고, 여기서는 순서를 결정적으로 고정한다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from registry.ids import new_ulid
from registry.sources.local import LocalSourceStore
from registry.sources.store import InvalidSourceKey, archive_key, doc_key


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
