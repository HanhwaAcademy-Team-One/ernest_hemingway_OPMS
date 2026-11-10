"""묶음 업로드 항목 규칙(CR-006 A-26, H24~H33). 파일 시스템과 zipfile을 모르는 순수 함수만 둔다.

압축 목록 한 줄과 폴더 업로드 파일 하나를 같은 Entry로 받아, 경로 정규화(H28) → 건너뜀 판정(H30) → 중복 경로(H31) →
상한(H25)을 본다. 정규화한 경로는 표시와 source_doc.relative_path로만 쓰고 저장 경로·키에 쓰지 않는다(H2, 원칙 16).
이름 목록(시스템 파일, 중첩 압축 확장자, 비슷한 구분자)은 코드 상수다(ALLOWED_EXTENSIONS 선례). 숫자 상한만 settings.upload에 있다.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from registry.config import UploadSettings
from registry.text_safety import is_category_c, is_hidden
from registry.uploads.policy import ALLOWED_EXTENSIONS, FALLBACK_NAME, PDF_MAGIC, XLSX_MAGIC, ext_of

BatchKind = Literal["archive", "folder"]
BatchStatus = Literal["registering", "complete"]
SkipReason = Literal[
    "unsafe_path", "system_file", "symlink", "encrypted", "unsupported_compression", "nested_archive",
    "unsupported_type", "name_too_long", "too_large", "empty", "not_xlsx", "duplicate_path",
]
LimitName = Literal["entries", "members", "unpacked_bytes"]

BATCH_KINDS: tuple[BatchKind, ...] = ("archive", "folder")  # contracts.UploadBatchKind와 같다(get_args 비교 테스트)
BATCH_STATUSES: tuple[BatchStatus, ...] = ("registering", "complete")  # contracts.UploadBatchStatus와 같다
SKIP_REASONS: tuple[SkipReason, ...] = (  # contracts.BatchSkipReason과 같다(get_args 비교 테스트)
    "unsafe_path", "system_file", "symlink", "encrypted", "unsupported_compression", "nested_archive",
    "unsupported_type", "name_too_long", "too_large", "empty", "not_xlsx", "duplicate_path",
)
SYSTEM_NAMES = ("__macosx", ".ds_store", "thumbs.db", "desktop.ini")  # casefold 비교
SYSTEM_PREFIXES = (".", "~$")  # 숨김 파일·폴더(AppleDouble ._x 포함), Office 잠금 파일
NESTED_ARCHIVE_EXTENSIONS = ("zip", "7z", "rar", "tar", "gz", "tgz", "bz2", "xz")
# 경로 구분자처럼 보이는 문자: 나눗셈 빗금, 분수 빗금, 전각 빗금, 전각 역빗금, 큰 역빗금(NFC로 바뀌지 않는다)
LOOKALIKE_SEPARATORS = ("\u2215", "\u2044", "\uff0f", "\uff3c", "\u29f8")
# 이름에 있으면 unsafe_path인 유니코드 범주: 제어(Cc), 서식(Cf, 양방향 제어·영폭 문자), 서로게이트(Cs), 줄·문단 구분(Zl·Zp).
# 설계(H28)의 Cc·Cf에 Cs·Zl·Zp와 text_safety.HIDDEN_CHARS를 더했다(표시 줄을 깨거나 보이지 않는 문자)
UNSAFE_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})
DRIVE_OR_STREAM = ":"  # 드라이브 문자(C:)·NTFS 대체 스트림(a.md:x)
MASK_CHAR = "?"  # 정규화할 수 없던 이름을 건너뜀 목록에 보일 때 범주 C 문자를 바꾸는 글자
FOLDER_FALLBACK_NAME = "폴더"  # 폴더 묶음의 경로들이 공유하는 첫 조각이 없을 때
# Windows에서 풀 때 '_'로 바뀌는 금지 문자(zipfile._sanitize_windows_name·7-Zip). ':'는 normalize_path가 이미 거부한다
WINDOWS_ILLEGAL = str.maketrans({ch: "_" for ch in '<>|"?*'})
WINDOWS_TRIMMED = " ."  # Windows가 경로 조각 끝에서 지우는 문자


@dataclass(frozen=True)
class Entry:
    """압축 목록 한 줄 또는 폴더 업로드 파일 하나(내용 전)."""

    index: int  # 원래 순서
    name: str  # 해석한 이름(압축은 archive.decode_member_name, 폴더는 paths[i])
    is_dir: bool
    is_symlink: bool
    encrypted: bool
    compression_ok: bool
    declared_size: int  # 압축은 ZipInfo.file_size, 폴더는 받은 파트 길이


@dataclass(frozen=True)
class Skip:
    index: int  # 원래 순서(건너뜀 목록을 이 순으로 둔다)
    path: str  # 정규화한 경로. unsafe_path면 masked_name
    reason: SkipReason


@dataclass(frozen=True)
class Plan:
    accepted: list[tuple[Entry, str]]  # (항목, 정규화 경로). casefold 경로 순
    skipped: list[Skip]  # 원래 순서


class BatchLimitExceeded(ValueError):
    """묶음 상한(H25) 초과. API가 413 ARCHIVE_LIMIT(details: limit·max·actual)로 바꾼다."""

    def __init__(self, limit: LimitName, maximum: int, actual: int) -> None:
        super().__init__(f"묶음 {limit} {actual}이(가) 상한 {maximum}을(를) 넘습니다")
        self.limit: LimitName = limit
        self.maximum = maximum
        self.actual = actual


def _unsafe_char(ch: str) -> bool:
    return unicodedata.category(ch) in UNSAFE_CATEGORIES or is_hidden(ch)


def normalize_path(name: str, max_path_chars: int) -> str | None:
    """H28. 정규화한 상대 경로('/' 구분, 조각마다 NFC). None이면 unsafe_path.

    역슬래시 → '/' → 위험 문자·비슷한 구분자 → 절대 경로·UNC → 어느 조각이든 ':' → 빈 조각과 '.' 버림, '..' 거부 → NFC →
    길이. 끝의 점·공백을 지우는 Windows 규칙은 흉내 내지 않는다('a.md.'는 확장자가 md가 아니다). 'CON.md'는 그대로 받는다
    (파일 시스템에 쓰지 않는다)."""
    text = name.replace("\\", "/")
    if any(_unsafe_char(ch) for ch in text) or any(sep in text for sep in LOOKALIKE_SEPARATORS):
        return None
    if text.startswith("/") or DRIVE_OR_STREAM in text:
        return None
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        return None
    path = "/".join(unicodedata.normalize("NFC", p) for p in parts)
    return path if len(path) <= max_path_chars else None


def masked_name(name: str, max_path_chars: int) -> str:
    """정규화할 수 없던 이름의 표시값(BatchSkipView.path): 범주 C 문자를 '?'로 바꾸고 max_path_chars로 자른다."""
    text = "".join(MASK_CHAR if is_category_c(ch) else ch for ch in name)
    return text[:max_path_chars]


def path_key(path: str) -> str:
    """순서 판단 키(H33). 정규화 경로는 이미 NFC다."""
    return path.casefold()


def extracted_key(path: str) -> str:
    """중복 판단 키(H31): 풀었을 때 같은 파일이 되는 경로는 같은 키다. Windows는 조각 끝의 점·공백을 지우고(빈 조각은 사라진다)
    금지 문자를 '_'로 바꾸며, Windows·macOS는 대소문자를 구분하지 않는다. 확장자 판정(H28)은 이 규칙을 흉내 내지 않는다."""
    parts = (part.translate(WINDOWS_ILLEGAL).rstrip(WINDOWS_TRIMMED) for part in path.split("/"))
    return "/".join(part for part in parts if part).casefold()


def _is_system(parts: Sequence[str]) -> bool:
    return any(p.casefold() in SYSTEM_NAMES or p.startswith(SYSTEM_PREFIXES) for p in parts)


def entry_reason(entry: Entry, path: str, upload: UploadSettings) -> SkipReason | None:
    """내용을 보지 않는 건너뜀 이유(H30). 정규화한 경로를 받는다. 받을 항목이면 None."""
    parts = path.split("/")
    leaf = parts[-1]
    ext = ext_of(leaf)
    checks: tuple[tuple[SkipReason, bool], ...] = (
        ("system_file", _is_system(parts)),
        ("symlink", entry.is_symlink),
        ("encrypted", entry.encrypted),
        ("unsupported_compression", not entry.compression_ok),
        ("nested_archive", ext in NESTED_ARCHIVE_EXTENSIONS),
        ("unsupported_type", ext not in ALLOWED_EXTENSIONS),
        ("name_too_long", len(leaf) > upload.max_name_chars),
        ("too_large", entry.declared_size > upload.max_bytes),
    )
    return next((reason for reason, hit in checks if hit), None)


def plan_entries(entries: Sequence[Entry], upload: UploadSettings) -> Plan:
    """항목 계획(H25·H28·H30·H31). 디렉터리 항목은 조용히 무시한다(항목 수에는 센다).

    중복 경로(extracted_key: NFC + Windows 풀기 규칙 + casefold)는 다른 이유보다 먼저 보고 모두 건너뛴다(도구마다 다른 것을 풀 수 있어 어느 쪽도 고르지 않는다).
    상한: 항목 수(max_zip_entries), 받을 항목 수(max_members), 받을 항목의 선언 크기 합(max_unpacked_bytes). 넘으면
    BatchLimitExceeded. 경계값(같음)은 통과한다."""
    _check_limit("entries", upload.max_zip_entries, len(entries))
    files = [e for e in entries if not e.is_dir]
    paths = {e.index: normalize_path(e.name, upload.batch.max_path_chars) for e in files}
    counts = Counter(extracted_key(p) for p in paths.values() if p is not None)
    accepted: list[tuple[Entry, str]] = []
    skipped: list[Skip] = []
    for entry in files:
        path = paths[entry.index]
        if path is None:
            skipped.append(Skip(entry.index, masked_name(entry.name, upload.batch.max_path_chars), "unsafe_path"))
            continue
        reason: SkipReason | None = "duplicate_path" if counts[extracted_key(path)] > 1 else entry_reason(entry, path, upload)
        if reason is None:
            accepted.append((entry, path))
        else:
            skipped.append(Skip(entry.index, path, reason))
    accepted.sort(key=lambda pair: (path_key(pair[1]), pair[1], pair[0].index))
    _check_limit("members", upload.batch.max_members, len(accepted))
    _check_limit("unpacked_bytes", upload.batch.max_unpacked_bytes, sum(e.declared_size for e, _ in accepted))
    return Plan(accepted=accepted, skipped=skipped)


def _check_limit(limit: LimitName, maximum: int, actual: int) -> None:
    if actual > maximum:
        raise BatchLimitExceeded(limit, maximum, actual)


def read_budget(upload: UploadSettings, read_so_far: int) -> int:
    """H25. 다음 항목을 읽을 바이트 상한 = min(max_bytes, max_unpacked_bytes − 지금까지 읽은 합) + 1.
    +1바이트를 읽었다면 그 항목이 크거나(too_large) 합계를 넘었다(check_read)."""
    return min(upload.max_bytes, upload.batch.max_unpacked_bytes - read_so_far) + 1


def check_read(upload: UploadSettings, read_so_far: int, data: bytes) -> SkipReason | None:
    """읽은 항목 하나를 상한과 비교한다. 합계를 넘으면 BatchLimitExceeded(unpacked_bytes), 항목 상한을 넘으면 too_large."""
    if len(data) > upload.max_bytes:
        return "too_large"
    _check_limit("unpacked_bytes", upload.batch.max_unpacked_bytes, read_so_far + len(data))
    return None


def check_content(path: str, data: bytes, upload: UploadSettings) -> SkipReason | None:
    """내용으로 정하는 건너뜀 이유: too_large(항목 상한), empty(0바이트), not_xlsx(xlsx인데 ZIP 매직이 아님),
    unsupported_type(pdf인데 PDF 매직이 아님).
    묶음 모듈은 xlsx를 열지 않는다(H27. 항목 수·해제 크기 검사는 parse 때 ExcelParser가 한다)."""
    if len(data) > upload.max_bytes:
        return "too_large"
    if not data:
        return "empty"
    ext = ext_of(path.rsplit("/", 1)[-1])
    if ext == "xlsx" and not data.startswith(XLSX_MAGIC):
        return "not_xlsx"
    if ext == "pdf" and not data.startswith(PDF_MAGIC):
        return "unsupported_type"
    return None


def leaf_of(path: str) -> str:
    """정규화 경로의 마지막 조각(문서의 표시 이름)."""
    return path.rsplit("/", 1)[-1]


def batch_name(kind: BatchKind, archive_name: str | None, paths: Sequence[str]) -> str:
    """H33. 압축이면 압축 파일의 표시 이름, 폴더면 모든 경로가 공유하는 첫 조각(조각이 둘 이상인 경로뿐일 때). 없으면 '폴더'."""
    if kind == "archive":
        return archive_name or FALLBACK_NAME
    split = [p.split("/") for p in paths]
    firsts = {parts[0] for parts in split if len(parts) > 1}
    if split and len(firsts) == 1 and all(len(parts) > 1 for parts in split):
        return firsts.pop()
    return FOLDER_FALLBACK_NAME
