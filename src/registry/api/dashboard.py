"""A-39 대시보드 상태 비율(KAN-128). 문서·온톨로지 제안의 상태별 건수를 운영 DB에서 세어 계약 모델로 옮긴다.

- 문서: 검토 건 기준, A-11(`list_documents`)의 total과 같은 행
- 제안: A-33(`ProposalStore.page`)의 total과 같은 행(자동 시도 실패는 빠진다, KAN-88)
- 상태 순서는 계약의 Literal 순서이고 0건인 상태도 넣는다(화면은 순서·색을 다시 정하지 않는다)
체크포인터·실행기는 쓰지 않는다(API 요청 스레드 규칙).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import get_args

from registry.api.deps import ApiServices
from registry.context import require
from registry.contracts import (
    DocStatus, DocStatusCount, DocStatusCounts, ProposalStatus, ProposalStatusCount, ProposalStatusCounts,
    StatusCountsView,
)

DOC_STATUSES: tuple[DocStatus, ...] = get_args(DocStatus)
PROPOSAL_STATUSES: tuple[ProposalStatus, ...] = get_args(ProposalStatus)


def status_counts(svc: ApiServices) -> StatusCountsView:
    docs = require(svc.ctx.ops, "ops").count_documents_by_status()
    proposals = svc.proposals.store.count_by_status()
    doc_items = [DocStatusCount(status=s, count=docs.get(s, 0)) for s in DOC_STATUSES]
    proposal_items = [ProposalStatusCount(status=s, count=proposals.get(s, 0)) for s in PROPOSAL_STATUSES]
    return StatusCountsView(
        documents=DocStatusCounts(total=sum(i.count for i in doc_items), items=doc_items),
        proposals=ProposalStatusCounts(total=sum(i.count for i in proposal_items), items=proposal_items),
        counted_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
