"""part_extreme이 실제 검색 계산(part_search)과 메모리 저장소로 극값을 정하는지(KAN-130 S5). 같은 기대를 Neo4j로도 본다(tests/integration)."""

from __future__ import annotations

import pytest

from registry.config import Settings
from tests.part_extreme_cases import (
    check_condition_filters_distribution, check_longest_and_shortest, check_non_numeric_is_not_compared, check_top_n_distinguishes_close_values,
)
from tests.part_extreme_util import SearchBackedSource
from tests.part_search_util import memory_repo, search_snapshot


@pytest.fixture
def source(settings: Settings) -> SearchBackedSource:
    return SearchBackedSource(memory_repo(search_snapshot()), settings)


def test_longest_and_shortest(source: SearchBackedSource) -> None:
    check_longest_and_shortest(source)


def test_top_n_distinguishes_close_values(source: SearchBackedSource) -> None:
    check_top_n_distinguishes_close_values(source)


def test_condition_filters_distribution(source: SearchBackedSource) -> None:
    check_condition_filters_distribution(source)


def test_non_numeric_is_not_compared(source: SearchBackedSource) -> None:
    check_non_numeric_is_not_compared(source)
