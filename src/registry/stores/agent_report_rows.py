"""에이전트 일치율 보고(CR-013 8단계)가 읽는 행. 운영 DB를 읽기만 한다(SqlOpsRepo.read_session, OpsRepo Protocol 밖의 SQL 도구.
job_store·proposal_store와 같은 방식). 비교는 registry.agent_report가 한다."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import select

from registry.stores.ops_repo import ReviewActionRow, ReviewPayloadRow, ReviewTaskRow, SourceDocRow, SqlOpsRepo

FIRST_ROUND = 1


def first_round_rows(ops: SqlOpsRepo) -> list[dict[str, Any]]:
    """첫 라운드 payload가 있는 검토 건마다 {review_no, filename, status, payload, judged_at(첫 라운드 payload 시각),
    actions(라운드·기록 순)}. 한 읽기 스냅샷."""
    with ops.read_session() as s:
        found = s.execute(
            select(ReviewTaskRow.review_id, ReviewTaskRow.review_no, ReviewTaskRow.status, SourceDocRow.filename,
                   ReviewPayloadRow.payload, ReviewPayloadRow.created_at.label("judged_at"))
            .join(SourceDocRow, SourceDocRow.doc_id == ReviewTaskRow.doc_id)
            .join(ReviewPayloadRow, (ReviewPayloadRow.review_id == ReviewTaskRow.review_id)
                  & (ReviewPayloadRow.review_round == FIRST_ROUND))
            .order_by(ReviewTaskRow.created_at, ReviewTaskRow.review_id)).all()
        actions: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for a in s.scalars(select(ReviewActionRow).order_by(ReviewActionRow.review_round, ReviewActionRow.created_at)):
            actions[a.review_id].append({"review_round": a.review_round, "reviewer": a.reviewer, "action": a.action,
                                         "payload": a.payload})
    return [{"review_no": r.review_no, "filename": r.filename, "status": r.status, "payload": r.payload, "judged_at": r.judged_at,
             "actions": actions.get(r.review_id, [])} for r in found]
