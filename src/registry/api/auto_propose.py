"""온톨로지 제안 자동 요청(KAN-88, CR-003 E2 개정). 생성까지만 자동이고 반영(apply·sync)은 관리자가 CLI로 한다.

파이프라인 작업이 검토 대기로 끝나면(Runner.subscribe_review) A-17과 같은 경로로 제안 행을 만들고 propose 작업을 넣는다.
판단은 하지 않는다. 할지는 followup.auto_request_allowed(A-17의 request_state + '이 검토 건의 제안이 하나도 없음')가 정하고,
키는 A-17과 같은 views.proposal_key_of다. 그래서 자동으로 만든 행과 버튼이 만든 행은 같은 키·같은 상태 전이를 탄다.
- 검토 건마다 처음 한 번이다. 실패한 제안(failed·invalid)과 다음 라운드는 검토자가 버튼(A-17)으로 다시 요청한다
- 자동 시도가 실패하면 화면·목록 배지·관리자 웹 목록은 제안이 없는 것처럼 보이고 버튼이 켜져 있다(followup.visible).
  검토자가 요청하지 않은 실패를 보이지 않기 위해서다. 행은 그대로 남아 CLI `ontology proposal list`로 볼 수 있다
- 대기열이 가득 찼거나 닫혔으면 넣지 않고 로그만 남긴다(아무것도 쓰지 않는다. 버튼은 그대로 켜져 있다)
- 옛 계약 버전의 payload면 넣지 않는다(A-17이 409 PAYLOAD_OUTDATED로 막는 건이다)
- 그사이 버튼이 먼저 만들었으면 store.request가 기존 행을 돌려주고 제출하지 않는다
requested_by는 followup.AUTO_REQUESTER다. settings.ontology_proposal.auto_request가 거짓이면 아무것도 하지 않는다.
CLI(`registry run`)에는 실행기가 없어 자동 요청이 없다(서버에서만).
"""

from __future__ import annotations

import logging

from registry.api.deps import ApiServices
from registry.api.runner import Job, QueueClosed, QueueFull
from registry.api.views import PayloadOutdated, check_payload_version, proposal_key_of
from registry.context import require
from registry.ids import new_ulid
from registry.proposals import followup

log = logging.getLogger(__name__)


def request_auto_proposal(svc: ApiServices, review_id: str) -> str | None:
    """조건이 맞으면 제안 행을 만들고 propose 작업을 넣는다. 새로 넣은 proposal_id, 넣지 않았으면 None."""
    if not svc.settings.ontology_proposal.auto_request:
        return None
    ops = require(svc.ctx.ops, "ops")
    task = ops.get_review_task(review_id)
    payload = ops.current_payload(review_id)
    if task is None or payload is None:
        return None
    try:
        check_payload_version(task, payload)
    except PayloadOutdated:
        return None
    review_round = int(payload["review_round"])
    store = svc.proposals.store
    base_version, prompt_version, key = proposal_key_of(svc.ctx, review_id, review_round, svc.proposal_prompt_version)
    if not followup.auto_request_allowed(task, payload, store.for_review(review_id), key):
        return None
    try:
        with svc.runner.slot() as submit:
            record, created = store.request(
                proposal_id=new_ulid(), proposal_key=key, review_id=review_id, doc_id=task["doc_id"],
                review_round=review_round, base_version=base_version, prompt_version=prompt_version,
                requested_by=followup.AUTO_REQUESTER)
            if created:
                submit(Job(review_id, "propose", proposal_id=record.proposal_id))
    except (QueueFull, QueueClosed) as exc:
        log.warning("제안 자동 요청을 넣지 못했다(대기열 %s, 검토자가 버튼으로 요청할 수 있다): 검토 %s",
                    type(exc).__name__, review_id)
        return None
    if not created:
        return None
    log.info("온톨로지 제안을 자동으로 요청했다: %s 검토 %s", record.proposal_id, review_id)
    return record.proposal_id


def install(svc: ApiServices) -> None:
    """실행기에 자동 요청을 건다(앱 수명 주기와 테스트가 부른다). 설정이 거짓이면 걸지 않는다."""
    if not svc.settings.ontology_proposal.auto_request:
        return

    def on_review(review_id: str) -> None:  # 예외는 실행기(Runner._after)가 로그로 남긴다
        request_auto_proposal(svc, review_id)

    svc.runner.subscribe_review(on_review)
