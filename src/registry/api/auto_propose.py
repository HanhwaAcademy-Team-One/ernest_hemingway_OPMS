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
같은 문서의 후보가 여럿이면(CR-012, 11/09) 같은 종류의 후보가 같은 새 클래스를 따로 제안하지 않게 proposals/dedupe.py가 판단한다.
같은 문서의 다른 검토 건에 제안이 진행 중이면 미루고(제안 행을 만들지 않아 '처음 한 번'을 쓰지 않는다. 그 제안이 끝나면
Runner.subscribe_proposal이 같은 문서의 다른 후보를 다시 시도한다), 이미 있는 제안이 이 후보의 블록을 덮으면 건너뛴다.
수동 요청(A-17)은 막지 않는다. 후보가 하나인 문서는 이 판단이 아무 일도 하지 않는다.
CLI(`registry run`)에는 실행기가 없어 자동 요청이 없다(서버에서만).
"""

from __future__ import annotations

import logging
import threading

from registry.api.deps import ApiServices
from registry.api.runner import Job, QueueClosed, QueueFull
from registry.api.views import PayloadOutdated, check_payload_version, proposal_key_of
from registry.context import require
from registry.ids import new_ulid
from registry.proposals import dedupe, followup

log = logging.getLogger(__name__)

# 판단(같은 문서의 진행 중·덮는 제안 읽기)과 요청(행 만들기)을 하나로 묶는다. 작업 스레드 둘이 같은 문서의 후보를 동시에
# 보면 둘 다 '진행 중인 제안 없음'으로 읽고 함께 요청하는 틈이 생긴다(같은 프로세스 안. 실행기가 프로세스마다 하나다)
_REQUEST_LOCK = threading.Lock()


def request_auto_proposal(svc: ApiServices, review_id: str) -> str | None:
    """조건이 맞으면 제안 행을 만들고 propose 작업을 넣는다. 새로 넣은 proposal_id, 넣지 않았으면 None."""
    if not svc.settings.ontology_proposal.auto_request:
        return None
    with _REQUEST_LOCK:
        return _request(svc, review_id)


def _request(svc: ApiServices, review_id: str) -> str | None:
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
    verdict = dedupe.judge(dedupe.sibling_proposals(ops, store, task), review_id=review_id, doc_id=task["doc_id"],
                           base_version=base_version, texts=dedupe.own_texts(payload, task["common_block_ids"]))
    if verdict.action != "request":
        level = logging.DEBUG if verdict.action == "defer" else logging.INFO  # 미룸은 제안 하나가 끝날 때마다 다시 보이므로 낮춘다
        log.log(level, "온톨로지 제안 자동 요청을 %s: 검토 %s, 같은 문서의 제안 %s",
                "미룬다(진행 중)" if verdict.action == "defer" else "건너뛴다(이미 덮임)", review_id,
                verdict.by.proposal_id if verdict.by else None)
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


def retry_siblings(svc: ApiServices, review_id: str) -> str | None:
    """제안 작업이 끝났다: 같은 문서에서 미뤄 둔(검토 대기이고 제안이 아직 없는) 후보를 다시 시도한다. 요청이 하나 들어가면
    멈춘다(나머지는 그 제안이 끝나면 다시 미룸 판단을 받는다). 새로 넣은 proposal_id, 없으면 None. 후보가 하나인 문서는 아무것도 하지 않는다."""
    ops = require(svc.ctx.ops, "ops")
    task = ops.get_review_task(review_id)
    if task is None:
        return None
    waiting = [t["review_id"] for t in ops.tasks_of_doc(task["doc_id"])
               if t["review_id"] != review_id and t["status"] == "in_review"]
    for rid, found in svc.proposals.store.for_reviews(waiting).items():
        if not found and (proposal_id := request_auto_proposal(svc, rid)) is not None:
            return proposal_id
    return None


def install(svc: ApiServices) -> None:
    """실행기에 자동 요청을 건다(앱 수명 주기와 테스트가 부른다). 설정이 거짓이면 걸지 않는다."""
    if not svc.settings.ontology_proposal.auto_request:
        return

    def on_review(review_id: str) -> None:  # 예외는 실행기(Runner._after)가 로그로 남긴다
        request_auto_proposal(svc, review_id)

    def on_proposal_end(review_id: str) -> None:
        retry_siblings(svc, review_id)

    svc.runner.subscribe_review(on_review)
    svc.runner.subscribe_proposal(on_proposal_end)
