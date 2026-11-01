"""묶음 업로드의 압축(zip) 읽기(CR-006 H29·H30·H46·H47). 표준 라이브러리 zipfile만 쓰고, 파일 시스템에 풀지 않는다.

순서: check_directory(ZipFile을 열기 전 EOCD 선검사: 항목 수·중앙 디렉터리 바이트) → open_archive(연 뒤 start_dir이 선검사의
중앙 디렉터리 위치와 같은지, 실제 항목 수) → entries_of(이름 해석·속성) → read_member(남은 예산까지만).
zipfile·zlib·struct가 손상된 압축에서 내는 예외는 ARCHIVE_ERRORS로 넓게 잡아 ArchiveInvalid로 바꾼다(422). except Exception은
쓰지 않는다(코드 결함을 가리지 않게). 시드를 고정한 손상 퍼징 테스트가 '성공 또는 ArchiveInvalid·BatchLimitExceeded'를 고정한다.
"""

from __future__ import annotations

import io
import stat
import struct
import zipfile
import zlib

from registry.config import UploadSettings
from registry.parsing.zipdir import (
    ZipDirectory, ZipDirectoryInvalid, ZipEntriesExceeded, check_entries, check_member_count, zip_directory,
)
from registry.uploads.batch import BatchLimitExceeded, Entry

ARCHIVE_ERRORS: tuple[type[BaseException], ...] = (
    zipfile.BadZipFile, zipfile.LargeZipFile, struct.error, ValueError, EOFError, OverflowError, UnicodeDecodeError,
    NotImplementedError, RuntimeError, zlib.error, OSError, KeyError, IndexError,
)
ZIP_MAGIC = b"PK\x03\x04"  # 첫 지역 파일 머리
EMPTY_ZIP_MAGIC = b"PK\x05\x06"  # 항목 없는 압축(EOCD만)
FLAG_ENCRYPTED = 0x1  # 범용 플래그 비트 0
FLAG_UTF8 = 0x800  # 범용 플래그 비트 11: 이름이 UTF-8
UNIX_SYSTEM = 3  # ZipInfo.create_system: Unix. 외부 속성 상위 16비트가 st_mode인 것은 이때뿐이다(H30)
SUPPORTED_COMPRESSION = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
NAME_FALLBACK_ENCODING = "cp437"  # zipfile이 플래그 없는 이름에 쓰는 인코딩(256바이트 전체 대응이라 되살릴 때 손실이 없다)
NAME_ENCODINGS = ("utf-8", "cp949")  # 플래그 없는 이름을 되살린 바이트에 차례로 엄격 적용한다(H29)
DIR_SUFFIXES = ("/", "\\")


class ArchiveInvalid(ValueError):
    """압축을 읽을 수 없다(손상, 형식 위반). reason은 원래 예외 이름 또는 검사 이름(details.reason)."""

    def __init__(self, reason: str, message: str = "압축 파일을 읽을 수 없습니다") -> None:
        super().__init__(message)
        self.reason = reason


def _invalid(exc: BaseException) -> ArchiveInvalid:
    return ArchiveInvalid(type(exc).__name__)


def has_zip_magic(data: bytes) -> bool:
    """압축 매직(첫 지역 파일 머리, 빈 압축이면 EOCD)."""
    return data.startswith(ZIP_MAGIC) or data.startswith(EMPTY_ZIP_MAGIC)


def check_directory(data: bytes, upload: UploadSettings) -> ZipDirectory:
    """ZipFile을 열기 전 EOCD 선검사(H46). 항목 수가 max_zip_entries를 넘으면 BatchLimitExceeded(entries).
    EOCD가 없거나 값이 파일과 맞지 않거나, 중앙 디렉터리 바이트가 항목 수 상한으로 정한 바이트 상한을 넘으면 ArchiveInvalid
    (정상 압축은 항목 수 상한 안에서 그 바이트를 넘을 수 없다. 항목 수를 작게 적어 검사를 우회하는 꼴이다)."""
    try:
        directory = zip_directory(data)
        check_entries(directory, max_entries=upload.max_zip_entries, max_name_chars=upload.batch.max_path_chars)
    except ZipDirectoryInvalid as exc:
        raise ArchiveInvalid("directory") from exc
    except ZipEntriesExceeded as exc:
        if exc.reason == "entries":
            raise BatchLimitExceeded("entries", exc.maximum, exc.actual) from exc
        raise ArchiveInvalid("directory_bytes") from exc
    return directory


def open_archive(data: bytes, directory: ZipDirectory, upload: UploadSettings) -> zipfile.ZipFile:
    """ZipFile로 연다(메모리, 쓰지 않음). 연 뒤 zipfile이 찾은 중앙 디렉터리 시작(start_dir)이 선검사 값과 다르면 ArchiveInvalid
    (EOCD 위치 규칙이 어긋나면 선검사가 다른 디렉터리를 본 것이다). 실제 항목 수가 상한을 넘으면 BatchLimitExceeded(entries)."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except ARCHIVE_ERRORS as exc:
        raise _invalid(exc) from exc
    try:
        if archive.start_dir != directory.cd_offset:
            raise ArchiveInvalid("start_dir")
        check_member_count(len(archive.infolist()), upload.max_zip_entries)
    except ZipEntriesExceeded as exc:
        archive.close()
        raise BatchLimitExceeded("entries", exc.maximum, exc.actual) from exc
    except ArchiveInvalid:
        archive.close()
        raise
    return archive


def decode_member_name(info: zipfile.ZipInfo) -> str:
    """H29. orig_filename만 쓴다(Windows의 zipfile은 filename의 역슬래시를 '/'로 바꾼다). UTF-8 플래그면 그대로, 아니면
    cp437로 원래 바이트를 되살려 UTF-8 → cp949(엄격) 순, 둘 다 안 되면 cp437 해석 그대로."""
    name = info.orig_filename
    if info.flag_bits & FLAG_UTF8:
        return name
    raw = name.encode(NAME_FALLBACK_ENCODING)
    for encoding in NAME_ENCODINGS:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return name


def is_symlink(info: zipfile.ZipInfo) -> bool:
    """H30. Unix가 만든 항목(create_system == 3)의 외부 속성 상위 16비트가 S_IFLNK일 때만. DOS·Windows 항목은 뜻이 달라 보지 않는다."""
    return info.create_system == UNIX_SYSTEM and stat.S_ISLNK(info.external_attr >> 16)


def entry_of(index: int, info: zipfile.ZipInfo) -> Entry:
    name = decode_member_name(info)
    return Entry(index=index, name=name, is_dir=name.endswith(DIR_SUFFIXES), is_symlink=is_symlink(info),
                 encrypted=bool(info.flag_bits & FLAG_ENCRYPTED),
                 compression_ok=info.compress_type in SUPPORTED_COMPRESSION, declared_size=info.file_size)


def entries_of(archive: zipfile.ZipFile) -> list[Entry]:
    """목록 순서 그대로의 항목. ARCHIVE_ERRORS → ArchiveInvalid."""
    try:
        return [entry_of(i, info) for i, info in enumerate(archive.infolist())]
    except ARCHIVE_ERRORS as exc:
        raise _invalid(exc) from exc


def read_member(archive: zipfile.ZipFile, index: int, budget: int) -> bytes:
    """index번째 항목을 budget바이트까지만 읽는다(H25 남은 예산). 선언 크기가 거짓이면 zipfile이 CRC 오류를 낸다.
    ARCHIVE_ERRORS → ArchiveInvalid."""
    try:
        info = archive.infolist()[index]
        with archive.open(info) as member:
            return member.read(budget)
    except ARCHIVE_ERRORS as exc:
        raise _invalid(exc) from exc

