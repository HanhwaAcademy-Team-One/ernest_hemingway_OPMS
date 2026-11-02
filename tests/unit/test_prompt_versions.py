"""프롬프트 본문을 바꾸고 version을 그대로 두면 실패한다(CLAUDE.md '하지 말 것', versions.lock)."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from registry.llm import client
from registry.llm.client import (
    AGENT_PROMPT_NAMES,
    PROMPT_NAMES,
    load_prompt,
    lock_problems,
    prompt_hashes,
    prompt_versions,
    read_lock,
    write_lock,
)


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
    """파이프라인 프롬프트와 Agent 프롬프트(CR-003 E27) 모두 잠근다."""
    assert set(read_lock()) == {*PROMPT_NAMES, *AGENT_PROMPT_NAMES}


def test_agent_prompt_body_change_without_version_bump_fails(prompt_dir: Path) -> None:
    lock = read_lock()
    _edit(prompt_dir / "ontology_proposal.md", "더하기만 한다.", "더하기만 한다!")
    assert any("ontology_proposal: 본문이 바뀌었는데 version이" in p for p in lock_problems(lock))
    with pytest.raises(ValueError, match="ontology_proposal"):
        write_lock()


def test_write_lock_covers_agent_prompts(prompt_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "VERSIONS_LOCK", prompt_dir / "versions.lock")
    (prompt_dir / "versions.lock").unlink()
    assert set(write_lock()) == {*PROMPT_NAMES, *AGENT_PROMPT_NAMES}
    assert lock_problems(read_lock()) == []


def test_review_task_records_pipeline_prompts_only() -> None:
    """prompt_versions()는 모든 review_task에 기록된다. 그래프 밖 Agent 프롬프트는 넣지 않는다(E27)."""
    assert set(prompt_versions()) == set(prompt_hashes()) == set(PROMPT_NAMES)
    assert not set(AGENT_PROMPT_NAMES) & set(PROMPT_NAMES)
    assert load_prompt("ontology_proposal").version == read_lock()["ontology_proposal"]["version"]
