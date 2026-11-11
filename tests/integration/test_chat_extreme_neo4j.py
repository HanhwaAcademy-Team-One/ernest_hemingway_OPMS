"""part_extreme의 극값 계산을 실제 Neo4j 값 분포·범위 검색으로(KAN-130 S5). 메모리 저장소 시험(tests/unit/test_chat_extreme_part_search.py)과 같은 기대다.
값 분포의 숫자 형(float)과 '허용오차 없는 범위(min=max)로 같은 값만 읽기'가 Neo4j에서도 성립하는지 본다."""

from __future__ import annotations

import pytest

from registry.config import Settings
from registry.ontology import loader
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo
from tests.conftest import part_no_format
from tests.part_extreme_cases import (
    check_condition_filters_distribution, check_longest_and_shortest, check_non_numeric_is_not_compared, check_top_n_distinguishes_close_values,
)
from tests.part_extreme_util import SearchBackedSource
from tests.part_search_util import PARTS
from tests.integration.test_chat_reads_neo4j import CLEAN, SEARCH, _put

pytestmark = pytest.mark.neo4j


@pytest.fixture
def source(clean_neo4j: Neo4jClient, settings: Settings) -> SearchBackedSource:
    loader.sync(clean_neo4j, SEARCH, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    for row in PARTS:
        if row.class_code in SEARCH.classes:
            clean_neo4j.write(lambda tx, row=row: _put(tx, row))
    return SearchBackedSource(Neo4jProductRepo(clean_neo4j, fmt=part_no_format()), settings)


def test_longest_and_shortest(source: SearchBackedSource) -> None:
    check_longest_and_shortest(source)


def test_top_n_distinguishes_close_values(source: SearchBackedSource) -> None:
    check_top_n_distinguishes_close_values(source)


def test_condition_filters_distribution(source: SearchBackedSource) -> None:
    check_condition_filters_distribution(source)


def test_non_numeric_is_not_compared(source: SearchBackedSource) -> None:
    check_non_numeric_is_not_compared(source)
