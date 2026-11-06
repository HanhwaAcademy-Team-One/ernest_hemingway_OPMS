"""spec_09 등록 시나리오(CR-012 7.2절, M15). 메모리 저장소(tests/gold)와 Neo4j(tests/integration)가 같은 시나리오를 돈다.

c1을 신규로 승인해 등록한 뒤 같은 값의 c3를 신규로 승인하면 c3가 stale(duplicate_appeared)이 되고 dedupe가 c1의 품번을 confirmed로
다시 판정한다. c3를 그 품번에 연결 승인하면 registered이고, 같은 문서의 c1이 이미 그 품번을 잇고 있어 상품 저장소가 '이미 등록됨'
경로로 들어가도 c3의 active 예약이 남지 않는다. 끝나면 reconcile의 예약 검사 1~5가 어긋남 0건이다.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from registry import service
from registry.context import require
from registry.stores.registry_audit import RegistryAudit, ReservationFindings, audit_reservations
from tests.gold.conftest import MultiGoldRun

NEW_C1, REPEAT_C3 = 1, 3  # spec_09: 후보 1(신규)과 같은 값의 반복 행 후보 3


def resume(run: MultiGoldRun, candidate_no: int, action: str, **fields: Any) -> service.RunResult:
    return service.resume_run(run.graph, run.ctx, run.review_id_of(candidate_no),
                              {"action": action, "reviewer": "gold", **fields})


def state_of(run: MultiGoldRun, candidate_no: int) -> dict[str, Any]:
    return dict(run.graph.get_state({"configurable": {"thread_id": run.review_id_of(candidate_no)}}).values)


def reservations_of(audit: RegistryAudit, review_id: str) -> list[tuple[str, str, str | None]]:
    """그 검토 건의 (품번, 상태, void 사유)."""
    return [(r.part_no, r.status, r.void_reason) for r in audit.review_reservations() if r.review_id == review_id]


def reservation_findings(run: MultiGoldRun, audit: RegistryAudit) -> ReservationFindings:
    """service.reconcile의 예약 검사 1~5(audit_reservations)를 지금 저장소 상태로 돌린다."""
    settings = require(run.ctx.settings, "settings")
    return audit_reservations(audit, require(run.ctx.ops, "ops").get_review_task, settings.part_no.to_format(),
                              settings.reconcile.stale_reservation_days, datetime.now(UTC))


def run_register_scenario(run: MultiGoldRun, audit: RegistryAudit) -> None:
    """spec_09의 등록 시나리오. 분할 확인과 후보별 첫 검토를 마친 MultiGoldRun에서 시작한다."""
    c1, c3 = run.review_id_of(NEW_C1), run.review_id_of(REPEAT_C3)
    assert reservation_findings(run, audit).count == 0

    first = resume(run, NEW_C1, "approve")  # ① c1을 신규로 승인: 마스터에 새 품목이 생긴다
    assert first.status == "registered"
    p1 = state_of(run, NEW_C1)["part_no"]
    assert reservations_of(audit, c1) == [(p1, "used", None)]

    stale = resume(run, REPEAT_C3, "approve")  # ② c3도 신규로 승인: 등록 순간 c1이 마스터에 있어 stale로 검토에 돌아온다
    assert stale.status == "in_review" and stale.payload is not None
    assert "duplicate_appeared" in [i["code"] for i in stale.payload["issues"]]
    top = stale.payload["duplicates"][0]
    assert (top["part_no"], top["verdict"]) == (p1, "confirmed")  # ③ dedupe가 c1의 품번을 확정 중복으로 다시 판정
    p2 = state_of(run, REPEAT_C3)["part_no"]  # c3가 예약해 둔 새 품번
    assert p2 != p1 and reservations_of(audit, c3) == [(p2, "active", None)]

    linked = resume(run, REPEAT_C3, "approve", link_to=p1)  # ④ c3를 c1의 품번에 연결 승인(같은 문서라 '이미 등록됨' 경로, M15)
    assert linked.status == "registered" and state_of(run, REPEAT_C3)["part_no"] == p1
    assert reservations_of(audit, c3) == [(p2, "void", "linked")]  # active가 남지 않는다
    assert p2 not in {r.part_no for r in audit.review_reservations() if r.status == "active"}

    findings = reservation_findings(run, audit)  # ⑤ reconcile 예약 검사 1~5
    assert findings.count == 0, findings
    others = {n: run.graph.get_state({"configurable": {"thread_id": run.review_id_of(n)}}).next for n in (2, 4, 5)}
    assert all(others.values()), "다른 후보는 영향 없이 검토 대기다"
