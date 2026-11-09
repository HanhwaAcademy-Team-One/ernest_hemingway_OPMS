"""원본 종류·내려받기 헤더(CR-006 H15·H16·H20). 형식은 보관 키의 확장자로만 정한다(사용자가 준 이름·내용으로 정하지 않는다)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal
from urllib.parse import quote

from registry.sources.store import KEY_PATTERN, ext_of_key
from registry.text_safety import strip_category_c

SourceKindName = Literal["text", "spreadsheet", "pdf"]
SOURCE_KINDS: tuple[SourceKindName, ...] = ("text", "spreadsheet", "pdf")  # contracts.SourceKind와 같다(get_args 비교 테스트)
RFC5987_SAFE = "!#$&+-.^_`|~"  # attr-char 중 영숫자 밖의 문자. 나머지는 퍼센트 인코딩(' * 포함)
ASCII_UNSAFE = frozenset('"\\%')  # filename="..." 대체 이름에서 '_'로 바꾸는 ASCII 문자
PATH_SEPARATORS = ("/", "\\")
EDGE_JUNK = re.compile(r"^[\s.]+|[\s.]+$")  # 앞뒤 공백·점
FALLBACK_STEM = "download"
CSP_SANDBOX = "sandbox; default-src 'none'"


@dataclass(frozen=True)
class Media:
    kind: SourceKindName | None  # 압축은 None
    content_type: str


MEDIA: dict[str, Media] = {
    "md": Media("text", "text/markdown"),
    "txt": Media("text", "text/plain"),
    "xlsx": Media("spreadsheet", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "csv": Media("text", "text/csv"),
    "pdf": Media("pdf", "application/pdf"),
    "zip": Media(None, "application/zip"),
}


def source_kind_of(storage_key: str | None) -> SourceKindName | None:
    """운영 DB의 storage_key만 보고 원본 종류를 정한다(파일을 열지 않는다). 키가 없거나 형식이 아니면 None."""
    if storage_key is None or KEY_PATTERN.fullmatch(storage_key) is None:
        return None
    return MEDIA[storage_key.rsplit(".", 1)[1]].kind


def safe_filename(filename: str, ext: str, max_name_chars: int) -> str:
    """H16: NFC → 범주 C 제거 → 경로 구분자 '_' → 앞뒤 공백·점 제거 → 확장자를 지키며 max_name_chars로 자름 →
    저장 확장자로 끝나지 않으면 붙임 → 비면 download.{ext}."""
    name = strip_category_c(unicodedata.normalize("NFC", filename))
    for sep in PATH_SEPARATORS:
        name = name.replace(sep, "_")
    name = EDGE_JUNK.sub("", name)
    suffix = f".{ext}"
    if name.lower().endswith(suffix.lower()):
        stem, suffix = name[: -len(suffix)], name[-len(suffix):]
    else:
        stem = name
    stem = EDGE_JUNK.sub("", stem[: max(max_name_chars - len(suffix), 0)])
    return f"{stem or FALLBACK_STEM}{suffix}"


def ascii_fallback(name: str) -> str:
    return "".join(ch if ch.isascii() and ch.isprintable() and ch not in ASCII_UNSAFE else "_" for ch in name)


def content_disposition(filename: str, ext: str, max_name_chars: int) -> str:
    """항상 attachment. filename은 ASCII 대체 이름, filename*는 RFC 5987 UTF-8 퍼센트 인코딩."""
    name = safe_filename(filename, ext, max_name_chars)
    return f"attachment; filename=\"{ascii_fallback(name)}\"; filename*=UTF-8''{quote(name, safe=RFC5987_SAFE)}"


def download_headers(filename: str, key: str, sha256: str, size: int, max_name_chars: int) -> dict[str, str]:
    """A-24·A-28 응답 헤더(H15). Content-Type은 키의 확장자로 허용 목록에서만 고른다(charset 없음)."""
    ext = ext_of_key(key)
    return {
        "Content-Type": MEDIA[ext].content_type,
        "Content-Disposition": content_disposition(filename, ext, max_name_chars),
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": CSP_SANDBOX,
        "Cache-Control": "no-store",
        "ETag": f'"{sha256}"',
        "Content-Length": str(size),
    }
