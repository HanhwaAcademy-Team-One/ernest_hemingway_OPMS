"""핵심 속성 유사도(PRD 7절 '유사도' 2~5). dedupe와 register(Step 8, 등록 순간 재확인)가 같은 순수 함수를 쓴다.

- 점수 = Σ(가중치 × 일치) / Σ(비교한 속성의 가중치). 가중치·허용오차는 스냅샷의 key_properties
- 숫자는 차이를 decimal_places 자리로 반올림한 뒤 허용오차 이하면 일치(부동소수 경계 방지), 개념·문자열은 코드 일치
- 문서 값이 null이고 candidates도 없으면 비교에서 뺀다. 모호(candidates)면 후보 중 하나가 기존 값과 같을 때 일치
- 핵심 속성 중 하나라도 문서 값이 null·모호·추정(inferred)·미해소이거나 기존 품번 값이 없으면 capped이고 판정은 최대 suspected
  (기존 품번 값이 없는 속성은 비교에서 빠지므로 나머지만 같아도 점수가 1.0이 된다. KAN-112)
- 후보의 클래스가 문서의 클래스와 다르면(같은 계열의 형제) 점수와 관계없이 최대 suspected이고 class_capped다. 클래스는 핵심 속성이 아니어서
  점수에 들지 않으므로, 평와셔 문서와 값이 같은 스프링와셔가 1.0 confirmed가 되는 것을 막는다(KAN-115). capped는 값의 불완전함만 뜻하고,
  화면은 두 플래그로 '의심까지만'의 사유를 따로 보인다
- confirmed ≥ dedupe.confirmed, suspected ≥ dedupe.suspected, 그 미만은 버린다. 점수순 상위 dedupe.top_k
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from registry.config import DedupeSettings
from registry.ontology.compiled import CompiledOntology
from registry.state import DupCandidate, PropValue


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def same_value(doc: Any, part: Any, key_prop: dict[str, Any], decimal_places: int) -> bool:
    if _number(doc) and _number(part):
        tolerance = Decimal(str(key_prop["tolerance"] or 0))
        if key_prop["tolerance_type"] == "relative":
            tolerance *= abs(Decimal(str(part)))
        gap = abs(Decimal(str(doc)) - Decimal(str(part)))
        return round(gap, decimal_places) <= tolerance
    return doc == part


def compare(values: Mapping[str, PropValue], part_values: Mapping[str, Any], key_props: list[dict[str, Any]],
            decimal_places: int) -> tuple[dict[str, bool | None], dict[str, dict[str, Any]]]:
    """(matched, conflicts). matched의 None은 비교에서 뺀 속성(문서 값도 후보도 없거나, 기존 품번에 값이 없음)."""
    matched: dict[str, bool | None] = {}
    conflicts: dict[str, dict[str, Any]] = {}
    for kp in key_props:
        key = kp["prop_key"]
        pv = values.get(key) or {}
        doc, candidates, part = pv.get("value"), pv.get("candidates"), part_values.get(key)
        if (doc is None and not candidates) or part is None:
            matched[key] = None
            continue
        hit = part in candidates if doc is None and candidates else same_value(doc, part, kp, decimal_places)
        matched[key] = hit
        if not hit:
            conflicts[key] = {"doc": doc if doc is not None else pv.get("raw_value"), "part": part}
    return matched, conflicts


def capped(values: Mapping[str, PropValue], key_props: list[dict[str, Any]], inferred: Collection[str]) -> bool:
    """문서 쪽: 핵심 속성 중 하나라도 null(미해소 포함)·모호·추정이면 확정 연결하지 않는다."""
    return any((values.get(kp["prop_key"]) or {}).get("value") is None or kp["prop_key"] in inferred
               for kp in key_props)


def part_incomplete(part_values: Mapping[str, Any], key_props: list[dict[str, Any]]) -> bool:
    """기존 품번 쪽: 핵심 속성 값이 하나라도 없으면 그 후보는 확정 연결하지 않는다(KAN-112)."""
    return any(part_values.get(kp["prop_key"]) is None for kp in key_props)


def score(matched: Mapping[str, bool | None], key_props: list[dict[str, Any]]) -> float | None:
    weights = {kp["prop_key"]: kp["weight"] for kp in key_props}
    compared = [k for k, hit in matched.items() if hit is not None]
    total = sum(weights[k] for k in compared)
    return None if total == 0 else sum(weights[k] for k in compared if matched[k]) / total


def candidate(part: dict[str, Any], values: Mapping[str, PropValue], key_props: list[dict[str, Any]],
              decimal_places: int) -> tuple[dict[str, bool | None], dict[str, dict[str, Any]], dict[str, Any]]:
    """(matched, conflicts, part_values). part_values는 후보 품번의 핵심 속성값(정규형)."""
    part_values = {kp["prop_key"]: part["values"].get(kp["prop_key"]) for kp in key_props}
    matched, conflicts = compare(values, part_values, key_props, decimal_places)
    return matched, conflicts, part_values


def score_candidates(snapshot: CompiledOntology, class_code: str, values: Mapping[str, PropValue],
                     candidates: list[dict[str, Any]], *, cfg: DedupeSettings, decimal_places: int,
                     inferred: Collection[str] = ()) -> list[DupCandidate]:
    """candidates는 ProductRepo.find_candidates의 [{part_no, class_code, values}]. 남는 후보를 점수순으로."""
    key_props = snapshot.key_properties(class_code)
    doc_capped = capped(values, key_props, inferred)
    out: list[DupCandidate] = []
    for part in candidates:
        matched, conflicts, part_values = candidate(part, values, key_props, decimal_places)
        value = score(matched, key_props)
        if value is None or value < cfg.suspected:
            continue
        is_capped = doc_capped or part_incomplete(part_values, key_props)
        class_capped = part["class_code"] != class_code
        verdict = "confirmed" if value >= cfg.confirmed and not is_capped and not class_capped else "suspected"
        out.append({"part_no": part["part_no"], "class_code": part["class_code"], "score": value, "verdict": verdict,
                    "capped": is_capped, "class_capped": class_capped, "via": "key_props", "supplier_part_source": None, "matched": matched,
                    "conflicts": conflicts, "part_values": part_values})
    out.sort(key=lambda c: (-c["score"], c["part_no"]))
    return out[: cfg.top_k]


@dataclass(frozen=True)
class DedupeScope:
    """dedupe의 후보 조회 범위(CR-004 D2·D22, CR-NEXT H8). blocking_key가 None이면 class_codes 전체를 조회한다.
    class_codes는 family_root 아래에서 고정 값이 같은 클래스(CompiledOntology.dedupe_class_codes, 자신 먼저)다.
    family_root·blocking_key는 운영 DB 범위 기록(dedupe_family·dedupe_blocking_key)과 새 품번 사건이 쓴다."""

    family_root: str
    blocking_key: str | None
    class_codes: list[str]


def dedupe_scope(snapshot: CompiledOntology, class_code: str | None,
                 values: Mapping[str, PropValue]) -> DedupeScope | None:
    """dedupe의 후보 조회 범위. 클래스가 없거나 family_root가 없으면 None(조회하지 않는다).
    dedupe 노드·service(범위 기록)·register(재확인·신규 등록 사건)가 같은 함수를 쓴다(CR-004 D22, CR-NEXT H8)."""
    if not class_code:
        return None
    root = snapshot.family_root(class_code)
    if not root:
        return None
    plain = {k: pv.get("value") for k, pv in values.items()}
    return DedupeScope(family_root=root, blocking_key=snapshot.blocking_key(class_code, plain),
                       class_codes=snapshot.dedupe_class_codes(class_code))
