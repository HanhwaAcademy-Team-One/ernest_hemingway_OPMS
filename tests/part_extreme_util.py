"""part_extreme 시험이 실제 검색 계산(part_search)을 쓰는 읽기 통로 대역(KAN-130 S5).

값 분포(part_value_counts)와 범위 검색(search_parts)을 서버가 쓰는 같은 함수(registry.part_search)와 저장소(메모리 또는 Neo4j)로 계산한다.
가짜가 서버의 일치 판단을 흉내 내지 않는다: 허용오차 없는 범위(min=max)가 같은 값만 고르는지, 값 분포의 숫자 형이 비교 가능한지를 확인하려는 것이다.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from registry import part_search
from registry.api.chat_source import _scalar
from registry.api.views import class_tree, part_search_page
from registry.chat.source import PartValueCounts, ValueCount
from registry.config import Settings
from registry.contracts import ClassNode, PartSearchCriterionIn, PartSearchIn, PartSearchPage, PartView, SearchPropertyView
from tests.part_search_util import PARTS, search_snapshot


class SearchBackedSource:
    """ChatReadSource 중 part_extreme이 쓰는 다섯 함수를 part_search로 구현한다. products는 ProductRepo(메모리·Neo4j)다."""

    def __init__(self, products: Any, settings: Settings) -> None:
        self.products, self.settings, self.snapshot = products, settings, search_snapshot()
        self.calls: list[str] = []

    def classes(self) -> list[ClassNode]:
        counts: dict[str, int] = {}
        for row in PARTS:
            if row.class_code in self.snapshot.classes:
                counts[row.class_code] = counts.get(row.class_code, 0) + 1
        return class_tree(self.snapshot, counts)

    def search_properties(self, class_code: str) -> list[SearchPropertyView] | None:
        self.calls.append("search_properties")
        return [SearchPropertyView.model_validate(row) for row in part_search.search_properties(self.snapshot, class_code)]

    def part_value_counts(self, class_code: str, prop_key: str, criteria: Sequence[PartSearchCriterionIn]) -> PartValueCounts:
        self.calls.append("part_value_counts")
        found = part_search.value_counts(self.snapshot, self.products, class_code, prop_key, list(criteria), self.settings)
        return PartValueCounts(class_code=found.class_code, prop_key=found.prop_key, total=found.total,
                               counts=tuple(ValueCount(value=_scalar(v), count=n) for v, n in found.counts))

    def search_parts(self, body: PartSearchIn) -> PartSearchPage:
        self.calls.append("search_parts")
        return part_search_page(self.snapshot, part_search.search(self.snapshot, self.products, body, self.settings))

    def parts_batch(self, part_nos: Sequence[str]) -> dict[str, PartView]:
        self.calls.append("parts_batch")
        return {}  # 핵심 속성 열은 '-'로 남는다(이 시험은 극값과 부품 선택을 본다)
