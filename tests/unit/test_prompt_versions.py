"""프롬프트 본문을 바꾸고 version을 그대로 두면 실패한다(CLAUDE.md '하지 말 것', versions.lock)."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from registry.llm import client
from registry.llm.client import PROMPT_NAMES, load_prompt, lock_problems, read_lock


def test_versions_lock_matches_prompts() -> None:
    assert lock_problems(read_lock()) == []


@pytest.fixture
def prompt_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    shutil.copytree(client.PROMPT_DIR, tmp_path, dirs_exist_ok=True)
    monkeypatch.setattr(client, "PROMPT_DIR", tmp_path)
    load_prompt.cache_clear()
    yield tmp_path
    load_prompt.cache_clear()


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_body_change_without_version_bump_fails(prompt_dir: Path) -> None:
    lock = read_lock()
    _edit(prompt_dir / "extract.md", "추출한다.", "추출한다!")
    assert any("extract: 본문이 바뀌었는데 version이" in p for p in lock_problems(lock))


def test_body_change_with_version_bump_needs_only_a_new_lock(prompt_dir: Path) -> None:
    lock = read_lock()
    _edit(prompt_dir / "extract.md", "추출한다.", "추출한다!")
    version = lock["extract"]["version"]
    _edit(prompt_dir / "extract.md", f"version: {version}", f"version: {version}.1")
    assert lock_problems(lock) == ["extract: versions.lock이 낡았다(registry prompts lock)"]


def test_every_prompt_is_locked() -> None:
    assert set(read_lock()) == set(PROMPT_NAMES)
