"""두 스냅샷 비교(CR-007 V12·V13·V23·V24). 계산은 순수 함수, 상태(결과 LRU·세마포어)는 VersionComparer가 갖는다.

- term_changes: 최상위 표기(terms) 절. diff_compiled는 표기를 비교하지 않으므로(판정 불변) 여기서만 만든다
- compare: diff_compiled → 절별 엔티티 개수 → 표기 절을 뒤에 붙임 → expand_nested → 상한
- introduced: 제안의 new_codes가 그 버전(구간)에서 처음 생겼는가
- VersionComparer: (base_hash, target_hash) 결과 LRU와 동시 비교 세마포어
잠금 순서: 맵 잠금 하나와 세마포어. 맵 잠금은 표 조회·등록에만 짧게 잡고, 잡은 채 세마포어를 기다리거나 계산하지 않는다.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, get_args

from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import (
    TERM_SECTION, BumpLevel, Change, Diff, DiffSection, codes_of, diff_compiled, expand_nested,
    owned_codes,
)

if TYPE_CHECKING:
    from registry.ontology.catalog import OntologyCatalog

SECTION_ORDER: tuple[str, ...] = (*get_args(DiffSection), TERM_SECTION)  # 절별 개수의 순서(계약 OntologyDiffSection과 같다)
TERM_PREFIX = "Term"  # 표기 절 변경의 target 접두("Term:hexbolt", "Term:hexbolt.text"). 다른 절의 "Class:" 꼴과 같다
TERM_LEVEL: BumpLevel = "patch"  # 표기 변화는 PRD 10.2절 기준으로 patch다. required_bump에는 넣지 않는다(V23)

SectionCount = tuple[str, int, int, int]  # (section, added, removed, changed)


@dataclass(frozen=True)
class ComparisonResult:
    """스냅샷 둘만으로 정해지는 부분. 캐시된다(메타데이터·제안·actual_bump는 요청마다 붙인다)."""

    required_bump: BumpLevel  # Diff.level(sync 기준, 표기 절 제외)
    total_changes: int  # 펼친 뒤 전체 변경 수(표기 절 포함)
    changes: tuple[Change, ...]  # 펼친 뒤, max_changes까지. diff_compiled 순서 뒤 표기 절
    sections: tuple[SectionCount, ...]  # 엔티티(코드) 단위, 상한 전 전체에서. 변경이 있는 절만 SECTION_ORDER 순서

    @property
    def truncated(self) -> bool:
        return self.total_changes > len(self.changes)


class ComparisonBusy(Exception):
    """동시 비교 수가 가득 차 대기 시한을 넘었다(V24). 다른 요청의 계산은 계속된다."""

    def __init__(self, wait_seconds: float) -> None:
        super().__init__(f"비교 대기 시한({wait_seconds}초)을 넘었다")
        self.wait_seconds = wait_seconds


def term_changes(base: CompiledOntology, target: CompiledOntology) -> list[Change]:
    """최상위 terms의 추가·삭제·변경(text·targets). section="term", code=norm, 수준 patch. Diff.add로 만든다(V23)."""
    diff = Diff()
    old, new = base.terms, target.terms
    for norm in sorted(set(old) - set(new)):
        diff.add(TERM_LEVEL, "removed", f"{TERM_PREFIX}:{norm}", section=TERM_SECTION, code=norm, field=None,
                 before_present=False, after_present=False)
    for norm in sorted(set(new) - set(old)):
        diff.add(TERM_LEVEL, "added", f"{TERM_PREFIX}:{norm}", section=TERM_SECTION, code=norm, field=None,
                 before_present=False, after_present=False)
    for norm in sorted(set(old) & set(new)):
        before, after = old[norm].model_dump(mode="json"), new[norm].model_dump(mode="json")
        for name in sorted(set(before) | set(after)):
            if before.get(name) != after.get(name):
                diff.add(TERM_LEVEL, "changed", f"{TERM_PREFIX}:{norm}.{name}", before.get(name), after.get(name),
                         section=TERM_SECTION, code=norm, field=name)
    return diff.changes


def section_counts(changes: Iterable[Change]) -> tuple[SectionCount, ...]:
    """절별 엔티티(코드) 단위 개수. 같은 코드의 변경 행이 여럿이어도(일반 필드 행과 특수 행) '변경 1'이다."""
    seen: dict[str, dict[str, set[str | None]]] = {}
    for change in changes:
        kinds = seen.setdefault(change.section or "", {"added": set(), "removed": set(), "changed": set()})
        kinds[change.kind].add(change.code)
    return tuple((section, len(seen[section]["added"]), len(seen[section]["removed"]), len(seen[section]["changed"]))
                 for section in SECTION_ORDER if section in seen)


def compare(base: CompiledOntology, target: CompiledOntology, *, max_changes: int) -> ComparisonResult:
    """diff_compiled → 절별 엔티티 개수(term 절 포함) → term_changes를 뒤에 붙임 → expand_nested → 상한."""
    diff = diff_compiled(base, target)
    top = [*diff.changes, *term_changes(base, target)]
    expanded = expand_nested(top)
    return ComparisonResult(required_bump=diff.level, total_changes=len(expanded),
                            changes=tuple(expanded[:max_changes]), sections=section_counts(top))


def introduced(new_codes: Iterable[str], target: CompiledOntology, base: CompiledOntology | None) -> bool:
    """new_codes ⊆ codes(target) 이고 (base가 없거나) owned(new_codes) ∩ codes(base) = ∅(V13). 코드는 CodeHistory.targets() 꼴.
    체계는 겹침에서 뺀다(diff.is_owned_code). 다른 제안이 같은 새 체계를 먼저 반영한 버전에 붙지 않으면 안 된다.

    겹침을 따질 코드가 없으면 거짓이다(모든 버전에 붙지 않게. apply의 '반영됨' 판정 bool(new_codes)과 같다).
    """
    codes, owned = set(new_codes), owned_codes(new_codes)
    if not owned or not codes <= set(codes_of(target).targets()):
        return False
    return base is None or not owned & set(codes_of(base).targets())


class VersionComparer:
    """비교 결과 LRU(cache_size)와 동시 비교 세마포어(max_concurrent, wait_seconds를 넘기면 ComparisonBusy).

    같은 쌍의 동시 첫 계산은 세마포어 수 안에서 중복될 수 있다(결과가 같아 무해, 설계 6절). 세마포어를 얻은 뒤
    결과 캐시를 한 번 더 보아, 기다리는 동안 다른 요청이 끝낸 계산은 다시 하지 않는다.
    """

    def __init__(self, *, cache_size: int, max_concurrent: int, wait_seconds: float, max_changes: int) -> None:
        if cache_size < 1 or max_concurrent < 1 or max_changes < 1:
            raise ValueError("cache_size·max_concurrent·max_changes는 1 이상이어야 한다")
        self._size = cache_size
        self._wait = wait_seconds
        self.max_changes = max_changes
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(max_concurrent)
        self._cache: OrderedDict[tuple[str, str], ComparisonResult] = OrderedDict()

    def compare(self, base: CompiledOntology, target: CompiledOntology) -> ComparisonResult:
        """(base.hash, target.hash) 결과 LRU(맵 잠금은 짧게) → BoundedSemaphore.acquire(timeout=wait_seconds)
        실패면 ComparisonBusy → 계산 → 세마포어 해제(finally) → LRU에 넣는다."""
        key = (base.hash, target.hash)
        if (hit := self._cached(key)) is not None:
            return hit
        if not self._slots.acquire(timeout=self._wait):
            raise ComparisonBusy(self._wait)
        try:
            result = self._cached(key) or compare(base, target, max_changes=self.max_changes)
        finally:
            self._slots.release()
        self._store(key, result)
        return result

    def _cached(self, key: tuple[str, str]) -> ComparisonResult | None:
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
            return hit

    def _store(self, key: tuple[str, str], result: ComparisonResult) -> None:
        with self._lock:
            self._cache[key] = result
            self._cache.move_to_end(key)
            while len(self._cache) > self._size:
                self._cache.popitem(last=False)


@dataclass(frozen=True)
class OntologyVersionDeps:
    """웹 API가 받는 묶음(V2). RegistryContext에는 넣지 않는다(노드가 쓰지 않는다)."""

    catalog: OntologyCatalog
    comparer: VersionComparer
