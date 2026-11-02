"""회수 판정 순수 함수(CR-009 G24 ⑥·G25 ②④): job_recovery.next_state·plan의 표 전부.
실행기에서의 표본(첫 시도의 stage_review가 in_review를 쓴 뒤 죽은 start 등)은 tests/unit/test_runner_durable.py."""

from __future__ import annotations

from typing import get_args

import pytest

from registry.job_recovery import RecoveryFacts, next_state, plan
from registry.jobs import PIPELINE_KINDS, RESUME_KINDS, JobKind

RESUME = sorted(RESUME_KINDS)


def test_kinds_are_covered() -> None:
    assert set(get_args(JobKind)) == {*PIPELINE_KINDS, "propose"}
    assert RESUME_KINDS == {"apply", "approve", "reject", "class", "recheck"}


@pytest.mark.parametrize(("has_thread", "expected"), [(False, "start"), (True, "retry")])
def test_start(has_thread: bool, expected: str) -> None:
    assert plan("start", RecoveryFacts(has_thread=has_thread)) == expected


@pytest.mark.parametrize("kind", ["start", "retry"])
@pytest.mark.parametrize("paused", [0, 1, 3])
def test_start_and_retry_already_paused_for_review_settle(kind: JobKind, paused: int) -> None:
    """B3-FIX-B(CR-009 마무리 db D1·25 D1): 그래프가 이미 review interrupt에서 멈췄으면 다시 돌릴 것이 없다(settle). 진입하지 않고
    빠진 기록(그 라운드 payload·결과 필드)만 체크포인트에서 채운다. 다시 돌리면(retry) 그 사이 다른 쪽이 잡은 processing을 가져간다."""
    assert plan(kind, RecoveryFacts(has_thread=True, paused_round=paused)) == "settle"
    assert plan(kind, RecoveryFacts(has_thread=True, paused_round=paused, job_round=paused)) == "settle"


@pytest.mark.parametrize("kind", RESUME)
@pytest.mark.parametrize(("paused", "job_round", "expected"), [
    (1, 1, "resume"),     # 아직 그 라운드의 interrupt에서 멈춰 있다: 저장된 재개 값으로 다시 재개
    (2, 1, "retry"),      # 이미 소비하고 다음 라운드에서 멈췄다
    (None, 1, "retry"),   # 소비하고 진행 중에 죽었다
    (1, None, "retry"),   # 재개 라운드를 모른다(재개하지 않는다)
])
def test_resume_kinds(kind: JobKind, paused: int | None, job_round: int | None, expected: str) -> None:
    assert plan(kind, RecoveryFacts(has_thread=True, paused_round=paused, job_round=job_round)) == expected


@pytest.mark.parametrize("facts", [RecoveryFacts(has_thread=False), RecoveryFacts(has_thread=True)])
def test_retry_without_a_paused_graph_retries(facts: RecoveryFacts) -> None:
    assert plan("retry", facts) == "retry"


@pytest.mark.parametrize("facts", [RecoveryFacts(has_thread=False), RecoveryFacts(has_thread=True, paused_round=1)])
def test_propose(facts: RecoveryFacts) -> None:
    assert plan("propose", facts) == "fail_proposal"


def test_unknown_kind_is_refused() -> None:
    with pytest.raises(ValueError):
        plan("nope", RecoveryFacts(has_thread=True))  # type: ignore[arg-type]


@pytest.mark.parametrize(("attempts", "cap", "state"), [(0, 3, "queued"), (2, 3, "queued"), (3, 3, "failed"),
                                                         (9, 3, "failed")])
def test_next_state(attempts: int, cap: int, state: str) -> None:
    assert next_state(attempts, cap) == state


def test_next_state_refuses_a_zero_cap() -> None:
    with pytest.raises(ValueError):
        next_state(1, 0)
