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


NOT_SCORED = "채점 대상 아님(정답에 이 필드가 없다)"


def issue_f1(outputs: Mapping[str, Any], reference_outputs: Mapping[str, Any]) -> dict[str, Any]:
    if "expected_issue_codes" not in reference_outputs:  # KAN-113 data/gold_kan113: 이슈 코드 기대값을 적지 않는다
        return {"key": "issue_f1", "score": None, "comment": NOT_SCORED}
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
    """1순위 품번과 판정이 같은가('후보 없음'은 둘 다 None). 정답에 판정 기대값이 없으면 채점하지 않는다(KAN-113)."""
    if "duplicate_verdict" not in reference_outputs:
        return {"key": "duplicate_verdict_accuracy", "score": None, "comment": NOT_SCORED}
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


# ---------------------------------------------------------------- KAN-113 비교 실험 지표(docs/changes/KAN-113-ontology-ablation.md 8절)
# 한 실험의 예제 전체를 모아 계산하는 summary evaluator다. 분모가 0이면 점수 없음(None).


def same_part_truth(reference_outputs: Mapping[str, Any]) -> str | None:
    """같은 부품의 정답 품번. data/gold_kan113은 same_part_as(실제 정답), 기존 gold는 duplicate_of(기대 동작)를 쓴다."""
    if "same_part_as" in reference_outputs:
        return reference_outputs["same_part_as"]
    return reference_outputs.get("duplicate_of")


def registered_link(out: Mapping[str, Any]) -> str | None:
    """자동 승인됐을 때 실제로 연결되는 품번. auto_decide는 confirmed만 연결하고 suspected·후보 없음은 신규로 승인한다."""
    return out.get("duplicate_of") if out.get("duplicate_verdict") == "confirmed" else None


def answer_wrong(out: Mapping[str, Any], ref: Mapping[str, Any]) -> bool:
    """자동 승인된 결과가 정답과 다른가(잘못 자동 통과의 '틀림'): 클래스, 속성, 실제 연결 품번(registered_link) 중 하나라도."""
    if out.get("class_code") != ref.get("class_code") or registered_link(out) != same_part_truth(ref):
        return True
    got: Mapping[str, Any] = out.get("props") or {}
    return any(not same_value(got.get(k), v) for k, v in (ref.get("props") or {}).items())


AUTO_ROUTES = ("auto_new", "auto_link")  # 시연 데이터셋 expected_route 중 사람 없이 끝나야 하는 것


def route_matches(out: Mapping[str, Any], ref: Mapping[str, Any]) -> bool:
    """기대 결과(expected_route)대로 처리됐나. 자동 신규·연결은 자동 승인되고 실제 연결(registered_link)도 정답과 같아야 하고,
    사람 검토(값 수정·반려)는 자동 승인되지 않아야 한다."""
    route = ref.get("expected_route")
    approved = out.get("auto_action") == "approve"
    if route == "auto_new":
        return approved and registered_link(out) is None
    if route == "auto_link":
        return approved and registered_link(out) == same_part_truth(ref)
    return not approved


def required_props(required: Mapping[str, list[str]], ref: Mapping[str, Any]) -> list[str]:
    """누락률의 분모: 정답 클래스의 필수 속성 중 정답 값이 null이 아닌 것. 저신뢰(정답 속성 없음)는 빠진다."""
    want: Mapping[str, Any] = ref.get("props") or {}
    return [k for k in required.get(ref.get("class_code") or "", []) if want.get(k) is not None]


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def kan113_metrics(outputs: list[Mapping[str, Any]], reference_outputs: list[Mapping[str, Any]],
                   required: Mapping[str, list[str]]) -> dict[str, Any]:
    pairs = list(zip(outputs, reference_outputs, strict=True))
    n = len(pairs)
    flagged = [(o, r) for o, r in pairs if o.get("duplicate_of")]
    truth_dup = [(o, r) for o, r in pairs if same_part_truth(r)]
    wrong_merge = [(o, r) for o, r in flagged if o["duplicate_of"] != same_part_truth(r)]
    slots = [(o, k) for o, r in pairs for k in required_props(required, r)]
    missing = [1 for o, k in slots if (o.get("props") or {}).get(k) is None]
    held = [o for o, _ in pairs if o.get("auto_action") != "approve"]  # 결정이 없으면(검토 전 실패) 사람에게 간 것으로 센다
    passed_wrong = [1 for o, r in pairs if o.get("auto_action") == "approve" and answer_wrong(o, r)]
    routed = [(o, r) for o, r in pairs if r.get("expected_route")]
    values = {
        "dup_precision": ratio(sum(o["duplicate_of"] == same_part_truth(r) for o, r in flagged), len(flagged)),
        "dup_recall": ratio(sum(o.get("duplicate_of") == same_part_truth(r) for o, r in truth_dup), len(truth_dup)),
        "wrong_merge_rate": ratio(len(wrong_merge), n),
        "wrong_merge_confirmed": float(sum(o.get("duplicate_verdict") == "confirmed" for o, _ in wrong_merge)),
        "required_missing_rate": ratio(len(missing), len(slots)),
        "human_review_rate": ratio(len(held), n),
        "wrong_auto_pass_rate": ratio(len(passed_wrong), n),
        "route_match_rate": ratio(sum(route_matches(o, r) for o, r in routed), len(routed)),  # 시연 데이터셋에만
    }
    return {"results": [{"key": k, "score": v} for k, v in values.items()]}


def kan113_summary(required: Mapping[str, list[str]]) -> Any:
    """langsmith.evaluate의 summary_evaluators에 넣는다. required는 클래스별 필수 속성(온톨로지 스냅샷에서 run_eval이 만든다)."""

    def kan113(outputs: list[dict[str, Any]], reference_outputs: list[dict[str, Any]]) -> dict[str, Any]:
        return kan113_metrics(outputs, reference_outputs, required)

    return kan113


def required_by_class(snapshot: Any) -> dict[str, list[str]]:
    return {c["class_code"]: [s["prop_key"] for s in snapshot.property_specs(c["class_code"]) if s["required"]]
            for c in snapshot.leaf_classes()}
