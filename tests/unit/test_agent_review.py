"""agent_review.assess(CR-013 검토 에이전트) 순수 함수. 운영 DB·그래프·LLM 없이."""

from __future__ import annotations

import json
from typing import Any

import pytest

from registry.agent_review import AGENT_REASONS, NEW_BASIS, RULE_VERSION, assess
from registry.contract_export import CONTRACTS_DIR
from registry.issues import ISSUE_CODES
from registry.lifecycle import CLASS_ONLY_ACTIONS, FULL_ACTIONS

KEYS = ("threadSize", "length", "material", "surfaceTreatment")


def prop(key: str, value: Any = "x", *, presence: str = "stated", raw_text: str | None = "원문",
         methods: list[str] | None = None, source: str = "extracted") -> dict[str, Any]:
    return {"prop_key": key, "label": f"{key} 라벨", "value": value, "presence": presence, "raw_text": raw_text,
            "methods": methods or ["llm", "code"], "source": source}


def dup(part_no: str, verdict: str = "confirmed", score: float = 1.0, *, class_code: str = "HexBolt",
        via: str = "key_props", conflicts: dict[str, Any] | None = None,
        matched: dict[str, bool | None] | None = None, **extra: Any) -> dict[str, Any]:
    return {"part_no": part_no, "class_code": class_code, "score": score, "verdict": verdict, "via": via,
            "conflicts": conflicts or {}, "matched": dict.fromkeys(KEYS, True) if matched is None else matched, **extra}


LENGTH_DIFFERS = {"length": {"doc": 20.0, "part": 30.0}}


def different(part_no: str, conflicts: dict[str, Any] | None = None, **changes: Any) -> dict[str, Any]:
    """다른 부품이라는 증거가 있는 의심 후보(CR-013-2): 상한 없음·핵심 속성 충돌."""
    fields: dict[str, Any] = {"capped": False, "class_capped": False, "conflicts": conflicts or LENGTH_DIFFERS,
                              "matched": {**dict.fromkeys(KEYS, True), "length": False}, **changes}
    return dup(part_no, "suspected", 0.8, **fields)


def issue(code: str, level: str = "warning", prop_key: str | None = None) -> dict[str, Any]:
    return {"stage": "validate", "level": level, "prop_key": prop_key, "code": code, "message": "m", "data": None}


def payload(*, round_: int = 1, class_code: str | None = "HexBolt", allowed: list[str] | None = None,
            issues: list[dict[str, Any]] | None = None, duplicates: list[dict[str, Any]] | None = None,
            properties: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"review_round": round_, "class": {"code": class_code}, "allowed_actions": list(allowed or FULL_ACTIONS),
            "approve_blockers": [], "issues": issues or [], "duplicates": duplicates or [],
            "properties": [prop(k) for k in KEYS] if properties is None else properties}


def codes(given: dict[str, Any]) -> list[str]:
    return [r.code for r in assess(given).reasons]


# ---------------------------------------------------------------------------- 에이전트 승인


def test_new_part_when_no_candidates() -> None:
    out = assess(payload())
    assert (out.verdict, out.link_to, out.reasons, out.rule_version) == ("agent_approved", None, [], RULE_VERSION)
    assert out.basis == [NEW_BASIS]


def test_link_to_single_confirmed_allows_only_the_duplicate_confirmed_warning() -> None:
    out = assess(payload(issues=[issue("duplicate_confirmed")], duplicates=[dup("P-1")]))
    assert (out.verdict, out.link_to) == ("agent_approved", "P-1")
    assert out.basis == ["확정 중복 P-1에 연결(점수 1.00, 핵심 속성 4개 일치)"]


def test_link_to_top_of_several_confirmed_with_suspected_alongside() -> None:
    dups = [dup("P-2", score=0.96), dup("P-1", score=1.0), dup("P-3", "suspected", 0.75, conflicts={"length": {}})]
    out = assess(payload(issues=[issue("duplicate_confirmed")], duplicates=dups))
    assert (out.verdict, out.link_to) == ("agent_approved", "P-1")
    assert out.basis == ["확정 중복 2건 중 최고 점수 품번 P-1에 연결(점수 1.00, 핵심 속성 4개 일치)",
                         "의심 후보 1건 함께 있음"]


def test_basis_marks_values_filled_by_convention() -> None:
    """원문 없이 not_found인데 값이 있으면 값 표의 관례로 채운 값이다(D28). 사람이 비운 값(null)은 표시하지 않는다."""
    props = [*(prop(k) for k in KEYS), prop("pitch", 1.25, presence="not_found", raw_text=None),
             prop("widthAcrossFlats", None, presence="not_found", raw_text=None)]
    out = assess(payload(properties=props))
    assert out.verdict == "agent_approved"
    assert out.basis == [NEW_BASIS, "pitch 라벨: 관례로 채움"]


# ---------------------------------------------------------------------------- 의심 후보가 모두 다른 부품(CR-013-2, D39)


def test_new_part_when_the_only_suspected_candidate_differs_in_a_key_property() -> None:
    out = assess(payload(duplicates=[different("P-9")]))
    assert (out.verdict, out.link_to, out.reasons) == ("agent_approved", None, [])
    assert out.basis == ["의심 후보 1건 모두 핵심 속성이 다름 → 신규 등록(P-9: length 라벨)"]


def test_new_part_when_every_suspected_candidate_differs_and_basis_lists_each() -> None:
    two = {"length": {"doc": 20.0, "part": 30.0}, "material": {"doc": "SUS304", "part": "SCM435"}}
    out = assess(payload(duplicates=[different("P-9"), different("P-8", two)]))
    assert (out.verdict, out.link_to) == ("agent_approved", None)
    assert out.basis == ["의심 후보 2건 모두 핵심 속성이 다름 → 신규 등록(P-9: length 라벨; P-8: length 라벨, material 라벨)"]


def test_conflict_key_without_a_property_label_keeps_its_key() -> None:
    out = assess(payload(duplicates=[different("P-9", {"headHeight": {"doc": 6.0, "part": 7.0}})]))
    assert out.basis == ["의심 후보 1건 모두 핵심 속성이 다름 → 신규 등록(P-9: headHeight)"]


@pytest.mark.parametrize("candidate", [
    different("P-9", capped=True),  # 값이 비었거나 추정값이라 같은지 모른다
    dup("P-9", "suspected", 0.8, conflicts=LENGTH_DIFFERS, class_capped=False),  # capped가 없는 옛 payload
    different("P-9", via="supplier_part_no"),  # 협력사 품번 근거(범위 밖)
    different("P-9") | {"conflicts": {}},  # 충돌이 없다(다르다는 증거가 없다)
    different("P-9", class_capped=True, class_code="HexFlangeBolt") | {"conflicts": {}},  # 형제 클래스인데 충돌 없음(분류 오류일 수 있다)
], ids=["capped", "capped_missing", "via_supplier", "no_conflicts", "sibling_no_conflicts"])
def test_suspected_without_proof_of_difference_goes_to_human(candidate: dict[str, Any]) -> None:
    out = assess(payload(duplicates=[candidate]))
    assert (out.verdict, out.basis) == ("needs_human", [])
    assert codes(payload(duplicates=[candidate])) == ["suspected_only"]


@pytest.mark.parametrize("candidate", [
    different("P-9", class_capped=True, class_code="HexFlangeBolt"),  # 형제 클래스(KAN-115)
    different("P-9", class_code="HexFlangeBolt"),  # class_capped가 없는 옛 payload(rv-0018·rv-0025)
], ids=["class_capped", "class_differs_old_payload"])
def test_sibling_class_candidate_with_a_conflict_is_a_different_part(candidate: dict[str, Any]) -> None:
    """형제 클래스 후보도 핵심 속성이 다르면 다른 부품이다. 분류가 틀렸어도 같은 부품이 아니다(CR-013-2)."""
    out = assess(payload(duplicates=[candidate]))
    assert (out.verdict, out.link_to) == ("agent_approved", None)
    assert out.basis == ["의심 후보 1건 모두 핵심 속성이 다름 → 신규 등록(P-9: length 라벨)"]


def test_one_unproven_candidate_among_different_ones_goes_to_human() -> None:
    assert codes(payload(duplicates=[different("P-9"), different("P-8", capped=True)])) == ["suspected_only"]


def test_different_candidates_do_not_override_issues_or_agent_reasons() -> None:
    """다른 부품이어도 이슈(경고 포함)·라운드·사람 값 조건은 그대로다. 중복 사유는 붙지 않는다."""
    assert codes(payload(issues=[issue("unit_assumed", prop_key="length")], duplicates=[different("P-9")]))         == ["unit_assumed"]
    assert codes(payload(round_=2, duplicates=[different("P-9")])) == ["not_first_round"]


def test_a_confirmed_candidate_keeps_the_link_rule_even_with_different_suspected_ones() -> None:
    out = assess(payload(issues=[issue("duplicate_confirmed")], duplicates=[dup("P-1"), different("P-9")]))
    assert (out.verdict, out.link_to) == ("agent_approved", "P-1")


# ---------------------------------------------------------------------------- 사람 검토(에이전트 사유)


@pytest.mark.parametrize(("given", "expected"), [
    (payload(round_=2), ["not_first_round"]),
    (payload(properties=[prop("length", 20.0, methods=["human"])]), ["human_value"]),
    (payload(properties=[prop("length", 20.0, source="override")]), ["human_value"]),
    (payload(allowed=CLASS_ONLY_ACTIONS), ["class_pending"]),
    (payload(class_code=None, allowed=CLASS_ONLY_ACTIONS), ["class_pending"]),
    (payload(duplicates=[dup("P-1", "suspected", 1.0)]), ["suspected_only"]),  # 점수 1.0이어도 의심 중복은 연결하지 않는다
    (payload(duplicates=[dup("P-1"), dup("P-2")]), ["confirmed_tie"]),
    (payload(duplicates=[dup("P-1", conflicts={"length": {"doc": 20.0, "part": 20.2}})]), ["candidate_conflicts"]),
    (payload(duplicates=[dup("P-1", class_code="HexFlangeBolt")]), ["candidate_class_mismatch"]),
    (payload(duplicates=[dup("P-1", matched={**dict.fromkeys(KEYS, True), "material": None})]), ["key_not_compared"]),
    (payload(duplicates=[dup("P-1", matched={})]), ["key_not_compared"]),
    (payload(duplicates=[dup("P-1", via="supplier_part_no")]), ["via_supplier_part"]),
])
def test_needs_human_for_each_agent_reason(given: dict[str, Any], expected: list[str]) -> None:
    out = assess(given)
    assert (out.verdict, out.link_to, out.basis) == ("needs_human", None, [])
    assert codes(given) == expected
    assert all(r.kind == "agent" and r.label == AGENT_REASONS[r.code] for r in out.reasons)


def test_tie_is_checked_only_at_the_top_score() -> None:
    """같은 점수가 최고 점수가 아니면 연결을 막지 않는다."""
    dups = [dup("P-1", score=1.0), dup("P-2", score=0.96), dup("P-3", score=0.96)]
    assert assess(payload(issues=[issue("duplicate_confirmed")], duplicates=dups)).link_to == "P-1"


def test_tie_reports_every_failure_of_the_first_top_candidate() -> None:
    dups = [dup("P-1", class_code="HexFlangeBolt", via="supplier_part_no"), dup("P-2")]
    assert codes(payload(duplicates=dups)) == ["confirmed_tie", "via_supplier_part", "candidate_class_mismatch"]


# ---------------------------------------------------------------------------- 사람 검토(이슈 사유)


@pytest.mark.parametrize("code", sorted(set(ISSUE_CODES) - {"duplicate_confirmed"}))
@pytest.mark.parametrize("level", ["warning", "error"])
def test_every_issue_code_sends_to_human_with_its_registered_label(code: str, level: str) -> None:
    """경고도 허용하지 않는다. 사유 이름은 이슈 등록부의 짧은 이름이다."""
    out = assess(payload(issues=[issue(code, level)]))
    assert out.verdict == "needs_human"
    assert [(r.code, r.label, r.kind) for r in out.reasons] == [(code, ISSUE_CODES[code].label, "issue")]


def test_issue_reasons_are_one_per_code_in_order_and_unknown_code_keeps_its_name() -> None:
    issues = [issue("unit_assumed", prop_key="length"), issue("old_code"), issue("unit_assumed", prop_key="pitch"),
              issue("missing_required", "error", "material")]
    out = assess(payload(issues=issues))
    assert [(r.code, r.label) for r in out.reasons] == [("unit_assumed", "단위 가정"), ("old_code", "old_code"),
                                                        ("missing_required", "필수값 누락")]


def test_approve_blockers_alone_send_to_human() -> None:
    """차단 이슈는 보통 issues에도 있지만, approve_blockers만 있어도 사람 검토다(같은 코드는 사유 하나)."""
    given = {**payload(issues=[issue("missing_required", "error", "length")]),
             "approve_blockers": ["missing_required:length", "format:pitch"]}
    assert codes(given) == ["missing_required", "format"]
    assert codes({**payload(), "approve_blockers": ["format:pitch"]}) == ["format"]


def test_duplicate_confirmed_without_link_conditions_reports_the_link_reason_not_the_issue() -> None:
    out = assess(payload(issues=[issue("duplicate_confirmed")], duplicates=[dup("P-1", class_code="HexFlangeBolt")]))
    assert codes(payload(issues=[issue("duplicate_confirmed")], duplicates=[dup("P-1", class_code="HexFlangeBolt")])) \
        == ["candidate_class_mismatch"]
    assert out.verdict == "needs_human"


def test_reasons_are_ordered_agent_then_issue_then_duplicate() -> None:
    given = payload(round_=2, issues=[issue("cross_rule", prop_key="length")], duplicates=[dup("P-1", "suspected")])
    assert codes(given) == ["not_first_round", "cross_rule", "suspected_only"]


# ---------------------------------------------------------------------------- 표와 계약 예시


def test_agent_reason_codes_do_not_collide_with_issue_codes() -> None:
    assert not set(AGENT_REASONS) & set(ISSUE_CODES)
    assert all(AGENT_REASONS.values())


def test_same_payload_gives_the_same_assessment() -> None:
    given = payload(issues=[issue("duplicate_confirmed")], duplicates=[dup("P-2", score=0.96), dup("P-1")])
    assert assess(given) == assess(json.loads(json.dumps(given)))


def _example(name: str) -> dict[str, Any]:
    return json.loads((CONTRACTS_DIR / "examples" / f"ReviewPayload.{name}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(("name", "expected"), [
    ("spec03_round1", ["ambiguous", "unresolved_concept", "missing_required", "suspected_only"]),
    ("spec03_round2", ["not_first_round", "human_value"]),  # 1라운드에 재질·강도 등급을 사람이 고쳤다
    ("spec03_stale", ["not_first_round", "human_value", "duplicate_appeared"]),  # 등록 단계에서 되돌아온 건
    ("spec05_doc_supplier_part", ["via_supplier_part"]),  # 문서 출처 협력사 품번으로 찾은 확정 중복은 연결하지 않는다
    ("spec06_after_set_class", ["not_first_round"]),
    ("spec06_low_confidence", ["class_pending", "low_confidence"]),  # 저신뢰면 추출 전이라 클래스 미정이다
    ("spec08_nut_low_confidence", ["class_pending", "low_confidence"]),
    ("spec07_no_class", ["class_pending", "low_confidence"]),
])
def test_contract_examples(name: str, expected: list[str]) -> None:
    out = assess(_example(name))
    assert out.verdict == "needs_human"
    assert [r.code for r in out.reasons] == expected


# ---------------------------------------------------------------------------- 옛 계약 버전 payload(PR 리뷰 확인 사항)

OLD_COPIES = sorted(path for version in ("2", "3", "4")
                    for path in (CONTRACTS_DIR.parent / "tests" / "fixtures" / f"contracts_v{version}").glob("ReviewPayload.*.json"))


@pytest.mark.parametrize("path", OLD_COPIES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_old_contract_payloads_are_assessed_without_errors(path: Any) -> None:
    """운영 DB에 남은 옛 계약 버전(v2~v4) payload도 키 누락 없이 판정한다(저장 payload 모양은 E24로 그대로였다).
    이 사본들은 지금 예시와 같은 판정을 낸다."""
    old = json.loads(path.read_text(encoding="utf-8"))
    out = assess(old)
    assert out.verdict in ("agent_approved", "needs_human")
    now = CONTRACTS_DIR / "examples" / path.name
    if now.exists():
        assert out == assess(json.loads(now.read_text(encoding="utf-8")))


def test_old_copies_exist() -> None:
    assert len(OLD_COPIES) >= 20  # v2·v3·v4 사본이 사라지면 위 확인이 비어 버린다
