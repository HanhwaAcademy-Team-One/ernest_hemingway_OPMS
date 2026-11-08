"""분할 확인 대기·확정 문서의 CLI 출력 줄(CR-012 4.3절 CLI). 표시만 한다: 판단은 split.decide·service.confirm_split이 한다.

문서에서 온 글자(파일 이름, 후보 표시 이름)는 문서 텍스트라 draft.escape_text(출력할 수 없는 글자와 줄바꿈을 이스케이프, 한글은
그대로)를 거친다(원칙 16). 이유 문구(split.REASON_MESSAGES)와 명령 안내는 코드가 만든 문장이다.
"""

from __future__ import annotations

from collections.abc import Sequence

from registry.planning import AUTO_SPLIT_AMBIGUOUS_REVIEWER
from registry.proposals.draft import escape_text
from registry.split import REASON_MESSAGES, CandidatePlan, SplitOption, SplitProposal
from registry.stores.doc_plan import FIRST_CANDIDATE_NO, PLAN_PROPOSED, DocPlanRecord
from registry.stores.ops_repo import ReviewTaskRecord, SourceDocRecord

LABEL_SHOWN_CHARS = 60  # 표시 이름을 출력에 싣는 상한(저장된 이름은 split.label_max_chars로 이미 잘려 있다)
FILENAME_SHOWN_CHARS = 120
RECOMMENDATION: dict[str, str] = {"table_rows": "표의 행마다 나누기", "sections": "제목 구역마다 나누기", "single": "나누지 않기"}
CONFIRM_USAGE = ("registry split confirm {doc} --reviewer 이름 [--no-split] [--use alternative] [--exclude 3,5] [--run]")
RUN_USAGE = "registry split run {doc}"


def _text(value: str | None, limit: int) -> str:
    return escape_text(value or "", limit, keep_printable=True)


def _option_lines(title: str, option: SplitOption) -> list[str]:
    commons = len(option.candidates[0].common_block_ids) if option.candidates else 0
    lines = [f"{title}: {RECOMMENDATION[option.method]}({option.method}), 후보 {len(option.candidates)}개, 공통 블록 {commons}개",
             "  번호 | 표시 이름 | 자기 블록 수"]
    lines += [f"  {_row(c)}" for c in option.candidates]
    return lines


def _row(candidate: CandidatePlan) -> str:
    return f"{candidate.candidate_no} | {_text(candidate.label, LABEL_SHOWN_CHARS)} | {len(candidate.block_ids)}"


def proposal_lines(doc: SourceDocRecord, plan: DocPlanRecord) -> list[str]:
    """분할안 표(권고, 이유, 후보 번호·표시 이름·자기 블록 수), 확인했으면 결정, 확인 대기면 다음 명령.
    plan은 ops.doc_plan(doc_id)의 계획 열이고 plan_proposal이 비어 있지 않아야 한다(분할안을 읽는 유일한 경로)."""
    stored = plan.get("plan_proposal")
    if not stored:
        raise ValueError(f"문서 {doc['doc_id']}에는 분할안이 없습니다")
    proposal = SplitProposal.from_dict(stored)
    pending = plan.get("plan_status") == PLAN_PROPOSED
    state = "확인 대기" if pending else "확인됨"
    lines = [f"문서 {doc['doc_no']}({doc['doc_id']}) {_text(doc['filename'], FILENAME_SHOWN_CHARS)}: 분할 {state}",
             f"권고: {RECOMMENDATION[proposal.recommended]}"]
    lines += [f"이유: {REASON_MESSAGES[code]}" for code in proposal.reasons]
    if proposal.split is not None:
        lines += _option_lines("분할안", proposal.split)
    if proposal.alternative is not None:
        lines += _option_lines("나눠 보기(--use alternative)", proposal.alternative)
    if proposal.split is None and proposal.alternative is None:
        lines.append("나눌 안이 없습니다(--no-split만 고를 수 있다)")
    decision = stored.get("decision")
    if decision:
        picked = "나누지 않기" if decision.get("action") == "no_split" else f"나누기({decision.get('use')})"
        excluded = ", ".join(str(n) for n in decision.get("exclude", [])) or "없음"
        lines.append(f"결정: {picked}, 뺀 후보 {excluded} - {_text(plan.get('plan_decided_by'), 80)} {plan.get('plan_decided_at')}")
    elif pending:
        lines.append(f"확인: {CONFIRM_USAGE.format(doc=doc['doc_no'])}")
    return lines


def auto_confirmed_lines(doc: SourceDocRecord, plan: DocPlanRecord, tasks: Sequence[ReviewTaskRecord]) -> list[str]:
    """분할을 확인 없이 확정했을 때(사용자 결정 11/09)의 출력: 자동 확정 안내, 확정된 분할안과 결정, 후보 표, 다음 명령.
    애매함을 규칙의 추천대로 넘겼으면(결정자 AUTO_SPLIT_AMBIGUOUS_REVIEWER) 애매했다는 것과 그 이유를 안내에 드러낸다."""
    return [*_auto_headline(plan, len(tasks)), *proposal_lines(doc, plan), *candidate_lines(tasks),
            f"처리: 서버 자동 시작이 켜져 있으면 서버가 후보 번호 순으로 이어 처리합니다. 이 명령으로 처리하려면: "
            f"{RUN_USAGE.format(doc=doc['doc_no'])}"]


def _auto_headline(plan: DocPlanRecord, count: int) -> list[str]:
    if plan.get("plan_decided_by") != AUTO_SPLIT_AMBIGUOUS_REVIEWER:
        return [f"분할 자동 확정: 애매함 없이 나뉘어 확인 없이 후보 {count}개를 만들었습니다. 잘못 나뉜 후보는 검토에서 반려하세요"]
    reasons = ", ".join(SplitProposal.from_dict(plan["plan_proposal"] or {}).reasons)
    if count == 1:
        return [f"분할 자동 확정: 애매했지만(이유: {reasons}) 규칙이 나누지 않아 문서 전체를 후보 1개로 넘겼습니다. "
                "여러 부품이 섞여 있을 수 있으니 검토에서 확인하세요"]
    return [f"분할 자동 확정: 애매했지만(이유: {reasons}) 규칙의 추천대로 후보 {count}개를 만들었습니다. 잘못 나뉜 후보는 검토에서 반려하세요"]


def candidate_lines(tasks: Sequence[ReviewTaskRecord]) -> list[str]:
    """후보 표(번호·review_no·표시 이름·상태·클래스). 후보 번호 순으로 받는다."""
    lines = ["후보 | review_no | 표시 이름 | 상태 | 클래스"]
    for task in tasks:
        lines.append(f"{task['candidate_no'] or FIRST_CANDIDATE_NO} | {task['review_no']} | {_text(task['candidate_label'], LABEL_SHOWN_CHARS)} | "
                     f"{task['status']} | {task['class_code'] or '-'}")
    return lines
