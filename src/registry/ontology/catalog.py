"""온톨로지 버전 목록·메타데이터·스냅샷 읽기(CR-007 V2·V6·V7). 읽기만 한다(정적 테스트로 고정).

- OntologyCatalog: 웹 API가 주입받는 Protocol. 노드가 보는 OntologySource는 넓히지 않는다(원칙 2)
- Neo4jOntologyCatalog: 운영. 메타데이터는 스냅샷 속성을 참조하지 않는 한 문장, 스냅샷은 SnapshotCache
- MemoryOntologyCatalog: 데모(FileOntologySource 한 버전)와 테스트(여러 버전)
잠금 순서: SnapshotCache의 맵 잠금 하나뿐이고 짧게 잡는다. 잡은 채 적재·Future 대기를 하지 않는다.
"""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal, Protocol

from registry.ontology.compiled import CompiledOntology, content_hash
from registry.ontology.diff import version_key

if TYPE_CHECKING:
    from neo4j import ManagedTransaction

    from registry.stores.neo4j_client import Neo4jClient

# V17(CR-007 U2에서 넓힘). ASCII 숫자, 부분마다 1~9자리, 앞자리 0 허용(원본 SEMVER spec.py와 같은 꼴, 유니코드 숫자는 거부).
# 부분이 9자리 이하라 version_key가 늘 int64 안이다. 부분이 10자리 이상인 버전(원본 SEMVER는 허용)은 경로로 열 수 없다(422)
VERSION_PATH_PATTERN = r"^[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}$"
# 목록 조각 오프셋의 경계. 운영 임계값이 아니다. Cypher 목록 조각(rows[$offset..$end])의 인덱스는 32비트 정수만 받는다
# (2**62는 'Expected an integer between -2147483648 and 2147483647' 오류, 테스트 컨테이너에서 확인. 설계 V17의 2**62를 낮춤)
SLICE_BOUND = 2**31 - 1
INT64_MAX = 2**63 - 1  # 바인딩할 수 있는 정수의 상한(저장소 정수 범위). 운영 임계값이 아니다
UnreadableReason = Literal["parse_failed", "hash_mismatch"]
Key = tuple[str, str]  # (version, hash)

_META_FIELDS = ("applied_at", "applied_by", "git_commit", "git_dirty", "compiler_version")
_CYPHER_INT = re.compile(r"-?[0-9]+")  # Cypher toInteger가 정수로 읽는 꼴(메모리 구현의 정렬 키)


@dataclass(frozen=True)
class VersionMeta:
    """:OntologyVersion의 메타데이터. 스냅샷은 담지 않는다."""

    version: str
    hash: str
    current: bool
    applied_at: str | None  # UTC 초 단위 ISO(V26). "2026-11-01T10:00:00+00:00"
    applied_by: str | None
    git_commit: str | None
    git_dirty: bool | None
    compiler_version: str | None
    previous_version: str | None  # semver로 바로 아래에 기록된 버전(V5). 가장 낮으면 None


class VersionNotFound(LookupError):
    """그 버전의 :OntologyVersion이 없다(메타데이터와 스냅샷 조회 사이에 사라진 경우 포함)."""

    def __init__(self, version: str) -> None:
        super().__init__(f"온톨로지 버전 {version}이 없다")
        self.version = version


class SnapshotUnreadable(Exception):
    """스냅샷을 이 서버의 모델로 읽을 수 없거나 기록된 해시와 다르다(V7). detail은 로그 전용이다(응답에 싣지 않는다)."""

    def __init__(self, meta: VersionMeta, reason: UnreadableReason, detail: str = "") -> None:
        super().__init__(f"온톨로지 버전 {meta.version}의 스냅샷을 읽을 수 없다({reason})")
        self.meta = meta
        self.reason: UnreadableReason = reason
        self.detail = detail


class SnapshotBusy(Exception):
    """같은 키의 스냅샷을 다른 요청이 적재하는 동안 대기 시한을 넘었다(V6). 적재는 계속되고 다음 요청이 결과를 받는다."""

    def __init__(self, wait_seconds: float) -> None:
        super().__init__(f"스냅샷 적재 대기 시한({wait_seconds}초)을 넘었다")
        self.wait_seconds = wait_seconds


class OntologyCatalog(Protocol):
    def page(self, offset: int, limit: int) -> tuple[list[VersionMeta], int]:
        """semver 내림차순 [offset, offset+limit)와 전체 수. 한 문장에서 읽어 같은 시점이다. previous_version을 채운다."""
        ...

    def get(self, version: str) -> VersionMeta | None: ...

    def snapshot(self, meta: VersionMeta) -> CompiledOntology:
        """(version, hash) 키. 실패는 SnapshotUnreadable, 대기 시한은 SnapshotBusy, 그사이 사라짐은 VersionNotFound."""
        ...


def verify(meta: VersionMeta, value: str | CompiledOntology | None) -> CompiledOntology:
    """역직렬화(문자열이면) → version·hash 일치 → content_hash(content()) == hash. 실패는 SnapshotUnreadable.

    몰래 고치지 않는다: 기본값으로 읽히더라도 해시가 다르면 hash_mismatch다(비교가 가짜 변경을 보이지 않게).
    """
    if isinstance(value, CompiledOntology):
        snapshot = value
    else:
        try:
            snapshot = CompiledOntology.from_json(value)  # type: ignore[arg-type]  # None·비문자열도 parse_failed
        except (ValueError, TypeError) as exc:  # pydantic ValidationError는 ValueError다
            raise SnapshotUnreadable(meta, "parse_failed", f"{type(exc).__name__}: {exc}") from None
    if snapshot.version != meta.version or snapshot.hash != meta.hash:
        raise SnapshotUnreadable(meta, "hash_mismatch",
                                 f"스냅샷 {snapshot.version}/{snapshot.hash}, 메타데이터 {meta.version}/{meta.hash}")
    actual = content_hash(snapshot.content())
    if actual != meta.hash:
        raise SnapshotUnreadable(meta, "hash_mismatch", f"내용 해시 {actual}, 기록 {meta.hash}")
    return snapshot


def iso_utc(value: Any) -> str | None:
    """Neo4j DateTime(또는 datetime)을 UTC 초 단위 ISO로 바꾼다(V26, 운영 DB 시각과 같은 꼴). 시간대가 없으면 UTC로 본다.
    문자열은 이미 바꾼 값(메모리 구현)으로 보고 그대로 둔다."""
    if value is None or isinstance(value, str):
        return value
    native = value.to_native() if hasattr(value, "to_native") else value
    if not isinstance(native, datetime):
        raise TypeError(f"applied_at이 시각이 아니다: {type(value).__name__}")
    if native.tzinfo is None:
        native = native.replace(tzinfo=UTC)
    return native.astimezone(UTC).isoformat(timespec="seconds")


def _clamp(offset: int, limit: int) -> tuple[int, int]:
    """목록 조각의 [offset, end). end는 previous_version 계산용으로 한 행 더 읽는다(limit + 1). 둘 다 SLICE_BOUND로 자른다."""
    if offset < 0 or limit < 1:
        raise ValueError(f"offset은 0 이상, limit은 1 이상이어야 한다(offset={offset}, limit={limit})")
    start = min(offset, SLICE_BOUND)
    return start, min(start + limit + 1, SLICE_BOUND)


def _with_previous(rows: Sequence[VersionMeta], limit: int) -> list[VersionMeta]:
    """정렬된 조각(limit + 1행까지)에서 앞 limit행을 내고, 각 행의 previous_version은 다음 행의 버전이다(V5)."""
    out = []
    for i, meta in enumerate(rows[:limit]):
        out.append(replace(meta, previous_version=rows[i + 1].version if i + 1 < len(rows) else None))
    return out


# ---------------------------------------------------------------- 스냅샷 캐시(V6)


class SnapshotCache:
    """키별 적재(V6). 표 셋(맵 잠금 하나로 보호): 적재 완료 LRU, 진행 중 Future, 실패 음성 캐시(만료 시각).

    get_or_load 흐름:
      1. 맵 잠금: 완료 LRU 적중이면 순서를 갱신하고 반환 / 음성 캐시가 유효하면 그 실패를 다시 던짐 /
         진행 중이면 그 Future를 집음 / 아니면 새 Future를 등록하고 '내가 적재자'
      2. 잠금 밖: 적재자는 load()를 실행하고 결과(또는 예외)를 Future에 넣는다. 나머지는 future.result(wait_seconds)
         → 시한이면 SnapshotBusy(적재는 계속되고 다음 요청이 그 결과를 받는다)
      3. 맵 잠금: 적재자가 진행 중 표에서 빼고, 성공이면 LRU에 넣고(넘치면 가장 오래된 것을 내보냄),
         SnapshotUnreadable이면 음성 캐시에 (실패, 지금 + ttl)을 넣는다(상한 같음). 그 밖의 예외(연결 오류)는 캐시하지 않는다
    clock은 주입한다(기본 time.monotonic). TTL 테스트가 시간을 정한다.
    """

    def __init__(self, *, size: int, failure_ttl_seconds: float, wait_seconds: float,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if size < 1:
            raise ValueError("size는 1 이상이어야 한다")
        self._size = size
        self._ttl = failure_ttl_seconds
        self._wait = wait_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._done: OrderedDict[Key, CompiledOntology] = OrderedDict()
        self._loading: dict[Key, Future[CompiledOntology]] = {}
        self._failed: OrderedDict[Key, tuple[SnapshotUnreadable, float]] = OrderedDict()

    def get_or_load(self, key: Key, load: Callable[[], CompiledOntology]) -> CompiledOntology:
        future, owner = self._claim(key)
        if not owner:
            try:
                return future.result(timeout=self._wait)
            except FutureTimeout:
                raise SnapshotBusy(self._wait) from None
        try:
            value = load()
        except BaseException as exc:
            self._finish(key, error=exc)
            future.set_exception(exc)
            raise
        self._finish(key, value=value)
        future.set_result(value)
        return value

    def _claim(self, key: Key) -> tuple[Future[CompiledOntology], bool]:
        """1단계(맵 잠금 안). 적중이면 이미 끝난 Future를 돌려준다. 음성 캐시가 유효하면 그 실패를 다시 던진다."""
        with self._lock:
            hit = self._done.get(key)
            if hit is not None:
                self._done.move_to_end(key)
                return _resolved(hit), False
            failed = self._failed.get(key)
            if failed is not None:
                error, expires = failed
                if self._clock() < expires:
                    raise SnapshotUnreadable(error.meta, error.reason, error.detail)
                del self._failed[key]
            pending = self._loading.get(key)
            if pending is not None:
                return pending, False
            future: Future[CompiledOntology] = Future()
            self._loading[key] = future
            return future, True

    def _finish(self, key: Key, *, value: CompiledOntology | None = None, error: BaseException | None = None) -> None:
        """3단계(맵 잠금 안). 표만 고치고 바로 놓는다."""
        with self._lock:
            self._loading.pop(key, None)
            if value is not None:
                self._done[key] = value
                self._done.move_to_end(key)
                while len(self._done) > self._size:
                    self._done.popitem(last=False)
            elif isinstance(error, SnapshotUnreadable):
                self._failed[key] = (error, self._clock() + self._ttl)
                self._failed.move_to_end(key)
                while len(self._failed) > self._size:
                    self._failed.popitem(last=False)

    def cached_keys(self) -> list[Key]:
        """완료 LRU의 키(오래된 것부터). 진단·테스트용 읽기."""
        with self._lock:
            return list(self._done)


def _resolved(value: CompiledOntology) -> Future[CompiledOntology]:
    future: Future[CompiledOntology] = Future()
    future.set_result(value)
    return future


# ---------------------------------------------------------------- Neo4j 구현(운영)


def _meta_of(row: Mapping[str, Any], previous: str | None = None) -> VersionMeta:
    return VersionMeta(version=row["version"], hash=row["hash"], current=bool(row["current"]),
                       applied_at=iso_utc(row["applied_at"]), applied_by=row["applied_by"],
                       git_commit=row["git_commit"], git_dirty=row["git_dirty"],
                       compiler_version=row["compiler_version"], previous_version=previous)


def _bindable_key(version: str) -> tuple[int, int, int] | None:
    """VERSION_PREVIOUS에 바인딩할 semver 키. semver가 아니거나 정수 범위를 넘으면 None(그때는 부르지 않는다)."""
    try:
        key = version_key(version)
    except ValueError:
        return None
    return key if all(0 <= part <= INT64_MAX for part in key) else None


class Neo4jOntologyCatalog:
    """client.read만 부른다(V19). 메타데이터는 매번 읽고, 스냅샷은 (version, hash) 키로 cache에 둔다."""

    def __init__(self, client: Neo4jClient, cache: SnapshotCache) -> None:
        self.client = client
        self.cache = cache

    def page(self, offset: int, limit: int) -> tuple[list[VersionMeta], int]:
        from registry.ontology import queries

        start, end = _clamp(offset, limit)
        record = self.client.read(lambda tx: tx.run(queries.VERSION_LIST, offset=start, end=end).single(strict=True))
        rows = [_meta_of(row) for row in record["rows"]]
        return _with_previous(rows, limit), int(record["total"])

    def get(self, version: str) -> VersionMeta | None:
        return self.client.read(_read_meta, version=version)

    def snapshot(self, meta: VersionMeta) -> CompiledOntology:
        return self.cache.get_or_load((meta.version, meta.hash), lambda: self._load(meta))

    def _load(self, meta: VersionMeta) -> CompiledOntology:
        from registry.ontology import queries

        def read(tx: ManagedTransaction) -> tuple[bool, Any]:
            record = tx.run(queries.VERSION_SNAPSHOT, version=meta.version).single()
            return (False, None) if record is None else (True, record["snapshot"])

        found, raw = self.client.read(read)
        if not found:
            raise VersionNotFound(meta.version)
        return verify(meta, raw)


def _read_meta(tx: ManagedTransaction, version: str) -> VersionMeta | None:
    """VERSION_META, 행이 있고 버전이 semver일 때만 VERSION_PREVIOUS(같은 읽기 트랜잭션)."""
    from registry.ontology import queries

    record = tx.run(queries.VERSION_META, version=version).single()
    if record is None:
        return None
    row = record.data()
    key = _bindable_key(row["version"])
    previous = None
    if key is not None:
        prev = tx.run(queries.VERSION_PREVIOUS, major=key[0], minor=key[1], patch=key[2]).single()
        previous = None if prev is None else prev["version"]
    return _meta_of(row, previous)


# ---------------------------------------------------------------- 메모리 구현(데모·테스트)


def _cypher_key(version: str) -> list[int | None]:
    """VERSION_LIST의 [toInteger(part) IN split(version, '.')] 앞 세 자리. 정수가 아니거나 없는 자리는 None(Cypher null)."""
    parts = version.split(".")
    return [int(p) if _CYPHER_INT.fullmatch(p) else None for p in (parts + [""] * 3)[:3]]


def _list_order(version: str) -> tuple[Any, ...]:
    """VERSION_LIST의 ORDER BY(키 내림차순, null이 앞, 끝에 version 내림차순)와 같은 순서를 내는 키(reverse=True로 쓴다)."""
    return (*((1, 0) if part is None else (0, part) for part in _cypher_key(version)), version)


def _lt(a: int | None, b: int) -> bool | None:
    return None if a is None else a < b


def _eq(a: int | None, b: int) -> bool | None:
    return None if a is None else a == b


def _or(a: bool | None, b: bool | None) -> bool | None:
    if a is True or b is True:
        return True
    return None if a is None or b is None else False


def _and(a: bool | None, b: bool | None) -> bool | None:
    if a is False or b is False:
        return False
    return None if a is None or b is None else True


def _below(version: str, key: tuple[int, int, int]) -> bool:
    """VERSION_PREVIOUS의 WHERE(Cypher 3값 논리. null이면 거짓)."""
    k0, k1, k2 = _cypher_key(version)
    major, minor, patch = key
    return _or(_lt(k0, major), _and(_eq(k0, major), _or(_lt(k1, minor), _and(_eq(k1, minor), _lt(k2, patch))))) is True


class MemoryOntologyCatalog:
    """버전 목록을 메모리에 둔다. 생성 때 verify를 한 번 부르고, 실패는 그 버전의 snapshot()이 다시 던진다.

    current·메타데이터 필드는 생성자가 정한다. metas[version]은 applied_at·applied_by·git_commit·git_dirty·
    compiler_version과 hash(기록된 해시. 스냅샷과 다르게 주면 hash_mismatch를 흉내 낸다)만 받는다. 정렬과
    previous_version은 Neo4j 구현의 쿼리와 같은 규칙이다.
    """

    def __init__(self, snapshots: Sequence[CompiledOntology], *, current: str,
                 metas: Mapping[str, Mapping[str, Any]] | None = None) -> None:
        metas = metas or {}
        versions = [s.version for s in snapshots]
        if len(set(versions)) != len(versions):
            raise ValueError(f"버전이 겹친다: {versions}")
        if unknown := set(metas) - set(versions):
            raise ValueError(f"스냅샷이 없는 버전의 메타데이터: {sorted(unknown)}")
        self._metas: dict[str, VersionMeta] = {}
        self._snapshots: dict[str, CompiledOntology | SnapshotUnreadable] = {}
        for snapshot in snapshots:
            meta = _memory_meta(snapshot, current=snapshot.version == current, extra=metas.get(snapshot.version, {}))
            self._metas[meta.version] = meta
            try:
                self._snapshots[meta.version] = verify(meta, snapshot)
            except SnapshotUnreadable as exc:
                self._snapshots[meta.version] = exc
        self._order = sorted(self._metas, key=_list_order, reverse=True)

    def page(self, offset: int, limit: int) -> tuple[list[VersionMeta], int]:
        start, end = _clamp(offset, limit)
        rows = [self._metas[v] for v in self._order[start:end]]
        return _with_previous(rows, limit), len(self._order)

    def get(self, version: str) -> VersionMeta | None:
        meta = self._metas.get(version)
        if meta is None:
            return None
        key = _bindable_key(version)
        below = [] if key is None else [v for v in self._order if _below(v, key)]
        return replace(meta, previous_version=below[0] if below else None)  # _order가 이미 내림차순이다

    def snapshot(self, meta: VersionMeta) -> CompiledOntology:
        stored = self._snapshots.get(meta.version)
        if stored is None:
            raise VersionNotFound(meta.version)
        if isinstance(stored, SnapshotUnreadable):
            raise SnapshotUnreadable(meta, stored.reason, stored.detail)
        if stored.hash != meta.hash:
            raise SnapshotUnreadable(meta, "hash_mismatch", f"스냅샷 {stored.hash}, 메타데이터 {meta.hash}")
        return stored


def _memory_meta(snapshot: CompiledOntology, *, current: bool, extra: Mapping[str, Any]) -> VersionMeta:
    if unknown := set(extra) - {*_META_FIELDS, "hash"}:
        raise ValueError(f"모르는 메타데이터 필드: {sorted(unknown)}")
    fields = {name: extra.get(name) for name in _META_FIELDS}
    fields["applied_at"] = iso_utc(fields["applied_at"])
    return VersionMeta(version=snapshot.version, hash=extra.get("hash", snapshot.hash), current=current,
                       previous_version=None, **fields)
