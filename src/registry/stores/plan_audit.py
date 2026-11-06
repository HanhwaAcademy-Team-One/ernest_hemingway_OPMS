"""reconcile 검사 15: 문서 계획(CR-012 4.6절). 판단은 순수 함수이고 모두 보고만 한다(--apply도 고치지 않는다. 사람이 판단한다).

- 15a 확정(confirmed) 문서의 검토 건 수가 candidate_count와 다르다
- 15b 확정 문서의 후보 번호가 1..N이 아니다(빠짐·겹침·번호 없음)
- 15c plan_method가 single이 아닌데 candidate_block_ids가 빈 검토 건이 있다
- 15d 확인 대기(proposed) 문서의 검토 건이 하나가 아니거나 후보 1이 uploaded가 아니다(v1.4)
- 15e 확인 대기가 split.confirm_stale_days를 넘은 문서(확인을 잊은 문서 목록, v1.4). 어긋난 데이터가 아니라 알림이라
  어긋남 수(count)에 넣지 않는다. 대기를 시작한 시각은 후보 1(uploaded로 돌아온 검토 건)의 updated_at이다.
행 모양은 {doc_id, doc_no, …}. 읽기는 OpsRepo의 list_source_docs·tasks_of_doc뿐이다(Protocol을 더하지 않는다).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from registry.stores.doc_plan import PLAN_CONFIRMED, PLAN_PROPOSED, PLAN_SINGLE
from registry.stores.ops_repo import ReviewTaskRecord, SourceDocRecord

AWAITING_FIRST_STATUS = "uploaded"  # 확인 대기 문서의 후보 1이 있어야 하는 상태(OpsRepo.record_proposal이 돌려놓는다)


@dataclass(frozen=True)
class PlanFindings:
    count_mismatch: list[dict[str, Any]] = field(default_factory=list)  # 15a [{doc_id, doc_no, candidate_count, tasks}]
    numbering: list[dict[str, Any]] = field(default_factory=list)  # 15b [{doc_id, doc_no, candidate_nos}] (번호 없음은 null)
    missing_blocks: list[dict[str, Any]] = field(default_factory=list)  # 15c [{doc_id, doc_no, plan_method, review_ids}]
    proposed_shape: list[dict[str, Any]] = field(default_factory=list)  # 15d [{doc_id, doc_no, tasks, first_status}]
    stale_proposals: list[dict[str, Any]] = field(default_factory=list)  # 15e [{doc_id, doc_no, waiting_since, days}] (정보)

    @property
    def count(self) -> int:
        """어긋남 수. 15e(확인을 잊은 문서 알림)는 세지 않는다."""
        return len(self.count_mismatch) + len(self.numbering) + len(self.missing_blocks) + len(self.proposed_shape)


def audit_doc_plans(docs: Iterable[SourceDocRecord], tasks_of: Callable[[str], list[ReviewTaskRecord]], *,
                    stale_days: int, now: datetime) -> PlanFindings:
    """계획이 있는(plan_status가 null이 아닌) 문서만 본다. tasks_of(doc_id)는 후보 번호 순 검토 건(OpsRepo.tasks_of_doc)."""
    count_mismatch, numbering, missing_blocks, proposed_shape, stale = [], [], [], [], []
    for doc in docs:
        status = doc["plan_status"]
        if status is None:
            continue
        tasks = tasks_of(doc["doc_id"])
        ident = {"doc_id": doc["doc_id"], "doc_no": doc["doc_no"]}
        if status == PLAN_CONFIRMED:
            if len(tasks) != doc["candidate_count"]:
                count_mismatch.append({**ident, "candidate_count": doc["candidate_count"], "tasks": len(tasks)})
            numbers = [t["candidate_no"] for t in tasks]
            if sorted(n if n is not None else 0 for n in numbers) != list(range(1, len(tasks) + 1)):
                numbering.append({**ident, "candidate_nos": numbers})
            if doc["plan_method"] != PLAN_SINGLE and (empty := [t["review_id"] for t in tasks
                                                                if not t["candidate_block_ids"]]):
                missing_blocks.append({**ident, "plan_method": doc["plan_method"], "review_ids": empty})
        elif status == PLAN_PROPOSED:
            first = tasks[0]["status"] if tasks else None
            if len(tasks) != 1 or first != AWAITING_FIRST_STATUS:
                proposed_shape.append({**ident, "tasks": len(tasks), "first_status": first})
            elif (since := _waiting_since(tasks[0])) is not None and now - since > timedelta(days=stale_days):
                stale.append({**ident, "waiting_since": tasks[0]["updated_at"], "days": (now - since).days})
    return PlanFindings(count_mismatch, numbering, missing_blocks, proposed_shape, stale)


def _waiting_since(first: ReviewTaskRecord) -> datetime | None:
    """확인 대기를 시작한 시각(후보 1의 updated_at). 읽을 수 없으면 None(알림에서 뺀다)."""
    try:
        moment = datetime.fromisoformat(first["updated_at"])
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
