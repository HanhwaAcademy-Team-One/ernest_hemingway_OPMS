"""registry export events(KAN-supplier-price 7절). 메모리 저장소로 본다. Neo4j판의 읽기 동치는 tests/integration/test_outbox_neo4j.py.

- 한 줄에 이벤트 하나인 JSON Lines(줄마다 따로 파싱된다), event_id 순서, --since·--limit·--type
- 아무것도 쓰지 않는다(읽음 표시 없음: 두 번 읽어도 같고 저장소가 그대로다)
- 출력은 ensure_ascii라 한글·제어 문자·줄바꿈이 한 줄 JSON을 깨지 않는다
- 잘못된 조건은 종료 코드 1과 오류 메시지(stdout에는 아무것도 없다)
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from registry import cli
from registry.context import RegistryContext
from registry.ids import new_ulid
from registry.stores.memory_product_repo import InMemoryProductRepo
from tests.outbox_util import SEED_NO, price, request

EXPORTED = {"event_id", "type", "occurred_at", "record_origin", "payload"}


@pytest.fixture
def runner(ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    @contextmanager
    def backend() -> Iterator[SimpleNamespace]:
        yield SimpleNamespace(ctx=ctx)

    monkeypatch.setattr(cli, "_supplier_backend", backend)
    return CliRunner()


def products(ctx: RegistryContext) -> InMemoryProductRepo:
    assert isinstance(ctx.products, InMemoryProductRepo)
    return ctx.products


@pytest.fixture
def filled(ctx: RegistryContext) -> InMemoryProductRepo:
    repo = products(ctx)
    repo.create_supplier("NewCo", "신규 협력사")
    repo.register_part(request(new_ulid(), SEED_NO, supplies=price("SupplierA", "120")))
    repo.register_part(request(new_ulid(), SEED_NO, supplies=price("SupplierB", "9", "USD")))
    repo.register_part(request(new_ulid(), SEED_NO, supplies=price("SupplierA", "130", accept=True)))
    return repo


def lines(output: str) -> list[dict[str, Any]]:
    """출력의 줄마다 JSON 하나로 파싱된다(빈 줄 없음)."""
    return [json.loads(line) for line in output.splitlines()]


def test_empty_master_prints_nothing(runner: CliRunner) -> None:
    result = runner.invoke(cli.app, ["export", "events"])
    assert result.exit_code == 0 and result.output == ""


def test_prints_one_json_line_per_event_in_event_id_order(runner: CliRunner, filled: InMemoryProductRepo) -> None:
    result = runner.invoke(cli.app, ["export", "events"])
    assert result.exit_code == 0, result.output
    rows = lines(result.output)
    assert len(rows) == 4 and len(result.output.splitlines()) == 4
    assert all(set(row) == EXPORTED for row in rows)
    assert [r["event_id"] for r in rows] == sorted(r["event_id"] for r in rows)
    stored = filled.list_outbox_events(None, 100, None)
    assert [(r["event_id"], r["type"], r["payload"]) for r in rows] == [(e["event_id"], e["type"], e["payload"]) for e in stored]
    changed = next(r for r in rows if r["type"] == "supply.price_changed")
    assert changed["payload"]["previous_unit_price"] == "120" and changed["payload"]["unit_price"] == "130"


def test_since_limit_and_type_options(runner: CliRunner, filled: InMemoryProductRepo) -> None:
    rows = lines(runner.invoke(cli.app, ["export", "events"]).output)
    page = lines(runner.invoke(cli.app, ["export", "events", "--limit", "2"]).output)
    assert page == rows[:2]
    rest = lines(runner.invoke(cli.app, ["export", "events", "--since", page[-1]["event_id"]]).output)
    assert rest == rows[2:]  # since는 그 id를 포함하지 않는다
    lower = page[-1]["event_id"].lower()  # 대문자로 바꿔 받는다
    assert lines(runner.invoke(cli.app, ["export", "events", "--since", lower, "--limit", "1"]).output) == rows[2:3]
    only = lines(runner.invoke(cli.app, ["export", "events", "--type", "supply.created"]).output)
    assert only == [r for r in rows if r["type"] == "supply.created"] and len(only) == 2
    assert runner.invoke(cli.app, ["export", "events", "--since", rows[-1]["event_id"]]).output == ""


def test_reading_writes_nothing_and_has_no_read_marker(runner: CliRunner, filled: InMemoryProductRepo) -> None:
    before = (filled.list_outbox_events(None, 100, None), dict(filled.master.outbox), filled.list_suppliers(),
              filled.list_supplies(None, None, 1, 100))
    first = runner.invoke(cli.app, ["export", "events"]).output
    second = runner.invoke(cli.app, ["export", "events"]).output
    assert first == second != ""  # 읽어 가도 이벤트가 줄지 않는다(커서는 ERP가 들고 있다)
    assert (filled.list_outbox_events(None, 100, None), dict(filled.master.outbox), filled.list_suppliers(),
            filled.list_supplies(None, None, 1, 100)) == before


def test_output_is_escaped_so_one_event_stays_one_line(runner: CliRunner, ctx: RegistryContext) -> None:
    """협력사 이름은 사람이 넣은 값이다. 제어 문자·줄 구분·한글이 있어도 출력은 이스케이프된 한 줄 JSON이고 값은 풀면 그대로다."""
    name = "협력사\u2028줄\x1b[31m끝\u200b"
    products(ctx).create_supplier("EscCo", name)
    result = runner.invoke(cli.app, ["export", "events"])
    assert result.exit_code == 0
    assert result.output.count("\n") == 1 and "\x1b" not in result.output and "\u2028" not in result.output
    assert result.output.isascii()
    [row] = lines(result.output)
    assert row["payload"]["supplier_name"] == name.strip()


@pytest.mark.parametrize("args", [["--since", "not-a-ulid"], ["--type", "supply.deleted"]])
def test_bad_conditions_exit_1_with_a_message_and_no_output(runner: CliRunner, filled: InMemoryProductRepo,
                                                            args: list[str]) -> None:
    result = runner.invoke(cli.app, ["export", "events", *args])
    assert result.exit_code == 1 and result.stdout == ""  # 오류 메시지는 stderr다
    assert "ULID" in result.output or "이벤트 종류" in result.output


@pytest.mark.parametrize("limit", ["0", "-1", "x"])
def test_bad_limit_is_refused_by_the_option_check(runner: CliRunner, filled: InMemoryProductRepo, limit: str) -> None:
    assert runner.invoke(cli.app, ["export", "events", "--limit", limit]).exit_code == 2
