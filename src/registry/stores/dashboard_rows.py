"""대시보드 반려 사유 집계(KAN-128 A-40)가 읽는 행. 운영 DB를 읽기만 한다(agent_report_rows와 같은 방식, OpsRepo Protocol 밖의 SQL 도구).

사유는 review_action.payload(JSON) 안에 있다. 방언마다 다른 JSON 추출을 쓰지 않으려고 반려 행을 읽어 코드에서 고른다.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from registry.stores.ops_repo import ReviewActionRow, ReviewTaskRow, SqlOpsRepo

REJECT = "reject"
REJECTED = "rejected"


def last_reject_rows(ops: SqlOpsRepo) -> list[dict[str, Any]]:
    """지금 rejected인 검토 건마다 마지막 반려 {reject_reason(없으면 None), created_at}."""
    query = (select(ReviewActionRow.review_id, ReviewActionRow.payload, ReviewActionRow.created_at)
             .join(ReviewTaskRow, ReviewTaskRow.review_id == ReviewActionRow.review_id)
             .where(ReviewActionRow.action == REJECT, ReviewTaskRow.status == REJECTED)
             .order_by(ReviewActionRow.review_round, ReviewActionRow.created_at))
    with ops.read_session() as s:
        last = {row.review_id: row for row in s.execute(query).all()}  # 라운드·기록 순이라 뒤의 행이 마지막 반려다
    return [{"reject_reason": (row.payload or {}).get("reject_reason"), "created_at": row.created_at} for row in last.values()]
