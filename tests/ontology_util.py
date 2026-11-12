"""테스트가 온톨로지 기준본(tests/fixtures/ontology)을 임시 디렉터리에 복사해 변형하는 도구."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from registry.config import PROJECT_ROOT
from registry.ontology.compile import compile_ontology
from registry.ontology.compiled import CompiledOntology

FIXTURE_DIR = PROJECT_ROOT / "tests" / "fixtures" / "ontology"
HEAD_DIR = PROJECT_ROOT / "tests" / "fixtures" / "ontology_head"  # 머리 모양 headType을 클래스가 고정하는 별도 온톨로지(CR-NEXT)
TEST_ISSUE_LEVELS: frozenset[str] = frozenset()  # 겹침 검사는 test_compile에서 settings로 따로 본다


def copy_fixture(dst: Path) -> Path:
    shutil.copytree(FIXTURE_DIR, dst, dirs_exist_ok=True)
    return dst


def copy_head(dst: Path) -> Path:
    shutil.copytree(HEAD_DIR, dst, dirs_exist_ok=True)
    return dst


def edit_yaml(path: Path, change: Callable[[Any], None]) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def replace_text(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{path.name}에 {old!r}이 없다"
    path.write_text(text.replace(old, new), encoding="utf-8")


def set_version(src: Path, version: str) -> None:
    edit_yaml(src / "ontology.yaml", lambda d: d.__setitem__("version", version))


def compile_dir(src: Path) -> CompiledOntology:
    return compile_ontology(src, issue_levels=TEST_ISSUE_LEVELS)


BASE = compile_dir(FIXTURE_DIR)  # 테스트 기준 스냅샷(tests/fixtures/ontology, 실제 원본과 같다)


@lru_cache(maxsize=1)
def head_snapshot() -> CompiledOntology:
    """고정 값(fixed)이 있는 기준 스냅샷(tests/fixtures/ontology_head). 이 픽스처를 쓰는 시험만 컴파일한다."""
    return compile_dir(HEAD_DIR)


@dataclass
class FakeOntologySource:
    """테스트용 OntologySource. current를 바꿔 '검토 중 규칙 버전 변경'을, versions로 버전별 스냅샷을 준다."""

    current: str = BASE.version
    versions: dict[str, CompiledOntology] = field(default_factory=dict)

    def current_version(self) -> str:
        return self.current

    def load(self, version: str) -> CompiledOntology:
        return self.versions.get(version) or BASE.model_copy(update={"version": version})


def no_fixed(snapshot: CompiledOntology) -> CompiledOntology:
    """같은 온톨로지에서 고정 값(fixed)만 지운 스냅샷. 실제 ontology/가 머리 모양을 고정한 0.20.0부터, 고정 값이 없을 때의
    동작(후보 범위가 계열 전체, extract가 모든 속성을 묻는다 등)을 보는 시험의 기준이다."""
    classes = {code: cls.model_copy(update={"properties": {k: e.model_copy(update={"fixed": None})
                                                           for k, e in cls.properties.items()}})
               for code, cls in snapshot.classes.items()}
    return snapshot.model_copy(update={"classes": classes})


@lru_cache(maxsize=1)
def legacy_snapshot() -> CompiledOntology:
    """고정 값이 없던 0.19.0 스냅샷(tests/fixtures/snapshots의 고정 사본). '이 CR 전의 온톨로지'와 비교하는 시험의 기준이다."""
    return CompiledOntology.from_json((PROJECT_ROOT / "tests" / "fixtures" / "snapshots"
                                       / "snapshot_0.19.0.json").read_text(encoding="utf-8"))


def without_class(snapshot: CompiledOntology, version: str, code: str) -> CompiledOntology:
    """그 클래스가 없어진 새 버전(class_removed 시나리오)."""
    classes = {k: v for k, v in snapshot.classes.items() if k != code}
    return snapshot.model_copy(update={"version": version, "classes": classes})


def with_property(snapshot: CompiledOntology, version: str, class_code: str, prop: str,
                  required: bool = False) -> CompiledOntology:
    """그 클래스에 속성 하나가 더해진 새 버전(재고정 후 property_specs 재계산 시나리오)."""
    cls = snapshot.classes[class_code]
    sample = next(iter(cls.properties.values()))
    # 견본 속성이 고정 값(fixed)을 가졌을 수 있어 복사본에서는 지운다(고정 값은 개념 속성에만 쓴다)
    props = {**cls.properties, prop: sample.model_copy(update={"required": required, "min": None, "max": None, "fixed": None})}
    classes = {**snapshot.classes, class_code: cls.model_copy(update={"properties": props})}
    return snapshot.model_copy(update={"version": version, "classes": classes})
