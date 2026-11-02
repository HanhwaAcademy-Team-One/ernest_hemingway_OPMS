"""sync 뒤 제안 상태 표시(CR-003 4.5절, E40). 현재 스냅샷의 코드로 approved → applied, 겹치는 나머지 → superseded.

부르는 곳은 둘뿐이다. `registry ontology sync` CLI가 sync에 성공한 직후(--allow-dirty면 부르지 않는다)와 단독 명령
`registry ontology proposal mark-synced`. loader.sync 안에 두지 않는다(eval prepare·Studio도 loader.sync를 부른다).
reconcile 검사 9(service.reconcile)는 approved → applied 판정(applied_candidates)과 충돌 판정(approved_conflicts)을 같이 쓴다.

'겹침'은 체계를 뺀 코드로 따진다(diff.owned_codes. 제안 검사 not_additive가 체계 재사용을 막지 않는 것과 같은 정의).
0. 충돌: new_codes가 서로 겹치는 approved가 둘 이상이면 그 제안들은 자동으로 표시하지 않는다(applied·superseded 모두).
   어느 것이 반영됐는지 사람이 git 기록으로 판단하고, reconcile 검사 9가 '충돌'로 보고한다(U7 R2a)
1. 현재 스냅샷의 코드 집합 C와 버전 V
2. 충돌이 아닌 approved이고 new_codes ⊆ C → applied(applied_version=V)
3. 상태가 draft·invalid·accepted·declined·approved(충돌 제외)이고 new_codes ∩ C ≠ ∅인 나머지 → superseded. superseded_by는 같은 코드를 V로
   반영한 제안(applied, applied_version == V) 중 proposal_id가 가장 작은 것이고, 없으면 null
4. 조건부 전이라 다시 돌려도 결과가 같다. decided_by는 쓰지 않는다(처리한 사람은 approve·reject만 남긴다).
   읽은 뒤 상태가 바뀌어 전이에 진 행(웹 판단과 겹침)은 '건너뜀'으로 보고하고 다음 실행에서 처리한다(CR-010 J11)
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import codes_of, owned_codes
from registry.ops_commands import RECONCILE
from registry.proposals.records import ProposalRecord, ProposalStatus, ProposalStore

APPROVED: ProposalStatus = "approved"
APPLIED: ProposalStatus = "applied"
SUPERSEDED: ProposalStatus = "superseded"
# 전이 표의 → superseded. accepted·declined(웹 판단, CR-010 J2)도 같은 코드가 반영되면 superseded다
SUPERSEDABLE: frozenset[ProposalStatus] = frozenset({"draft", "invalid", "accepted", "declined", "approved"})


@dataclass(frozen=True)
class SyncedReport:
    version: str
    applied: list[str] = field(default_factory=list)  # 이번에 applied로 바꾼 proposal_id
    superseded: list[tuple[str, str | None]] = field(default_factory=list)  # (proposal_id, superseded_by)
    conflicts: list[str] = field(default_factory=list)  # 코드가 겹치는 approved라 표시하지 않은 proposal_id(U7 R2a)
    # 읽은 뒤 상태가 바뀌어(웹 판단 등) 조건부 전이에 진 proposal_id. 다음 실행에서 처리한다(CR-010 J11, db 사소 4)
    skipped: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [f"제안 표시(온톨로지 {self.version}): applied {len(self.applied)}건, superseded {len(self.superseded)}건"]
        out += [f"  applied {pid}" for pid in self.applied]
        out += [f"  superseded {pid} (반영한 제안 {by or '-'})" for pid, by in self.superseded]
        if self.conflicts:
            out.append(f"  코드가 겹치는 approved {len(self.conflicts)}건은 표시하지 않았다({', '.join(self.conflicts)}). "
                       f"`{RECONCILE}`의 검사 9가 충돌로 보고한다. 어느 제안이 반영됐는지 git 기록으로 확인한다")
        if self.skipped:
            out.append(f"  건너뜀 {len(self.skipped)}건(표시하는 사이 상태가 바뀌었다. 다시 실행하면 처리한다): "
                       f"{', '.join(self.skipped)}")
        return out


def current_codes(current: CompiledOntology) -> frozenset[str]:
    """현재 스냅샷의 코드("Class:HexNut" 형식, ProposalRecord.new_codes와 같다)."""
    return frozenset(codes_of(current).targets())


def _overlap(a: ProposalRecord, b: ProposalRecord) -> bool:
    """다른 제안이고 체계를 뺀 새 코드가 겹친다."""
    return a.proposal_id != b.proposal_id and bool(owned_codes(a.new_codes) & owned_codes(b.new_codes))


def approved_conflicts(records: Iterable[ProposalRecord]) -> list[ProposalRecord]:
    """approved 중 new_codes가 다른 approved와 겹치는 제안(proposal_id순). 자동 표시에서 뺀다(U7 R2a)."""
    approved = [r for r in records if r.status == APPROVED and r.new_codes]
    return sorted((r for r in approved if any(_overlap(o, r) for o in approved)), key=lambda r: r.proposal_id)


def applied_candidates(records: Iterable[ProposalRecord], codes: frozenset[str]) -> list[ProposalRecord]:
    """approved이고 새 코드가 모두 현재 스냅샷에 있는 제안(applied로 바꿀 것). 새 코드가 없는 행과 충돌(approved_conflicts)은
    대상이 아니다."""
    rows = list(records)
    conflicted = {r.proposal_id for r in approved_conflicts(rows)}
    return [r for r in rows if r.status == APPROVED and r.new_codes and set(r.new_codes) <= codes
            and r.proposal_id not in conflicted]


def _superseded_by(record: ProposalRecord, applied: list[ProposalRecord]) -> str | None:
    overlap = [a.proposal_id for a in applied if _overlap(a, record)]
    return min(overlap) if overlap else None


def mark_synced(store: ProposalStore, current: CompiledOntology) -> SyncedReport:
    """current는 sync가 방금 반영한 현재 스냅샷(Neo4j 현재 버전)."""
    codes = current_codes(current)
    approved = store.list({APPROVED})
    conflicted = {r.proposal_id for r in approved_conflicts(approved)}
    report = SyncedReport(version=current.version, conflicts=sorted(conflicted))
    for record in applied_candidates(approved, codes):
        if store.transition(record.proposal_id, from_={APPROVED}, to=APPLIED, applied_version=current.version):
            report.applied.append(record.proposal_id)
    applied_here = [r for r in store.list({APPLIED}) if r.applied_version == current.version]
    for record in sorted(store.list(set(SUPERSEDABLE)), key=lambda r: r.proposal_id):
        if not owned_codes(record.new_codes) & codes or record.proposal_id in conflicted:
            continue
        by = _superseded_by(record, applied_here)
        if store.transition(record.proposal_id, from_={record.status}, to=SUPERSEDED, superseded_by=by):
            report.superseded.append((record.proposal_id, by))
        else:
            report.skipped.append(record.proposal_id)
    return report
