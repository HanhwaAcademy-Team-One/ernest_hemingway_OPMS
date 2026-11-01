"""reconcile 검사 10: 원본 보관(CR-006 H38). 판단은 순수 함수이고 모두 보고만 한다(파일은 다시 만들 수 없고, 지우기는 파괴 작업이다).

- 10a 키는 있는데 파일 없음
- 10b 크기가 기록(size_bytes)과 다름(기본은 stat만). 10b' verify면 전부 스트리밍으로 읽어 SHA-256을 비교한다
  한 행이 10a와 10b에 겹치지 않는다(파일이 없으면 10a만, 크기가 다르면 해시는 보지 않는다)
- 10c 보관소에만 있는 파일(어느 행도 가리키지 않는 키). 업로드 중이거나 같은 보관 폴더를 쓰는 다른 운영 DB의 파일일 수 있다.
  남은 임시 파일('{키}.tmp-{ULID}', 후속 R1)도 여기서 따로 보고한다. 업로드 중이면 곧 사라지고, 남아 있으면 쓰기 도중 멈췄거나
  지우지 못한 것이다(백신 잠금 등). 나이 기준 숫자는 두지 않고 수정 시각을 함께 낸다
- 10d storage_key가 없는 문서(registry migrate sources --apply 안내)
- 10e 등록 중(registering)으로 남은 묶음
행 모양은 문서면 {doc_id, doc_no, storage_key, ...}, 묶음 압축이면 {batch_id, storage_key, ...}다.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from registry.sources.store import InvalidSourceKey, SourceFileStore, SourceMissing, sha256_stream

if TYPE_CHECKING:  # 운영 DB 모듈을 실행 때 끌어오지 않는다(보관소 구현 local.py가 이 모듈의 LeftoverFile을 쓴다)
    from registry.stores.ops_repo import SourceDocRecord, UploadBatchRecord

INCOMPLETE_BATCH_STATUS = "registering"  # uploads.batch.BATCH_STATUSES의 '등록 중'(계약 UploadBatchStatus)


@dataclass(frozen=True)
class LeftoverFile:
    """보관소에 남은 임시 파일 하나(10c 보고용)."""

    name: str  # 보관소 루트 기준 상대 이름('/' 구분)
    size_bytes: int
    modified_at: str  # ISO 8601(UTC)


@runtime_checkable
class LeftoverListing(Protocol):
    """임시 파일을 만드는 보관소 구현(로컬)만 가진 선택 기능. SourceFileStore Protocol은 바꾸지 않는다.
    원격 구현(조건부 쓰기)은 임시 파일이 없으므로 이 기능이 없고, 그때 10c의 임시 파일 보고는 빈 목록이다."""

    def leftovers(self) -> list[LeftoverFile]: ...


def leftovers_of(store: SourceFileStore) -> list[LeftoverFile]:
    return store.leftovers() if isinstance(store, LeftoverListing) else []


@dataclass(frozen=True)
class SourceFindings:
    missing: list[dict[str, Any]] = field(default_factory=list)  # 10a [{doc_id, doc_no | batch_id, storage_key}]
    size_mismatch: list[dict[str, Any]] = field(default_factory=list)  # 10b [{…, size_bytes, actual}]
    hash_mismatch: list[dict[str, Any]] = field(default_factory=list)  # 10b' verify만 [{…, sha256, actual}]
    orphans: list[str] = field(default_factory=list)  # 10c 키
    leftovers: list[dict[str, Any]] = field(default_factory=list)  # 10c 남은 임시 파일 [{name, size_bytes, modified_at}]
    not_stored: list[dict[str, Any]] = field(default_factory=list)  # 10d [{doc_id, doc_no, path}]
    incomplete_batches: list[dict[str, Any]] = field(default_factory=list)  # 10e [{batch_id, filename, uploaded_at}]
    verified: bool = False  # 10b'를 했는지(--verify-sources)

    @property
    def count(self) -> int:
        """어긋남 수. 10d도 넣는다(슈퍼바이저 확정)."""
        return (len(self.missing) + len(self.size_mismatch) + len(self.hash_mismatch) + len(self.orphans)
                + len(self.leftovers) + len(self.not_stored) + len(self.incomplete_batches))


@dataclass(frozen=True)
class _Stored:
    """보관 키가 있는 행 하나(문서 또는 묶음 압축)."""

    ident: dict[str, Any]
    key: str
    sha256: str | None
    size_bytes: int | None


def _stored_rows(docs: Iterable[SourceDocRecord], batches: Iterable[UploadBatchRecord]) -> list[_Stored]:
    rows = [_Stored({"doc_id": d["doc_id"], "doc_no": d["doc_no"], "storage_key": d["storage_key"]},
                    d["storage_key"], d["sha256"], d["size_bytes"]) for d in docs if d["storage_key"]]
    rows += [_Stored({"batch_id": b["batch_id"], "storage_key": b["storage_key"]}, b["storage_key"], b["sha256"],
                     b["size_bytes"]) for b in batches if b["storage_key"]]
    return rows


def _actual_hash(store: SourceFileStore, key: str) -> str | None:
    try:
        with store.open(key) as fh:
            return sha256_stream(fh)[0]
    except SourceMissing:
        return None


def _stat(store: SourceFileStore, key: str) -> int | None:
    try:
        return store.stat(key)
    except InvalidSourceKey:  # 형식이 아닌 키가 운영 DB에 있다(손으로 고친 행). 파일을 찾을 수 없는 것과 같다
        return None


def _check_row(row: _Stored, store: SourceFileStore, verify: bool, out: dict[str, list[dict[str, Any]]]) -> None:
    actual = _stat(store, row.key)
    if actual is None:
        out["missing"].append(row.ident)
        return
    if row.size_bytes is not None and actual != row.size_bytes:
        out["size_mismatch"].append({**row.ident, "size_bytes": row.size_bytes, "actual": actual})
        return
    if not verify or row.sha256 is None:
        return
    digest = _actual_hash(store, row.key)
    if digest is None:  # stat 뒤에 사라졌다
        out["missing"].append(row.ident)
    elif digest != row.sha256:
        out["hash_mismatch"].append({**row.ident, "sha256": row.sha256, "actual": digest})


def leftover_row(item: LeftoverFile) -> dict[str, Any]:
    return {"name": item.name, "size_bytes": item.size_bytes, "modified_at": item.modified_at}


def audit_sources(docs: Sequence[SourceDocRecord], batches: Sequence[UploadBatchRecord], store: SourceFileStore, *,
                  verify: bool, leftovers: Sequence[LeftoverFile] = ()) -> SourceFindings:
    """검사 10. docs는 OpsRepo.list_source_docs(), batches는 list_upload_batches()(상태 무관) 그대로다.
    leftovers는 leftovers_of(store)(보관소가 임시 파일을 만드는 구현일 때만)."""
    rows = _stored_rows(docs, batches)
    out: dict[str, list[dict[str, Any]]] = {"missing": [], "size_mismatch": [], "hash_mismatch": []}
    for row in rows:
        _check_row(row, store, verify, out)
    referenced = {row.key for row in rows}
    return SourceFindings(
        missing=out["missing"], size_mismatch=out["size_mismatch"], hash_mismatch=out["hash_mismatch"],
        orphans=[key for key in store.keys() if key not in referenced],
        leftovers=[leftover_row(item) for item in leftovers],
        not_stored=[{"doc_id": d["doc_id"], "doc_no": d["doc_no"], "path": d["path"]} for d in docs
                    if not d["storage_key"]],
        incomplete_batches=[{"batch_id": b["batch_id"], "filename": b["filename"], "uploaded_at": b["uploaded_at"]}
                            for b in batches if b["status"] == INCOMPLETE_BATCH_STATUS],
        verified=verify)


def modified_iso(timestamp: float) -> str:
    """파일 수정 시각(st_mtime) → ISO 8601(UTC, 초 단위)."""
    return datetime.fromtimestamp(timestamp, UTC).isoformat(timespec="seconds")
