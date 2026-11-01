"""반영된 적 있는 코드의 이력(CR-003 OntologyHistory, E18·E19). File 구현과 Neo4j 구현(@neo4j)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from registry.ontology import loader
from registry.ontology.diff import CodeHistory, codes_of, retired_codes
from registry.ontology.source import FileOntologyHistory, FileOntologySource, Neo4jOntologyHistory
from registry.proposals.records import OntologyHistory
from registry.stores.neo4j_client import Neo4jClient
from tests.ontology_util import BASE, FIXTURE_DIR, compile_dir, copy_fixture, edit_yaml, set_version

CLEAN = loader.GitState(commit="0" * 40, dirty=False)


def test_file_history_is_the_codes_of_its_single_version() -> None:
    source = FileOntologySource(FIXTURE_DIR)
    history: OntologyHistory = FileOntologyHistory(source)
    codes = history.codes_ever()
    assert codes == codes_of(source.compiled) == codes_of(BASE)
    assert "HexBolt" in codes.classes and "threadSize" in codes.properties and "SUS304" in codes.concepts
    assert not retired_codes(codes, source.compiled)  # 버전 하나라 지운 코드가 없다


def _add_carriage_bolt(data: Any) -> None:
    data["classes"]["CarriageBolt"] = {"parent": "Bolt", "label": {"ko": "캐리지볼트", "en": "Carriage bolt"},
                                       "definition": "둥근 머리 볼트"}


@pytest.mark.neo4j
def test_neo4j_history_keeps_codes_removed_in_a_later_version(clean_neo4j: Neo4jClient, tmp_path: Path) -> None:
    """9.0.0에만 있던 CarriageBolt가 10.0.0에서 지워져도 합집합에 남는다. ALL_VERSION_SNAPSHOTS는 버전 문자열 순이라
    "10.0.0"이 "9.0.0"보다 먼저 오지만, 합집합이므로 순서와 무관하다."""
    history = Neo4jOntologyHistory(clean_neo4j)
    assert history.codes_ever() == CodeHistory()  # 버전이 없으면 빈 이력

    older = copy_fixture(tmp_path / "v9")
    edit_yaml(older / "classes.yaml", _add_carriage_bolt)
    set_version(older, "9.0.0")
    loader.sync(clean_neo4j, compile_dir(older), git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    assert "CarriageBolt" in history.codes_ever().classes

    newer = copy_fixture(tmp_path / "v10")
    set_version(newer, "10.0.0")
    current = compile_dir(newer)
    loader.sync(clean_neo4j, current, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")

    codes = history.codes_ever()
    assert "CarriageBolt" in codes.classes
    assert codes == codes_of(compile_dir(older)) | codes_of(current)
    assert retired_codes(codes, current).classes == {"CarriageBolt"}
    assert history.codes_ever() == codes  # 캐시를 거친 두 번째 읽기도 같다
