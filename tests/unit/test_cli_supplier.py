"""registry supplier add·list(KAN-supplier-price 6절). 메모리 저장소로 본다. Neo4j판의 동작은 tests/integration/test_supplies_neo4j.py."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from registry import cli, service
from registry.context import RegistryContext
from registry.stores.memory_product_repo import InMemoryProductRepo


@pytest.fixture
def runner(ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    """CLI의 _supplier_backend(운영 조립)를 테스트 context로 바꾼다."""

    @contextmanager
    def backend() -> Iterator[SimpleNamespace]:
        yield SimpleNamespace(ctx=ctx)

    monkeypatch.setattr(cli, "_supplier_backend", backend)
    return CliRunner()


def products(ctx: RegistryContext) -> InMemoryProductRepo:
    assert isinstance(ctx.products, InMemoryProductRepo)
    return ctx.products


def test_add_creates_a_supplier_that_check_supplier_accepts(runner: CliRunner, ctx: RegistryContext) -> None:
    with pytest.raises(service.UnknownSupplier):
        service.check_supplier(ctx, "NewCo")
    result = runner.invoke(cli.app, ["supplier", "add", "NewCo", "신규 협력사"])
    assert result.exit_code == 0, result.output
    assert "만들었습니다" in result.output
    assert {"code": "NewCo", "name": "신규 협력사"} in products(ctx).list_suppliers()
    assert service.check_supplier(ctx, "NewCo") == "NewCo"


def test_add_is_idempotent_for_the_same_name(runner: CliRunner, ctx: RegistryContext) -> None:
    runner.invoke(cli.app, ["supplier", "add", "NewCo", "신규 협력사"])
    result = runner.invoke(cli.app, ["supplier", "add", "NewCo", "신규 협력사"])
    assert result.exit_code == 0 and "이미 있습니다" in result.output
    assert [s for s in products(ctx).list_suppliers() if s["code"] == "NewCo"] == [{"code": "NewCo", "name": "신규 협력사"}]


def test_add_with_another_name_fails_without_overwriting(runner: CliRunner, ctx: RegistryContext) -> None:
    runner.invoke(cli.app, ["supplier", "add", "NewCo", "신규 협력사"])
    result = runner.invoke(cli.app, ["supplier", "add", "NewCo", "다른 이름"])
    assert result.exit_code == 1
    assert "NewCo" in result.output and "신규 협력사" in result.output  # 오류는 stderr(CliRunner는 합쳐 보인다)
    assert {"code": "NewCo", "name": "신규 협력사"} in products(ctx).list_suppliers()


def test_add_seed_supplier_with_another_name_fails(runner: CliRunner) -> None:
    assert runner.invoke(cli.app, ["supplier", "add", "SupplierA", "바꾼 이름"]).exit_code == 1


@pytest.mark.parametrize("args", [["A|B", "이름"], ["A B", "이름"], ["NewCo", "   "]])
def test_add_refuses_bad_input(runner: CliRunner, ctx: RegistryContext, args: list[str]) -> None:
    before = products(ctx).list_suppliers()
    result = runner.invoke(cli.app, ["supplier", "add", *args])
    assert result.exit_code == 1
    assert products(ctx).list_suppliers() == before


def test_add_needs_both_arguments(runner: CliRunner) -> None:
    assert runner.invoke(cli.app, ["supplier", "add", "OnlyCode"]).exit_code == 2  # typer 사용법 오류


def test_list_prints_suppliers_by_code(runner: CliRunner) -> None:
    runner.invoke(cli.app, ["supplier", "add", "NewCo", "신규 협력사"])
    result = runner.invoke(cli.app, ["supplier", "list"])
    assert result.exit_code == 0
    assert result.output.splitlines() == ["NewCo\t신규 협력사", "SupplierA\t가상 협력사 A", "SupplierB\t가상 협력사 B"]


def test_list_when_empty(runner: CliRunner, ctx: RegistryContext) -> None:
    products(ctx).suppliers.clear()
    assert "협력사 없음" in runner.invoke(cli.app, ["supplier", "list"]).output
