"""에이전트 판정과 담당자 결정의 일치율 보고(CR-013 8단계, `registry agent report`). 순수 함수다. 운영 DB를 읽는 쪽은
stores/agent_report_rows.py이고, 여기서는 받은 행만 비교한다.

판정은 저장된 첫 라운드 payload와 agent_review.RULE_VERSION으로 언제든 다시 나오므로(E24) 따로 저장한 값이 없다.
규칙을 바꾸면 지난 건에 새 규칙을 대 본 결과가 나온다(시험 운영을 따로 두지 않는 이유).

- 대상: 첫 라운드 payload가 있는 검토 건. 판정(신규·연결·사람 검토)마다 담당자의 첫 결정(승인·수정·클래스 지정·반려)과 비교한다
- 중복 다시 확인(recheck)은 결정이 아니라 건너뛴다. 그 뒤 라운드의 결정은 다른 화면을 보고 한 것이라 '참고'로만 센다
- 켜는 기준(대상 수, 허용 불일치)은 팀이 정한다. 이 모듈은 세기만 한다
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from registry.agent_review import RULE_VERSION, assess
from registry.decision import AGENT_REVIEWER
from registry.proposals.draft import escape_text

DECISIVE = ("approve", "edit", "set_class", "reject")  # 결정. recheck는 값을 그대로 두고 후보만 다시 보는 요청이라 뺀다
FIRST_ROUND = 1

# 판정 → 보고의 무리 이름
NEW, LINK, HUMAN = "신규 판정", "연결 판정", "사람 검토 판정"
# 비교 결과
MATCH = "일치"
SERIOUS = "심각한 불일치"
NOTE = "참고"
MISSED = "놓친 후보"  # 판정은 사람 검토인데 담당자가 첫 라운드에 수정 없이 승인
HUMAN_OK = "사람 검토 맞음"
AUTO = "자동 등록"
PENDING = "결정 전"
OUTCOME_ORDER = (MATCH, SERIOUS, NOTE, AUTO, MISSED, HUMAN_OK, PENDING)  # 요약 줄에 보이는 순서


@dataclass(frozen=True)
class Compared:
    review_no: str
    filename: str
    judged: str  # NEW·LINK·HUMAN
    outcome: str  # MATCH·SERIOUS·NOTE·MISSED·HUMAN_OK·AUTO·PENDING
    detail: str


@dataclass
class AgentReport:
    rows: list[Compared] = field(default_factory=list)

    def counts(self) -> Counter[tuple[str, str]]:
        return Counter((r.judged, r.outcome) for r in self.rows)

    def lines(self, *, show_all: bool = False) -> list[str]:
        counts = self.counts()
        out = [f"에이전트 판정 비교(규칙 {RULE_VERSION}, 첫 라운드 payload가 있는 검토 건 {len(self.rows)}건)"]
        for judged in (NEW, LINK, HUMAN):
            parts = [f"{outcome} {counts[(judged, outcome)]}" for outcome in OUTCOME_ORDER if counts[(judged, outcome)]]
            total = sum(n for (j, _), n in counts.items() if j == judged)
            out.append(f"  {judged} {total}건: {', '.join(parts) if parts else '-'}")
        shown = [r for r in self.rows if show_all or r.outcome in (SERIOUS, MISSED)]
        if shown:
            out.append("건별:" if show_all else "심각한 불일치·놓친 후보:")
            # 파일 이름은 업로드한 사람이 정한 데이터다(원칙 16). 출력은 escape_text로만
            out += [f"  {r.review_no} {escape_text(r.filename)}: {r.judged} → {r.outcome}({r.detail})" for r in shown]
        return out


def compare(rows: Sequence[Mapping[str, Any]]) -> AgentReport:
    """rows: {review_no, filename, status, payload(첫 라운드), actions([{review_round, reviewer, action, payload}], 라운드순)}."""
    return AgentReport(rows=[_compare(row) for row in rows])


def _compare(row: Mapping[str, Any]) -> Compared:
    assessment = assess(row["payload"])
    if assessment.verdict == "agent_approved":
        judged, expected = (LINK, assessment.link_to) if assessment.link_to else (NEW, None)
    else:
        judged, expected = HUMAN, None
    first = next((a for a in row["actions"] if a["action"] in DECISIVE), None)
    outcome, detail = _outcome(judged, expected, first, row["status"])
    return Compared(review_no=row["review_no"], filename=row["filename"], judged=judged, outcome=outcome, detail=detail)


def _outcome(judged: str, expected: str | None, first: Mapping[str, Any] | None, status: str) -> tuple[str, str]:
    if first is None:
        return PENDING, f"상태 {status}"
    action, link_to = first["action"], (first.get("payload") or {}).get("link_to")
    if first["reviewer"] == AGENT_REVIEWER:
        return AUTO, "등록됨" if status == "registered" else f"등록 단계에서 되돌아옴(상태 {status})"
    if judged == HUMAN:
        if action == "approve" and first["review_round"] == FIRST_ROUND:
            return MISSED, "첫 라운드에 수정 없이 승인"
        return HUMAN_OK, _action_label(action, link_to)
    if first["review_round"] != FIRST_ROUND:
        # 중복 다시 확인 뒤 다른 화면(새 후보)을 보고 한 결정이라 첫 라운드 판정과 견주지 않는다. 자동 등록이었다면 첫 라운드에
        # 등록했고, 그 사이 같은 부품이 생기면 등록 순간 재판정(:DedupeLock)이 잡는다
        return NOTE, f"중복 다시 확인 뒤 라운드 {first['review_round']}에 {_action_label(action, link_to)}"
    if action != "approve":
        return SERIOUS, _action_label(action, link_to)
    if link_to != expected:
        return SERIOUS, f"판정 {expected or '신규'}, 담당자 {link_to or '신규'}"
    return (MATCH, "등록됨") if status == "registered" else (NOTE, f"승인했지만 상태 {status}(등록 단계에서 되돌아옴 등)")


def _action_label(action: str, link_to: str | None) -> str:
    labels = {"edit": "값 수정", "set_class": "클래스 지정", "reject": "반려"}
    if action == "approve":
        return f"{link_to} 연결 승인" if link_to else "신규 승인"
    return labels.get(action, action)
