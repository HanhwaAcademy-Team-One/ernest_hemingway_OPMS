"""스냅샷 호환(CR-NEXT H5): 고정 값(fixed)이 없는 원본의 스냅샷 해시·JSON은 필드를 더하기 전과 바이트까지 같다.

tests/fixtures/snapshots/는 온톨로지 0.19.0을 `fixed`가 생기기 전 코드로 컴파일해 고정한 사본이다.
실제 ontology/와 비교하지 않는다(ontology/는 다음 버전에서 바뀌므로 이 시험이 깨진다). 고정한 소스 사본과 JSON만 쓴다.
"""

from __future__ import annotations

import json

from registry.config import PROJECT_ROOT
from registry.ontology.compiled import CompiledOntology, content_hash
from tests.ontology_util import compile_dir

SNAPSHOTS = PROJECT_ROOT / "tests" / "fixtures" / "snapshots"
FROZEN_SOURCE = SNAPSHOTS / "ontology_0.19.0"
FROZEN_JSON = SNAPSHOTS / "snapshot_0.19.0.json"
FROZEN_HASH = "sha256:fee1d9e4c72c314ace998794738986ed4324b56b93f65a7a164eb7b892b6f32c"  # 변경 전 코드가 낸 값


def _frozen_text() -> str:
    return FROZEN_JSON.read_bytes().decode("utf-8")


def test_frozen_json_hash_is_valid() -> None:
    """고정한 JSON을 읽어 내용 해시를 다시 계산하면 저장된 해시와 같다(catalog의 무결성 검사와 같은 식)."""
    snapshot = CompiledOntology.from_json(_frozen_text())
    assert snapshot.version == "0.19.0"
    assert snapshot.hash == FROZEN_HASH
    assert content_hash(snapshot.content()) == FROZEN_HASH


def test_frozen_source_compiles_to_same_hash() -> None:
    assert compile_dir(FROZEN_SOURCE).hash == FROZEN_HASH


def test_frozen_source_compiles_to_same_json() -> None:
    """고정 값이 없으면 to_json도 변경 전과 같은 문자열이다(새 필드가 JSON에 끼어들지 않는다)."""
    assert compile_dir(FROZEN_SOURCE).to_json() == _frozen_text()


def test_frozen_json_roundtrip_is_stable() -> None:
    snapshot = CompiledOntology.from_json(_frozen_text())
    assert snapshot.to_json() == _frozen_text()
    assert CompiledOntology.from_json(snapshot.to_json()) == snapshot


def test_no_fixed_key_without_fixed_values() -> None:
    """content()와 JSON 어디에도 fixed 키가 없다(None이면 뺀다)."""
    snapshot = CompiledOntology.from_json(_frozen_text())
    assert '"fixed"' not in json.dumps(snapshot.content(), ensure_ascii=False)
    assert '"fixed"' not in snapshot.to_json()
