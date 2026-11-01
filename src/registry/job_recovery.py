"""영속 작업 큐의 회수·포기 판정(CR-009 G24 ⑥·G25 ②④). 순수 함수만 둔다(운영 DB·그래프를 읽지 않는다).

- next_state: 회수(다른 인스턴스의 만료 running)와 포기(LeaseLost 뒤 done(abandoned=True))가 같은 표를 쓴다.
  꺼낸 횟수(attempts)가 상한(job.max_attempts) 안이면 queued로 돌려 다시 꺼내고, 상한이면 failed다
- plan: 다시 꺼낸 작업(attempt ≥ 2)을 어떻게 돌릴지. 사실(RecoveryFacts)은 실행기가 체크포인트·운영 DB에서 모아 넘긴다
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from registry.jobs import RESUME_KINDS, JobKind

NextState = Literal["queued", "failed"]
# start: 처음처럼 시작 / retry: 같은 thread를 입력 없이 잇기 / resume: 저장된 재개 값으로 다시 재개 /
# fail_proposal: 제안을 다시 돌리지 않고 failed(server_restarted)로(사용자가 다시 요청한다)
Plan = Literal["start", "retry", "resume", "fail_proposal"]


def next_state(attempts: int, max_attempts: int) -> NextState:
    """회수·포기 뒤의 작업 행 상태. attempts는 지금까지 꺼낸 횟수(펜스 토큰)다."""
    if max_attempts < 1:
        raise ValueError(f"max_attempts는 1 이상이다: {max_attempts}")
    return "queued" if attempts < max_attempts else "failed"


@dataclass(frozen=True)
class RecoveryFacts:
    """다시 꺼낸 작업을 정하는 사실. has_thread: 체크포인터에 그 thread가 있다.
    paused_round: 그래프가 review interrupt에서 멈춰 결정을 기다리는 라운드(멈추지 않았으면 None).
    job_round: 재개 작업의 라운드(api_action.review_round. 재개가 아니면 None)."""

    has_thread: bool
    paused_round: int | None = None
    job_round: int | None = None


def plan(kind: JobKind, facts: RecoveryFacts) -> Plan:
    """G25 ④의 표.
    - start: thread가 있으면 retry(그래프가 이미 시작됐다), 없으면 start
    - 재개(apply·approve·reject·class·recheck): 그래프가 아직 그 라운드의 interrupt에서 멈춰 있으면 resume(재개 값을 아직
      소비하지 않았다), 아니면 retry(이미 소비했다. 같은 thread를 입력 없이 잇는다)
    - retry: retry
    - propose: fail_proposal"""
    if kind == "propose":
        return "fail_proposal"
    if kind == "start":
        return "retry" if facts.has_thread else "start"
    if kind in RESUME_KINDS:
        waiting = facts.paused_round is not None and facts.paused_round == facts.job_round
        return "resume" if waiting else "retry"
    if kind == "retry":
        return "retry"
    raise ValueError(f"회수 판정이 없는 작업 종류: {kind!r}")
