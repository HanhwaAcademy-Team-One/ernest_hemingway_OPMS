"""테스트가 온톨로지 기준본(tests/fixtures/ontology)을 임시 디렉터리에 복사해 변형하는 도구."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from registry.config import PROJECT_ROOT
from registry.ontology.compile import compile_ontology
from registry.ontology.compiled import CompiledOntology

FIXTURE_DIR = PROJECT_ROOT / "tests" / "fixtures" / "ontology"
TEST_ISSUE_LEVELS: frozenset[str] = frozenset()  # 겹침 검사는 test_compile에서 settings로 따로 본다


def copy_fixture(dst: Path) -> Path:
    shutil.copytree(FIXTURE_DIR, dst, dirs_exist_ok=True)
    return dst


def edit_yaml(path: Path, change: Callable[[Any], None]) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def replace_text(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{path.name}에 {old!r}이 없다"
    path.write_text(text.replace(old, new), encoding="utf-8")


def set_version(src: Path, version: str) -> None:
    edit_yaml(src / "ontology.yaml", lambda d: d.__setitem__("version", version))


def compile_dir(src: Path) -> CompiledOntology:
    return compile_ontology(src, issue_levels=TEST_ISSUE_LEVELS)
