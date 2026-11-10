"""기존 사양서와 gold에서 만든 실제 PDF fixture 회귀 검사.

PDF에는 마크다운 기호가 없으므로 gold 문구의 줄 앞 `#`은 떼고 찾는다. 제목이라는 정보는 headings 기대값으로 따로 본다.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from registry.config import PROJECT_ROOT, Settings
from registry.parsing.base import ParserRegistry, build_parsers
from registry.split import plan_candidates
from tests.ontology_util import BASE

PDF_FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "pdf"
EXPECTED: dict[str, dict[str, Any]] = json.loads((PDF_FIXTURES / "expected.json").read_text(encoding="utf-8"))
MARKDOWN_HEADING = re.compile(r"^#+\s*")


@pytest.fixture
def parsers(settings: Settings) -> ParserRegistry:
    return build_parsers(settings.upload, settings.split)


def _parse_expectations(gold: dict[str, Any]) -> list[dict[str, Any]]:
    entries = gold.get("candidates", [gold])
    expected: list[dict[str, Any]] = []
    for entry in entries:
        for bundle in entry["checkpoints"].values():
            expected.extend(bundle.get("parse", {}).get("must_contain", []))
    # 다중 후보의 공통 블록은 후보마다 반복되므로 의미 조각만 중복 제거한다.
    return list({item["text_has"]: item for item in expected}.values())


@pytest.mark.parametrize("filename", sorted(EXPECTED))
def test_pdf_fixture_preserves_the_existing_gold_meaning(filename: str, parsers: ParserRegistry) -> None:
    expected = EXPECTED[filename]
    path = PDF_FIXTURES / filename
    layout = parsers.layout(path)
    gold = json.loads((PROJECT_ROOT / expected["gold"]).read_text(encoding="utf-8"))

    assert (PROJECT_ROOT / expected["source"]).is_file()
    assert (PROJECT_ROOT / expected["llm_gold"]).is_file()
    assert layout.extra_signals["pages"] == expected["pages"]
    assert len(layout.blocks) == expected["blocks"]
    assert len(layout.tables) == expected["tables"]

    texts = [block["text"] for block in layout.blocks]
    for fragment in _parse_expectations(gold):
        wanted = MARKDOWN_HEADING.sub("", fragment["text_has"])
        assert any(wanted in text for text in texts), fragment
    assert not any(
        unicodedata.category(char).startswith("C") and char not in "\n\r\t"
        for text in texts for char in text
    )

    if candidate_count := expected.get("candidate_count"):
        assert gold["plan"]["candidate_count"] == candidate_count
        assert sum(bool(cell) for table in layout.tables for cell in table.first_cells) == candidate_count


@pytest.mark.parametrize("filename", sorted(EXPECTED))
def test_pdf_fixture_headings_follow_the_font_size(filename: str, parsers: ParserRegistry) -> None:
    layout = parsers.layout(PDF_FIXTURES / filename)
    assert [[h.level, h.text] for h in layout.headings] == EXPECTED[filename]["headings"]
    assert layout.hidden_headings == 0


@pytest.mark.parametrize("filename", sorted(name for name, entry in EXPECTED.items() if "sections" in entry))
def test_pdf_fixture_with_sections_splits_like_the_markdown(filename: str, parsers: ParserRegistry, settings: Settings) -> None:
    expected = EXPECTED[filename]
    gold = json.loads((PROJECT_ROOT / expected["gold"]).read_text(encoding="utf-8"))
    plan = plan_candidates(parsers.layout(PDF_FIXTURES / filename), BASE, settings.split, "test-v1")
    assert plan.method == "sections"
    assert [candidate.label for candidate in plan.candidates] == expected["sections"]
    assert gold["plan"]["candidate_count"] == len(expected["sections"])
