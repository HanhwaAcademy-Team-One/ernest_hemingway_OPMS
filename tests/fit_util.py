"""적합성 판정(fit_check) 테스트 도구. tests/fixtures/ontology를 임시 폴더에 복사해 문맥 속성(holeDepth, mm)과 fit_check 규칙을 더한다.

실제 ontology/와 tests/fixtures/ontology는 바꾸지 않는다(사람이 나중에 통합한다). 규칙의 숫자(여유 2.0, 빠듯함 1.0)는 모두 시험용 가정이다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from registry.ontology.compiled import CompiledOntology
from tests.ontology_util import compile_dir, copy_fixture, edit_yaml

CONTEXT_RULE = "bolt_length_vs_hole_depth"
STACK_RULE = "bolt_length_with_washer_stack"
HOLE_DEPTH = {"label": {"ko": "홈 깊이", "en": "Hole depth"}, "datatype": "decimal", "canonical_unit": "mm"}
RULE_MESSAGE = "볼트 길이는 홈 깊이에 나사 끝 여유를 더한 값 이상이어야 한다"


def context_rule(**change: Any) -> dict[str, Any]:
    rule: dict[str, Any] = {
        "id": CONTEXT_RULE, "type": "fit_check", "applies_to": "Bolt", "subject": {"prop": "length"}, "op": "ge",
        "against": {"context": "holeDepth"}, "margin": {"add": 2.0}, "warn_within": 1.0, "severity": "warning",
        "message": RULE_MESSAGE,
    }
    rule.update(change)
    return rule


def stack_rule(**change: Any) -> dict[str, Any]:
    rule: dict[str, Any] = {
        "id": STACK_RULE, "type": "fit_check", "applies_to": "Bolt", "subject": {"prop": "length"}, "op": "ge",
        "against": {"class": "Washer", "prop": "thickness"}, "margin": {"add": 2.0}, "severity": "warning",
        "message": "와셔를 끼운 볼트는 와셔 두께만큼 더 길어야 한다",
    }
    rule.update(change)
    return rule


def add_rules(src: Path, *rules: dict[str, Any], hole_depth: bool = True, properties: dict[str, Any] | None = None) -> Path:
    """src(원본 사본)에 문맥 속성과 규칙들을 더한다."""
    def props(doc: Any) -> None:
        if hole_depth:
            doc["properties"].setdefault("holeDepth", HOLE_DEPTH)  # 기준 사본에는 정의 문장까지 있는 holeDepth가 이미 있다
        doc["properties"].update(properties or {})

    edit_yaml(src / "properties.yaml", props)
    # 기준 사본은 실제 온톨로지와 같아 fit_check 규칙이 이미 있다. 시험이 정의하는 규칙만 남긴다
    edit_yaml(src / "rules.yaml", lambda doc: doc.__setitem__(
        "rules", [r for r in doc["rules"] if r["type"] != "fit_check"] + list(rules)))
    return src


def fit_source(dst: Path, *rules: dict[str, Any]) -> Path:
    """기준 사본에 holeDepth와 규칙을 더한 원본 폴더. 규칙을 주지 않으면 문맥 규칙 하나."""
    return add_rules(copy_fixture(dst), *(rules or (context_rule(),)))


def fit_snapshot(dst: Path, *rules: dict[str, Any]) -> CompiledOntology:
    return compile_dir(fit_source(dst, *rules))
