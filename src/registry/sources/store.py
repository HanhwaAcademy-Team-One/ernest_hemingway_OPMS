"""원본 보관소 Protocol과 키 규칙(CR-006 H1·H2·H7).

키는 서버가 만든 상대 키뿐이다: 문서 `{doc_id}.{확장자}`(md·txt·xlsx·csv·pdf), 압축 `archives/{batch_id}.zip`. 사용자 입력(파일 이름,
압축 안 경로)은 키에 들어가지 않는다. 보관소에는 delete가 없다(보존 정책: 기한 없이 보관, H8).
노드는 이 모듈을 쓰지 않는다(RegistryContext.sources는 service·API·CLI만 읽는다. tests/unit/test_import_boundaries.py).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

DOC_EXTENSIONS = ("md", "txt", "xlsx", "csv", "pdf")  # uploads.policy.ALLOWED_EXTENSIONS와 같다(테스트로 고정)
ARCHIVE_DIR = "archives"  # 압축 원본을 두는 한 단계 폴더
ULID_CHARS = "[0-9A-HJKMNP-TV-Z]{26}"  # Crockford base32 대문자(ids.new_ulid)
KEY_PATTERN = re.compile(rf"^(?:{ULID_CHARS}\.(?:md|txt|xlsx|csv|pdf)|{ARCHIVE_DIR}/{ULID_CHARS}\.zip)$")
STREAM_CHUNK_BYTES = 1 << 16  # 스트리밍 해시·전송 청크. service.sha256_of도 이것을 쓴다


class InvalidSourceKey(ValueError):
    """KEY_PATTERN에 맞지 않거나 보관소 루트 밖을 가리키는 키."""


class SourceMissing(LookupError):
    """키에 해당하는 파일이 보관소에 없다."""


class SourceKeyConflict(RuntimeError):
    """같은 키에 다른 내용이 이미 있다. 덮어쓰지 않는다."""


@dataclass(frozen=True)
class StoredSource:
    key: str
    sha256: str  # 소문자 16진수 64자
    size_bytes: int


def check_key(key: str) -> str:
    """키 형식 검사. re.fullmatch라 끝의 줄바꿈도 통과하지 못한다."""
    if not isinstance(key, str) or KEY_PATTERN.fullmatch(key) is None:
        raise InvalidSourceKey(f"보관소 키 형식이 아닙니다: {key!r}")
    return key


def doc_key(doc_id: str, ext: str) -> str:
    """문서 원본의 키 {doc_id}.{확장자(소문자)}."""
    return check_key(f"{doc_id}.{ext.lower()}")


def archive_key(batch_id: str) -> str:
    """묶음 압축 원본의 키 archives/{batch_id}.zip."""
    return check_key(f"{ARCHIVE_DIR}/{batch_id}.zip")


def ext_of_key(key: str) -> str:
    return check_key(key).rsplit(".", 1)[1]


def sha256_stream(stream: BinaryIO) -> tuple[str, int]:
    """(SHA-256 16진수, 크기). STREAM_CHUNK_BYTES씩 읽어 파일 전체를 메모리에 올리지 않는다."""
    digest = hashlib.sha256()
    size = 0
    for chunk in iter(lambda: stream.read(STREAM_CHUNK_BYTES), b""):
        digest.update(chunk)
        size += len(chunk)
    return digest.hexdigest(), size


def stored_of(key: str, data: bytes) -> StoredSource:
    return StoredSource(key=key, sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data))


class SourceFileStore(Protocol):
    def put(self, key: str, data: bytes) -> StoredSource:
        """원자적으로, 없을 때만 만든다. 같은 키에 같은 내용이 있으면 쓰지 않고 그것을 돌려준다(멱등).
        다른 내용이면 SourceKeyConflict."""
        ...

    def open(self, key: str) -> BinaryIO:
        """읽기 스트림. 부르는 쪽이 닫는다. 없으면 SourceMissing."""
        ...

    def stat(self, key: str) -> int | None:
        """크기(바이트). 없으면 None(reconcile 10a·10b)."""
        ...

    def local_path(self, key: str) -> Path:
        """파이프라인(parse)이 읽을 로컬 파일 경로. 로컬 구현은 보관 위치 그대로다. 원격 구현은 키마다 정해진 캐시 경로에
        내려받아 돌려준다(그 구현 때). 파일이 있는지는 보지 않는다."""
        ...

    def keys(self) -> Iterator[str]:
        """KEY_PATTERN에 맞는 키 전부(reconcile 10c). 로컬은 루트와 archives/ 한 단계만 본다. 임시 파일 등 다른 이름은 내지 않는다."""
        ...
