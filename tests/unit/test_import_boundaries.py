"""import 경계(CR-003 E41·E37). 웹 API와 실행기에는 온톨로지 원본을 바꾸는 경로(apply·synced)가 없고,
생성 서비스(service)는 주입받기만 한다(ProposalDeps.generate). 소스를 정적으로 읽어 확인한다(실행하지 않는다)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from registry.config import PROJECT_ROOT

API_DIR = PROJECT_ROOT / "src" / "registry" / "api"
FORBIDDEN = ("registry.proposals.apply", "registry.proposals.synced", "registry.proposals.service")


def imported(path: Path) -> set[str]:
    """파일이 import하는 모듈 이름 전부(from X import Y는 X와 X.Y 둘 다)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def api_files() -> list[Path]:
    files = sorted(API_DIR.rglob("*.py"))
    assert API_DIR / "runner.py" in files and API_DIR / "routes_proposals.py" in files
    return files


@pytest.mark.parametrize("path", api_files(), ids=lambda p: p.name)
def test_api_does_not_import_apply_synced_or_service(path: Path) -> None:
    bad = sorted(n for n in imported(path) if n.startswith(FORBIDDEN))
    assert not bad, f"{path.name}가 {bad}를 import한다(웹·실행기에서 자동 반영 경로 금지, 생성 함수는 주입)"


def test_checker_catches_forbidden_forms(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    for line in ("import registry.proposals.apply", "from registry.proposals import synced",
                 "from registry.proposals.service import ProposalService"):
        sample.write_text(line + "\n", encoding="utf-8")
        assert any(n.startswith(FORBIDDEN) for n in imported(sample)), line
    sample.write_text("from registry.proposals import followup, records\n", encoding="utf-8")
    assert not any(n.startswith(FORBIDDEN) for n in imported(sample))
