"""평가자 5종(PRD 12절). langsmith.evaluate가 (outputs, reference_outputs)로 부른다.

outputs는 target의 반환(첫 검토 시점), reference_outputs는 데이터셋 정답(gold의 정답 필드)이다.
no_fabrication만 낮을수록 좋다(gold에서 null인 속성에 값을 낸 비율).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

NUMBER_TOLERANCE = 1e-6  # 정규화 값은 이미 decimal_places로 반올림돼 있다. 부동소수 표기 차이만 흡수한다


def same_value(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(float(a) - float(b)) <= NUMBER_TOLERANCE
    return a == b


def class_match(outputs: Mapping[str, Any], reference_outputs: Mapping[str, Any]) -> dict[str, Any]:
    return {"key": "class_match", "score": float(outputs.get("class_code") == reference_outputs.get("class_code"))}


def prop_accuracy(outputs: Mapping[str, Any], reference_outputs: Mapping[str, Any]) -> dict[str, Any]:
    """정답의 속성마다 정규화 값이 같은가. 정답에 속성이 없으면(저신뢰 경로, 추출 전) 출력도 비어 있어야 1."""
    want: Mapping[str, Any] = reference_outputs.get("props") or {}
    got: Mapping[str, Any] = outputs.get("props") or {}
    if not want:
        return {"key": "prop_accuracy", "score": float(not got)}
    per_prop = {k: same_value(got.get(k), v) for k, v in want.items()}
    results = [{"key": "prop_accuracy", "score": sum(per_prop.values()) / len(per_prop)}]
    results += [{"key": f"prop:{k}", "score": float(ok)} for k, ok in sorted(per_prop.items())]
    return {"results": results}


def issue_f1(outputs: Mapping[str, Any], reference_outputs: Mapping[str, Any]) -> dict[str, Any]:
    want = set(reference_outputs.get("expected_issue_codes") or [])
    got = set(outputs.get("issue_codes") or [])
    if not want and not got:
        return {"key": "issue_f1", "score": 1.0}
    hit = len(want & got)
    precision = hit / len(got) if got else 0.0
    recall = hit / len(want) if want else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"key": "issue_f1", "score": f1,
            "comment": f"빠짐 {sorted(want - got)} / 더 나옴 {sorted(got - want)}" if want != got else None}


def duplicate_verdict_accuracy(outputs: Mapping[str, Any], reference_outputs: Mapping[str, Any]) -> dict[str, Any]:
    """1순위 품번과 판정이 같은가('후보 없음'은 둘 다 None)."""
    got = (outputs.get("duplicate_of"), outputs.get("duplicate_verdict"))
    want = (reference_outputs.get("duplicate_of"), reference_outputs.get("duplicate_verdict"))
    return {"key": "duplicate_verdict_accuracy", "score": float(got == want)}


def no_fabrication(outputs: Mapping[str, Any], reference_outputs: Mapping[str, Any]) -> dict[str, Any]:
    """gold에서 null인 속성 중 값을 낸 비율(낮을수록 좋다). null인 속성이 없으면 0."""
    want: Mapping[str, Any] = reference_outputs.get("props") or {}
    got: Mapping[str, Any] = outputs.get("props") or {}
    nulls = [k for k, v in want.items() if v is None]
    made_up = [k for k in nulls if got.get(k) is not None]
    return {"key": "no_fabrication", "score": len(made_up) / len(nulls) if nulls else 0.0,
            "comment": f"날조 {made_up}" if made_up else None}


EVALUATORS = [class_match, prop_accuracy, issue_f1, duplicate_verdict_accuracy, no_fabrication]
