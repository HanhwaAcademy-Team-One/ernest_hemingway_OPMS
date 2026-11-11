"""온톨로지 버전 열람 웹 API(CR-007 A-29~A-32, V5·V7·V10~V14·V17·V21·V24). 여러 버전의 MemoryOntologyCatalog. Neo4j 없이."""

from __future__ import annotations

import dataclasses
import json
import logging
import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from neo4j.exceptions import ServiceUnavailable, SessionExpired, TransientError
from pydantic import ValidationError
from sqlalchemy import func, inspect, select, table

from registry.api import ontology_views, routes_ontology
from registry.api.app import create_app
from registry.api.ontology_views import canonical_json, proposal_refs
from registry.contracts import (
    PAGE_MAX, ApiError, OntologyDiffView, OntologySchemaView, OntologyVersionPage, OntologyVersionView,
)
from registry.ontology import compare as compare_mod
from registry.ontology.catalog import (
    MemoryOntologyCatalog, OntologyCatalog, SnapshotBusy, VersionMeta, VersionNotFound,
)
from registry.ontology.compare import ComparisonBusy, OntologyVersionDeps, VersionComparer
from registry.ontology.compile import COMPILER_VERSION
from registry.ontology.compiled import CompiledOntology, TermEntry, TermTarget, content_hash
from registry.proposals.records import ProposalRecord, ProposalStatus
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import Api, ApiFactory, api_factory
from tests.ontology_util import BASE
from tests.proposal_util import stage_applied

URL = "/api/v1/ontology/versions"
NUT_CODES = ("Class:BlindRivet", "Class:Rivet")


# ---------------------------------------------------------------- 스냅샷 변형


def _rehash(snapshot: CompiledOntology, version: str, **update: Any) -> CompiledOntology:
    """내용을 고친 사본(verify를 통과하도록 해시를 다시 계산한다)."""
    out = snapshot.model_copy(update={"version": version, **update})
    return out.model_copy(update={"hash": content_hash(out.content())})


def _with_nut(snapshot: CompiledOntology, version: str) -> CompiledOntology:
    """Rivet(비리프)·BlindRivet(리프) 클래스와 표기 blindrivet을 더한 버전(minor)."""
    bolt, hexbolt = snapshot.classes["Bolt"], snapshot.classes["HexBolt"]
    root = bolt.path[:-1]
    nut = bolt.model_copy(update={"label": {"ko": "리벳", "en": "Rivet"}, "path": [*root, "Rivet"], "terms": ["rivet"]})
    blindrivet = hexbolt.model_copy(update={"label": {"ko": "블라인드리벳", "en": "Blind rivet"}, "parent": "Rivet",
                                        "path": [*root, "Rivet", "BlindRivet"], "terms": ["blindrivet"]})
    terms = {**snapshot.terms, "blindrivet": TermEntry(text="Blind rivet", targets=[TermTarget(type="class", code="BlindRivet")])}
    return _rehash(snapshot, version, classes={**snapshot.classes, "Rivet": nut, "BlindRivet": blindrivet}, terms=terms)


def _relabel(snapshot: CompiledOntology, version: str, code: str, **label: str | None) -> CompiledOntology:
    cls = snapshot.classes[code]
    return _rehash(snapshot, version, classes={**snapshot.classes,
                                               code: cls.model_copy(update={"label": {**cls.label, **label}})})


V3 = _rehash(BASE, "0.3.0")
V4 = _with_nut(V3, "0.4.0")
V5 = _relabel(V4, "0.5.0", "HexBolt", ko="육각 볼트")
META_V3 = {"applied_at": "2026-10-01T09:00:00+00:00", "applied_by": "kim", "git_commit": "a" * 40, "git_dirty": False,
           "compiler_version": COMPILER_VERSION}


def _deps(*snapshots: CompiledOntology, current: str | None = None, metas: dict[str, dict[str, Any]] | None = None,
          max_changes: int = 2000, catalog: OntologyCatalog | None = None) -> OntologyVersionDeps:
    catalog = catalog or MemoryOntologyCatalog(snapshots, current=current or snapshots[-1].version, metas=metas)
    return OntologyVersionDeps(catalog=catalog, comparer=VersionComparer(cache_size=8, max_concurrent=2,
                                                                         wait_seconds=10, max_changes=max_changes))


@dataclasses.dataclass
class _Vanishing:
    """메타데이터는 있는데 스냅샷 조회 사이에 노드가 사라진 카탈로그(VersionNotFound), 또는 적재 대기 시한(SnapshotBusy)."""

    inner: OntologyCatalog
    vanish: frozenset[str] = frozenset()
    busy: frozenset[str] = frozenset()

    def page(self, offset: int, limit: int) -> tuple[list[VersionMeta], int]:
        return self.inner.page(offset, limit)

    def get(self, version: str) -> VersionMeta | None:
        return self.inner.get(version)

    def snapshot(self, meta: VersionMeta) -> CompiledOntology:
        if meta.version in self.vanish:
            raise VersionNotFound(meta.version)
        if meta.version in self.busy:
            raise SnapshotBusy(10)
        return self.inner.snapshot(meta)


class _BusyComparer(VersionComparer):
    def compare(self, base: CompiledOntology, target: CompiledOntology) -> compare_mod.ComparisonResult:
        raise ComparisonBusy(2.5)


class _NoRunner:
    """체크포인터·실행기를 쓰면 실패하는 대역(V21)."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"온톨로지 열람 API가 실행기({name})를 썼다")


# ---------------------------------------------------------------- 도구


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def _api(make: ApiFactory, deps: OntologyVersionDeps) -> Api:
    api = make(ontology_versions=deps)
    svc = dataclasses.replace(api.services, runner=_NoRunner())  # type: ignore[arg-type]
    return Api(client=TestClient(create_app(svc)), services=svc)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    same = {"compiler_version": COMPILER_VERSION}
    return _api(make, _deps(V3, V4, V5, metas={"0.3.0": META_V3, "0.4.0": same, "0.5.0": same}))


def _store(api: Api) -> SqlProposalStore:
    store = api.services.proposals.store
    assert isinstance(store, SqlProposalStore)
    return store


def add_proposal(api: Api, *, codes: tuple[str, ...], applied_version: str | None,
                 status: ProposalStatus = "applied") -> ProposalRecord:
    """검토 건(문서 포함)과 제안 행 하나를 운영 DB에 둔다. 전이 표대로 queued → … → status."""
    return stage_applied(_store(api), api.ops, codes=codes, applied_version=applied_version, status=status,
                         target_class="BlindRivet")


def error(res: Any) -> Any:
    return ApiError.model_validate(res.json()).error


def _version(api: Api, version: str) -> OntologyVersionView:
    res = api.client.get(f"{URL}/{version}")
    assert res.status_code == 200, res.text
    return OntologyVersionView.model_validate(res.json())


def _diff(api: Api, base: str, target: str) -> OntologyDiffView:
    res = api.client.get(f"{URL}/{base}/diff/{target}")
    assert res.status_code == 200, res.text
    return OntologyDiffView.model_validate(res.json())


def _row_counts(api: Api) -> dict[str, int]:
    engine = api.ops.engine
    with engine.connect() as conn:
        return {name: conn.execute(select(func.count()).select_from(table(name))).scalar_one()
                for name in inspect(engine).get_table_names()}


# ---------------------------------------------------------------- 등록

ROUTES = (URL, f"{URL}/{{version}}", f"{URL}/{{version}}/schema", f"{URL}/{{base}}/diff/{{target}}")


def test_openapi_lists_ontology_routes_with_503(api: Api) -> None:
    """A-29~A-32가 등록되어 있고 오류 응답 표에 503(ONTOLOGY_BUSY)이 있다. 모두 GET뿐이다."""
    paths = api.client.get("/openapi.json").json()["paths"]
    for path in ROUTES:
        assert set(paths[path]) == {"get"}, path
        assert "503" in paths[path]["get"]["responses"], path


# ---------------------------------------------------------------- A-29 목록


def test_list_default_size_semver_descending_with_metadata(api: Api) -> None:
    res = api.client.get(URL)
    assert res.status_code == 200, res.text
    page = OntologyVersionPage.model_validate(res.json())
    assert (page.total, page.page, page.size) == (3, 1, api.services.settings.ontology_versions.default_page_size)
    assert [(v.version, v.previous_version, v.current) for v in page.items] == [
        ("0.5.0", "0.4.0", True), ("0.4.0", "0.3.0", False), ("0.3.0", None, False)]
    low = page.items[2]
    assert (low.applied_at, low.applied_by, low.git_commit, low.git_dirty, low.compiler_version, low.hash) == (
        "2026-10-01T09:00:00+00:00", "kim", "a" * 40, False, COMPILER_VERSION, V3.hash)


def test_list_page_boundary_keeps_previous_version(api: Api) -> None:
    page = api.client.get(URL, params={"page": 2, "size": 1}).json()
    assert [(v["version"], v["previous_version"]) for v in page["items"]] == [("0.4.0", "0.3.0")]
    assert (page["total"], page["page"], page["size"]) == (3, 2, 1)


@pytest.mark.parametrize("params", [{"size": 101}, {"size": 0}, {"page": 0}, {"page": -1}, {"size": "x"}])
def test_list_rejects_out_of_range_query(api: Api, params: dict[str, Any]) -> None:
    res = api.client.get(URL, params=params)
    assert res.status_code == 422 and error(res).code == "INVALID_REQUEST"


def test_list_max_size_is_allowed(api: Api) -> None:
    res = api.client.get(URL, params={"size": api.services.settings.ontology_versions.max_page_size})
    assert res.status_code == 200 and len(res.json()["items"]) == 3


@pytest.mark.parametrize("page", [4, PAGE_MAX])
def test_list_page_past_the_end_is_empty_not_error(api: Api, page: int) -> None:
    """전체 수를 넘는 쪽은 상한(PAGE_MAX) 안이면 오류 없이 빈 쪽이다(V17)."""
    res = api.client.get(URL, params={"page": page, "size": 1})
    assert res.status_code == 200, res.text
    assert res.json()["items"] == [] and res.json()["total"] == 3


@pytest.mark.parametrize("page", [PAGE_MAX + 1, 10**30])
def test_list_page_over_page_max_is_422(api: Api, page: int) -> None:
    """B2-FIX-B: V17의 '쪽 번호 상한 없음'을 목록 API 공통 상한(PAGE_MAX, 넘으면 422)으로 바꿨다."""
    res = api.client.get(URL, params={"page": page, "size": 1})
    assert res.status_code == 422 and error(res).code == "INVALID_REQUEST"


def test_list_empty_catalog(make: ApiFactory) -> None:
    api = _api(make, _deps(catalog=MemoryOntologyCatalog([], current="0.0.0")))
    assert api.client.get(URL).json() == {"items": [], "total": 0, "page": 1, "size": 20}


# ---------------------------------------------------------------- A-30 상세

def test_version_counts_and_summary(api: Api) -> None:
    view = _version(api, "0.4.0")
    assert view.summary.version == "0.4.0" and view.summary.previous_version == "0.3.0"
    assert view.snapshot_problem is None and view.current_compiler_version == COMPILER_VERSION
    assert view.counts is not None
    assert (view.counts.classes, view.counts.leaf_classes, view.counts.terms) == (
        len(V4.classes), sum(c.leaf for c in V4.classes.values()), len(V4.terms))
    assert (view.counts.properties, view.counts.concepts, view.counts.units, view.counts.rules) == (
        len(V4.properties), len(V4.concepts), len(V4.units), len(V4.rules))
    assert view.counts.schemes == len({c.scheme for c in V4.concepts.values()} | {
        p.scheme for p in V4.properties.values() if p.scheme})
    assert view.proposals == []


def test_version_proposals_follow_v13(api: Api, caplog: pytest.LogCaptureFixture) -> None:
    """기록 버전 == V 이거나 introduced가 참인 applied 행만, proposal_id순(V13)."""
    own = add_proposal(api, codes=NUT_CODES, applied_version="0.4.0")  # V에서 처음 생김
    late = add_proposal(api, codes=("Class:Rivet",), applied_version="0.5.0")  # 늦게 표시됨(기록은 뒤 버전)
    old = add_proposal(api, codes=("Class:HexBolt",), applied_version="0.4.0")  # 기록은 V인데 이전 버전에 이미 있음
    add_proposal(api, codes=NUT_CODES, applied_version=None, status="approved")  # applied가 아님
    add_proposal(api, codes=("Property:length",), applied_version="0.3.0")  # 무관한 버전
    empty = add_proposal(api, codes=(), applied_version="0.5.0")  # new_codes가 비면 introduced는 거짓
    add_proposal(api, codes=NUT_CODES, applied_version="dev")  # semver가 아님: 건너뛰고 경고
    with caplog.at_level(logging.WARNING, logger="registry.api.ontology_views"):
        view = _version(api, "0.4.0")
    refs = {r.proposal_id: r for r in view.proposals}
    assert list(refs) == sorted(refs) == sorted([own.proposal_id, late.proposal_id, old.proposal_id])
    assert (refs[own.proposal_id].introduced, refs[late.proposal_id].introduced, refs[old.proposal_id].introduced) == (
        True, True, False)
    ref = refs[own.proposal_id]
    task = api.ops.get_review_task(own.review_id)
    assert task is not None
    assert (ref.review_id, ref.review_no, ref.target_class, ref.new_codes, ref.decided_by, ref.applied_version) == (
        own.review_id, task["review_no"], "BlindRivet", list(NUT_CODES), "admin", "0.4.0")
    assert "'dev'" in caplog.text
    later = {r.proposal_id: r.introduced for r in _version(api, "0.5.0").proposals}
    assert later == {late.proposal_id: False, empty.proposal_id: False}  # 기록이 V면 introduced가 거짓이어도 보인다


def test_version_unreadable_snapshot_is_200_with_problem(make: ApiFactory) -> None:
    api = _api(make, _deps(V3, V4, metas={"0.4.0": {"hash": "sha256:" + "0" * 64}}))
    own = add_proposal(api, codes=NUT_CODES, applied_version="0.4.0")
    view = _version(api, "0.4.0")
    assert (view.counts, view.snapshot_problem) == (None, "hash_mismatch")
    assert [(r.proposal_id, r.introduced) for r in view.proposals] == [(own.proposal_id, None)]


def test_version_unreadable_previous_makes_introduced_null(make: ApiFactory) -> None:
    api = _api(make, _deps(V3, V4, metas={"0.3.0": {"hash": "sha256:" + "0" * 64}}))
    own = add_proposal(api, codes=NUT_CODES, applied_version="0.4.0")
    add_proposal(api, codes=NUT_CODES, applied_version="0.5.0")  # introduced를 정할 수 없으니 기록 버전만 본다
    view = _version(api, "0.4.0")
    assert view.counts is not None and view.snapshot_problem is None
    assert [(r.proposal_id, r.introduced) for r in view.proposals] == [(own.proposal_id, None)]


def test_version_lowest_has_no_base(api: Api) -> None:
    """가장 낮은 버전은 기준이 없어 '대상에 모두 있음'만 본다."""
    old = add_proposal(api, codes=("Class:HexBolt",), applied_version="0.4.0")
    assert [(r.proposal_id, r.introduced) for r in _version(api, "0.3.0").proposals] == [(old.proposal_id, True)]


def test_version_not_found_vanished_and_bad_path(make: ApiFactory) -> None:
    api = _api(make, _deps(catalog=_Vanishing(MemoryOntologyCatalog([V3, V4], current="0.4.0"),
                                              vanish=frozenset({"0.4.0"}))))
    for path, status, code in ((f"{URL}/0.4.0", 404, "ONTOLOGY_VERSION_NOT_FOUND"),
                               (f"{URL}/9.9.9", 404, "ONTOLOGY_VERSION_NOT_FOUND"),
                               (f"{URL}/01.2.3", 404, "ONTOLOGY_VERSION_NOT_FOUND"),  # 앞자리 0은 형식상 받는다
                               (f"{URL}/1.2", 422, "INVALID_REQUEST"),
                               (f"{URL}/1234567890.0.0", 422, "INVALID_REQUEST"),  # 부분 10자리 이상은 열 수 없다
                               (f"{URL}/１.2.3", 422, "INVALID_REQUEST")):
        res = api.client.get(path)
        assert (res.status_code, error(res).code) == (status, code), path
    assert error(api.client.get(f"{URL}/9.9.9")).details == {"version": "9.9.9"}


@dataclasses.dataclass
class _Down:
    """Neo4j에 닿지 못하는 카탈로그(B2-FIX-B, 25 S5). 드라이버가 다시 시도한 뒤 올리는 예외를 그대로 던진다."""

    error: Exception

    def page(self, offset: int, limit: int) -> tuple[list[VersionMeta], int]:
        raise self.error

    def get(self, version: str) -> VersionMeta | None:
        raise self.error

    def snapshot(self, meta: VersionMeta) -> CompiledOntology:
        raise self.error


@pytest.mark.parametrize("exc", [ServiceUnavailable("연결 끊김"), SessionExpired("세션 만료"), TransientError("일시 오류")],
                         ids=["unavailable", "expired", "transient"])
def test_neo4j_outage_is_503_with_retry_after(make: ApiFactory, exc: Exception) -> None:
    """목록·메타데이터 읽기(_meta)의 Neo4j 장애는 500이 아니라 503 ONTOLOGY_BUSY + Retry-After(snapshot_wait_seconds)."""
    api = _api(make, _deps(catalog=_Down(exc)))
    wait = api.services.settings.ontology_versions.snapshot_wait_seconds
    for path in (URL, f"{URL}/0.4.0", f"{URL}/0.4.0/schema", f"{URL}/0.3.0/diff/0.4.0"):
        res = api.client.get(path)
        assert res.status_code == 503, (path, res.text)
        assert error(res).code == "ONTOLOGY_BUSY" and error(res).details == {"retry_after_seconds": wait}
        assert res.headers["Retry-After"] == str(math.ceil(wait))


def test_neo4j_outage_while_loading_snapshot_is_503(make: ApiFactory) -> None:
    """메타데이터는 읽었는데 스냅샷 적재 중에 끊겨도 503이다(SnapshotCache는 연결 오류를 캐시하지 않는다)."""
    class _SnapshotDown(MemoryOntologyCatalog):
        def snapshot(self, meta: VersionMeta) -> CompiledOntology:
            raise ServiceUnavailable("적재 중 끊김")

    api = _api(make, _deps(catalog=_SnapshotDown([V3, V4], current="0.4.0")))
    for path in (f"{URL}/0.4.0/schema", f"{URL}/0.3.0/diff/0.4.0"):
        res = api.client.get(path)
        assert res.status_code == 503 and error(res).code == "ONTOLOGY_BUSY", path


def test_version_snapshot_wait_timeout_is_503_with_retry_after(make: ApiFactory) -> None:
    api = _api(make, _deps(catalog=_Vanishing(MemoryOntologyCatalog([V3, V4], current="0.4.0"),
                                              busy=frozenset({"0.4.0"}))))
    for path in (f"{URL}/0.4.0", f"{URL}/0.4.0/schema", f"{URL}/0.3.0/diff/0.4.0"):
        res = api.client.get(path)
        assert res.status_code == 503, path
        assert error(res).code == "ONTOLOGY_BUSY" and error(res).details == {"retry_after_seconds": 10}
        assert res.headers["Retry-After"] == "10"


def test_version_previous_busy_is_503(make: ApiFactory) -> None:
    """이전 버전 적재의 대기 시한도 503이다(읽을 수 없음과 달리 다시 시도하면 된다)."""
    api = _api(make, _deps(catalog=_Vanishing(MemoryOntologyCatalog([V3, V4], current="0.4.0"),
                                              busy=frozenset({"0.3.0"}))))
    assert api.client.get(f"{URL}/0.4.0").status_code == 503


@pytest.mark.parametrize(("view", "path"), [
    ("version_page", URL), ("version_view", f"{URL}/0.4.0"), ("schema_view", f"{URL}/0.4.0/schema"),
    ("diff_view", f"{URL}/0.3.0/diff/0.4.0"),
])
def test_response_model_error_is_500_not_proposal_body_invalid(api: Api, monkeypatch: pytest.MonkeyPatch, view: str,
                                                              path: str) -> None:
    """B3-FIX-A R1: 응답 모델을 만들다 난 pydantic ValidationError는 코드·계약 결함이라 500이다. 제안 본문 문제(409
    PROPOSAL_BODY_INVALID)로 바꾸지 않는다(그 매핑은 그래프 빌더의 ProposalBodyInvalid만 본다)."""
    with pytest.raises(ValidationError) as caught:
        OntologyVersionView.model_validate({})

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise caught.value

    monkeypatch.setattr(routes_ontology, view, broken)
    res = TestClient(create_app(api.services), raise_server_exceptions=False).get(path)
    assert res.status_code == 500 and "PROPOSAL_BODY_INVALID" not in res.text


# ---------------------------------------------------------------- A-31 스키마


def test_schema_classes_depth_first_with_structure(api: Api) -> None:
    res = api.client.get(f"{URL}/0.4.0/schema")
    assert res.status_code == 200, res.text
    schema = OntologySchemaView.model_validate(res.json())
    assert (schema.version, schema.hash) == ("0.4.0", V4.hash)
    assert [(c.code, c.depth) for c in schema.classes] == [
        ("Assembly", 0), ("JointModule", 1), ("ToolIOModule", 1),  # 조립품(로봇 장비급·구조, 0.17.0)
        ("ElectricalPart", 0), ("Cable", 1), ("Connector", 1),  # 전기 부품(로봇 부품급, 0.16.0)
        ("Equipment", 0), ("OperatingDevice", 1), ("TeachPendant", 2), ("RobotArm", 1), ("RobotController", 1),  # 장비(0.17.0)
        ("MechanicalPart", 0), ("Cover", 1), ("Fastener", 1),  # 커버(0.16.0)
        ("Bolt", 2), ("ButtonHeadBolt", 3), ("CountersunkHeadBolt", 3), ("HandTightBolt", 3), ("WingBolt", 4), ("HexBolt", 3), ("HexFlangeBolt", 3), ("SocketHeadBolt", 3),  # 손조임·나비(KAN-121), 소켓 헤드(PDM 시연), 버튼·접시 머리(0.20.0)
        ("Nut", 2), ("HandTightNut", 3), ("WingNut", 4), ("HexFlangeNut", 3), ("HexNut", 3),  # 너트 계열(KAN-112), 나비(KAN-121)
        ("Rivet", 2), ("BlindRivet", 3),
        ("Washer", 2), ("FlatWasher", 3), ("LockWasher", 3), ("SpringWasher", 4),  # 원본의 와셔 계열(KAN-115)
        ("ToothLockWasher", 4),  # 톱니와셔(KAN-121)
        ("LocatingPin", 1)]  # 위치 결정 핀(0.16.0)
    hexbolt = next(c for c in schema.classes if c.code == "HexBolt")
    source = V4.classes["HexBolt"]
    assert (hexbolt.label, hexbolt.label_en, hexbolt.parent, hexbolt.leaf) == ("육각볼트", "Hex bolt", "Bolt", True)
    assert [p.prop_key for p in hexbolt.properties] == sorted(source.properties)
    length = next(p for p in hexbolt.properties if p.prop_key == "length")
    assert (length.required, length.min, length.max, length.severity) == (
        source.properties["length"].required, source.properties["length"].min, source.properties["length"].max,
        source.properties["length"].severity)
    assert [k.model_dump() for k in hexbolt.key_properties] == [k.model_dump() for k in source.key_properties]
    assert (hexbolt.distinguishing, hexbolt.own_distinguishing, hexbolt.sibling_markers, hexbolt.rules,
            hexbolt.terms) == (source.distinguishing, source.own_distinguishing, source.sibling_markers, source.rules,
                               source.terms)
    assert hexbolt.declared_json == canonical_json(source.declared) and json.loads(hexbolt.declared_json) == source.declared


def test_schema_sections_sorted_and_json_fields_canonical(api: Api) -> None:
    schema = OntologySchemaView.model_validate(api.client.get(f"{URL}/0.4.0/schema").json())
    assert [p.key for p in schema.properties] == sorted(V4.properties)
    assert [(c.scheme, c.code) for c in schema.concepts] == sorted((c.scheme, k) for k, c in V4.concepts.items())
    assert [r.rule_id for r in schema.rules] == sorted(V4.rules)
    assert [u.key for u in schema.units] == sorted(V4.units)
    assert [t.norm for t in schema.terms] == sorted(V4.terms)
    assert schema.severity_defaults == V4.severity_defaults
    for prop in schema.properties:
        assert prop.value_patterns_json == canonical_json(V4.properties[prop.key].value_patterns)
    for rule in schema.rules:
        assert rule.spec_json == canonical_json(V4.rules[rule.rule_id].spec)
    blindrivet = next(t for t in schema.terms if t.norm == "blindrivet")
    assert (blindrivet.text, [(x.type, x.code) for x in blindrivet.targets]) == ("Blind rivet", [("class", "BlindRivet")])


def test_schema_label_falls_back_to_code(make: ApiFactory) -> None:
    unlabeled = _rehash(V3, "0.3.1", classes={**V3.classes, "Bolt": V3.classes["Bolt"].model_copy(
        update={"label": {"en": "Bolt"}})})
    api = _api(make, _deps(unlabeled))
    bolt = next(c for c in api.client.get(f"{URL}/0.3.1/schema").json()["classes"] if c["code"] == "Bolt")
    assert (bolt["label"], bolt["label_en"]) == ("Bolt", "Bolt")


def test_schema_unreadable_is_409_without_raw_detail(make: ApiFactory) -> None:
    api = _api(make, _deps(V3, V4, metas={"0.4.0": {"hash": "sha256:" + "0" * 64, "git_commit": "b" * 40,
                                                   "compiler_version": "0"}}))
    res = api.client.get(f"{URL}/0.4.0/schema")
    assert res.status_code == 409
    body = error(res)
    assert body.code == "SNAPSHOT_UNREADABLE"
    assert body.details == {"version": "0.4.0", "reason": "hash_mismatch", "compiler_version": "0",
                            "current_compiler_version": COMPILER_VERSION, "git_commit": "b" * 40}
    assert body.message == ("온톨로지 버전 0.4.0의 스냅샷을 이 서버가 읽을 수 없습니다. "
                            f"관리자가 git 커밋 {'b' * 40}의 원본으로 확인해야 합니다")
    assert V4.hash not in res.text  # 예외 원문(스냅샷 해시)은 로그에만


# ---------------------------------------------------------------- A-32 비교


def test_diff_low_to_high(api: Api) -> None:
    own = add_proposal(api, codes=NUT_CODES, applied_version="0.4.0")
    late = add_proposal(api, codes=("Class:Rivet",), applied_version="0.5.0")  # 구간 밖 기록, 구간 안에서 도입
    old = add_proposal(api, codes=("Class:HexBolt",), applied_version="0.4.0")  # 구간 안 기록, 도입은 아님
    add_proposal(api, codes=("Class:HexBolt",), applied_version="0.3.0")  # 구간 (아래, 위]의 아래 경계는 빠진다
    view = _diff(api, "0.3.0", "0.4.0")
    assert (view.base.version, view.target.version) == ("0.3.0", "0.4.0")
    assert (view.required_bump, view.actual_bump, view.bump_sufficient, view.content_equal) == (
        "minor", "minor", True, False)
    assert view.compiler_mismatch is False and view.truncated is False
    assert [(s.section, s.added, s.removed, s.changed) for s in view.sections] == [("class", 2, 0, 0), ("term", 1, 0, 0)]
    assert [(c.section, c.code, c.field, c.kind, c.before_json, c.after_json) for c in view.changes] == [
        ("class", "BlindRivet", None, "added", None, None), ("class", "Rivet", None, "added", None, None),
        ("term", "blindrivet", None, "added", None, None)]
    assert view.total_changes == 3 and view.changes[0].target == "Class:BlindRivet"
    assert {r.proposal_id: r.introduced for r in view.proposals} == {
        own.proposal_id: True, late.proposal_id: True, old.proposal_id: False}
    assert [r.proposal_id for r in view.proposals] == sorted(r.proposal_id for r in view.proposals)


def test_diff_high_to_low_is_lower_and_insufficient(api: Api) -> None:
    own = add_proposal(api, codes=NUT_CODES, applied_version="0.4.0")
    view = _diff(api, "0.4.0", "0.3.0")
    assert (view.required_bump, view.actual_bump, view.bump_sufficient) == ("major", "lower", False)
    assert [(c.kind, c.code) for c in view.changes] == [("removed", "BlindRivet"), ("removed", "Rivet"), ("removed", "blindrivet")]
    assert [(r.proposal_id, r.introduced) for r in view.proposals] == [(own.proposal_id, True)]  # 구간은 방향과 무관


def test_diff_same_version_is_equal(api: Api) -> None:
    add_proposal(api, codes=NUT_CODES, applied_version="0.4.0")
    view = _diff(api, "0.4.0", "0.4.0")
    assert (view.content_equal, view.bump_sufficient, view.required_bump, view.actual_bump) == (True, True, "none", "none")
    assert (view.total_changes, view.changes, view.sections, view.proposals) == (0, [], [], [])


def test_diff_bump_insufficient(make: ApiFactory) -> None:
    api = _api(make, _deps(V3, _with_nut(V3, "0.3.1")))
    view = _diff(api, "0.3.0", "0.3.1")
    assert (view.required_bump, view.actual_bump, view.bump_sufficient) == ("minor", "patch", False)


def test_diff_term_text_only(make: ApiFactory) -> None:
    """표기 원문만 다르면 해시가 다르고 변경은 표기 절뿐, required_bump는 sync 기준(none)이다(V23)."""
    hexbolt = V3.terms["hexbolt"]
    retext = _rehash(V3, "0.3.1", terms={**V3.terms, "hexbolt": hexbolt.model_copy(update={"text": "HEX BOLT"})})
    view = _diff(_api(make, _deps(V3, retext)), "0.3.0", "0.3.1")
    assert (view.content_equal, view.required_bump, view.actual_bump, view.bump_sufficient) == (
        False, "none", "patch", True)
    assert [(s.section, s.added, s.removed, s.changed) for s in view.sections] == [("term", 0, 0, 1)]
    assert [(c.section, c.code, c.field, c.level, c.before_json, c.after_json) for c in view.changes] == [
        ("term", "hexbolt", "text", "patch", json.dumps(hexbolt.text, ensure_ascii=False), '"HEX BOLT"')]


def test_diff_nested_field_and_json_null_vs_absent(make: ApiFactory) -> None:
    """펼친 잎 경로(label.en). JSON null은 "null", 그쪽에 없음은 None(V10)."""
    no_en = _relabel(V3, "0.3.0", "HexBolt", en=None)
    view = _diff(_api(make, _deps(no_en, _rehash(V3, "0.3.1"))), "0.3.0", "0.3.1")
    assert [(c.code, c.field, c.kind, c.before_json, c.after_json) for c in view.changes] == [
        ("HexBolt", "label.en", "changed", "null", '"Hex bolt"')]
    assert view.changes[0].target == "Class:HexBolt.label.en"


def test_diff_truncated_counts_all(make: ApiFactory) -> None:
    api = _api(make, _deps(V3, V4, max_changes=2))
    view = _diff(api, "0.3.0", "0.4.0")
    assert (view.total_changes, len(view.changes), view.truncated) == (3, 2, True)
    assert [(s.section, s.added) for s in view.sections] == [("class", 2), ("term", 1)]  # 상한 전 전체


def test_diff_compiler_mismatch(make: ApiFactory) -> None:
    api = _api(make, _deps(V3, V4, metas={"0.3.0": {"compiler_version": "0"}, "0.4.0": {"compiler_version": "1"}}))
    assert _diff(api, "0.3.0", "0.4.0").compiler_mismatch is True
    assert _diff(api, "0.4.0", "0.4.0").compiler_mismatch is False


def test_diff_not_found_names_missing_side(api: Api) -> None:
    for path, missing in ((f"{URL}/9.9.9/diff/0.4.0", "9.9.9"), (f"{URL}/0.4.0/diff/9.9.9", "9.9.9"),
                          (f"{URL}/8.8.8/diff/9.9.9", "8.8.8")):  # base를 먼저 본다
        res = api.client.get(path)
        assert res.status_code == 404 and error(res).details == {"version": missing}, path


def test_diff_unreadable_reports_base_first(make: ApiFactory) -> None:
    bad = {"hash": "sha256:" + "0" * 64}
    api = _api(make, _deps(V3, V4, V5, metas={"0.3.0": bad, "0.4.0": bad}))
    res = api.client.get(f"{URL}/0.3.0/diff/0.4.0")
    assert res.status_code == 409 and error(res).details["version"] == "0.3.0"
    res = api.client.get(f"{URL}/0.5.0/diff/0.4.0")
    assert res.status_code == 409 and error(res).details["version"] == "0.4.0"


def test_diff_semaphore_timeout_is_503(make: ApiFactory) -> None:
    deps = _deps(V3, V4)
    busy = dataclasses.replace(deps, comparer=_BusyComparer(cache_size=1, max_concurrent=1, wait_seconds=2.5,
                                                            max_changes=1))
    res = _api(make, busy).client.get(f"{URL}/0.3.0/diff/0.4.0")
    assert res.status_code == 503 and error(res).details == {"retry_after_seconds": 2.5}
    assert res.headers["Retry-After"] == "3"  # 초 단위 정수로 올림


def test_diff_same_pair_second_request_uses_cache(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []
    real = compare_mod.compare

    def counting(base: CompiledOntology, target: CompiledOntology, *, max_changes: int) -> compare_mod.ComparisonResult:
        calls.append((base.version, target.version))
        return real(base, target, max_changes=max_changes)

    monkeypatch.setattr(compare_mod, "compare", counting)
    first, second = _diff(api, "0.3.0", "0.4.0"), _diff(api, "0.3.0", "0.4.0")
    assert first == second and calls == [("0.3.0", "0.4.0")]


# ---------------------------------------------------------------- 읽기 전용(V19·V21)


def test_routes_do_not_use_runner_or_write(api: Api) -> None:
    add_proposal(api, codes=NUT_CODES, applied_version="0.4.0")
    before = _row_counts(api)
    for path in (URL, f"{URL}/0.4.0", f"{URL}/0.4.0/schema", f"{URL}/0.3.0/diff/0.5.0", f"{URL}/9.9.9"):
        assert api.client.get(path).status_code in (200, 404), path  # 실행기 대역은 쓰면 AssertionError
    assert _row_counts(api) == before


# ---------------------------------------------------------------- 변환 함수(ontology_views)


class _CountingOps:
    """documents_by_ids 호출 수를 센다. 검토 건 하나는 운영 DB에 없다(review_no null)."""

    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self.docs = docs
        self.calls: list[list[str]] = []

    def documents_by_ids(self, doc_ids: list[str], *, part_no: str | None = None) -> list[dict[str, Any]]:
        self.calls.append(doc_ids)
        return [d for d in self.docs if d["doc_id"] in doc_ids and (part_no is None or d.get("part_no") == part_no)]


def _record(pid: str, *, review_id: str, doc_id: str, codes: tuple[str, ...], applied: str | None,
            status: ProposalStatus = "applied") -> ProposalRecord:
    return ProposalRecord(
        proposal_id=pid, proposal_key=f"k-{pid}", review_id=review_id, doc_id=doc_id, review_round=1,
        base_version="0.3.0", prompt_version="1", status=status, requested_by="kim", requested_at="t", request_count=1,
        last_requested_by="kim", last_requested_at="t", draft=None, edited=None, check_result=None, llm_output=None,
        new_codes=codes, target_class="BlindRivet", error_code=None, error=None, decided_by="admin", decided_at="t",
        decision_reason=None, target_version="0.4.0", applied_version=applied, superseded_by=None, trace_id=None,
        updated_at="t")


def test_proposal_refs_batches_review_numbers_once() -> None:
    ops = _CountingOps([{"doc_id": "d1", "review_id": "r1", "review_no": "rv-0001"}])
    records = [_record("p2", review_id="r2", doc_id="d2", codes=NUT_CODES, applied="0.4.0"),
               _record("p1", review_id="r1", doc_id="d1", codes=NUT_CODES, applied="0.4.0"),
               _record("p3", review_id="r3", doc_id="d3", codes=NUT_CODES, applied="0.4.0", status="approved"),
               _record("p4", review_id="r4", doc_id="d4", codes=NUT_CODES, applied=None)]
    refs = proposal_refs(records, ops, in_range=lambda text, _key: text == "0.4.0", target=V4, base=V3)  # type: ignore[arg-type]
    assert [(r.proposal_id, r.review_no, r.introduced) for r in refs] == [("p1", "rv-0001", True), ("p2", None, True)]
    assert ops.calls == [["d1", "d2"]]


def test_proposal_refs_calls_documents_once_even_when_empty() -> None:
    ops = _CountingOps([])
    assert proposal_refs([], ops, in_range=lambda *_: True, target=V4, base=V3) == []  # type: ignore[arg-type]
    assert ops.calls == [[]]


def test_version_page_clamps_offset_to_slice_bound() -> None:
    seen: list[tuple[int, int]] = []

    class _Recording(MemoryOntologyCatalog):
        def page(self, offset: int, limit: int) -> tuple[list[VersionMeta], int]:
            seen.append((offset, limit))
            return super().page(offset, limit)

    deps = _deps(catalog=_Recording([V3], current="0.3.0"))
    assert ontology_views.version_page(deps, 10**30, 7).items == []
    assert seen == [(ontology_views.SLICE_BOUND, 7)]
