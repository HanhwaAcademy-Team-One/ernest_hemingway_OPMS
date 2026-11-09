"""원본 종류·내려받기 헤더(CR-006 H15·H16·H20)."""

from __future__ import annotations

import typing
from urllib.parse import unquote

import pytest

from registry import contracts as c
from registry.sources.media import (
    CSP_SANDBOX, MEDIA, SOURCE_KINDS, content_disposition, download_headers, safe_filename, source_kind_of,
)
from registry.sources.store import DOC_EXTENSIONS

MAX = 255
ULID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"


def utf8_name(header: str) -> str:
    return unquote(header.split("filename*=UTF-8''", 1)[1])


def ascii_name(header: str) -> str:
    return header.split('filename="', 1)[1].split('"', 1)[0]


def test_media_table_and_kinds_match_contract() -> None:
    assert set(MEDIA) == {*DOC_EXTENSIONS, "zip"}
    assert typing.get_args(c.SourceKind) == SOURCE_KINDS  # 계약 Literal과 같다(CR-006 U1이 맡은 비교)
    assert {m.kind for m in MEDIA.values()} == {*SOURCE_KINDS, None}


def test_source_kind_of() -> None:
    assert source_kind_of(f"{ULID}.md") == "text" and source_kind_of(f"{ULID}.txt") == "text"
    assert source_kind_of(f"{ULID}.xlsx") == "spreadsheet"
    assert source_kind_of(f"{ULID}.pdf") == "pdf"
    assert source_kind_of(None) is None and source_kind_of(f"archives/{ULID}.zip") is None
    assert source_kind_of("../x.md") is None  # 형식이 아닌 키는 원본 없음으로 본다


def test_csv_is_a_text_source_served_as_text_csv() -> None:
    assert source_kind_of(f"{ULID}.csv") == "text" and MEDIA["csv"].content_type == "text/csv"
    headers = download_headers("견적.csv", f"{ULID}.csv", "ab" * 32, 10, MAX)
    assert headers["Content-Type"] == "text/csv" and headers["Content-Disposition"].startswith("attachment; ")


def test_pdf_is_downloaded_as_application_pdf() -> None:
    headers = download_headers("사양서.pdf", f"{ULID}.pdf", "ab" * 32, 10, MAX)
    assert source_kind_of(f"{ULID}.pdf") == "pdf" and headers["Content-Type"] == "application/pdf"


def test_ascii_name_is_kept() -> None:
    header = content_disposition("spec_03.txt", "txt", MAX)
    assert header == "attachment; filename=\"spec_03.txt\"; filename*=UTF-8''spec_03.txt"


def test_korean_name_is_percent_encoded_with_ascii_fallback() -> None:
    header = content_disposition("볼트 사양서.md", "md", MAX)
    assert utf8_name(header) == "볼트 사양서.md"
    assert ascii_name(header) == "__ ___.md"
    assert "%EB%B3%BC" in header  # '볼'


def test_quote_percent_apostrophe_star_are_encoded() -> None:
    header = content_disposition("a\"b%c'd*e.txt", "txt", MAX)
    assert ascii_name(header) == "a_b_c'd*e.txt"
    encoded = header.split("filename*=UTF-8''", 1)[1]
    assert "%22" in encoded and "%25" in encoded and "%27" in encoded and "%2A" in encoded
    assert utf8_name(header) == "a\"b%c'd*e.txt"


@pytest.mark.parametrize("name, expected", [
    ("a\r\nX-Evil: 1.md", "aX-Evil: 1.md"),  # 헤더 주입(CR/LF 제거)
    ("spec\u202etxt.exe.md", "spectxt.exe.md"),  # 오른쪽-왼쪽 덮어쓰기
    ("a\u200bb.md", "ab.md"),  # 영폭 공백
    ("dir/sub\\x.md", "dir_sub_x.md"),
    ("  .x.md. ", "x.md"),
    ("", "download.md"),
    ("...", "download.md"),
    ("readme", "readme.md"),  # 저장 확장자를 붙인다
    ("report.txt", "report.txt.md"),
    ("REPORT.MD", "REPORT.MD"),  # 대소문자만 다른 확장자는 그대로
    ("\u1100\u1161.md", "가.md"),  # NFD → NFC
])
def test_safe_filename(name: str, expected: str) -> None:
    assert safe_filename(name, "md", MAX) == expected


def test_long_name_is_cut_keeping_the_extension() -> None:
    name = safe_filename("가" * 300 + ".xlsx", "xlsx", MAX)
    assert len(name) == MAX and name.endswith(".xlsx") and name.startswith("가")
    assert len(safe_filename("b" * 300, "md", MAX)) == MAX


def test_header_has_no_control_characters() -> None:
    header = content_disposition("x\x00\x07\x1f\x7f\r\n.md", "md", MAX)
    assert all(ch.isprintable() for ch in header)


def test_download_headers() -> None:
    sha = "a" * 64
    headers = download_headers("볼트.xlsx", f"{ULID}.xlsx", sha, 1234, MAX)
    assert headers["Content-Type"] == MEDIA["xlsx"].content_type
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Content-Security-Policy"] == CSP_SANDBOX
    assert headers["Cache-Control"] == "no-store"
    assert headers["ETag"] == f'"{sha}"' and headers["Content-Length"] == "1234"
    assert headers["Content-Disposition"].startswith("attachment; ")
    assert download_headers("a.md", f"{ULID}.md", sha, 1, MAX)["Content-Type"] == "text/markdown"  # charset 없음
    assert download_headers("a.zip", f"archives/{ULID}.zip", sha, 1, MAX)["Content-Type"] == "application/zip"
