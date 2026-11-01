"""제안 관계 그래프의 접점(CR-010 4.6절, C10-0). 구현은 C10-1(proposals/graph.py·graph_service.py), 조립·라우트는 C10-2.

- BuiltGraph: 그래프 빌더의 결과. 제안 상태에 기대지 않는다(G1). 판단 상태(ProposalDecisionState)는 API가 요청마다 붙인다
- ProposalNotReady: 본문이 없는 제안(queued·running·failed) → 409 PROPOSAL_NOT_READY
- ProposalBodyInvalid: 저장된 본문을 정규형 ProposalDraft로 읽지 못함 → 409 PROPOSAL_BODY_INVALID(B3-FIX-A R1. 그 밖의
  pydantic ValidationError는 코드·계약 결함이라 500으로 둔다)
- GraphBusy: 계산 슬롯을 시한 안에 얻지 못함 → 503 ONTOLOGY_BUSY(Retry-After = wait_seconds)
- ProposalGraphBuilder: C10-2(API·데모)가 의존하는 Protocol. C10-2는 가짜 구현으로 시험하고, 실제 연결은 C10-1 머지 뒤
  context.py 한 곳이다
neo4j·sqlalchemy·ontology.loader를 import하지 않는다(G15).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from registry.contracts import (
    GraphEdgeView, GraphFinding, GraphNodeView, OntologyChangeView, ProposalGraphBasis,
)
from registry.proposals.records import ProposalRecord


@dataclass(frozen=True)
class BuiltGraph:
    """build_graph의 결과(G1). 같은 (content_digest, basis.hash)면 같은 값이다(LRU 키, G14)."""

    content_digest: str
    basis: ProposalGraphBasis
    nodes: tuple[GraphNodeView, ...]
    edges: tuple[GraphEdgeView, ...]
    truncated: bool
    findings: tuple[GraphFinding, ...]
    changes: tuple[OntologyChangeView, ...]
    total_changes: int
    changes_truncated: bool


class ProposalNotReady(Exception):
    """제안에 본문(edited·draft)이 없다. 409 PROPOSAL_NOT_READY."""

    def __init__(self, proposal_id: str, status: str) -> None:
        self.proposal_id = proposal_id
        self.status = status
        super().__init__(f"그래프를 그릴 본문이 없다: {proposal_id} ({status})")


class ProposalBodyInvalid(ValueError):
    """저장된 본문(edited·draft)이 정규형 ProposalDraft가 아니다(요청이 아니라 저장된 데이터의 문제). 409
    PROPOSAL_BODY_INVALID. errors는 검증 오류 수이고 원문은 __cause__(로그에만)다."""

    def __init__(self, proposal_id: str, errors: int) -> None:
        self.proposal_id = proposal_id
        self.errors = errors
        super().__init__(f"저장된 제안 본문이 정규형이 아니다: {proposal_id} (오류 {errors}개)")


class GraphBusy(Exception):
    """그래프 계산 차례를 graph_wait_seconds 안에 얻지 못했다. 503 ONTOLOGY_BUSY, Retry-After는 wait_seconds(올림)."""

    def __init__(self, wait_seconds: float) -> None:
        self.wait_seconds = wait_seconds
        super().__init__(f"그래프 계산 대기 시한 {wait_seconds}초를 넘었다")


class ProposalGraphBuilder(Protocol):
    """제안 관계 그래프(A-34)와 accept 판정(A-35)의 기준. 구현은 C10-1의 ProposalGraphService."""

    def build(self, record: ProposalRecord) -> BuiltGraph:
        """현재 버전 기준. 카탈로그·Neo4j 예외(SnapshotBusy·SnapshotUnreadable·OntologyVersionNotFound·
        UNAVAILABLE_ERRORS)는 그대로 올리고 X3(api/ontology_errors.py)이 바꾼다. 현재 버전의 카탈로그 메타·스냅샷이 없으면
        (VersionNotFound) OntologyVersionNotFound로 바꿔 올린다(409 ONTOLOGY_NOT_SYNCED, B3-FIX-A S4).
        본문이 없으면 ProposalNotReady, 저장된 본문이 정규형이 아니면 ProposalBodyInvalid, 계산 차례를 못 얻으면 GraphBusy."""
        ...

    def last_basis_version(self) -> str | None:
        """이 프로세스가 마지막으로 계산하거나 캐시에서 돌려준 그래프의 기준 버전(메모리 값, G14). 없으면 None.
        decline의 basis_version 기록용이고 Neo4j를 부르지 않는다(4.7절 5, 25 v2 S2)."""
        ...
