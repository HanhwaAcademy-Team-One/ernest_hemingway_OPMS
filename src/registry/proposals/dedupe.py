"""같은 문서 안 후보들의 제안 중복 요청 방지(CR-012, 사용자 결정 11/09). 읽을 때 계산하는 순수 함수다. 쓰지 않는다.

한 문서에서 여러 후보(검토 건)가 나오면 클래스를 못 정한 후보마다 온톨로지 제안이 따로 요청된다. 같은 종류의 후보가
같은 새 클래스를 여러 번 따로 제안하고, 하나를 반영하면 나머지는 낡은 제안이 된다. 같은 종류인지는 제안이 만들어지기
전에는 알 수 없으므로 LLM 호출을 늘리지 않고 두 규칙으로 줄인다. 자동 요청(api/auto_propose.py)만 쓰고, 수동 요청(A-17)은 막지 않는다.
- R1 미룸(defer): 같은 문서의 다른 검토 건에 같은 base_version의 제안이 진행 중(queued·running)이면 지금 요청하지 않는다.
  제안 행을 만들지 않으므로 '검토 건마다 처음 한 번'을 쓰지 않은 채로 남고, 그 제안이 끝나면 다시 시도한다
- R2 덮임(covered): 같은 문서의 다른 검토 건에 같은 base_version의 제안이 있고(COVERING_STATUSES) 그 제안 본문의 새 클래스 라벨·표기가
  이 후보의 자기 블록에 표기 일치(term_in_text)하면 이미 그 제안이 다룬다고 보고 요청하지 않는다
덮임을 먼저 본다(덮이면 기다릴 이유가 없다). 제안 본문은 신뢰할 수 없는 문장이므로 판정에만 쓰고 어디에도 쓰지 않는다.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from registry.ontology.terms import MIN_TERM_LENGTH, normalize_term, term_in_text
from registry.proposals.records import IN_FLIGHT_STATUSES, ProposalRecord, ProposalStatus, ProposalStore
from registry.stores.ops_repo import OpsRepo, ReviewTaskRecord

# 이 후보를 덮을 수 있는 제안의 상태: 생성에 성공했고 거절되지 않았다. failed·invalid(쓸 수 없음)와 declined·rejected(거절),
# superseded(본문이 어떤 코드로 반영됐는지 알 수 없음)는 덮지 않는다
COVERING_STATUSES: frozenset[ProposalStatus] = frozenset({"draft", "accepted", "approved", "applied"})

Action = Literal["request", "defer", "covered"]


@dataclass(frozen=True)
class Verdict:
    """action: 요청한다 / 미룬다(R1) / 덮였다(R2). by는 미루거나 덮은 다른 검토 건의 제안(요청이면 None)."""

    action: Action
    by: ProposalRecord | None = None


def surface_forms(proposal: ProposalRecord) -> list[str]:
    """제안 본문(수정본이 있으면 수정본)의 새 클래스 라벨·표기. 정규화 후 MIN_TERM_LENGTH자 미만은 오탐이 많아 뺀다."""
    body: Mapping[str, Any] = proposal.edited or proposal.draft or {}
    forms: list[str] = []
    for cls in body.get("classes") or ():
        forms += [cls.get("label_ko"), cls.get("label_en"), *(cls.get("terms") or ())]
    return [f for f in forms if isinstance(f, str) and len(normalize_term(f)) >= MIN_TERM_LENGTH]


def covers(proposal: ProposalRecord, texts: Iterable[str]) -> bool:
    """제안의 새 클래스 표기가 texts(이 후보의 자기 블록 텍스트) 중 하나에 있는가."""
    forms = surface_forms(proposal)
    return any(term_in_text(form, text) for text in texts for form in forms)


def own_texts(payload: Mapping[str, Any], common_block_ids: Sequence[str] | None) -> list[str]:
    """후보의 자기 블록 텍스트. 모든 후보가 함께 읽는 공통 블록은 뺀다(map_class.own_only_blocks와 같은 기준)."""
    common = set(common_block_ids or ())
    return [b["text"] for b in payload.get("blocks") or () if b["block_id"] not in common]


def judge(proposals: Iterable[ProposalRecord], *, review_id: str, doc_id: str, base_version: str,
          texts: Sequence[str]) -> Verdict:
    """이 후보(review_id)의 자동 요청을 할까. proposals는 같은 문서의 제안(다른 검토 건의 것만 본다. 최신 먼저가 좋다).
    같은 문서·같은 base_version·다른 검토 건의 제안만 고려한다."""
    others = [p for p in proposals if p.review_id != review_id and p.doc_id == doc_id and p.base_version == base_version]
    for proposal in others:
        if proposal.status in COVERING_STATUSES and covers(proposal, texts):
            return Verdict("covered", proposal)
    busy = next((p for p in others if p.status in IN_FLIGHT_STATUSES), None)
    return Verdict("defer", busy) if busy is not None else Verdict("request")


def sibling_proposals(ops: OpsRepo, store: ProposalStore, task: ReviewTaskRecord) -> list[ProposalRecord]:
    """같은 문서의 다른 검토 건의 제안(최신 먼저). 후보가 하나인 문서는 빈 목록이다."""
    ids = [t["review_id"] for t in ops.tasks_of_doc(task["doc_id"]) if t["review_id"] != task["review_id"]]
    if not ids:
        return []
    found = [p for rows in store.for_reviews(ids).values() for p in rows]
    return sorted(found, key=lambda p: (p.requested_at, p.proposal_id), reverse=True)
