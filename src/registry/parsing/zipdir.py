"""ZIP 중앙 디렉터리 선검사(CR-006 H46, 후속 결정 반영). 표준 라이브러리 struct만 쓴다. 묶음 업로드와 xlsx 파서가 함께 쓴다.

zipfile.ZipFile()은 열 때 중앙 디렉터리 전체를 ZipInfo로 만든다. 그 비용을 항목 수 검사 앞에서 끊으려고 EOCD만 먼저 읽는다.
EOCD 위치는 zipfile(_EndRecData)과 같은 규칙으로 찾는다: 끝 22바이트가 주석 없는 EOCD면 그것, 아니면 꼬리 22 + 65535바이트에서
마지막 서명(rfind). zip64 위치 표시는 EOCD 바로 앞 20바이트, zip64 EOCD는 그 앞 56바이트다(zipfile처럼 항상 살펴본다).
중앙 디렉터리 시작 = EOCD 위치 − cd_size(zip64면 76바이트를 더 뺀다. zipfile의 start_dir과 같다).

zipfile은 EOCD의 항목 수가 아니라 cd_size 바이트만큼 돌며 항목을 만든다(while total < size_cd). 그래서 항목 수를 작게 적고 cd_size를
크게 적으면 항목 수 검사를 우회한다. 이를 막으려고 cd_size에 바이트 상한(cd_byte_cap)을 두고, 연 뒤에도 len(infolist())를 다시 본다
(check_member_count).

zipfile의 EOCD 위치 규칙(특히 zip64)은 파이썬 패치 버전에 따라 바뀔 수 있다. 그래서 연 뒤 zipfile이 계산한 중앙 디렉터리
시작(ZipFile.start_dir)이 선검사 값(cd_offset)과 같은지 다시 보고, 다르면 거부한다(check_start_dir, 후속 R2). 둘이 다르면 선검사가
zipfile과 다른 레코드를 읽은 것이라 항목 수·바이트 상한을 믿을 수 없다.
"""

from __future__ import annotations

import struct
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

EOCD_SIG = b"PK\x05\x06"
ZIP64_LOCATOR_SIG = b"PK\x06\x07"
ZIP64_EOCD_SIG = b"PK\x06\x06"
EOCD_MIN = 22
MAX_COMMENT = 65535
ZIP64_LOCATOR_SIZE = 20
ZIP64_EOCD_SIZE = 56
CD_ENTRY_MIN = 46  # 중앙 디렉터리 항목의 최소 크기(가변 필드 0)
NAME_BYTES_PER_CHAR = 4  # UTF-8 한 글자의 최대 바이트(이름 글자 수 상한 → 바이트 상한)
CD_ENTRY_SLACK = 512  # 항목마다 확장 필드(zip64·NTFS 시각·Unix 속성 등)와 항목 주석에 주는 여유 바이트
EOCD_STRUCT = "<4s4H2LH"
ZIP64_LOCATOR_STRUCT = "<4sLQL"
ZIP64_EOCD_STRUCT = "<4sQ2H2L4Q"

Reader = Callable[[int, int], bytes]  # (위치, 길이) → 바이트(파일 끝에서 잘리면 짧게)


class ZipDirectoryInvalid(ValueError):
    """EOCD가 없거나, 값이 파일과 맞지 않는다."""


class ZipEntriesExceeded(ValueError):
    """항목 수(entries) 또는 중앙 디렉터리 바이트(directory_bytes)가 상한을 넘는다."""

    def __init__(self, reason: Literal["entries", "directory_bytes"], maximum: int, actual: int) -> None:
        super().__init__(f"ZIP {reason} {actual}이(가) 상한 {maximum}을(를) 넘는다")
        self.reason: Literal["entries", "directory_bytes"] = reason
        self.maximum = maximum
        self.actual = actual


@dataclass(frozen=True)
class ZipDirectory:
    entries: int  # EOCD(zip64면 zip64 EOCD)의 전체 항목 수
    cd_size: int  # 중앙 디렉터리 바이트
    cd_offset: int  # 중앙 디렉터리의 실제 시작 위치(zipfile의 start_dir과 같다)


def zip_directory(source: bytes | Path) -> ZipDirectory:
    """ZipFile을 열기 전에 EOCD(필요하면 zip64 EOCD)만 읽는다. 경로면 꼬리 EOCD_MIN + MAX_COMMENT 바이트와 zip64 레코드만 읽는다."""
    if isinstance(source, Path):
        with source.open("rb") as fh:
            size = fh.seek(0, 2)

            def read_file(offset: int, length: int) -> bytes:
                fh.seek(offset)
                return fh.read(length)

            return _directory(read_file, size)
    view = memoryview(source)
    return _directory(lambda offset, length: bytes(view[offset:offset + length]), len(source))


def _directory(read: Reader, size: int) -> ZipDirectory:
    location, record = _find_eocd(read, size)
    (_, _, _, _, entries, cd_size, _, _) = struct.unpack(EOCD_STRUCT, record)
    extra = 0
    zip64 = _zip64(read, location)
    if zip64 is not None:
        entries, cd_size = zip64
        extra = ZIP64_EOCD_SIZE + ZIP64_LOCATOR_SIZE
    cd_offset = location - cd_size - extra
    if cd_offset < 0:
        raise ZipDirectoryInvalid("중앙 디렉터리 위치가 파일 밖이다")
    if entries > cd_size // CD_ENTRY_MIN:
        raise ZipDirectoryInvalid("항목 수가 중앙 디렉터리 크기와 맞지 않는다")
    return ZipDirectory(entries=entries, cd_size=cd_size, cd_offset=cd_offset)


def _find_eocd(read: Reader, size: int) -> tuple[int, bytes]:
    """(EOCD 위치, 22바이트 레코드). zipfile._EndRecData와 같은 순서."""
    if size < EOCD_MIN:
        raise ZipDirectoryInvalid("EOCD가 없다(파일이 너무 짧다)")
    last = read(size - EOCD_MIN, EOCD_MIN)
    if len(last) == EOCD_MIN and last[:4] == EOCD_SIG and last[-2:] == b"\x00\x00":
        return size - EOCD_MIN, last
    start = max(size - MAX_COMMENT - EOCD_MIN, 0)
    tail = read(start, size - start)
    found = tail.rfind(EOCD_SIG)
    if found < 0:
        raise ZipDirectoryInvalid("EOCD가 없다")
    record = tail[found:found + EOCD_MIN]
    if len(record) != EOCD_MIN:
        raise ZipDirectoryInvalid("EOCD가 잘렸다")
    return start + found, record


def _zip64(read: Reader, location: int) -> tuple[int, int] | None:
    """zip64 위치 표시가 EOCD 바로 앞에 있으면 (항목 수, cd_size). 없으면 None(zipfile._EndRecData64와 같은 판단)."""
    if location < ZIP64_LOCATOR_SIZE:
        return None
    locator = read(location - ZIP64_LOCATOR_SIZE, ZIP64_LOCATOR_SIZE)
    if len(locator) != ZIP64_LOCATOR_SIZE:
        return None
    sig, disk_no, _, disks = struct.unpack(ZIP64_LOCATOR_STRUCT, locator)
    if sig != ZIP64_LOCATOR_SIG:
        return None
    if disk_no != 0 or disks > 1:
        raise ZipDirectoryInvalid("여러 디스크로 나뉜 압축은 받지 않는다")
    at = location - ZIP64_LOCATOR_SIZE - ZIP64_EOCD_SIZE
    if at < 0:
        raise ZipDirectoryInvalid("zip64 EOCD 위치가 파일 밖이다")
    record = read(at, ZIP64_EOCD_SIZE)
    if len(record) != ZIP64_EOCD_SIZE:
        return None
    (sig, _, _, _, _, _, _, entries, cd_size, _) = struct.unpack(ZIP64_EOCD_STRUCT, record)
    if sig != ZIP64_EOCD_SIG:
        return None
    return entries, cd_size


def cd_byte_cap(max_entries: int, max_name_chars: int) -> int:
    """중앙 디렉터리 바이트 상한 = 항목 수 상한 × (항목 최소 크기 + 이름 최대 바이트 + 여유)."""
    return max_entries * (CD_ENTRY_MIN + max_name_chars * NAME_BYTES_PER_CHAR + CD_ENTRY_SLACK)


def check_entries(directory: ZipDirectory, *, max_entries: int, max_name_chars: int) -> None:
    """EOCD 항목 수와 중앙 디렉터리 바이트를 상한과 비교한다. 넘으면 ZipEntriesExceeded."""
    if directory.entries > max_entries:
        raise ZipEntriesExceeded("entries", max_entries, directory.entries)
    cap = cd_byte_cap(max_entries, max_name_chars)
    if directory.cd_size > cap:
        raise ZipEntriesExceeded("directory_bytes", cap, directory.cd_size)


def check_start_dir(start_dir: int, directory: ZipDirectory) -> None:
    """ZipFile을 연 뒤 zipfile의 start_dir이 선검사의 cd_offset과 같은지. 다르면 ZipDirectoryInvalid(후속 R2)."""
    if start_dir != directory.cd_offset:
        raise ZipDirectoryInvalid(f"중앙 디렉터리 시작이 선검사({directory.cd_offset})와 zipfile({start_dir})에서 다르다")


def check_member_count(count: int, max_entries: int) -> None:
    """ZipFile을 연 뒤 실제 항목 수(len(infolist()))를 다시 본다(EOCD 항목 수를 작게 적은 압축)."""
    if count > max_entries:
        raise ZipEntriesExceeded("entries", max_entries, count)
