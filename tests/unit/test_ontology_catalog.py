"""온톨로지 버전 카탈로그(CR-007 V2~V7·V17·V19·V26): 메모리 구현의 목록·조회, verify, SnapshotCache, 정적 검사. Neo4j 없이."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from typing import Annotated, Any

import pytest
from pydantic import Field, TypeAdapter, ValidationError

from registry.config import PROJECT_ROOT
from registry.ontology import queries
from registry.ontology.catalog import (
    SLICE_BOUND, VERSION_PATH_PATTERN, MemoryOntologyCatalog, SnapshotBusy, SnapshotCache, SnapshotUnreadable,
    VersionMeta, VersionNotFound, iso_utc, verify,
)
from registry.ontology.compiled import CompiledOntology
from registry.stores.ops_repo import _now
from tests.ontology_util import BASE

NEW_QUERIES = ("VERSION_LIST", "VERSION_META", "VERSION_PREVIOUS")
WRITE_WORDS = ("MERGE", "CREATE", "SET", "DELETE", "DETACH", "REMOVE", "CALL", "LOAD CSV", "FOREACH")
JOIN_TIMEOUT = 10  # 테스트 스레드가 끝나기를 기다리는 상한(초). 순서는 Event가 정하고, 이 값은 교착 때 테스트를 끝내는 안전판이다
SHORT_WAIT = 0.05  # 대기 시한 테스트의 시한(초). 적재자는 Event로 붙잡혀 있어 시한이 반드시 지난다


def _v(version: str) -> CompiledOntology:
    return BASE.model_copy(update={"version": version})


def _catalog(*versions: str, current: str | None = None, **kwargs: Any) -> MemoryOntologyCatalog:
    return MemoryOntologyCatalog([_v(v) for v in versions], current=current or versions[0], **kwargs)


def _meta(snapshot: CompiledOntology = BASE, **changes: Any) -> VersionMeta:
    fields = {"version": snapshot.version, "hash": snapshot.hash, "current": True, "applied_at": None,
              "applied_by": None, "git_commit": None, "git_dirty": None, "compiler_version": "1",
              "previous_version": None} | changes
    return VersionMeta(**fields)


# ---------------------------------------------------------------- MemoryOntologyCatalog.page·get


def test_page_is_semver_descending_with_previous_versions() -> None:
    catalog = _catalog("0.3.0", "0.10.0", "0.9.0", current="0.10.0")
    rows, total = catalog.page(0, 10)
    assert [(m.version, m.previous_version, m.current) for m in rows] == [
        ("0.10.0", "0.9.0", True), ("0.9.0", "0.3.0", False), ("0.3.0", None, False)]
    assert total == 3


def test_page_ties_and_non_semver_are_deterministic() -> None:
    """키가 같은 버전은 문자열 내림차순, 비semver(키 null)는 내림차순에서 앞쪽(Neo4j ORDER BY와 같다)."""
    rows, _ = _catalog("01.2.3", "1.2.3", "dev", "0.9.0").page(0, 10)
    assert [m.version for m in rows] == ["dev", "1.2.3", "01.2.3", "0.9.0"]


def test_page_offset_limit_and_boundary_previous() -> None:
    catalog = _catalog("0.3.0", "0.10.0", "0.9.0")
    assert [(m.version, m.previous_version) for m in catalog.page(1, 1)[0]] == [("0.9.0", "0.3.0")]  # 페이지 경계
    assert [(m.version, m.previous_version) for m in catalog.page(2, 5)[0]] == [("0.3.0", None)]
    assert catalog.page(0, 2)[1] == 3


@pytest.mark.parametrize("offset", [3, 100, SLICE_BOUND, SLICE_BOUND * 4])
def test_page_past_end_is_empty_with_total(offset: int) -> None:
    assert _catalog("0.3.0", "0.10.0", "0.9.0").page(offset, 5) == ([], 3)


def test_empty_catalog() -> None:
    catalog = MemoryOntologyCatalog([], current="0.3.0")
    assert catalog.page(0, 20) == ([], 0)
    assert catalog.get("0.3.0") is None


@pytest.mark.parametrize(("offset", "limit"), [(-1, 5), (0, 0), (0, -1)])
def test_page_rejects_bad_bounds(offset: int, limit: int) -> None:
    with pytest.raises(ValueError):
        _catalog("0.3.0").page(offset, limit)


def test_get_gives_previous_version() -> None:
    catalog = _catalog("0.3.0", "0.10.0", "0.9.0", current="0.10.0")
    assert catalog.get("0.10.0") == _meta(_v("0.10.0"), compiler_version=None, previous_version="0.9.0")
    assert catalog.get("0.9.0").previous_version == "0.3.0"  # type: ignore[union-attr]
    assert catalog.get("0.3.0").previous_version is None  # type: ignore[union-attr]
    assert catalog.get("0.4.0") is None


def test_get_previous_skips_ties_and_non_semver() -> None:
    """상세의 previous_version은 semver로 '아래'인 버전만 본다(VERSION_PREVIOUS). 목록의 이웃 행과 다를 수 있다(설계 6절)."""
    catalog = _catalog("01.2.3", "1.2.3", "dev", "0.9.0")
    assert catalog.get("1.2.3").previous_version == "0.9.0"  # type: ignore[union-attr]  # 같은 키 01.2.3은 아래가 아니다
    assert catalog.get("dev").previous_version is None  # type: ignore[union-attr]  # 비semver는 조회하지 않는다
    rows, _ = catalog.page(0, 10)
    assert rows[1].version == "1.2.3" and rows[1].previous_version == "01.2.3"  # 목록은 이웃 행


def test_memory_metas_and_current() -> None:
    applied = datetime(2026, 11, 1, 19, 0, 0, 500, tzinfo=timezone(timedelta(hours=9)))
    catalog = _catalog("0.3.0", "0.4.0", current="0.4.0", metas={
        "0.3.0": {"applied_at": applied, "applied_by": "kim", "git_commit": "a" * 40, "git_dirty": False,
                  "compiler_version": "1"}})
    old = catalog.get("0.3.0")
    assert old is not None and not old.current
    assert (old.applied_at, old.applied_by, old.git_commit, old.git_dirty) == (
        "2026-11-01T10:00:00+00:00", "kim", "a" * 40, False)
    new = catalog.get("0.4.0")
    assert new is not None and new.current and new.applied_at is None and new.compiler_version is None


@pytest.mark.parametrize("bad", [
    {"versions": ["0.3.0", "0.3.0"]},
    {"versions": ["0.3.0"], "metas": {"0.4.0": {}}},
    {"versions": ["0.3.0"], "metas": {"0.3.0": {"snapshot": "{}"}}},
])
def test_memory_rejects_bad_construction(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        MemoryOntologyCatalog([_v(v) for v in bad["versions"]], current="0.3.0", metas=bad.get("metas"))


def test_memory_snapshot_and_unreadable() -> None:
    catalog = _catalog("0.3.0", "0.4.0", metas={"0.4.0": {"hash": "sha256:" + "0" * 64}})
    meta = catalog.get("0.3.0")
    assert meta is not None and catalog.snapshot(meta).version == "0.3.0"
    broken = catalog.get("0.4.0")
    assert broken is not None and broken.hash == "sha256:" + "0" * 64  # 메타데이터는 읽힌다
    with pytest.raises(SnapshotUnreadable) as info:
        catalog.snapshot(broken)
    assert info.value.reason == "hash_mismatch" and info.value.meta == broken
    with pytest.raises(VersionNotFound):
        catalog.snapshot(_meta(_v("9.9.9")))
    with pytest.raises(SnapshotUnreadable):  # 같은 버전 다른 해시(재초기화된 DB 흉내)
        catalog.snapshot(_meta(_v("0.3.0"), hash="sha256:" + "1" * 64))


# ---------------------------------------------------------------- verify(V7)


def test_verify_accepts_matching_snapshot() -> None:
    assert verify(_meta(), BASE.to_json()) == BASE
    assert verify(_meta(), BASE) is BASE


@pytest.mark.parametrize("raw", ["not json", None, 42, BASE.to_json().replace('"rules":', '"surprise":1,"rules":', 1)])
def test_verify_parse_failed(raw: Any) -> None:
    with pytest.raises(SnapshotUnreadable) as info:
        verify(_meta(), raw)
    assert info.value.reason == "parse_failed"
    assert "SnapshotUnreadable" not in str(info.value) and info.value.detail  # 원문은 detail(로그)에만


@pytest.mark.parametrize("meta_changes", [{"version": "0.4.0"}, {"hash": "sha256:" + "0" * 64}])
def test_verify_hash_mismatch_on_meta(meta_changes: dict[str, str]) -> None:
    with pytest.raises(SnapshotUnreadable) as info:
        verify(_meta(**meta_changes), BASE.to_json())
    assert info.value.reason == "hash_mismatch"


def test_verify_hash_mismatch_on_tampered_content() -> None:
    tampered = BASE.to_json().replace("육각볼트", "변조볼트")
    assert tampered != BASE.to_json()
    with pytest.raises(SnapshotUnreadable) as info:
        verify(_meta(), tampered)
    assert info.value.reason == "hash_mismatch"


# ---------------------------------------------------------------- applied_at(V26)


class _FakeNeo4jDateTime:
    """neo4j.time.DateTime 대역(나노초를 가진 값). to_native()만 쓴다."""

    def __init__(self, native: datetime) -> None:
        self.native = native

    def to_native(self) -> datetime:
        return self.native


def test_applied_at_is_utc_seconds_iso_like_ops_db() -> None:
    zoned = _FakeNeo4jDateTime(datetime(2026, 11, 1, 10, 0, 0, 999999, tzinfo=UTC))
    assert iso_utc(zoned) == "2026-11-01T10:00:00+00:00"
    kst = datetime(2026, 11, 1, 19, 0, 5, tzinfo=timezone(timedelta(hours=9)))
    assert iso_utc(kst) == "2026-11-01T10:00:05+00:00"
    assert iso_utc(datetime(2026, 11, 1, 10, 0, 0)) == "2026-11-01T10:00:00+00:00"  # 시간대 없음은 UTC
    assert iso_utc(None) is None
    shape = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")
    assert shape.match(iso_utc(zoned) or "") and shape.match(_now())
    with pytest.raises(TypeError):
        iso_utc(12345)


# ---------------------------------------------------------------- SnapshotCache(V6)


class _Loads:
    """호출 수를 세는 load. gate가 있으면 started를 알린 뒤 gate가 열릴 때까지 기다린다."""

    def __init__(self, value: CompiledOntology = BASE, *, gate: threading.Event | None = None,
                 error: BaseException | None = None) -> None:
        self.value, self.gate, self.error = value, gate, error
        self.calls = 0
        self.started = threading.Event()

    def __call__(self) -> CompiledOntology:
        self.calls += 1
        self.started.set()
        if self.gate is not None:
            assert self.gate.wait(JOIN_TIMEOUT)
        if self.error is not None:
            raise self.error
        return self.value


def _cache(size: int = 2, *, ttl: float = 30.0, wait: float = 5.0,
           clock: Callable[[], float] | None = None) -> SnapshotCache:
    if clock is None:
        return SnapshotCache(size=size, failure_ttl_seconds=ttl, wait_seconds=wait)
    return SnapshotCache(size=size, failure_ttl_seconds=ttl, wait_seconds=wait, clock=clock)


def _in_thread(fn: Callable[[], Any]) -> tuple[threading.Thread, dict[str, Any]]:
    out: dict[str, Any] = {}

    def run() -> None:
        try:
            out["value"] = fn()
        except BaseException as exc:  # noqa: BLE001  # 테스트가 결과로 본다
            out["error"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    return thread, out


def test_cache_hit_and_lru_order() -> None:
    cache = _cache(size=2)
    a, b, c = _Loads(_v("0.1.0")), _Loads(_v("0.2.0")), _Loads(_v("0.3.0"))
    assert cache.get_or_load(("0.1.0", "h"), a) is cache.get_or_load(("0.1.0", "h"), a)
    assert a.calls == 1
    cache.get_or_load(("0.2.0", "h"), b)
    cache.get_or_load(("0.1.0", "h"), a)  # 적중이 순서를 갱신한다
    cache.get_or_load(("0.3.0", "h"), c)  # 가장 오래된 0.2.0을 내보낸다
    assert cache.cached_keys() == [("0.1.0", "h"), ("0.3.0", "h")]
    cache.get_or_load(("0.2.0", "h"), b)
    assert (a.calls, b.calls, c.calls) == (1, 2, 1)


def test_cache_key_includes_hash() -> None:
    cache, load = _cache(), _Loads()
    cache.get_or_load(("0.3.0", "sha256:a"), load)
    cache.get_or_load(("0.3.0", "sha256:b"), load)
    assert load.calls == 2


def test_misses_of_different_keys_do_not_block_each_other() -> None:
    cache, gate = _cache(), threading.Event()
    slow = _Loads(_v("0.1.0"), gate=gate)
    thread, out = _in_thread(lambda: cache.get_or_load(("0.1.0", "h"), slow))
    assert slow.started.wait(JOIN_TIMEOUT)
    assert cache.get_or_load(("0.2.0", "h"), _Loads(_v("0.2.0"))).version == "0.2.0"  # A가 붙잡힌 동안 B가 끝난다
    assert "value" not in out
    gate.set()
    thread.join(JOIN_TIMEOUT)
    assert out["value"].version == "0.1.0"


def test_same_key_misses_load_once() -> None:
    cache, gate = _cache(), threading.Event()
    load = _Loads(gate=gate)
    first, out1 = _in_thread(lambda: cache.get_or_load(("0.3.0", "h"), load))
    assert load.started.wait(JOIN_TIMEOUT)
    second, out2 = _in_thread(lambda: cache.get_or_load(("0.3.0", "h"), load))
    gate.set()
    first.join(JOIN_TIMEOUT)
    second.join(JOIN_TIMEOUT)
    assert load.calls == 1 and out1["value"] is out2["value"] is BASE


def test_waiter_times_out_with_busy_then_next_call_hits() -> None:
    cache, gate = _cache(wait=SHORT_WAIT), threading.Event()
    load = _Loads(gate=gate)
    thread, out = _in_thread(lambda: cache.get_or_load(("0.3.0", "h"), load))
    assert load.started.wait(JOIN_TIMEOUT)
    with pytest.raises(SnapshotBusy) as info:
        cache.get_or_load(("0.3.0", "h"), load)
    assert info.value.wait_seconds == SHORT_WAIT
    gate.set()
    thread.join(JOIN_TIMEOUT)
    assert out["value"] is BASE
    assert cache.get_or_load(("0.3.0", "h"), load) is BASE and load.calls == 1


def test_unreadable_is_negatively_cached_for_ttl() -> None:
    now = [100.0]
    cache = _cache(ttl=30.0, clock=lambda: now[0])
    load = _Loads(error=SnapshotUnreadable(_meta(), "parse_failed", "원문"))
    for _ in range(2):
        with pytest.raises(SnapshotUnreadable) as info:
            cache.get_or_load(("0.3.0", "h"), load)
        assert info.value.reason == "parse_failed"
    assert load.calls == 1
    now[0] = 129.9
    with pytest.raises(SnapshotUnreadable):
        cache.get_or_load(("0.3.0", "h"), load)
    assert load.calls == 1
    now[0] = 130.0  # TTL이 지나면 다시 읽는다(운영자가 고친 경우)
    load.error = None
    assert cache.get_or_load(("0.3.0", "h"), load) is BASE and load.calls == 2


def test_other_errors_are_not_cached() -> None:
    cache, load = _cache(), _Loads(error=ConnectionError("연결 끊김"))
    for _ in range(2):
        with pytest.raises(ConnectionError):
            cache.get_or_load(("0.3.0", "h"), load)
    assert load.calls == 2
    with pytest.raises(VersionNotFound):  # 사라진 버전도 캐시하지 않는다
        cache.get_or_load(("0.4.0", "h"), _Loads(error=VersionNotFound("0.4.0")))


def test_negative_cache_is_bounded() -> None:
    cache = _cache(size=2)
    loads = {v: _Loads(error=SnapshotUnreadable(_meta(), "hash_mismatch")) for v in ("a", "b", "c")}
    for version, load in loads.items():
        with pytest.raises(SnapshotUnreadable):
            cache.get_or_load((version, "h"), load)
    with pytest.raises(SnapshotUnreadable):
        cache.get_or_load(("a", "h"), loads["a"])  # 가장 오래된 실패는 밀려나 다시 읽는다
    assert [load.calls for load in loads.values()] == [2, 1, 1]


def test_waiter_gets_loader_failure() -> None:
    cache, gate = _cache(), threading.Event()
    load = _Loads(gate=gate, error=SnapshotUnreadable(_meta(), "parse_failed"))
    first, out1 = _in_thread(lambda: cache.get_or_load(("0.3.0", "h"), load))
    assert load.started.wait(JOIN_TIMEOUT)
    second, out2 = _in_thread(lambda: cache.get_or_load(("0.3.0", "h"), load))
    gate.set()
    first.join(JOIN_TIMEOUT)
    second.join(JOIN_TIMEOUT)
    assert isinstance(out1["error"], SnapshotUnreadable) and isinstance(out2["error"], SnapshotUnreadable)
    assert load.calls == 1


# ---------------------------------------------------------------- 정적 검사(V3·V17·V19)


@pytest.mark.parametrize("name", NEW_QUERIES)
def test_new_queries_are_metadata_only_and_read_only(name: str) -> None:
    text = getattr(queries, name)
    assert "snapshot" not in text.lower()
    found = [w for w in WRITE_WORDS if re.search(rf"\b{w.replace(' ', r'\s+')}\b", text, flags=re.IGNORECASE)]
    assert found == [], (name, found)


@pytest.mark.parametrize("module", ["catalog.py", "compare.py"])
def test_catalog_modules_do_not_write(module: str) -> None:
    text = (PROJECT_ROOT / "src" / "registry" / "ontology" / module).read_text(encoding="utf-8")
    for forbidden in (".write(", ".schema(", "ALL_VERSION_SNAPSHOTS"):
        assert forbidden not in text, (module, forbidden)


_PATH = TypeAdapter(Annotated[str, Field(pattern=VERSION_PATH_PATTERN)])  # FastAPI Path(pattern=…)와 같은 검사기


# 앞자리 0은 받는다(원본 SEMVER spec.py와 같은 꼴, CR-007 U2 결정). 부분 10자리 이상은 받지 않는다(int64 경계)
@pytest.mark.parametrize("version", ["0.0.0", "0.3.0", "0.10.0", "999999999.0.1", "1.999999999.999999999",
                                     "01.2.3", "1.02.3", "000000000.0.0"])
def test_path_pattern_accepts(version: str) -> None:
    assert _PATH.validate_python(version) == version


@pytest.mark.parametrize("version", ["１.2.3", "1.２.3", "1234567890.0.0", "1.0000000000.0", "1.2.3.4", "1..3", "1.2.", "",
                                     "1.2", "a.b.c", "1.2.3\n", " 1.2.3", "-1.2.3"])
def test_path_pattern_rejects(version: str) -> None:
    with pytest.raises(ValidationError):
        _PATH.validate_python(version)
    assert len("999999999.999999999.999999999") == 29  # 최대 길이(V17)
