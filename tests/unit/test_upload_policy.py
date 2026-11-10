"""단건 업로드 정책(CR-006 H10·H11). A-01·CLI run·묶음 항목이 같은 함수를 쓴다."""

from __future__ import annotations

import io

import pytest

from registry.config import Settings
from registry.sources.store import DOC_EXTENSIONS
from registry.uploads.policy import (
    ALLOWED_EXTENSIONS, PDF_MAGIC, XLSX_MAGIC, UploadRejected, check_document, check_name, display_name, ext_of,
    read_capped,
)


def test_allowed_extensions_match_store_keys() -> None:
    assert ALLOWED_EXTENSIONS == DOC_EXTENSIONS


@pytest.mark.parametrize("raw, expected", [
    ("../../etc/spec.txt", "spec.txt"), ("C:\\Users\\kim\\spec.md", "spec.md"), (None, "upload"), ("", "upload"),
    ("dir/", "dir"), ("spec.md", "spec.md"),
])
def test_display_name_drops_the_path(raw: str | None, expected: str) -> None:
    assert display_name(raw) == expected


@pytest.mark.parametrize("name, ext", [
    ("a.MD", "md"), ("a.b.txt", "txt"), ("a.md.", ""), ("a.md ", "md "), ("noext", ""), ("a.xlsx", "xlsx"),
])
def test_ext_of_does_not_strip_trailing_dots_or_spaces(name: str, ext: str) -> None:
    assert ext_of(name) == ext


def test_unsupported_types(settings: Settings) -> None:
    for name in ("a.docx", "a.md.", "a.md ", "noext", "a.zip"):
        with pytest.raises(UploadRejected) as exc:
            check_name(name, settings.upload)
        assert exc.value.reason == "unsupported_type"
    with pytest.raises(UploadRejected) as exc:
        check_name("bundle.zip", settings.upload)
    assert "묶음 업로드" in str(exc.value)


def test_name_length_boundary(settings: Settings) -> None:
    limit = settings.upload.max_name_chars
    assert limit == 255
    ok = "a" * (limit - 3) + ".md"
    assert check_name(ok, settings.upload) == "md"
    with pytest.raises(UploadRejected) as exc:
        check_name("a" * (limit - 2) + ".md", settings.upload)
    assert (exc.value.reason, exc.value.limit) == ("name_too_long", limit)


def test_read_capped_boundary(settings: Settings) -> None:
    limit = settings.upload.max_bytes
    assert read_capped(io.BytesIO(b"a" * limit), limit) == b"a" * limit
    with pytest.raises(UploadRejected) as exc:
        read_capped(io.BytesIO(b"a" * (limit + 1)), limit, "x.txt")
    assert (exc.value.reason, exc.value.limit, exc.value.filename) == ("too_large", limit, "x.txt")


def test_xlsx_magic(settings: Settings) -> None:
    assert check_document("a.xlsx", XLSX_MAGIC + b"rest", settings.upload) == "xlsx"
    with pytest.raises(UploadRejected) as exc:
        check_document("a.xlsx", b"plain text", settings.upload)  # 확장자만 바꾼 파일
    assert exc.value.reason == "unsupported_type"
    assert check_document("A.TXT", b"plain", settings.upload) == "txt"


def test_pdf_magic(settings: Settings) -> None:
    assert check_document("a.PDF", PDF_MAGIC + b"1.7", settings.upload) == "pdf"
    with pytest.raises(UploadRejected) as exc:
        check_document("a.pdf", b"plain text", settings.upload)
    assert exc.value.reason == "unsupported_type"


def test_csv_is_accepted_and_named_in_the_rejection_messages(settings: Settings) -> None:
    assert check_document("견적.CSV", "품명,규격\n".encode(), settings.upload) == "csv"
    for name in ("a.docx", "a.zip"):
        with pytest.raises(UploadRejected) as exc:
            check_name(name, settings.upload)
        assert "csv" in str(exc.value)


def test_display_name_strips_unicode_category_c() -> None:
    """후속(db 사소): 제어·서식(양방향 제어, 영폭 문자) 문자를 지운다. 확장자 위장을 표시 이름에 남기지 않는다."""
    rlo, zwsp, bom = chr(0x202E), chr(0x200B), chr(0xFEFF)
    assert display_name(f"spec{rlo}txt.md") == "spectxt.md"
    assert display_name(f"{bom}사양{zwsp}서.md") == "사양서.md"
    assert display_name("a\r\nb.md") == "ab.md"
    assert display_name(rlo) == "upload"  # 지운 뒤 비면 대체 이름
    assert display_name("사양서 v2.md") == "사양서 v2.md"  # 공백·한글은 그대로
