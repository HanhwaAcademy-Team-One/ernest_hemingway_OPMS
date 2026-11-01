"""묶음 업로드 웹 API 규칙(CR-006 A-26·A-27·A-28, H21~H37). 라우트(routes_batches.py)는 이 함수를 부르고 응답만 한다.

A-26은 2단계다(H24). 1단계(요청 형식 → 게이트 → 협력사 → 압축·폴더 검사 → 항목 계획 → 남은 예산으로 읽기 → 내용 검사)는
메모리에서만 하고, 실패하면 아무것도 쓰지 않는다. 2단계(묶음 키 발급 → 압축 원본 보관 → 묶음 행 → 문서마다 register_upload →
묶음 완료)는 1단계가 끝난 뒤에만 한다. 2단계 도중 오류는 다른 라우트처럼 500이고, 등록된 문서는 남고 묶음은 registering으로 남는다
(reconcile 10e, H32). 처리 시작(A-02)은 하지 않는다(H34). 항목 규칙은 uploads.batch, 압축 읽기는 uploads.archive에 있다.
"""

from __future__ import annotations

import io
import unicodedata
import zipfile
from collections.abc import Awaitable, Callable, Iterator, MutableMapping, Sequence
from dataclasses import dataclass, field
from typing import Any, BinaryIO

from fastapi.responses import StreamingResponse

from registry import service
from registry.api import requests
from registry.api.deps import ApiServices
from registry.api.errors import ApiException
from registry.api.gates import GateBusy
from registry.contracts import BatchSkipView, UploadBatchView
from registry.context import require
from registry.ids import new_ulid
from registry.sources.media import download_headers
from registry.sources.store import STREAM_CHUNK_BYTES, SourceFileStore, SourceMissing, archive_key, sha256_stream
from registry.stores.ops_repo import UploadBatchRecord
from registry.uploads import archive as zips
from registry.uploads import policy
from registry.uploads.batch import (
    BatchKind, BatchLimitExceeded, Entry, Skip, batch_name, check_content, check_read, leaf_of, plan_entries,
    read_budget,
)

Part = tuple[str | None, BinaryIO]  # (업로드 파일 이름, 내용 스트림)
Reader = Callable[[int, int], bytes]  # (항목 index, 예산) → 바이트
Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]


@dataclass
class _Source:
    """1단계 입력: 묶음 이름, 항목 목록, 항목 읽기. 압축이면 원본 바이트(보관용)와 닫을 ZipFile."""

    kind: BatchKind
    archive_name: str | None
    entries: list[Entry]
    read: Reader
    archive_data: bytes | None = None
    opened: list[zipfile.ZipFile] = field(default_factory=list)

    def close(self) -> None:
        for archive in self.opened:
            archive.close()


@dataclass(frozen=True)
class _Prepared:
    """1단계 결과: 등록할 (정규화 경로, 바이트)(경로 순)와 건너뛴 항목(원래 순)."""

    members: list[tuple[str, bytes]]
    skipped: list[Skip]
    paths: list[str]  # 정규화한 모든 경로(묶음 이름, H33)


# ---------------------------------------------------------------- 오류 변환


def _invalid_request(reason: str, **details: Any) -> ApiException:
    return ApiException(422, "INVALID_REQUEST", "묶음 업로드 요청 형식이 맞지 않습니다", {"reason": reason, **details})


def _limit(exc: BatchLimitExceeded) -> ApiException:
    return ApiException(413, "ARCHIVE_LIMIT", f"{exc} 묶음을 나눠서 올려 주세요",
                        {"limit": exc.limit, "max": exc.maximum, "actual": exc.actual})


def _archive_invalid(exc: zips.ArchiveInvalid) -> ApiException:
    return ApiException(422, "ARCHIVE_INVALID", "압축 파일이 손상됐거나 읽을 수 없는 형식입니다", {"reason": exc.reason})


def _not_zip(name: str) -> ApiException:
    return ApiException(415, "UNSUPPORTED_FILE_TYPE", "묶음 업로드는 zip 압축 파일이나 폴더만 받습니다", {"filename": name})


def _skip_view(skip: Skip) -> dict[str, str]:
    return {"path": skip.path, "reason": skip.reason}


# ---------------------------------------------------------------- A-26 묶음 업로드


def upload(svc: ApiServices, *, archive: Part | None, files: Sequence[Part] | None, paths: Sequence[str] | None,
           supplier: str | None) -> UploadBatchView:
    """A-26. 검사 순서는 설계 4.2절(요청 형식 → 게이트 → 협력사 → 압축·폴더 → 계획 → 읽기 → 내용)."""
    kind = _kind(archive, files, paths)
    try:
        release = svc.batch_gate.try_enter()
    except GateBusy as exc:
        raise ApiException(429, "UPLOAD_BUSY", "다른 묶음 업로드를 처리하고 있습니다. 잠시 뒤 다시 시도해 주세요",
                           {"max_concurrent": exc.max_concurrent}) from exc
    try:
        supplier = _supplier(svc, supplier)
        source = _archive_source(svc, archive) if archive is not None else _folder_source(svc, files or (), paths or ())
        try:
            prepared = _prepare(svc, source)
        finally:
            source.close()
        return _register(svc, source, prepared, supplier)
    finally:
        release()


def _kind(archive: Part | None, files: Sequence[Part] | None, paths: Sequence[str] | None) -> BatchKind:
    """1단계 0: archive와 files는 하나만. 폴더면 paths가 files와 같은 수, 압축이면 paths가 없다."""
    if (archive is None) == (not files):
        raise _invalid_request("archive_or_files")
    if archive is not None:
        if paths:
            raise _invalid_request("archive_or_files")
        return "archive"
    if len(paths or ()) != len(files or ()):
        raise _invalid_request("paths_mismatch", files=len(files or ()), paths=len(paths or ()))
    return "folder"


def _supplier(svc: ApiServices, supplier: str | None) -> str | None:
    try:
        return service.check_supplier(svc.ctx, supplier)
    except service.UnknownSupplier as exc:
        raise ApiException(422, "UNKNOWN_SUPPLIER", str(exc), {"supplier": exc.supplier}) from exc


def _archive_source(svc: ApiServices, part: Part) -> _Source:
    """압축: 확장자(415) → 이름 길이(422) → 크기(413) → 매직(415) → EOCD 선검사(413·422) → 열기·목록(422·413)."""
    limits = svc.settings.upload
    name = policy.display_name(part[0])
    if policy.ext_of(name) != policy.ARCHIVE_EXTENSION:
        raise _not_zip(name)
    if len(name) > limits.max_name_chars:
        raise requests.rejected(policy.UploadRejected("name_too_long", name, limits.max_name_chars))
    try:
        data = policy.read_capped(part[1], limits.batch.max_archive_bytes, name)
    except policy.UploadRejected as exc:
        raise requests.rejected(exc) from exc
    if not zips.has_zip_magic(data):
        raise _not_zip(name)
    try:
        directory = zips.check_directory(data, limits)
        opened = zips.open_archive(data, directory, limits)
    except BatchLimitExceeded as exc:
        raise _limit(exc) from exc
    except zips.ArchiveInvalid as exc:
        raise _archive_invalid(exc) from exc
    source = _Source("archive", name, [], lambda index, budget: zips.read_member(opened, index, budget),
                     archive_data=data, opened=[opened])
    try:
        source.entries = zips.entries_of(opened)
    except zips.ArchiveInvalid as exc:
        source.close()
        raise _archive_invalid(exc) from exc
    return source


def _same_name(path: str, filename: str | None) -> bool:
    nfc = unicodedata.normalize
    return nfc("NFC", policy.display_name(path)) == nfc("NFC", policy.display_name(filename))


def _size(stream: BinaryIO) -> int:
    """받은 파트의 길이(내용을 메모리에 올리지 않는다). 읽을 때는 처음부터 예산만큼만 읽는다."""
    size = stream.seek(0, io.SEEK_END)
    stream.seek(0)
    return size


def _folder_source(svc: ApiServices, files: Sequence[Part], paths: Sequence[str]) -> _Source:
    """폴더: 파트 수(413 entries, 읽기 전) → 파트마다 paths[i]의 마지막 조각과 표시 이름(422 path_name_mismatch)."""
    limits = svc.settings.upload
    if len(files) > limits.max_zip_entries:
        raise _limit(BatchLimitExceeded("entries", limits.max_zip_entries, len(files)))
    for index, ((filename, _), path) in enumerate(zip(files, paths, strict=True)):
        if not _same_name(path, filename):
            raise _invalid_request("path_name_mismatch", index=index)
    entries = [Entry(index=i, name=path, is_dir=False, is_symlink=False, encrypted=False, compression_ok=True,
                     declared_size=_size(stream)) for i, ((_, stream), path) in enumerate(zip(files, paths, strict=True))]

    def read(index: int, budget: int) -> bytes:
        stream = files[index][1]
        stream.seek(0)
        return stream.read(budget)

    return _Source("folder", None, entries, read)


def _prepare(svc: ApiServices, source: _Source) -> _Prepared:
    """항목 계획(413) → 받을 항목을 경로 순으로 남은 예산까지 읽기(413·422) → 내용 검사. 등록할 것이 없으면 422 ARCHIVE_EMPTY."""
    limits = svc.settings.upload
    try:
        plan = plan_entries(source.entries, limits)
        members: list[tuple[str, bytes]] = []
        skipped = list(plan.skipped)
        read_total = 0
        for entry, path in plan.accepted:
            data = source.read(entry.index, read_budget(limits, read_total))
            reason = check_read(limits, read_total, data) or check_content(path, data, limits)
            if reason is not None:
                skipped.append(Skip(entry.index, path, reason))
                continue
            read_total += len(data)
            members.append((path, data))
    except BatchLimitExceeded as exc:
        raise _limit(exc) from exc
    except zips.ArchiveInvalid as exc:
        raise _archive_invalid(exc) from exc
    skipped.sort(key=lambda s: s.index)
    if not members:
        raise ApiException(422, "ARCHIVE_EMPTY", "등록할 문서가 없습니다(지원 형식은 md, txt, xlsx입니다)",
                           {"skipped": [_skip_view(s) for s in skipped]})
    paths = [path for _, path in plan.accepted] + [s.path for s in plan.skipped if s.reason != "unsafe_path"]
    return _Prepared(members=members, skipped=skipped, paths=paths)


def _register(svc: ApiServices, source: _Source, prepared: _Prepared, supplier: str | None) -> UploadBatchView:
    """2단계(H24·H32). 파일을 먼저 쓰고 행을 나중에 쓴다(A-01과 같은 순서)."""
    ops = require(svc.ctx.ops, "ops")
    sources = require(svc.ctx.sources, "sources")
    batch_id = new_ulid()
    stored = sources.put(archive_key(batch_id), source.archive_data) if source.archive_data is not None else None
    ops.add_upload_batch(batch_id=batch_id, kind=source.kind,
                         filename=batch_name(source.kind, source.archive_name, prepared.paths),
                         storage_key=stored.key if stored else None, sha256=stored.sha256 if stored else None,
                         size_bytes=stored.size_bytes if stored else None, supplier=supplier)
    for path, data in prepared.members:
        leaf = leaf_of(path)
        service.register_upload(svc.ctx, data, ext=policy.ext_of(leaf), filename=leaf, supplier=supplier,
                                supplier_part_no=None, status="uploaded", batch_id=batch_id, relative_path=path)
    ops.finish_upload_batch(batch_id, member_count=len(prepared.members),
                            skipped=[_skip_view(s) for s in prepared.skipped])
    return batch(svc, batch_id)


# ---------------------------------------------------------------- A-27 묶음 조회


def _batch_record(svc: ApiServices, batch_id: str) -> UploadBatchRecord:
    found = require(svc.ctx.ops, "ops").get_upload_batch(batch_id)
    if found is None:
        raise ApiException(404, "BATCH_NOT_FOUND", "묶음 업로드를 찾을 수 없습니다", {"batch_id": batch_id})
    return found


def batch(svc: ApiServices, batch_id: str) -> UploadBatchView:
    """A-27(A-26 응답도 이것). 문서는 relative_path 순(casefold), 건너뜀은 원래 목록 순."""
    record = _batch_record(svc, batch_id)
    tasks = require(svc.ctx.ops, "ops").tasks_of_batch(batch_id)
    return UploadBatchView(
        batch_id=record["batch_id"], kind=record["kind"], filename=record["filename"],  # type: ignore[arg-type]  # DB 문자열
        supplier=record["supplier"], status=record["status"],  # type: ignore[arg-type]
        archive_stored=record["storage_key"] is not None, documents=requests.documents(svc, tasks),
        skipped=[BatchSkipView.model_validate(s) for s in record["skipped"]], uploaded_at=record["uploaded_at"],
    )


# ---------------------------------------------------------------- A-28 압축 원본 내려받기


class GatedStreamingResponse(StreamingResponse):
    """전송이 끝나거나 끊기거나 취소돼도(생성기를 시작하기 전 끊김 포함) 게이트 자리를 놓는 스트림 응답."""

    def __init__(self, content: Iterator[bytes], *, release: Callable[[], None], headers: dict[str, str]) -> None:
        super().__init__(content, headers=headers)
        self._release = release

    async def __call__(self, scope: Scope, receive: Callable[[], Awaitable[Message]],
                       send: Callable[[Message], Awaitable[None]]) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._release()


def _chunks(store: SourceFileStore, key: str) -> Iterator[bytes]:
    with store.open(key) as stream:
        yield from iter(lambda: stream.read(STREAM_CHUNK_BYTES), b"")


def archive_source(svc: ApiServices, batch_id: str) -> StreamingResponse:
    """A-28. 묶음 행 → storage_key(폴더 묶음은 404 SOURCE_NOT_STORED) → 게이트(429) → 스트리밍 해시 비교(404·409) → 청크 전송."""
    record = _batch_record(svc, batch_id)
    key = record["storage_key"]
    if key is None:
        raise ApiException(404, "SOURCE_NOT_STORED", "이 묶음에는 보관한 압축 원본이 없습니다(폴더 업로드)",
                           {"batch_id": batch_id})
    try:
        release = svc.download_gate.try_enter()
    except GateBusy as exc:
        raise ApiException(429, "DOWNLOAD_BUSY", "내려받기가 몰려 있습니다. 잠시 뒤 다시 시도해 주세요",
                           {"max_concurrent": exc.max_concurrent}) from exc
    try:
        store = require(svc.ctx.sources, "sources")
        sha256, size = _verify(store, key, record)
        headers = download_headers(record["filename"], key, sha256, size, svc.settings.upload.max_name_chars)
        return GatedStreamingResponse(_chunks(store, key), release=release, headers=headers)
    except BaseException:
        release()
        raise


def _verify(store: SourceFileStore, key: str, record: UploadBatchRecord) -> tuple[str, int]:
    """보관본을 스트리밍으로 해시해 행의 sha256·size_bytes와 비교한다(H7). 없으면 404, 다르면 409."""
    try:
        with store.open(key) as stream:
            sha256, size = sha256_stream(stream)
    except SourceMissing as exc:
        raise ApiException(404, "SOURCE_MISSING", "보관한 압축 원본 파일이 없습니다",
                           {"batch_id": record["batch_id"]}) from exc
    if sha256 != record["sha256"] or size != record["size_bytes"]:
        raise ApiException(409, "SOURCE_MISMATCH", "보관한 압축 원본이 기록과 다릅니다",
                           {"batch_id": record["batch_id"]})
    return sha256, size
