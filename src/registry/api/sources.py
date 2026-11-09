"""A-24 원본 내려받기·A-25 텍스트 원문 보기(CR-006 H14~H19, H45). 라우트(routes_documents.py)는 이 함수를 부르고 응답만 한다.
A-28(묶음 압축 내려받기, api/batches.py)도 같은 내려받기 공용 함수(stream_stored)를 쓴다.

- 경로의 doc_id로 운영 DB 행을 찾고 그 행의 storage_key로만 읽는다(사용자 입력이 경로가 되지 않는다)
- 순서: 행 → storage_key → 내려받기 게이트(없으면 429) → 스트리밍 해시 비교(기록과 다르면 409) → 전송
- 내려받기 응답은 항상 attachment이고 Content-Type은 키의 확장자로 허용 목록에서만 고른다(sources.media.download_headers)
- 게이트 자리는 응답이 끝날 때(정상 종료·연결 끊김·취소) 응답 객체의 __call__ finally에서 놓는다. 응답을 만들기 전에
  끝나는 경로(404·409·그 밖의 예외)는 여기서 놓는다. 놓는 함수는 한 번만 놓으므로 겹쳐 불러도 된다
- A-25는 운영 DB review_payload(현재 라운드)만 읽는다. 체크포인터는 읽지 않는다. payload의 contract_version은 보지 않는다(H19)
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, BinaryIO, cast

from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from registry.api.deps import ApiServices
from registry.api.errors import ApiException
from registry.api.gates import GateBusy
from registry.contracts import SourceLineRange, SourceTextView, TextEncoding
from registry.context import require
from registry.ops_commands import MIGRATE_SOURCES, RECONCILE_REPORT, RECONCILE_VERIFY_SOURCES
from registry.parsing.base import ParseError
from registry.parsing.csv import CsvSpan, csv_spans
from registry.parsing.text import TextSpan, decode_text, normalized_lines, split_blocks, split_spans
from registry.sources.media import download_headers, source_kind_of
from registry.sources.store import STREAM_CHUNK_BYTES, SourceFileStore, SourceMissing, ext_of_key, sha256_stream
from registry.stores.ops_repo import SourceDocRecord

log = logging.getLogger(__name__)

Release = Callable[[], None]


# ---------------------------------------------------------------- 공통 검사


def _stored_doc(svc: ApiServices, doc_id: str) -> tuple[SourceDocRecord, str]:
    """(행, storage_key). 행이 없으면 404 DOCUMENT_NOT_FOUND, 키가 없으면 404 SOURCE_NOT_STORED."""
    doc = require(svc.ctx.ops, "ops").get_source_doc(doc_id)
    if doc is None:
        raise ApiException(404, "DOCUMENT_NOT_FOUND", "문서를 찾을 수 없습니다")
    key = doc["storage_key"]
    if not key:
        raise ApiException(404, "SOURCE_NOT_STORED", "이 문서는 원본을 보관하지 않았습니다",
                           {"doc_id": doc_id, "command": MIGRATE_SOURCES})
    return doc, key


def _enter(svc: ApiServices) -> Release:
    try:
        return svc.download_gate.try_enter()
    except GateBusy as exc:
        raise ApiException(429, "DOWNLOAD_BUSY", "원본 내려받기가 몰려 있습니다. 잠시 뒤 다시 시도해 주세요",
                           {"max_concurrent": exc.max_concurrent}) from exc


def _missing(doc_id: str) -> ApiException:
    return ApiException(404, "SOURCE_MISSING", "보관소에서 원본 파일을 찾을 수 없습니다",
                        {"doc_id": doc_id, "command": RECONCILE_REPORT})


def _mismatch(doc_id: str) -> ApiException:
    return ApiException(409, "SOURCE_MISMATCH", "보관된 원본이 기록된 해시와 다릅니다",
                        {"doc_id": doc_id, "command": RECONCILE_VERIFY_SOURCES})


def _open(store: SourceFileStore, key: str, missing: ApiException) -> BinaryIO:
    try:
        return store.open(key)
    except SourceMissing as exc:
        raise missing from exc


# ---------------------------------------------------------------- 내려받기 공용(A-24 문서·A-28 묶음 압축)


@dataclass(frozen=True)
class StoredDownload:
    """내려받을 보관 원본 하나. 오류의 details는 경로마다 달라(doc_id·batch_id) 부르는 쪽이 만들어 넘긴다."""

    key: str
    filename: str  # 표시 이름(Content-Disposition, sources.media.content_disposition이 정리한다)
    sha256: str | None  # 운영 DB 기록
    size_bytes: int | None
    missing: ApiException  # 404 SOURCE_MISSING
    mismatch: ApiException  # 409 SOURCE_MISMATCH


def _chunks(stream: BinaryIO) -> Iterator[bytes]:
    yield from iter(lambda: stream.read(STREAM_CHUNK_BYTES), b"")


class GatedStream(StreamingResponse):
    """파일 스트림을 청크로 보내고, 응답이 끝나면(정상·연결 끊김·취소·오류) 파일을 닫고 게이트 자리를 놓는다.
    생성기의 finally는 생성기가 시작되기 전에 연결이 끊기면 돌지 않으므로 응답 객체의 __call__에서 놓는다."""

    def __init__(self, stream: BinaryIO, release: Release, headers: Mapping[str, str]) -> None:
        self._stream = stream
        self._release = release
        super().__init__(_chunks(stream), headers=dict(headers))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.close()

    def close(self) -> None:
        """여러 번 불러도 된다(자리는 한 번만 놓인다)."""
        try:
            self._stream.close()
        finally:
            self._release()


def _verify(store: SourceFileStore, item: StoredDownload) -> tuple[str, int]:
    """스트리밍으로 해시·크기를 다시 계산해 기록과 비교한다(H7). 없으면 item.missing(404), 다르면 item.mismatch(409)."""
    with _open(store, item.key, item.missing) as fh:
        sha256, size = sha256_stream(fh)
    if sha256 != item.sha256 or size != item.size_bytes:
        log.warning("보관 원본 %s가 기록과 다르다(크기 %s → %d)", item.key, item.size_bytes, size)
        raise item.mismatch
    return sha256, size


def stream_stored(svc: ApiServices, item: StoredDownload) -> GatedStream:
    """A-24·A-28 공용: 게이트(429) → 스트리밍 해시 비교(404·409) → 다시 열어 청크 전송(보관소는 덮어쓰지 않으므로 그 사이
    바뀌지 않는다). 응답을 만들기 전에 끝나면 여기서 자리를 놓고, 만든 뒤에는 GatedStream이 놓는다."""
    release = _enter(svc)
    try:
        store = require(svc.ctx.sources, "sources")
        sha256, size = _verify(store, item)
        stream = _open(store, item.key, item.missing)
    except BaseException:
        release()
        raise
    try:
        headers = download_headers(item.filename, item.key, sha256, size, svc.settings.upload.max_name_chars)
        return GatedStream(stream, release, headers)
    except BaseException:
        stream.close()
        release()
        raise


# ---------------------------------------------------------------- A-24


def download(svc: ApiServices, doc_id: str) -> GatedStream:
    """A-24. 문서 행 → storage_key → stream_stored."""
    doc, key = _stored_doc(svc, doc_id)
    return stream_stored(svc, StoredDownload(key=key, filename=doc["filename"], sha256=doc["sha256"],
                                             size_bytes=doc["size_bytes"], missing=_missing(doc_id),
                                             mismatch=_mismatch(doc_id)))


# ---------------------------------------------------------------- A-25


def _read_text_source(store: SourceFileStore, doc: SourceDocRecord, key: str, max_bytes: int) -> bytes:
    """max_bytes + 1까지만 읽고 해시를 확인한다. 기록 크기가 상한 안인데 파일이 넘으면 409, 기록부터 상한 밖이면 415."""
    with _open(store, key, _missing(doc["doc_id"])) as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        if doc["size_bytes"] <= max_bytes:
            raise _mismatch(doc["doc_id"])
        raise ApiException(415, "SOURCE_NOT_TEXT", "원문 보기 상한을 넘는 원본입니다(내려받기로 확인하세요)",
                           {"doc_id": doc["doc_id"], "reason": "too_large", "max_bytes": max_bytes})
    if hashlib.sha256(data).hexdigest() != doc["sha256"] or len(data) != doc["size_bytes"]:
        raise _mismatch(doc["doc_id"])
    return data


def block_locations(spans: list[TextSpan], text: str, blocks: list[Mapping[str, Any]]) -> dict[str, SourceLineRange]:
    """H18: split_spans의 (kind, text) 투영이 split_blocks와 같을 때만, payload 블록 중 b{i}의 kind·text가 i번째 span과 같은
    블록에만 줄 범위를 준다. 투영이 다르면 빈 dict(틀린 줄을 가리키지 않는다)."""
    if [(kind, body) for kind, body, _, _ in spans] != split_blocks(text):
        return {}
    return _locate({f"b{i}": span for i, span in enumerate(spans, start=1)}, blocks)


def csv_block_locations(spans: list[CsvSpan], blocks: list[Mapping[str, Any]]) -> dict[str, SourceLineRange]:
    """csv: 블록 id가 r{시작 줄}이므로 csv_spans(CsvParser와 같은 읽기)의 span을 id로 찾는다. 시작~끝 줄이 줄 범위다
    (따옴표 안 줄바꿈이 있는 레코드는 여러 줄). payload 블록의 kind·text가 span과 같은 블록에만 범위를 준다."""
    return _locate({f"r{span[2]}": span for span in spans}, blocks)


def _locate(by_id: Mapping[str, tuple[str, str, int, int]], blocks: list[Mapping[str, Any]]) -> dict[str, SourceLineRange]:
    out: dict[str, SourceLineRange] = {}
    for block in blocks:
        span = by_id.get(str(block.get("block_id")))
        if span is not None and block.get("kind") == span[0] and block.get("text") == span[1]:
            out[str(block["block_id"])] = SourceLineRange(line_start=span[2], line_end=span[3])
    return out


def _payload_blocks(svc: ApiServices, doc_id: str) -> list[Mapping[str, Any]]:
    """문서의 모든 검토 건(후보) 현재 payload blocks의 합집합(운영 DB review_payload, 한 문장). 후보마다 자기 블록과 공통 블록만
    갖고 있어, 한 후보만 보면 다른 후보의 블록은 줄 범위를 못 얻는다(CR-012 A-25). payload가 없으면(uploaded·processing) 건너뛴다."""
    ops = require(svc.ctx.ops, "ops")
    payloads = ops.current_payloads([t["review_id"] for t in ops.tasks_of_doc(doc_id)])
    union: dict[str, Mapping[str, Any]] = {}
    for payload in payloads.values():
        blocks = payload.get("blocks")
        for block in blocks if isinstance(blocks, list) else []:
            if isinstance(block, Mapping):
                union.setdefault(str(block.get("block_id")), block)  # 공통 블록은 후보마다 같다
    return list(union.values())


def source_text(svc: ApiServices, doc_id: str) -> SourceTextView:
    """A-25. md·txt·csv만(엑셀은 415). 파서와 같은 디코딩(ENCODINGS)으로 줄 목록을 주고 블록 → 줄 범위는 서버가 계산한다."""
    doc, key = _stored_doc(svc, doc_id)
    kind = source_kind_of(key)
    if kind != "text":
        raise ApiException(415, "SOURCE_NOT_TEXT", "텍스트(md·txt·csv) 원본만 원문으로 볼 수 있습니다",
                           {"doc_id": doc_id, "source_kind": kind})
    store = require(svc.ctx.sources, "sources")
    max_bytes = svc.settings.upload.max_bytes
    release = _enter(svc)  # 읽기·디코딩·줄 나누기까지 자리 안에서 한다(메모리를 묶는다)
    try:
        text, encoding = _decoded(_read_text_source(store, doc, key, max_bytes), doc_id)
        locations = _locations(svc, key, text, _payload_blocks(svc, doc_id))
        return SourceTextView(doc_id=doc_id, filename=doc["filename"], encoding=cast(TextEncoding, encoding),
                              lines=normalized_lines(text), locations=locations)
    finally:
        release()


def _locations(svc: ApiServices, key: str, text: str, blocks: list[Mapping[str, Any]]) -> dict[str, SourceLineRange]:
    """원본 형식별 블록 → 줄 범위. csv는 파서와 같은 상한·품명 단어로 읽고, 읽지 못하면 범위를 비운다(틀린 줄을 가리키지 않는다)."""
    if ext_of_key(key) != "csv":
        return block_locations(split_spans(text), text, blocks)
    try:
        spans = csv_spans(text, svc.settings.split.item_name_headers, svc.settings.upload.max_rows_per_sheet)
    except ParseError:
        return {}
    return csv_block_locations(spans, blocks)


def _decoded(data: bytes, doc_id: str) -> tuple[str, str]:
    try:
        return decode_text(data)
    except ParseError as exc:
        raise ApiException(415, "SOURCE_NOT_TEXT", "원본의 텍스트 인코딩을 읽지 못했습니다",
                           {"doc_id": doc_id, "reason": "encoding"}) from exc

