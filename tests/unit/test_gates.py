"""기다리지 않는 동시 처리 게이트(CR-006 H36·H45). 자리를 미리 잡은 상태로 부른다(스레드 타이밍에 기대지 않는다)."""

from __future__ import annotations

import pytest

from registry.api.gates import ConcurrencyGate, GateBusy


def test_gate_refuses_without_waiting_when_full() -> None:
    gate = ConcurrencyGate(2)
    first, second = gate.try_enter(), gate.try_enter()
    with pytest.raises(GateBusy) as exc:
        gate.try_enter()
    assert exc.value.max_concurrent == 2
    first()
    third = gate.try_enter()  # 놓은 자리를 다시 쓴다
    second()
    third()
    assert [gate.try_enter() for _ in range(2)]


def test_release_is_idempotent() -> None:
    gate = ConcurrencyGate(1)
    release = gate.try_enter()
    release()
    release()  # 두 번 놓아도 자리가 늘지 않는다(BoundedSemaphore가 넘치지 않는다)
    held = gate.try_enter()
    with pytest.raises(GateBusy):
        gate.try_enter()
    held()


def test_gate_needs_a_positive_size() -> None:
    with pytest.raises(ValueError):
        ConcurrencyGate(0)
