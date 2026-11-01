"""로컬 볼륨 보관소(CR-006 H5·H6). 지금 유일한 SourceFileStore 구현이다. 조립은 context.py 한 곳이다.

쓰기(H6, 후속 결정 반영):
- 같은 폴더의 임시 파일 '{이름}.tmp-{ULID}'에 open('xb')로 쓰고 flush·fsync한 뒤 os.link(임시, 최종)로 '최종이 없을 때만' 만든다.
  임시 파일은 어떤 경우에도 지운다. 반쪽 파일이 키 이름으로 보이지 않는다
- FileExistsError면 기존 파일의 해시를 스트리밍으로 비교한다. 같으면 멱등(쓰지 않는다), 다르면 SourceKeyConflict
- 하드 링크를 지원하지 않는 파일 시스템(링크 미지원 errno뿐: Windows winerror 1·50, POSIX EPERM·ENOTSUP·EOPNOTSUPP·EXDEV)이면
  최종 키를 O_CREAT|O_EXCL로 직접 만들어 쓰고, 쓰기에 실패하면 그 파일을 지운다(배타 생성은 유지). 지원 여부는 보관소마다 한 번
  확인해 기억한다. PermissionError(백신 등)·ENOSPC 같은 다른 오류는 대체 경로로 가지 않고 그대로 실패한다. 시작 거부는 하지 않는다
- 임시 파일 정리(지우기)가 실패해도(백신·색인기가 잡은 WinError 32 등) put은 실패하지 않는다(최종 파일은 이미 온전하다).
  로그만 남기고, 남은 임시 파일은 leftovers()로 reconcile 10c에 따로 보고한다(후속 R1)
"""

from __future__ import annotations

import errno
import logging
import os
import re
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from registry.ids import new_ulid
from registry.sources.audit import LeftoverFile, modified_iso
from registry.sources.store import (
    ARCHIVE_DIR, KEY_PATTERN, ULID_CHARS, InvalidSourceKey, SourceKeyConflict, SourceMissing, StoredSource, check_key,
    sha256_stream, stored_of,
)

log = logging.getLogger(__name__)

TEMP_SUFFIX = ".tmp-"  # 임시 파일 이름 '{최종 이름}.tmp-{ULID}'. KEY_PATTERN에 맞지 않아 keys()에 나오지 않는다
TEMP_ID = re.compile(ULID_CHARS)  # 임시 파일 이름의 끝 조각
BACKSLASH = chr(92)  # 소스에 역슬래시 이스케이프를 두지 않으려고 문자 코드로 쓴다
LONG_PREFIX = BACKSLASH * 2 + "?" + BACKSLASH  # Windows 확장 경로 접두어(resolve()가 경합에서 떼지 못하고 남길 수 있다)
UNC_LONG_PREFIX = LONG_PREFIX + "UNC" + BACKSLASH  # 확장 경로 꼴의 UNC(서버 공유 폴더)
LINK_UNSUPPORTED_WINERRORS = frozenset({1, 50})  # ERROR_INVALID_FUNCTION(FAT 등), ERROR_NOT_SUPPORTED
LINK_UNSUPPORTED_ERRNOS = frozenset({errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV})
EXCLUSIVE_FLAGS = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
FILE_MODE = 0o644


class _LinkUnsupported(Exception):
    """os.link가 '이 파일 시스템은 하드 링크를 지원하지 않는다'로 실패했다(대체 경로로 간다)."""


def link_unsupported(exc: OSError) -> bool:
    """링크 미지원 오류인지. Windows는 winerror로, 그 밖에는 errno로 본다."""
    winerror = getattr(exc, "winerror", None)
    if winerror is not None:
        return winerror in LINK_UNSUPPORTED_WINERRORS
    return exc.errno in LINK_UNSUPPORTED_ERRNOS


class LocalSourceStore:
    """생성자는 파일 시스템을 건드리지 않는다(첫 put에서 폴더를 만든다).
    키 → 경로: KEY_PATTERN 검사 → root.joinpath(*PurePosixPath(key).parts) → resolve()가 root.resolve() 아래인지 확인."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._link_supported: bool | None = None  # None: 아직 모름. 첫 put에서 정한다

    # ---- 키 → 경로

    def _path(self, key: str) -> Path:
        """키 → 경로. resolve() 결과의 Windows 확장 경로 접두어(LONG_PREFIX·UNC_LONG_PREFIX)를 떼고 대소문자를 운영체제 규칙으로
        맞춰 비교한다. 보관 폴더가 아직 없을 때 읽기(open·stat·local_path)가 다른 스레드의 첫 쓰기(폴더 생성)와 겹치면 resolve()가
        루트와 키 경로에 서로 다른 꼴을 돌려줄 수 있어, 그대로 비교하면 '없음' 대신 InvalidSourceKey가 났다(CR-008 U5 후속)."""
        check_key(key)
        root = plain_path(self.root.resolve())
        path = root.joinpath(*PurePosixPath(key).parts)
        if not is_within(plain_path(path.resolve()), root):
            raise InvalidSourceKey(f"보관소 루트 밖을 가리키는 키입니다: {key!r}")
        return path

    def local_path(self, key: str) -> Path:
        return self._path(key)

    # ---- 쓰기

    def put(self, key: str, data: bytes) -> StoredSource:
        # 키 형식을 확인한 뒤 키의 폴더를 먼저 만들고 경로로 바꾼다(CR-008 U5 부하 확인에서 찾음). Windows의 resolve()
        # (ntpath.realpath, 비엄격)는 확인하는 사이 다른 스레드가 그 폴더를 만들면 '\\?\' 접두어를 떼지 못한 값을 돌려줘,
        # 첫 업로드끼리 겹치면 루트 밖 키로 거절됐다. 폴더가 이미 있으면 resolve() 값이 흔들리지 않는다
        check_key(key)
        self.root.joinpath(*PurePosixPath(key).parts).parent.mkdir(parents=True, exist_ok=True)
        final = self._path(key)
        stored = stored_of(key, data)
        if self._link_supported is not False:
            try:
                created = self._put_linked(final, data)
            except _LinkUnsupported:
                log.warning("보관소 %s는 하드 링크를 지원하지 않아 배타 생성으로 쓴다", self.root)
                self._link_supported = False
            else:
                self._link_supported = True
                return stored if created else self._existing(final, stored)
        return stored if self._put_exclusive(final, data) else self._existing(final, stored)

    @staticmethod
    def _put_linked(final: Path, data: bytes) -> bool:
        """임시 파일 → os.link. 새로 만들었으면 True, 최종이 이미 있으면 False. 링크 미지원이면 _LinkUnsupported."""
        temp = final.with_name(f"{final.name}{TEMP_SUFFIX}{new_ulid()}")
        try:
            with temp.open("xb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            try:
                os.link(temp, final)
            except FileExistsError:
                return False
            except OSError as exc:
                if link_unsupported(exc):
                    raise _LinkUnsupported from exc
                raise
            return True
        finally:
            _discard_temp(temp)

    @staticmethod
    def _put_exclusive(final: Path, data: bytes) -> bool:
        """최종 키를 배타로 만들어 직접 쓴다. 이미 있으면 False. 쓰다 실패하면 그 파일을 지우고 다시 던진다."""
        try:
            fd = os.open(final, EXCLUSIVE_FLAGS, FILE_MODE)
        except FileExistsError:
            return False
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
        except BaseException:
            try:
                final.unlink(missing_ok=True)
            except OSError:
                log.exception("쓰다 실패한 보관 파일 %s를 지우지 못했다(reconcile 10b가 크기로 찾는다)", final)
            raise
        return True

    @staticmethod
    def _existing(final: Path, stored: StoredSource) -> StoredSource:
        with final.open("rb") as fh:
            sha256, _ = sha256_stream(fh)
        if sha256 != stored.sha256:
            raise SourceKeyConflict(f"보관소 키 {stored.key}에 다른 내용이 이미 있습니다(덮어쓰지 않는다)")
        return stored

    # ---- 읽기

    def open(self, key: str) -> BinaryIO:
        try:
            return self._path(key).open("rb")
        except FileNotFoundError as exc:
            raise SourceMissing(key) from exc

    def stat(self, key: str) -> int | None:
        try:
            return self._path(key).stat().st_size
        except FileNotFoundError:
            return None

    def keys(self) -> Iterator[str]:
        """루트와 archives/ 한 단계만 본다(재귀 없음). 심볼릭 링크·폴더·임시 파일·다른 이름은 내지 않는다."""
        yield from sorted(_scan(self.root, ""))
        yield from sorted(_scan(self.root / ARCHIVE_DIR, f"{ARCHIVE_DIR}/"))

    def leftovers(self) -> list[LeftoverFile]:
        """남은 임시 파일('{키}.tmp-{ULID}'). keys()와 같은 두 폴더만 본다(reconcile 10c, sources.audit.LeftoverListing)."""
        found = _scan_leftovers(self.root, "") + _scan_leftovers(self.root / ARCHIVE_DIR, f"{ARCHIVE_DIR}/")
        return sorted(found, key=lambda item: item.name)


def _scan(folder: Path, prefix: str) -> list[str]:
    try:
        with os.scandir(folder) as entries:
            return [prefix + e.name for e in entries
                    if KEY_PATTERN.fullmatch(prefix + e.name) and e.is_file(follow_symlinks=False)]
    except FileNotFoundError:
        return []


def plain_path(path: Path) -> Path:
    """Windows 확장 경로 접두어(LONG_PREFIX, UNC_LONG_PREFIX)를 뗀 경로. UNC 꼴은 역슬래시 둘로 시작하는 보통 UNC 경로로
    돌린다. 그 밖에는 그대로다(POSIX의 resolve() 결과는 '/'로 시작하므로 해당하지 않는다)."""
    text = str(path)
    if text[:len(UNC_LONG_PREFIX)].upper() == UNC_LONG_PREFIX:
        return Path(BACKSLASH * 2 + text[len(UNC_LONG_PREFIX):])
    if text.startswith(LONG_PREFIX):
        return Path(text[len(LONG_PREFIX):])
    return path


def is_within(path: Path, root: Path) -> bool:
    """path가 root이거나 그 아래인지. 운영체제 규칙(os.path.normcase)으로 대소문자·구분자를 맞춰 비교한다."""
    target, base = os.path.normcase(str(path)), os.path.normcase(str(root)).rstrip(BACKSLASH + "/")
    return target == base or any(target.startswith(base + sep) for sep in {os.sep, "/"})


def _discard_temp(temp: Path) -> None:
    """임시 파일을 지운다. 실패는 로그만 남긴다(put의 결과를 바꾸지 않는다. 남은 파일은 leftovers()가 보고한다)."""
    try:
        temp.unlink(missing_ok=True)
    except OSError:
        log.warning("보관소 임시 파일 %s를 지우지 못했다(reconcile 10c가 남은 임시 파일로 보고한다)", temp, exc_info=True)


def is_leftover_name(name: str) -> bool:
    """'{키}.tmp-{ULID}' 꼴인지. name은 루트 기준 상대 이름('archives/…' 포함)."""
    key, sep, tail = name.rpartition(TEMP_SUFFIX)
    return bool(sep) and KEY_PATTERN.fullmatch(key) is not None and TEMP_ID.fullmatch(tail) is not None


def _scan_leftovers(folder: Path, prefix: str) -> list[LeftoverFile]:
    out: list[LeftoverFile] = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if not is_leftover_name(prefix + entry.name) or not entry.is_file(follow_symlinks=False):
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                except FileNotFoundError:  # 그 사이 지워졌다(정상 업로드의 정리)
                    continue
                out.append(LeftoverFile(name=prefix + entry.name, size_bytes=info.st_size,
                                        modified_at=modified_iso(info.st_mtime)))
    except FileNotFoundError:
        return []
    return out
