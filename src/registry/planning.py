"""문서 계획 실행과 분할 확인(CR-012 3.4·4.3절). service.py가 가져다 쓰고 같은 이름으로 다시 내보낸다.

- plan_document: 후보 번호가 없는 검토 건의 문서를 계획한다(그래프 밖, 파일을 읽는다). 확정된 계획이 있으면 그것을, 확인 대기면
  PlanPending을, 계획이 없으면 파싱 → layout → split.propose 해서 확인이 필요 없으면 single을 확정 기록하고 필요하면 분할안만 기록한다
  (애매함 없는 분할안, 그리고 애매해도 규칙의 추천을 따를 수 있는 분할안은 이어서 자동으로 확정한다, 사용자 결정 11/09)
- confirm_split: 분할안에 사람의 결정을 적용해 계획을 확정하고 형제 검토 건(uploaded)을 만든다(운영 DB만 읽고 쓴다. 그래프·
  체크포인터·파일을 읽지 않아 API 요청 스레드에서 불러도 된다)
- planned_input: 확정된 계획의 후보 열·계획 버전·협력사 품번 보류로 그래프 입력을 만든다(single이면 입력 그대로, M8·M9)

규칙(어디서 나누고 무엇을 확인받는가)은 registry.split의 순수 함수에 있고, 이 모듈은 저장과 순서(fence, 조건부 기록)만 맡는다.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from registry.context import RegistryContext, require
from registry.ids import new_ulid
from registry.ontology.compiled import CompiledOntology
from registry.parsing.base import DocLayoutSource
from registry.split import (
    AutoDecision, CandidatePlan, DocPlan, SplitDecision, SplitMethod, SplitProposal, auto_decision, decide, needs_confirmation, propose,
)
from registry.stores.doc_plan import (
    AWAITING_FIRST_STATUS, FIRST_CANDIDATE_NO, PLAN_CONFIRMED, PLAN_PROPOSED, PLAN_SINGLE, CandidateColumns, DocPlanRecord, SiblingTask,
)
from registry.stores.ops_repo import OpsRepo, ReviewTaskRecord, SourceDocRecord
from registry.tracing import thread_location

log = logging.getLogger(__name__)

# 분할을 자동 확정할 때 결정 기록(plan_decided_by, 결정 reviewer)에 남기는 이름. 판단 규칙이 바뀌면 버전을 올린다.
# 서버 상수라 입력 Reviewer 검사 대상이 아니고 contracts.REVIEWER_MAX_LEN·plan_decided_by(200자) 안이다.
AUTO_SPLIT_REVIEWER = "auto-split v1"  # 애매함 없는 분할
AUTO_SPLIT_AMBIGUOUS_REVIEWER = "auto-split v1 (애매함 자동 해소)"  # 애매했지만 규칙의 추천대로 넘긴 분할(기록에서 구분한다)

# 펜스(CR-009 G42): 영속 작업 큐의 임대를 아직 쥐었는지 확인한다(아니면 LeaseLost). 계획 기록 바로 앞에서 부른다
Fence = Callable[[], None]


@dataclass(frozen=True)
class PlanPending:
    """분할 확인 대기: 그래프를 돌리지 않는다. recorded는 이 호출이 분할안을 기록하고 후보 1을 uploaded로 돌려놓았다는 뜻이다
    (false면 이미 있던 분할안을 읽은 것이라 후보 1의 상태는 부르는 쪽이 정한다)."""

    doc_id: str
    recorded: bool = False
    auto_confirmed: bool = False  # 이 호출이 분할안을 사람 대신 확정했다(후보 검토 건이 uploaded로 생겼다, 11/09)


class SplitNotPending(RuntimeError):
    """분할 확인을 받을 수 없다: 확인 대기가 아니거나(이미 확인됨·분할안 없음) 후보 1이 uploaded가 아니다(처리 중)."""

    def __init__(self, doc_id: str) -> None:
        super().__init__(f"문서 {doc_id}은(는) 지금 분할 확인을 받을 수 있는 상태가 아닙니다")
        self.doc_id = doc_id


def _no_fence() -> None:
    """펜스가 없는 실행(CLI·평가·테스트, 메모리 큐)."""


def source_path_of(ctx: RegistryContext, doc: SourceDocRecord) -> str:
    """읽을 원본의 로컬 경로(H12). storage_key가 있으면 보관소의 local_path, 없으면(평가·이전 전 행) 행의 path."""
    if doc["storage_key"]:
        return str(require(ctx.sources, "sources").local_path(doc["storage_key"]))
    return doc["path"]


# ---------------------------------------------------------------- 계획 실행


def plan_document(ctx: RegistryContext, task: ReviewTaskRecord, fence: Fence | None = None) -> DocPlan | PlanPending:
    """후보 번호가 없는 검토 건의 문서를 계획한다(M2, v1.4). _drive의 실패 기록 범위 안에서 부른다(파싱 실패·후보 상한 초과는
    예외로 올라가 그 검토 건이 failed가 되고 형제는 생기지 않는다).

    - 확정 계획이 있으면(plan_status == confirmed) 그것을 돌려준다(확인 뒤 후보 1의 시작, 회수된 작업, 다시 처리)
    - 확인 대기면(proposed) PlanPending(아무것도 쓰지 않는다. 시작 진입이 먼저 막으므로 정상 경로에서는 오지 않는다)
    - 계획이 없으면 분할안을 만든다. 확인이 필요하면 fence() → record_proposal(분할안 기록 + 후보 1 processing → uploaded) →
      PlanPending. split.auto_decision이 결정을 내는 분할안(애매함 없음, 또는 애매하지만 규칙의 추천을 따른다, 11/09)이면
      이어서 사람이 누르는 것과 같은 확정까지 한다(PlanPending.auto_confirmed). 확인이 필요 없으면 fence() → record_plan(single, 확정) →
      DocPlan. 기록은 모두 plan_status가 비었을 때만 쓰는 조건부 갱신이라, 진 쪽은 먼저 기록된 계획을 읽는다"""
    ops = require(ctx.ops, "ops")
    doc = _doc_of(ops, task)
    recorded = _recorded(ops, doc)
    if recorded is not None:
        return recorded
    proposal = _propose(ctx, doc)
    (fence or _no_fence)()  # 기록 바로 앞(G42). 임대를 잃은 작업자는 계획을 쓰지 않는다
    if needs_confirmation(proposal):
        if ops.record_proposal(doc["doc_id"], task["review_id"], proposal.to_dict()):
            if (auto := auto_decision(proposal, require(ctx.settings, "settings").split)) is not None:
                return _auto_confirm(ctx, doc["doc_id"], auto, fence)
            log.info("분할 확인 대기: %s 권고 %s, 이유 %s", doc["doc_id"], proposal.recommended, proposal.reasons)
            return PlanPending(doc["doc_id"], recorded=True)
    else:
        plan = decide(proposal, SplitDecision(action="no_split"))  # 확실히 하나: 문서 전체가 후보 1개
        if ops.record_plan(doc["doc_id"], task["review_id"], _record_of(plan), []):
            return plan
    recorded = _recorded(ops, _doc_of(ops, task))  # 졌다: 다른 쪽이 먼저 기록한 계획
    if recorded is None:
        raise RuntimeError(f"문서 {doc['doc_id']}의 계획을 기록하지 못했다(후보 1 {task['review_id']}의 상태가 바뀌었다)")
    return recorded


def _auto_confirm(ctx: RegistryContext, doc_id: str, auto: AutoDecision, fence: Fence | None) -> PlanPending:
    """방금 기록한 분할안을 사람 확인 없이 확정한다(사용자 결정 11/09, split.auto_decision). 사람이 누르는 것과 같은 confirm_split을
    부르므로 조건부 기록(진 쪽은 아무것도 쓰지 않는다)과 결정 기록이 같다. 결정자는 애매함 없는 분할이면 AUTO_SPLIT_REVIEWER,
    애매했지만 규칙의 추천대로 넘겼으면 AUTO_SPLIT_AMBIGUOUS_REVIEWER다. 나누지 않는 결정이면 문서 전체가 후보 1개인 single 계획이 된다.
    분할안 기록(record_proposal)과 이 확정은 두 번의 쓰기라 사이에서 죽거나 임대를 잃으면 문서는 proposed로 남아 사람이 확인한다
    (후보 1은 이미 uploaded이고 형제는 아직 없다). 그 사이 사람이 먼저 확인했으면(SplitNotPending) 그 계획을 그대로 둔다.
    어느 쪽이든 이 작업은 그래프를 돌리지 않고 끝난다: 후보 1과 형제를 자동 시작이 후보 번호 순으로 이어 처리한다."""
    (fence or _no_fence)()  # 두 번째 기록 앞(G42)
    decided_by = AUTO_SPLIT_AMBIGUOUS_REVIEWER if auto.resolved_ambiguity else AUTO_SPLIT_REVIEWER
    try:
        plan = confirm_split(ctx, doc_id, auto.decision, decided_by=decided_by)
    except SplitNotPending:
        log.info("분할 자동 확정을 건너뜀(그사이 다른 쪽이 확인했다): %s", doc_id)
        return PlanPending(doc_id, recorded=True)
    log.info("분할 자동 확정: %s %s 후보 %d개%s", doc_id, plan.method, len(plan.candidates),
             " (애매함 자동 해소)" if auto.resolved_ambiguity else "")
    return PlanPending(doc_id, recorded=True, auto_confirmed=True)


def _doc_of(ops: OpsRepo, task: ReviewTaskRecord) -> SourceDocRecord:
    doc = ops.get_source_doc(task["doc_id"])
    if doc is None:
        raise LookupError(f"검토 건 {task['review_id']}의 문서 {task['doc_id']}가 운영 DB에 없다")
    return doc


def _recorded(ops: OpsRepo, doc: SourceDocRecord) -> DocPlan | PlanPending | None:
    """이미 기록된 계획. 계획 전이면 None."""
    if doc["plan_status"] == PLAN_PROPOSED:
        return PlanPending(doc["doc_id"])
    if doc["plan_status"] != PLAN_CONFIRMED:
        return None
    candidates = [CandidatePlan(candidate_no=t["candidate_no"] or FIRST_CANDIDATE_NO,
                                block_ids=list(t["candidate_block_ids"] or []),
                                common_block_ids=list(t["common_block_ids"] or []), label=t["candidate_label"] or "")
                  for t in ops.tasks_of_doc(doc["doc_id"])]
    return DocPlan(method=cast(SplitMethod, doc["plan_method"]), version=doc["plan_version"] or "", candidates=candidates,
                   signals=dict(doc["plan_signals"] or {}))


def _propose(ctx: RegistryContext, doc: SourceDocRecord) -> SplitProposal:
    """원본을 layout으로 읽어 현재 온톨로지 버전의 스냅샷으로 분할안을 만든다(M5: 이 버전이 계획 버전이 된다)."""
    parsers = require(ctx.parsers, "parsers")
    if not isinstance(parsers, DocLayoutSource):
        raise TypeError(f"문서 파서가 layout을 지원하지 않는다: {type(parsers).__name__}")
    ontology = require(ctx.ontology, "ontology")
    version = ontology.current_version()
    snapshot = ontology.load(version)
    if not isinstance(snapshot, CompiledOntology):
        raise TypeError(f"분할은 컴파일된 스냅샷이 필요하다: {type(snapshot).__name__}")
    layout = parsers.layout(Path(source_path_of(ctx, doc)))
    return propose(layout, snapshot, require(ctx.settings, "settings").split, version)


def _record_of(plan: DocPlan) -> DocPlanRecord:
    """계획 → source_doc 계획 열. 후보 1의 후보 열(first)은 single이 아닐 때만 준다(single이면 candidate_no=1만, M8).
    협력사 품번 보류(M9)는 후보가 둘 이상일 때다."""
    record: DocPlanRecord = {"plan_method": plan.method, "plan_version": plan.version, "candidate_count": len(plan.candidates),
                             "plan_signals": dict(plan.signals), "supplier_part_no_withheld": plan.method != PLAN_SINGLE}
    if plan.method != PLAN_SINGLE:
        record["first"] = _columns_of(plan.candidates[0])
    return record


def _columns_of(candidate: CandidatePlan) -> CandidateColumns:
    return {"candidate_no": candidate.candidate_no, "candidate_block_ids": list(candidate.block_ids),
            "common_block_ids": list(candidate.common_block_ids), "candidate_label": candidate.label or None}


# ---------------------------------------------------------------- 분할 확인


def confirm_split(ctx: RegistryContext, doc_id: str, decision: SplitDecision, *, decided_by: str) -> DocPlan:
    """분할안에 결정을 적용해 계획을 확정하고 형제 검토 건(uploaded)을 만든다(A-37·CLI split confirm·gold).
    운영 DB만 읽고 쓴다(그래프·체크포인터·원본 파일을 읽지 않는다). decide가 SplitTooFew·InvalidSplitDecision을 낸다.
    확인 대기가 아니거나 후보 1이 uploaded가 아니거나 조건부 기록에 졌으면 SplitNotPending(쓴 것이 없다).
    형제의 review_id(ULID)·review_no·langsmith_thread를 기록 전에 발급한다. 지면 쓰이지 않은 표시 번호에 빈칸이 생긴다(6.3절).
    저장하는 결정은 {action, use, exclude, reviewer}이고 시각은 source_doc.plan_decided_at이다."""
    ops = require(ctx.ops, "ops")
    stored = ops.doc_plan(doc_id)  # 분할안(plan_proposal)을 읽는 유일한 경로
    proposal_json = stored.get("plan_proposal") if stored else None
    if stored is None or stored["plan_status"] != PLAN_PROPOSED or not proposal_json:
        raise SplitNotPending(doc_id)
    plan = decide(SplitProposal.from_dict(proposal_json), decision)
    tasks = ops.tasks_of_doc(doc_id)
    if len(tasks) != 1 or tasks[0]["status"] != AWAITING_FIRST_STATUS:  # 확인 대기의 문서는 후보 1뿐이다
        raise SplitNotPending(doc_id)
    project = require(ctx.settings, "settings").LANGSMITH_PROJECT
    siblings: list[SiblingTask] = []
    for candidate in plan.candidates[1:]:
        review_id = new_ulid()
        siblings.append({**_columns_of(candidate), "review_id": review_id, "review_no": ops.next_display_no("rv"),
                         "langsmith_thread": thread_location(project, review_id)})
    saved = {"action": decision.action, "use": decision.use, "exclude": sorted(decision.exclude), "reviewer": decided_by}
    if not ops.confirm_plan(doc_id, tasks[0]["review_id"], _record_of(plan), siblings, decided_by=decided_by, decision=saved):
        raise SplitNotPending(doc_id)
    log.info("분할 확인: %s %s 후보 %d개, 형제 %d건", doc_id, plan.method, len(plan.candidates), len(siblings))
    return plan


# ---------------------------------------------------------------- 그래프 입력


def planned_input(ctx: RegistryContext, base: dict[str, Any]) -> dict[str, Any]:
    """기본 그래프 입력(review_id·doc_id·source_path·…)에 확정 계획을 더한다. 계획이 없거나 single이면 base 그대로다(M8).
    여러 부품 문서면 계획 버전(M5)과 이 검토 건의 후보 열을 더하고, 협력사 품번 보류(M9)면 supplier_part_no를 None으로 둔다
    (협력사 코드 supplier는 표시용으로 그대로). 읽는 곳은 계획을 기록한 운영 DB 행뿐이다."""
    ops = require(ctx.ops, "ops")
    doc = ops.get_source_doc(base["doc_id"])
    if doc is None or doc["plan_status"] != PLAN_CONFIRMED or doc["plan_method"] in (None, PLAN_SINGLE):
        return base
    task = ops.get_review_task(base["review_id"])
    if task is None or not task["candidate_block_ids"] or task["candidate_no"] is None:
        raise RuntimeError(f"문서 {doc['doc_id']}의 계획과 검토 건 {base['review_id']}의 후보 열이 맞지 않습니다")
    planned = {**base, "ontology_version": doc["plan_version"], "candidate_no": task["candidate_no"],
               "candidate_block_ids": list(task["candidate_block_ids"]), "common_block_ids": list(task["common_block_ids"] or [])}
    if doc["supplier_part_no_withheld"]:
        planned["supplier_part_no"] = None
    return planned
