"""소스 파일에 양방향 제어 문자와 보이지 않는 문자를 리터럴로 두지 않는다(CR-003 U3c 후속, U5).

src/·tests/·web/src/의 텍스트 파일을 모두 읽는다. 금지: 양방향 제어(U+202A~202E, U+2066~2069), Cf 범주(제로폭·BOM 등),
줄·문단 구분(U+2028·2029), 탭·줄바꿈 밖의 Cc, draft.HIDDEN_CHARS. 테스트가 그런 문자를 써야 하면 \\u 표기나 chr()로 쓴다.
문서 원문을 흉내 내는 테스트 픽스처 데이터(.md·.json)만 허용 목록으로 둔다.
"""

from __future__ import annotations

import unicodedata
from fnmatch import fnmatch
from pathlib import Path

import pytest

from registry.config import PROJECT_ROOT
from registry.proposals.draft import is_hidden

ROOTS = ("src", "tests", "web/src")
SKIP_DIRS = frozenset({"__pycache__", "node_modules", ".pytest_cache"})
BINARY_SUFFIXES = frozenset({".pyc", ".xlsx", ".xls", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff",
                             ".woff2", ".ttf", ".otf", ".zip", ".sqlite", ".pdf"})
ALLOWED = ("tests/fixtures/*.md", "tests/fixtures/*.json")  # 테스트 픽스처 데이터(fnmatch의 *는 /도 넘는다)
WHITESPACE_CONTROLS = frozenset("\t\n\r")


def forbidden(ch: str) -> bool:
    cp = ord(ch)
    if ch in WHITESPACE_CONTROLS:
        return False
    return (0x202A <= cp <= 0x202E or 0x2066 <= cp <= 0x2069 or cp in (0x2028, 0x2029)
            or unicodedata.category(ch) in ("Cf", "Cc") or is_hidden(ch))


def findings(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return []  # 텍스트가 아니다
    return [f"{n}: U+{ord(ch):04X}" for n, line in enumerate(text.split("\n"), 1) for ch in line if forbidden(ch)]


def source_files() -> list[Path]:
    out = []
    for root in ROOTS:
        for path in sorted((PROJECT_ROOT / root).rglob("*")):
            rel = path.relative_to(PROJECT_ROOT).as_posix()
            if (path.is_file() and not SKIP_DIRS & set(path.parts) and path.suffix not in BINARY_SUFFIXES
                    and not any(fnmatch(rel, pattern) for pattern in ALLOWED)):
                out.append(path)
    return out


def test_sources_have_no_invisible_or_bidi_literals() -> None:
    files = source_files()
    assert any(p.name == "draft.py" for p in files) and any(p.suffix == ".tsx" for p in files)
    bad = {p.relative_to(PROJECT_ROOT).as_posix(): found for p in files if (found := findings(p))}
    assert not bad, f"보이지 않는 문자·양방향 제어 문자 리터럴(\\u 표기로 바꾼다): {bad}"


@pytest.mark.parametrize("cp", [0x202E, 0x2066, 0x200B, 0xFEFF, 0x2028, 0x2029, 0x3164, 0xE0041, 0x07])
def test_checker_catches_each_kind(tmp_path: Path, cp: int) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text(f"x = '{chr(cp)}'\n", encoding="utf-8")
    assert findings(sample) == [f"1: U+{cp:04X}"]
    sample.write_text("x = '\\u202e'\t# 이스케이프 표기와 한글은 괜찮다\r\n", encoding="utf-8")
    assert findings(sample) == []
