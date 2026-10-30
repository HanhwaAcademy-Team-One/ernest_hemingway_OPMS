"""규칙만 바꿔 sync하면 코드 수정 없이 validate 판정이 바뀐다(PRD Step 6). testcontainers Neo4j."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from registry.context import RegistryContext
from registry.ontology import loader
from registry.ontology.source import Neo4jOntologySource
from registry.stores.neo4j_client import Neo4jClient
from tests.ontology_util import compile_dir, copy_fixture, edit_yaml, set_version
from tests.unit.test_normalize_validate import codes, pv, run_both, state_of

pytestmark = pytest.mark.neo4j

CLEAN = loader.GitState(commit="0" * 40, dirty=False)


def test_length_max_change_changes_out_of_range(clean_neo4j: Neo4jClient, ctx: RegistryContext,
                                                tmp_path: Path) -> None:
    src = copy_fixture(tmp_path / "ontology")
    before = compile_dir(src)
    loader.sync(clean_neo4j, before, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 100))
    set_version(src, "0.4.0")
    loader.sync(clean_neo4j, compile_dir(src), git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")

    source = Neo4jOntologySource(clean_neo4j)
    assert source.current_version() == "0.4.0"
    neo4j_ctx = dataclasses.replace(ctx, ontology=source)
    same_input = state_of(pv("threadSize", "M8"), pv("length", "200"), pv("material", "SUS304"),
                          pv("surfaceTreatment", "Zn"), pv("strengthGrade", "A2-70"))
    old = run_both(neo4j_ctx, {**same_input, "ontology_version": before.version})
    new = run_both(neo4j_ctx, {**same_input, "ontology_version": "0.4.0"})
    assert "out_of_range:length" not in codes(old, "validate")
    assert "out_of_range:length" in codes(new, "validate")
