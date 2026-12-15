"""reconcile 검사 16: 협력사 단가 SUPPLIES의 출처(KAN-supplier-price 6절). 보고만 하고 --apply로 고치지 않는다.
InMemoryProductRepo·메모리 운영 DB로 본다. Neo4j판의 동치는 tests/integration/test_supplies_neo4j.py."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from registry import cli, service
from registry.ids import new_ulid
from registry.stores.registry_audit import InMemoryRegistryAudit, SupplyFindings, SupplyRow, audit_supplies
from tests.fakes import proposal_deps
from tests.unit.test_reconcile import Env, env  # noqa: F401  (픽스처)

NOW = datetime(2026, 10, 31, tzinfo=UTC)
SEED_NO = "P-00000000001"


def put_supply(env: Env, supplier: str, part_no: str, review_id: str | None, *, source: str | None = "document",
               value: str = "120") -> None:
    """등록 경로를 거치지 않고 관계를 직접 둔다(출처가 어긋난 데이터를 만든다)."""
    env.repo.master.supplies[(supplier, part_no)] = {"unit_price": value, "currency": "KRW", "source": source,
                                                    "review_id": review_id}


def test_clean_state_reports_nothing(env: Env) -> None:
    assert env.reconcile().supplies == SupplyFindings()
    put_supply(env, "SupplierA", SEED_NO, env.task("registered"))  # 이 운영 DB에 검토 건이 있다
    report = env.reconcile()
    assert report.supplies.count == 0 and report.problems == 0


def test_review_unknown_to_this_ops_db_is_16b_and_counted(env: Env) -> None:
    gone = new_ulid()
    put_supply(env, "SupplierA", SEED_NO, gone)
    put_supply(env, "SupplierB", SEED_NO, gone)  # 같은 검토 건의 두 관계는 각각 보고한다
    report = env.reconcile()
    assert report.supplies.missing_review == []
    assert report.supplies.unknown_review == [
        {"supplier": "SupplierA", "part_no": SEED_NO, "review_id": gone},
        {"supplier": "SupplierB", "part_no": SEED_NO, "review_id": gone}]
    assert report.problems == 2 and report.unknown == []  # 부품 쪽 unknown(정보)과 섞지 않는다


def test_relation_without_review_is_16a_not_16b(env: Env) -> None:
    put_supply(env, "SupplierA", SEED_NO, None, source=None)
    report = env.reconcile()
    assert report.supplies.missing_review == [{"supplier": "SupplierA", "part_no": SEED_NO, "source": None}]
    assert report.supplies.unknown_review == [] and report.problems == 1


def test_apply_changes_nothing(env: Env) -> None:
    put_supply(env, "SupplierA", SEED_NO, new_ulid())
    put_supply(env, "SupplierB", SEED_NO, None)
    before = {k: dict(v) for k, v in env.repo.master.supplies.items()}
    report = env.reconcile(apply=True)
    assert report.supplies.count == 2 and report.voided == [] and report.applied == []
    assert env.repo.master.supplies == before  # 단가를 추정해 지우거나 채우지 않는다


def test_audit_asks_each_review_once_and_passes_only_known_ones() -> None:
    asked: list[str] = []

    def known(review_id: str) -> bool:
        asked.append(review_id)
        return review_id == "R1"

    rows = [SupplyRow("A", "P1", "R1", "document"), SupplyRow("B", "P1", "R1", "input"), SupplyRow("A", "P2", "R2", "document"),
            SupplyRow("B", "P2", "R2", "document"), SupplyRow("C", "P3", None, None)]
    found = audit_supplies(rows, known)
    assert asked == ["R1", "R2"]
    assert [r["supplier"] for r in found.unknown_review] == ["A", "B"] and len(found.missing_review) == 1 and found.count == 3


def test_in_memory_audit_reads_supplies_in_order(env: Env) -> None:
    put_supply(env, "SupplierB", SEED_NO, "R2", source="input")
    put_supply(env, "SupplierA", "P-00000000002", "R1")
    assert InMemoryRegistryAudit(env.repo).supply_provenance() == [
        SupplyRow("SupplierA", "P-00000000002", "R1", "document"), SupplyRow("SupplierB", SEED_NO, "R2", "input")]


def test_snapshot_copies_supplies(env: Env) -> None:
    put_supply(env, "SupplierA", SEED_NO, "R1")
    snap = env.repo.reservations_snapshot()
    env.repo.master.supplies[("SupplierA", SEED_NO)]["review_id"] = "R9"
    env.repo.master.supplies.clear()
    assert snap.supplies == {("SupplierA", SEED_NO): {"unit_price": "120", "currency": "KRW", "source": "document",
                                                      "review_id": "R1"}}


def test_cli_lines_and_json_for_check16(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    put_supply(env, "SupplierA", SEED_NO, new_ulid())
    put_supply(env, "SupplierB", SEED_NO, None, source=None)
    real = service.reconcile

    def fake(graph: Any, ctx: Any, **kwargs: Any) -> service.ReconcileReport:
        return real(graph, ctx, audit=InMemoryRegistryAudit(env.repo), proposals=kwargs["proposals"], now=NOW)

    @contextmanager
    def backend() -> Iterator[tuple[Any, Any]]:
        yield env.graph, SimpleNamespace(ctx=env.ctx, audit=None, proposals=proposal_deps(env.ops), jobs=None)

    monkeypatch.setattr(cli, "_backend", backend)
    monkeypatch.setattr(service, "reconcile", fake)
    result = CliRunner().invoke(cli.app, ["reconcile", "--apply"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout[:result.stdout.rindex("}") + 1])
    assert [r["supplier"] for r in payload["supplies"]["unknown_review"]] == ["SupplierA"]
    assert [r["supplier"] for r in payload["supplies"]["missing_review"]] == ["SupplierB"]
    assert "어긋난 건 2건" in result.stdout
    assert "- 16 검토 건 출처(review_id)가 없는 협력사 단가 1건(보고만)" in result.stdout
    assert "- 16 이 운영 DB에 검토 건이 없는 협력사 단가 1건(보고만." in result.stdout


def test_cli_lines_without_findings_stay_clean() -> None:
    report = service.ReconcileReport(mismatched=[], unknown=[], applied=[])
    assert cli._reconcile_lines(report, apply=False) == ["어긋난 건 없음"]
