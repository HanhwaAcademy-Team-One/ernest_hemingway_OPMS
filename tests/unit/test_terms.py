"""표기 정규화와 표기 일치(PRD 7절 '표기 일치', 10.3절)."""

from __future__ import annotations

import pytest

from registry.ontology.terms import normalize_part_no, normalize_term, term_in_text


@pytest.mark.parametrize(("text", "expected"), [
    ("BOLT, HEX", "bolthex"),
    ("Stainless 304", "stainless304"),
    ("sts-304", "sts304"),
    ("Ｍ８", "m8"),  # NFKC
    ("육각 볼트", "육각볼트"),
    ("M8×30", "m8×30"),  # 기호는 남긴다
])
def test_normalize_term(text: str, expected: str) -> None:
    assert normalize_term(text) == expected


@pytest.mark.parametrize(("term", "text", "expected"), [
    ("BOLT HEX", "BOLT, HEX M8-30 STS Zn", True),
    ("BOLT HEX", "ANCHORBOLTHEXAGON", False),
    ("육각볼트", "육각볼트 M10", True),
    ("육각볼트", "육각볼트M10", True),  # 한글 → 영문, 문자 종류가 바뀌는 곳
    ("볼트", "앵커볼트", False),  # 한글 단어 중간
    ("Hex bolt", "hex-bolt, M8", True),
    ("STS", "STS304", True),  # 영문 → 숫자는 문자 종류가 바뀌는 곳이라 경계다
    ("Zn", "Zn plating", True),
    ("Zn", "ZnCr", False),
    ("", "anything", False),
])
def test_term_in_text(term: str, text: str, expected: bool) -> None:
    assert term_in_text(term, text) is expected


def test_term_in_text_finds_later_boundary_match() -> None:
    assert term_in_text("bolt", "boltx BOLT")


@pytest.mark.parametrize("variant", ["HB-0830", "hb 0830", "HB0830", "hb.08/30", "ＨＢ－０８３０"])
def test_normalize_part_no(variant: str) -> None:
    assert normalize_part_no(variant) == "HB0830"


@pytest.mark.parametrize("variant", ["HB‐0830", "HB‑0830", "HB‒0830", "HB–0830", "HB—0830",
                                     "HB−0830"])
def test_normalize_part_no_drops_unicode_dashes(variant: str) -> None:
    """유니코드 하이픈·대시(Pd)와 마이너스 기호(U+2212, NFKC 뒤에도 남는다)도 하이픈이다."""
    assert normalize_part_no(variant) == "HB0830"


def test_min_term_length_lives_in_terms_and_settings_does_not_import_the_compiled_ontology() -> None:
    """설정(config)이 도메인(컴파일된 온톨로지)에 의존하지 않는다: 상수는 terms에 있고 compiled는 같은 값을 다시 내보낸다."""
    import ast

    from registry import config
    from registry.config import PROJECT_ROOT
    from registry.ontology import compiled, terms

    assert compiled.MIN_TERM_LENGTH is terms.MIN_TERM_LENGTH
    tree = ast.parse((PROJECT_ROOT / "src" / "registry" / "config.py").read_text(encoding="utf-8"))
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert "registry.ontology.compiled" not in imported and config.MIN_TERM_LENGTH == terms.MIN_TERM_LENGTH
