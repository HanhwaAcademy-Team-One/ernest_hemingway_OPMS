"""검토 에이전트 판정(CR-013). 저장된 검토 payload만 보는 순수 함수다. LLM을 부르지 않고 저장소를 읽지 않는다.

에이전트는 등록하지 않는다. 판정(agent_approved·needs_human)과 근거·사유를 표시만 하고, 사람이 최종 확인해야 등록된다.
저장되는 ReviewPayload는 바꾸지 않고(E24) 읽을 때 계산한다. 같은 payload와 RULE_VERSION이면 같은 판정이 나온다.

- payload의 allowed_actions·issues·duplicates는 lifecycle·decision·dedupe가 계산해 운영 DB에 저장한 값이다. 새로 판단하지 않고 묶는다
- 이슈 사유의 짧은 이름은 issues.py 등록부에서 읽는다(이슈 코드를 늘리지 않는다). 이슈가 아닌 탈락 사유는 AGENT_REASONS에 둔다
- 클래스·속성·개념 이름으로 분기하지 않는다(원칙 1). 핵심 속성은 후보의 matched 키로 본다
- 확정 중복 없이 의심 후보만 있어도, 모든 후보가 다른 부품이라는 증거(상한 없음·협력사 품번 근거 아님·핵심 속성 충돌)가 있으면 신규다(CR-013-2, D39)
- 규칙을 바꾸면 RULE_VERSION을 올린다. review_queue.group_of가 이 판정을 읽으면 배포 때 registry migrate review-queue --apply가 필요하다
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from registry.contracts import AgentAssessment, AgentReason
from registry.issues import ISSUE_CODES

RULE_VERSION = "3"  # 2: 의심 후보가 모두 다른 부품이면 신규(CR-013-2, D39) 3: 협력사 확인이 필요한 건은 사람에게(협력사·단가)

FIRST_ROUND = 1  # 라운드는 1부터 센다(decision.current_round). 처음 검토하는 건의 라운드
APPROVE = "approve"
CONFIRMED = "confirmed"
LINK_ISSUE = "duplicate_confirmed"  # 연결 판정에서만 허용하는 이슈(확정 중복 경고)
SUPPLIER_VIA = "supplier_part_no"  # 협력사 품번으로 찾은 후보. 이번 범위에서는 연결 근거로 쓰지 않는다
HUMAN_METHOD = "human"
OVERRIDE_SOURCE = "override"
NOT_FOUND = "not_found"

# 이슈가 아닌 탈락 사유. 코드 → 짧은 이름. 이슈 코드와 겹치지 않는다(테스트가 고정)
AGENT_REASONS: dict[str, str] = {
    "not_first_round": "처음 검토가 아님",
    "human_value": "사람이 수정한 값 있음",
    "class_pending": "클래스 미정",
    "suspected_only": "확정 중복 없이 의심 중복만 있음",
    "confirmed_tie": "점수가 같은 확정 중복",
    "candidate_conflicts": "연결 후보와 속성 충돌",
    "candidate_class_mismatch": "연결 후보의 클래스가 다름",
    "key_not_compared": "비교하지 않은 핵심 속성 있음",
    "via_supplier_part": "협력사 품번 근거(이번 범위 밖)",
    "supplier_unconfirmed": "문서의 협력사 확인 필요",
}

NEW_BASIS = "중복 후보 0건 → 신규 등록"
DIFFERENT_BASIS = "의심 후보 {count}건 모두 핵심 속성이 다름 → 신규 등록({detail})"


def assess(payload: Mapping[str, Any]) -> AgentAssessment:
    """저장된 검토 payload(ReviewPayload 모양의 dict) 하나를 판정한다. 사유가 하나라도 있으면 needs_human이다.

    사유 순서: 라운드·사람 값·클래스 → 이슈(처음 나온 순) → 중복. 근거는 에이전트 승인일 때만 채운다."""
    reasons = [*_agent_reasons(payload),
               *_issue_reasons(payload.get("issues") or [], payload.get("approve_blockers") or [])]
    class_code = (payload.get("class") or {}).get("code")
    labels = {p["prop_key"]: p.get("label") or p["prop_key"] for p in payload.get("properties") or []}
    link_to, dup_basis, dup_reasons = _duplicate_decision(payload.get("duplicates") or [], class_code, labels)
    reasons += dup_reasons
    if reasons:
        return AgentAssessment(verdict="needs_human", link_to=None, basis=[], reasons=reasons,
                               rule_version=RULE_VERSION)
    basis = [*dup_basis, *_value_notes(payload.get("properties") or [])]
    return AgentAssessment(verdict="agent_approved", link_to=link_to, basis=basis, reasons=[],
                           rule_version=RULE_VERSION)


def _agent(code: str) -> AgentReason:
    return AgentReason(code=code, label=AGENT_REASONS[code], kind="agent")


def _agent_reasons(payload: Mapping[str, Any]) -> list[AgentReason]:
    """처음 검토(라운드 1, 사람 값 없음)와 클래스가 정해졌는지(추출 뒤라 approve가 허용됨)."""
    out = []
    if payload.get("review_round") != FIRST_ROUND:
        out.append(_agent("not_first_round"))
    if any(_is_human(p) for p in payload.get("properties") or []):
        out.append(_agent("human_value"))
    if not (payload.get("class") or {}).get("code") or APPROVE not in (payload.get("allowed_actions") or []):
        out.append(_agent("class_pending"))
    if payload.get("supplier_unconfirmed"):  # 문서에서 읽은 협력사는 사람이 확인해야 단가를 저장한다. 에이전트는 확인할 수 없다
        out.append(_agent("supplier_unconfirmed"))
    return out


def _is_human(prop: Mapping[str, Any]) -> bool:
    return HUMAN_METHOD in (prop.get("methods") or []) or prop.get("source") == OVERRIDE_SOURCE


def _issue_reasons(issues: Sequence[Mapping[str, Any]], blockers: Sequence[str]) -> list[AgentReason]:
    """활성 이슈와 승인 차단 이슈("code:prop_key")를 코드별 사유 하나로. 확정 중복 경고는 빼고 중복 판정(_duplicate_decision)이
    맡는다. 경고도 사유다. 차단 이슈는 보통 issues에도 있지만 approve_blockers만으로도 사람 검토로 보낸다.
    등록부에 없는 옛 코드는 이름 = 코드다(review_queue.reason_items와 같다)."""
    out: dict[str, AgentReason] = {}
    for code in [i["code"] for i in issues] + [key.split(":", 1)[0] for key in blockers]:
        if code == LINK_ISSUE or code in out:
            continue
        registered = ISSUE_CODES.get(code)
        out[code] = AgentReason(code=code, label=registered.label if registered else code, kind="issue")
    return list(out.values())


def _duplicate_decision(duplicates: Sequence[Mapping[str, Any]], class_code: str | None,
                        labels: Mapping[str, str]) -> tuple[str | None, list[str], list[AgentReason]]:
    """(연결 품번, 근거, 사유). 후보가 없거나 의심 후보가 모두 다른 부품이면 신규, 확정 중복이 있으면 점수가 가장 높은
    확정 중복에 연결한다."""
    if not duplicates:
        return None, [NEW_BASIS], []
    confirmed = [d for d in duplicates if d["verdict"] == CONFIRMED]
    if not confirmed:
        if all(_proven_different(d) for d in duplicates):
            return None, [_different_basis(duplicates, labels)], []
        return None, [], [_agent("suspected_only")]
    top_score = max(d["score"] for d in confirmed)
    # 점수는 dedupe가 같은 가중치로 계산한 값이라 같은 일치면 같은 수다(반올림 비교가 필요 없다)
    tops = [d for d in confirmed if d["score"] == top_score]
    top = tops[0]
    reasons = [_agent(code) for code in _link_failures(top, class_code)]
    if len(tops) > 1:
        reasons.insert(0, _agent("confirmed_tie"))
    if reasons:
        return None, [], reasons
    return top["part_no"], _link_basis(top, len(confirmed), len(duplicates) - len(confirmed)), []


def _proven_different(candidate: Mapping[str, Any]) -> bool:
    """다른 부품이라는 증거가 있는 의심 후보(CR-013-2): 값이 모두 있어 상한이 없고, 협력사 품번 근거가 아니며,
    핵심 속성 충돌이 있다. capped가 없는 옛 payload는 모르는 것으로 본다. 형제 클래스 후보(class_capped)도 충돌이 있으면
    다른 부품이다(충돌은 문서 클래스의 핵심 속성으로 비교한 값이라, 분류가 틀렸어도 같은 부품이 아니다). 충돌 없는 형제
    클래스 후보는 분류 오류로 같은 부품을 놓쳤을 수 있어 사람에게 간다."""
    return (candidate.get("capped") is False and candidate.get("via") != SUPPLIER_VIA
            and bool(candidate.get("conflicts")))


def _different_basis(duplicates: Sequence[Mapping[str, Any]], labels: Mapping[str, str]) -> str:
    """후보마다 다른 핵심 속성의 라벨. 후보 수는 settings.dedupe.top_k로 이미 제한돼 있어 줄이지 않는다."""
    detail = "; ".join(f"{d['part_no']}: {', '.join(labels.get(k, k) for k in d['conflicts'])}" for d in duplicates)
    return DIFFERENT_BASIS.format(count=len(duplicates), detail=detail)


def _link_failures(top: Mapping[str, Any], class_code: str | None) -> list[str]:
    """연결 후보가 지켜야 할 조건 중 어긋난 것. 핵심 속성은 matched 키로 보고, 비어 있으면 비교하지 않은 것이다."""
    matched = top.get("matched") or {}
    failed = []
    if top.get("via") == SUPPLIER_VIA:
        failed.append("via_supplier_part")
    if top.get("conflicts"):
        failed.append("candidate_conflicts")
    if top.get("class_code") != class_code:
        failed.append("candidate_class_mismatch")
    if not matched or any(hit is None for hit in matched.values()):
        failed.append("key_not_compared")
    return failed


def _link_basis(top: Mapping[str, Any], confirmed_count: int, suspected_count: int) -> list[str]:
    detail = f"점수 {top['score']:.2f}, 핵심 속성 {len(top['matched'])}개 일치"
    if confirmed_count == 1:
        basis = [f"확정 중복 {top['part_no']}에 연결({detail})"]
    else:
        basis = [f"확정 중복 {confirmed_count}건 중 최고 점수 품번 {top['part_no']}에 연결({detail})"]
    if suspected_count:
        basis.append(f"의심 후보 {suspected_count}건 함께 있음")
    return basis


def _value_notes(properties: Sequence[Mapping[str, Any]]) -> list[str]:
    """원문에 없는데 값이 있는 속성(값 표의 관례로 채운 값, D28). 원문 인용 없이 not_found인데 값이 있으면 관례로 채운 것이다.
    evidence 메모 문장을 비교하지 않는다."""
    return [f"{p['label']}: 관례로 채움" for p in properties
            if p.get("value") is not None and p.get("presence") == NOT_FOUND and not p.get("raw_text")]
