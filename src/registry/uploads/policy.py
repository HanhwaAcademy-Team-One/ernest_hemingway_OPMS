"""단건 업로드 정책(CR-006 H10·H11, api/requests.py에서 옮김): 허용 확장자, xlsx 매직, 표시 이름, 상한 읽기, 이름 길이.

웹 A-01, 묶음 업로드 항목, CLI run이 같은 규칙을 쓴다. 표시 이름은 표시용이고 저장 경로·키에 쓰지 않는다(키는 서버가 만든다).
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import BinaryIO, Literal

from registry.config import UploadSettings
from registry.text_safety import strip_category_c

ALLOWED_EXTENSIONS = ("md", "txt", "xlsx", "csv", "pdf")  # sources.store.DOC_EXTENSIONS와 같다(테스트로 고정)
XLSX_MAGIC = b"PK\x03\x04"  # xlsx는 ZIP 파일이다
PDF_MAGIC = b"%PDF-"
ARCHIVE_EXTENSION = "zip"  # 단건 업로드가 받지 않고 묶음 업로드로 안내하는 확장자
FALLBACK_NAME = "upload"

RejectReason = Literal["unsupported_type", "too_large", "name_too_long"]


class UploadRejected(ValueError):
    """업로드 정책 위반. limit는 too_large면 max_bytes, name_too_long이면 max_name_chars."""

    def __init__(self, reason: RejectReason, filename: str, limit: int | None = None) -> None:
        super().__init__(_message(reason, filename, limit))
        self.reason: RejectReason = reason
        self.filename = filename
        self.limit = limit


def _message(reason: RejectReason, filename: str, limit: int | None) -> str:
    if reason == "too_large":
        return f"파일이 {(limit or 0) / 1_000_000:g}MB를 넘습니다"
    if reason == "name_too_long":
        return f"파일 이름이 {limit}자를 넘습니다"
    if ext_of(filename) == ARCHIVE_EXTENSION:
        return "압축(zip) 파일은 묶음 업로드로 올려 주세요. 단건 업로드는 md, txt, xlsx, csv, pdf 파일만 받습니다."
    return "지원하지 않는 형식입니다. md, txt, xlsx, csv, pdf 파일만 올릴 수 있어요."


def display_name(filename: str | None) -> str:
    """표시용 원래 이름. 유니코드 범주 C(제어·서식(Cf: 양방향 제어·영폭 문자)·서로게이트·사용자 정의·미지정) 문자를 지우고
    경로 부분은 버린다(저장 경로는 서버가 정한다). 확장자 위장('spec\u202etxt.md')과 헤더·로그 오염을 막는다."""
    cleaned = strip_category_c(filename or "")
    name = PurePosixPath(cleaned.replace("\\", "/")).name
    return name or FALLBACK_NAME


def ext_of(name: str) -> str:
    """마지막 '.' 뒤를 소문자로. 공백·점을 지우지 않는다('a.md ' → 'md ', 'a.md.' → ''). 점이 없으면 ''."""
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def read_capped(stream: BinaryIO, max_bytes: int, filename: str = "") -> bytes:
    """max_bytes + 1까지만 읽는다. 넘으면 UploadRejected("too_large")."""
    data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise UploadRejected("too_large", filename, max_bytes)
    return data


def check_name(name: str, upload: UploadSettings) -> str:
    """확장자와 이름 길이(내용을 읽기 전에 본다). 통과하면 확장자(소문자)."""
    ext = ext_of(name)
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadRejected("unsupported_type", name)
    if len(name) > upload.max_name_chars:
        raise UploadRejected("name_too_long", name, upload.max_name_chars)
    return ext


def check_document(name: str, data: bytes, upload: UploadSettings) -> str:
    """확장자·이름 길이·xlsx/pdf 매직(확장자만 바꾼 파일). 통과하면 확장자(소문자)."""
    ext = check_name(name, upload)
    if ext == "xlsx" and not data.startswith(XLSX_MAGIC):
        raise UploadRejected("unsupported_type", name)
    if ext == "pdf" and not data.startswith(PDF_MAGIC):
        raise UploadRejected("unsupported_type", name)
    return ext
