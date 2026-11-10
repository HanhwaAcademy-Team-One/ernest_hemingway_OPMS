"""두 스냅샷 비교 서비스(CR-007 V11·V12·V13·V23·V24): 표기 절, 절별 개수, 상한, introduced, VersionComparer. Neo4j 없이."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, get_args

import pytest

from registry.ontology import compare as compare_mod
from registry.ontology.catalog import MemoryOntologyCatalog
from registry.ontology.compare import (
    SECTION_ORDER, ComparisonBusy, ComparisonResult, OntologyVersionDeps, VersionComparer, compare, introduced,
    section_counts, term_changes,
)
from registry.ontology.compiled import CompiledOntology, TermEntry, TermTarget, content_hash
from registry.ontology.diff import DiffSection, diff_compiled, expand_nested
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml

JOIN_TIMEOUT = 10  # 테스트 스레드가 끝나기를 기다리는 상한(초). 교착 때 테스트를 끝내는 안전판이다
SHORT_WAIT = 0.05  # 세마포어 대기 시한(초). 계산은 Event로 붙잡혀 있어 시한이 반드시 지난다


def _rehash(snapshot: CompiledOntology, version: str | None = None) -> CompiledOntology:
    """내용을 고친 사본의 해시를 다시 계산한다(verify를 통과하는 스냅샷)."""
    out = snapshot.model_copy(update={"version": version or snapshot.version})
    return out.model_copy(update={"hash": content_hash(out.content())})


def _with_terms(snapshot: CompiledOntology, **terms: TermEntry | None) -> CompiledOntology:
    merged = {**snapshot.terms, **{k: v for k, v in terms.items() if v is not None}}
    for key in [k for k, v in terms.items() if v is None]:
        merged.pop(key)
    return _rehash(snapshot.model_copy(update={"terms": merged}))


@pytest.fixture
def src(tmp_path: Path) -> Path:
    return copy_fixture(tmp_path / "ontology")


def test_section_order_is_diff_sections_then_term() -> None:
    assert SECTION_ORDER == (*get_args(DiffSection), "term")


# ---------------------------------------------------------------- term_changes(V23)


def test_term_changes_added_removed_text_and_targets() -> None:
    hexbolt = BASE.terms["hexbolt"]
    new = _with_terms(BASE, hexbolt=hexbolt.model_copy(update={"text": "HEX BOLT"}),
                      bolt=BASE.terms["bolt"].model_copy(update={"targets": [TermTarget(type="class", code="HexBolt")]}),
                      newterm=TermEntry(text="New term", targets=[TermTarget(type="class", code="Bolt")]),
                      **{"6각볼트": None})
    changes = term_changes(BASE, new)
    assert [(c.kind, c.code, c.field, c.target, c.before_present, c.after_present) for c in changes] == [
        ("removed", "6각볼트", None, "Term:6각볼트", False, False),
        ("added", "newterm", None, "Term:newterm", False, False),
        ("changed", "bolt", "targets", "Term:bolt.targets", True, True),
        ("changed", "hexbolt", "text", "Term:hexbolt.text", True, True),
    ]
    assert {(c.level, c.section) for c in changes} == {("patch", "term")}
    assert changes[3].before == hexbolt.text and changes[3].after == "HEX BOLT"
    assert term_changes(BASE, BASE) == []


def test_text_only_difference_shows_as_term_change_not_required_bump() -> None:
    """TermEntry.text만 바뀌면 해시는 다르고 diff_compiled는 0건이다. 비교는 표기 절 1건, required_bump는 none(sync와 같다)."""
    new = _with_terms(BASE, hexbolt=BASE.terms["hexbolt"].model_copy(update={"text": "HEX BOLT"}))
    assert new.hash != BASE.hash
    assert diff_compiled(BASE, new).changes == []
    result = compare(BASE, new, max_changes=10)
    assert result.required_bump == "none" and result.total_changes == 1
    assert [(c.section, c.code, c.field) for c in result.changes] == [("term", "hexbolt", "text")]
    assert result.sections == (("term", 0, 0, 1),)


# ---------------------------------------------------------------- compare: 절별 개수·상한


def test_sections_count_entities_not_rows(src: Path) -> None:
    edit_yaml(src / "classes.yaml", lambda d: d["classes"].__setitem__(
        "MiniHexBolt", {"parent": "HexBolt", "label": {"ko": "소형육각볼트"}}))
    target = compile_dir(src)
    result = compare(BASE, target, max_changes=10_000)
    top = diff_compiled(BASE, target).changes
    hexbolt_rows = [c for c in top if c.code == "HexBolt"]
    assert {c.field for c in hexbolt_rows} >= {"leaf", "leaf_to_branch"}  # 같은 클래스의 여러 행
    changed_classes = {c.code for c in top if c.section == "class" and c.kind == "changed"}
    counts = {s[0]: s[1:] for s in result.sections}
    assert counts["class"] == (1, 0, len(changed_classes))  # MiniHexBolt 추가 1, HexBolt는 '변경 1'
    assert result.required_bump == "major"
    assert [s[0] for s in result.sections] == [s for s in SECTION_ORDER if s in counts]


def test_cap_keeps_total_and_counts_before_cap(src: Path) -> None:
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 100))
    target = compile_dir(src)
    full = compare(BASE, target, max_changes=10_000)
    capped = compare(BASE, target, max_changes=2)
    assert full.total_changes > 2 and not full.truncated
    assert capped.total_changes == full.total_changes and capped.truncated
    assert capped.changes == full.changes[:2] and capped.sections == full.sections
    assert full.changes == tuple(expand_nested(diff_compiled(BASE, target).changes))  # 표기 절 없음


def test_same_snapshot_has_no_changes() -> None:
    assert compare(BASE, BASE, max_changes=10) == ComparisonResult("none", 0, (), ())


def test_section_counts_severity_defaults_without_code() -> None:
    new = BASE.model_copy(update={"severity_defaults": {**BASE.severity_defaults, "cross_rule": "error",
                                                         "format": "warning"}})
    assert section_counts(diff_compiled(BASE, new).changes) == (("severity_defaults", 0, 0, 1),)


# ---------------------------------------------------------------- introduced(V13)


def _with_class(snapshot: CompiledOntology, code: str) -> CompiledOntology:
    return snapshot.model_copy(update={"classes": {**snapshot.classes, code: snapshot.classes["HexBolt"]}})


@pytest.mark.parametrize(("codes", "target_has", "base_has", "expected"), [
    (["Class:BlindRivet", "Class:Rivet"], ["BlindRivet", "Rivet"], [], True),
    (["Class:BlindRivet", "Class:Rivet"], ["BlindRivet", "Rivet"], ["Rivet"], False),  # 기준에 이미 있다
    (["Class:BlindRivet", "Class:Rivet"], ["BlindRivet"], [], False),  # 대상에 일부 없다
    (["Class:HexBolt"], [], [], False),  # 기준(BASE)에 이미 있다
    ([], [], [], False),  # 코드가 없는 제안은 어느 버전에도 붙지 않는다
])
def test_introduced(codes: list[str], target_has: list[str], base_has: list[str], expected: bool) -> None:
    target, base = BASE, BASE
    for code in target_has:
        target = _with_class(target, code)
    for code in base_has:
        base = _with_class(base, code)
    assert introduced(codes, target, base) is expected


def test_introduced_ignores_a_scheme_another_proposal_added_first() -> None:
    """제안 기준 버전 뒤에 다른 제안이 같은 새 체계를 먼저 반영했어도, 이 제안의 클래스가 처음 생긴 버전에 붙는다(maint-1 B1).
    체계는 제안 검사(not_additive)도 겹침으로 보지 않는다."""
    assert introduced(["Class:BlindRivet", "Scheme:material"], _with_class(BASE, "BlindRivet"), BASE)


def test_introduced_without_base_only_checks_target() -> None:
    assert introduced(["Class:HexBolt", "Concept:SUS304", "Scheme:material", "Property:length"], BASE, None)
    assert not introduced(["Class:Rivet"], BASE, None)


# ---------------------------------------------------------------- VersionComparer(V24)


class _CountingCompare:
    """compare 모듈의 compare 대역. 호출을 세고, gate가 있으면 started를 알린 뒤 기다린다. error가 있으면 던진다."""

    def __init__(self, *, gate: threading.Event | None = None, error: BaseException | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self.gate, self.error = gate, error
        self.started = threading.Event()
        self.real = compare_mod.compare

    def __call__(self, base: CompiledOntology, target: CompiledOntology, *, max_changes: int) -> ComparisonResult:
        self.calls.append((base.hash, target.hash))
        self.started.set()
        if self.gate is not None:
            assert self.gate.wait(JOIN_TIMEOUT)
        if self.error is not None:
            error, self.error = self.error, None
            raise error
        return self.real(base, target, max_changes=max_changes)


def _comparer(**changes: Any) -> VersionComparer:
    options = {"cache_size": 2, "max_concurrent": 1, "wait_seconds": SHORT_WAIT, "max_changes": 100} | changes
    return VersionComparer(**options)


V2 = _rehash(_with_class(BASE, "Rivet"), "0.4.0")
V3 = _rehash(_with_class(V2, "Spacer"), "0.5.0")


def test_comparer_caches_by_hash_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _CountingCompare()
    monkeypatch.setattr(compare_mod, "compare", fake)
    comparer = _comparer(cache_size=2)
    first = comparer.compare(BASE, V2)
    assert comparer.compare(BASE, V2) is first and len(fake.calls) == 1
    assert comparer.compare(BASE.model_copy(update={"version": "9.9.9"}), V2) is first  # 키는 해시다
    comparer.compare(V2, BASE)  # 방향이 다르면 다른 쌍
    comparer.compare(V2, V3)  # 상한 2: 가장 오래된 (BASE, V2)를 내보낸다
    comparer.compare(BASE, V2)
    assert fake.calls == [(BASE.hash, V2.hash), (V2.hash, BASE.hash), (V2.hash, V3.hash), (BASE.hash, V2.hash)]
    assert [c.code for c in first.changes] == ["Rivet"]


def test_comparer_busy_when_slots_full(monkeypatch: pytest.MonkeyPatch) -> None:
    gate = threading.Event()
    fake = _CountingCompare(gate=gate)
    monkeypatch.setattr(compare_mod, "compare", fake)
    comparer = _comparer(max_concurrent=1)
    out: dict[str, Any] = {}
    thread = threading.Thread(target=lambda: out.setdefault("value", comparer.compare(BASE, V2)))
    thread.start()
    assert fake.started.wait(JOIN_TIMEOUT)
    with pytest.raises(ComparisonBusy) as info:
        comparer.compare(V2, V3)  # 다른 쌍도 차례를 기다리다 시한을 넘는다
    assert info.value.wait_seconds == SHORT_WAIT
    gate.set()
    thread.join(JOIN_TIMEOUT)
    assert comparer.compare(BASE, V2) is out["value"] and len(fake.calls) == 1  # 시한이 지나도 계산은 끝나 캐시된다


def test_comparer_releases_slot_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _CountingCompare(error=RuntimeError("계산 실패"))
    monkeypatch.setattr(compare_mod, "compare", fake)
    comparer = _comparer(max_concurrent=1)
    with pytest.raises(RuntimeError):
        comparer.compare(BASE, V2)
    assert comparer.compare(BASE, V2).changes  # 세마포어가 풀려 있어 시한 없이 계산한다
    assert len(fake.calls) == 2


@pytest.mark.parametrize("bad", [{"cache_size": 0}, {"max_concurrent": 0}, {"max_changes": 0}])
def test_comparer_rejects_bad_limits(bad: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        _comparer(**bad)


def test_comparer_applies_max_changes() -> None:
    result = _comparer(max_changes=1).compare(BASE, V3)
    assert result.total_changes == 2 and len(result.changes) == 1 and result.truncated


def test_deps_bundle() -> None:
    catalog = MemoryOntologyCatalog([BASE], current=BASE.version)
    deps = OntologyVersionDeps(catalog=catalog, comparer=_comparer())
    meta = deps.catalog.get(BASE.version)
    assert meta is not None
    snapshot = deps.catalog.snapshot(meta)
    assert deps.comparer.compare(snapshot, snapshot).total_changes == 0
