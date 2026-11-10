"""제안 그래프 서비스(CR-010 G14, proposals/graph_service.py): (지문, 기준) LRU, 계산 슬롯, 슬롯 뒤 재확인, codes_ever 기준
해시당 1회, last_basis_version, 예외 전달. 순서는 이벤트로 정하고 sleep에 기대지 않는다(GraphBusy는 짧은 대기 시한)."""

from __future__ import annotations

import threading
from dataclasses import replace
from typing import Any

import pytest

from registry.config import Settings
from registry.ontology.catalog import MemoryOntologyCatalog, VersionMeta, VersionNotFound
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import CodeHistory, codes_of
from registry.ontology.source import OntologyVersionNotFound
from registry.proposals.graph import build_graph
from registry.proposals.graph_service import ProposalGraphService
from registry.proposals.graph_types import BuiltGraph, GraphBusy, ProposalGraphBuilder, ProposalNotReady
from registry.proposals.records import ProposalRecord
from tests.proposal_util import BASE_DIR as FIXTURE_DIR  # 제안 테스트의 기준(너트 없는 사본, tests/proposal_util)
from tests.proposal_util import compiled, nut_draft
from tests.unit.test_proposal_graph import record, two_versions

JOIN_SECONDS = 30  # 스레드가 끝나기를 기다리는 안전 상한(정상이면 바로 끝난다)


class Source:
    def __init__(self, version: str) -> None:
        self.version = version
        self.calls = 0

    def current_version(self) -> str:
        self.calls += 1
        if not self.version:
            raise OntologyVersionNotFound("현재 버전이 없다")
        return self.version


class History:
    def __init__(self, codes: CodeHistory) -> None:
        self.codes = codes
        self.calls = 0

    def codes_ever(self) -> CodeHistory:
        self.calls += 1
        return self.codes


class CountingBuild:
    """build_graph를 부르며 횟수를 센다. gate를 주면 그 이벤트가 설 때까지 계산 안에서 기다린다(슬롯을 쥔 채)."""

    def __init__(self) -> None:
        self.calls = 0
        self.entered = threading.Event()
        self.gate: threading.Event | None = None

    def __call__(self, rec: ProposalRecord, basis: CompiledOntology, *, settings: Settings,
                 history: CodeHistory) -> BuiltGraph:
        self.calls += 1
        self.entered.set()
        if self.gate is not None:
            assert self.gate.wait(JOIN_SECONDS)
        return build_graph(rec, basis, settings=settings, history=history)


@pytest.fixture
def base(settings: Settings) -> CompiledOntology:
    return compiled(FIXTURE_DIR, settings)


@pytest.fixture
def nut(settings: Settings, base: CompiledOntology) -> dict[str, Any]:
    return nut_draft(settings, base).model_dump(mode="json")


def service(settings: Settings, snapshots: list[CompiledOntology], current: str, *, slots: int = 2,
            wait: float = 10.0, cache: int = 16) -> tuple[ProposalGraphService, Source, History, CountingBuild]:
    cfg = settings.proposal_review.model_copy(update={"max_concurrent_graphs": slots, "graph_wait_seconds": wait,
                                                      "graph_cache_size": cache})
    source, history, build = Source(current), History(codes_of(snapshots[0])), CountingBuild()
    svc = ProposalGraphService(source=source, catalog=MemoryOntologyCatalog(snapshots, current=current),
                               history=history, settings=settings.model_copy(update={"proposal_review": cfg}),
                               build=build)
    return svc, source, history, build


def run_thread(target: Any) -> tuple[threading.Thread, dict[str, Any]]:
    out: dict[str, Any] = {}

    def body() -> None:
        try:
            out["result"] = target()
        except BaseException as exc:  # 스레드 안의 예외를 테스트로 넘긴다
            out["error"] = exc

    thread = threading.Thread(target=body)
    thread.start()
    return thread, out


def test_service_satisfies_the_protocol(settings: Settings, base: CompiledOntology) -> None:
    svc: ProposalGraphBuilder = service(settings, [base], base.version)[0]
    assert svc.last_basis_version() is None


def test_same_digest_and_basis_builds_once(settings: Settings, base: CompiledOntology, nut: dict[str, Any]) -> None:
    svc, source, _history, build = service(settings, [base], base.version)
    rec = record(nut, base, settings)
    first = svc.build(rec)
    assert svc.build(rec) is first and build.calls == 1
    assert source.calls == 2  # 기준은 요청마다 읽는다(sync를 알아챈다)
    assert svc.last_basis_version() == base.version


def test_decide_keeps_the_digest_so_no_rebuild(settings: Settings, base: CompiledOntology, nut: dict[str, Any]) -> None:
    svc, _source, _history, build = service(settings, [base], base.version)
    rec = record(nut, base, settings)
    svc.build(rec)
    decided = replace(rec, status="accepted", updated_at="2026-11-02T00:00:09+00:00")  # 판단은 본문을 바꾸지 않는다
    svc.build(decided)
    assert build.calls == 1


def test_digest_change_in_the_same_second_rebuilds(settings: Settings, base: CompiledOntology,
                                                   nut: dict[str, Any]) -> None:
    svc, _source, _history, build = service(settings, [base], base.version)
    rec = record(nut, base, settings)
    svc.build(rec)
    check = {**(rec.check_result or {}), "warnings": [{"code": "no_evidence", "target": None, "message": "x"}]}
    changed = replace(rec, check_result=check)  # updated_at은 그대로(db D1)
    assert svc.build(changed).content_digest != svc.build(rec).content_digest
    assert build.calls == 2


def test_lru_evicts_the_oldest(settings: Settings, base: CompiledOntology, nut: dict[str, Any]) -> None:
    svc, _source, _history, build = service(settings, [base], base.version, cache=1)
    one, two = record(nut, base, settings), replace(record(nut, base, settings), check_result={"errors": []})
    svc.build(one)
    svc.build(two)
    svc.build(one)
    assert build.calls == 3


def test_codes_ever_once_per_basis_hash(settings: Settings, base: CompiledOntology, nut: dict[str, Any]) -> None:
    newer = two_versions(base, nut, settings)
    svc, source, history, _build = service(settings, [base, newer], base.version)
    svc.build(record(nut, base, settings))
    svc.build(replace(record(nut, base, settings), check_result={"errors": []}))
    assert history.calls == 1
    source.version = "0.4.0"  # sync로 현재 버전이 바뀌었다
    graph = svc.build(record(nut, base, settings))
    assert history.calls == 2
    assert graph.basis.stale and graph.basis.basis_version == "0.4.0" and svc.last_basis_version() == "0.4.0"


def test_same_content_with_another_base_version_is_not_shared(settings: Settings, base: CompiledOntology,
                                                              nut: dict[str, Any]) -> None:
    svc, _source, _history, build = service(settings, [base], base.version)
    rec = record(nut, base, settings)
    other = replace(rec, proposal_id="P2", base_version="0.2.0")
    assert not svc.build(rec).basis.stale
    assert svc.build(other).basis.stale and build.calls == 2


def test_full_slots_raise_graph_busy(settings: Settings, base: CompiledOntology, nut: dict[str, Any]) -> None:
    svc, _source, _history, build = service(settings, [base], base.version, slots=1, wait=0.01)
    build.gate = threading.Event()
    rec = record(nut, base, settings)
    thread, out = run_thread(lambda: svc.build(rec))
    assert build.entered.wait(JOIN_SECONDS)  # 첫 요청이 슬롯을 쥐고 계산 중이다
    other = replace(rec, check_result={"errors": []})
    with pytest.raises(GraphBusy) as caught:
        svc.build(other)
    assert caught.value.wait_seconds == 0.01
    build.gate.set()
    thread.join(JOIN_SECONDS)
    assert "result" in out and build.calls == 1


def test_waiter_rechecks_the_cache_after_getting_the_slot(settings: Settings, base: CompiledOntology,
                                                          nut: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """A가 계산하는 동안 B(같은 키)가 캐시를 놓치고 슬롯을 기다린다. A가 끝나면 B는 슬롯을 얻은 뒤 다시 확인해 적중한다."""
    svc, _source, _history, build = service(settings, [base], base.version, slots=1)
    build.gate = threading.Event()
    rec = record(nut, base, settings)
    first, out_a = run_thread(lambda: svc.build(rec))
    assert build.entered.wait(JOIN_SECONDS)
    missed = threading.Event()
    original = svc._cached

    def watched(key: Any) -> BuiltGraph | None:
        hit = original(key)
        if threading.current_thread() is not first and hit is None:
            missed.set()
        return hit

    monkeypatch.setattr(svc, "_cached", watched)
    second, out_b = run_thread(lambda: svc.build(rec))
    assert missed.wait(JOIN_SECONDS)  # B는 첫 확인에서 놓쳤다(A가 아직 계산 중)
    build.gate.set()
    first.join(JOIN_SECONDS)
    second.join(JOIN_SECONDS)
    assert build.calls == 1
    assert out_b["result"] is out_a["result"]


def test_not_ready_before_reading_the_basis(settings: Settings, base: CompiledOntology, nut: dict[str, Any]) -> None:
    svc, source, _history, build = service(settings, [base], base.version)
    with pytest.raises(ProposalNotReady):
        svc.build(replace(record(nut, base, settings), draft=None, status="queued"))
    assert source.calls == 0 and build.calls == 0


def test_basis_errors_pass_through(settings: Settings, base: CompiledOntology, nut: dict[str, Any]) -> None:
    svc, source, _history, build = service(settings, [base], base.version)
    rec = record(nut, base, settings)
    source.version = "9.9.9"  # 카탈로그에 없는 현재 버전
    # B3-FIX-A S4: 현재 버전의 메타가 없으면 '그 버전이 없음'(404)이 아니라 sync가 끝나지 않은 상태(409 ONTOLOGY_NOT_SYNCED)다
    with pytest.raises(OntologyVersionNotFound) as caught:
        svc.build(rec)
    assert not isinstance(caught.value, VersionNotFound) and isinstance(caught.value.__cause__, VersionNotFound)
    source.version = ""
    with pytest.raises(OntologyVersionNotFound):
        svc.build(rec)
    assert build.calls == 0 and svc.last_basis_version() is None


def test_build_failure_releases_the_slot(settings: Settings, base: CompiledOntology, nut: dict[str, Any]) -> None:
    svc, _source, _history, build = service(settings, [base], base.version, slots=1, wait=0.01)
    broken = replace(record(nut, base, settings), draft={"not": "a draft"})
    with pytest.raises(ValueError):
        svc.build(broken)
    svc.build(record(nut, base, settings))  # 슬롯이 풀려 있다(GraphBusy가 아니다)
    assert build.calls == 2


def test_current_snapshot_vanishing_is_not_synced(settings: Settings, base: CompiledOntology,
                                                  nut: dict[str, Any]) -> None:
    """B3-FIX-A S4: 메타는 읽었는데 스냅샷 조회 사이에 사라져도(카탈로그의 VersionNotFound) 현재 버전 기준이라 NOT_SYNCED다."""
    class Vanishing(MemoryOntologyCatalog):
        def snapshot(self, meta: VersionMeta) -> CompiledOntology:
            raise VersionNotFound(meta.version)

    svc = ProposalGraphService(source=Source(base.version), catalog=Vanishing([base], current=base.version),
                               history=History(codes_of(base)), settings=settings)
    with pytest.raises(OntologyVersionNotFound):
        svc.build(record(nut, base, settings))


def test_codes_ever_is_read_before_taking_a_compute_slot(settings: Settings, base: CompiledOntology,
                                                         nut: dict[str, Any]) -> None:
    """B3-FIX-A S5: codes_ever(Neo4j)는 계산 슬롯을 잡기 전에 읽는다. 슬롯 안은 순수 계산뿐이라 Neo4j가 느려도 다른 제안의
    요청이 graph_wait_seconds 뒤 503이 되지 않는다. 기준 해시당 한 번은 그대로이고, 캐시에 있으면 부르지 않는다."""
    svc, _source, history, build = service(settings, [base], base.version, slots=1, wait=0.01)
    free: list[bool] = []
    real = history.codes_ever

    def probing() -> CodeHistory:
        # 슬롯이 하나라 다른 요청(다른 지문)이 지금 계산 차례를 얻을 수 있으면 슬롯이 비어 있다
        other = replace(record(nut, base, settings), check_result={"errors": [], "warnings": [], "impacts": []})
        history.codes_ever = real  # type: ignore[method-assign]  # 안쪽 요청은 여기서 다시 재지 않는다
        try:
            svc.build(other)
            free.append(True)
        except GraphBusy:
            free.append(False)
        return real()

    history.codes_ever = probing  # type: ignore[method-assign]
    svc.build(record(nut, base, settings))
    assert free == [True]
    assert history.calls == 2 and build.calls == 2  # 바깥 요청이 부른 probing의 real() + 안쪽 요청의 real()
    svc.build(replace(record(nut, base, settings), check_result={"errors": []}))
    assert history.calls == 2  # 같은 기준 해시면 다시 부르지 않는다
