"""registry migrate parts(CR-002 D11·5절)의 순수 분류와 CLI 출력. Neo4j판은 tests/integration/test_migrate_parts.py."""

from __future__ import annotations

from typing import Any

import pytest
from typer.testing import CliRunner

from registry import cli, ops_commands
from registry.api import routes_drafts, routes_parts
from registry.config import Settings
from registry.ids import new_ulid
from registry.stores import part_migration
from registry.stores.part_migration import (
    LEGACY_SEED_REVIEW_ID, PartMigration, classify_part, is_ulid, plan_parts, split_links,
)
from registry.stores.seed import SEED_SOURCE

ULID = new_ulid()


@pytest.mark.parametrize(("created_by_review", "expected"), [
    (LEGACY_SEED_REVIEW_ID, "seed"),
    (ULID, "review"),
    (ULID.lower(), "review"),  # python-ulid는 대소문자를 가리지 않는다
    (None, "unknown"),
    ("rv-0001", "unknown"),  # C1 이전 표시 번호
    ("R-other", "unknown"),  # 테스트용 키
    ("R1", "unknown"),
    ("8" + "Z" * 25, "unknown"),  # 26자지만 128비트를 넘는다
    ("01ARZ3NDEKTSV4RRFFQ69G5FAU", "unknown"),  # U는 Crockford base32가 아니다
    (12345, "unknown"),
])
def test_classify_part(created_by_review: Any, expected: str) -> None:
    assert classify_part(created_by_review) == expected


def test_is_ulid_only_for_strings() -> None:
    assert is_ulid(ULID) and not is_ulid(None) and not is_ulid(b"x" * 26)


def test_plan_parts_splits_rows_in_order() -> None:
    rows = [{"part_no": "P-1", "created_by_review": LEGACY_SEED_REVIEW_ID}, {"part_no": "P-2", "created_by_review": ULID},
            {"part_no": "P-3", "created_by_review": None}, {"part_no": "P-4", "created_by_review": "rv-0001"},
            {"part_no": "P-5", "created_by_review": LEGACY_SEED_REVIEW_ID}]
    plan = plan_parts(rows)
    assert plan.seed == ["P-1", "P-5"]
    assert plan.review == [{"part_no": "P-2", "created_by_review": ULID}]
    assert plan.unknown == [{"part_no": "P-3", "created_by_review": None}, {"part_no": "P-4", "created_by_review": "rv-0001"}]


def test_split_links_clears_only_seed_source() -> None:
    rows = [{"key": "A|1", "part_no": "P-1", "source": SEED_SOURCE},
            {"key": "B|2", "part_no": "P-2", "source": "document"},
            {"key": "C|3", "part_no": "P-3", "source": None}]
    clear, mismatch = split_links(rows)
    assert clear == [{"key": "A|1", "part_no": "P-1"}]
    assert mismatch == [{"key": "B|2", "part_no": "P-2", "source": "document"},
                        {"key": "C|3", "part_no": "P-3", "source": None}]


def test_changes_do_not_count_unknown_or_mismatch() -> None:
    report = PartMigration(applied=False, seed=["P-1"], review=["P-2"], seed_creator_cleared=["P-9"],
                           unknown=[{"part_no": "P-3", "created_by_review": None}],
                           links_cleared=[{"key": "A|1", "part_no": "P-1"}],
                           link_mismatch=[{"key": "B|2", "part_no": "P-2", "source": "document"}])
    assert report.changes == 4
    text = "\n".join(report.lines())
    assert text.startswith("dry run(쓰지 않음)") and "P-3" in text and "B|2" in text
    assert "표지값을 지울 시드 품목 1건" in text and "created_by_review 제거(record_origin=seed) P-9" in text
    assert PartMigration(applied=True).changes == 0 and PartMigration(applied=True).lines()[0].startswith("적용")


def test_legacy_seed_marker_is_the_old_value() -> None:
    assert LEGACY_SEED_REVIEW_ID == "seed"


# ---------------------------------------------------------------------------- CLI


class FakeClient:
    @classmethod
    def from_conn(cls, conn: Any) -> FakeClient:
        return cls()

    def __enter__(self) -> FakeClient:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


@pytest.mark.parametrize(("args", "applied", "hint"), [
    ([], False, "쓰려면 --apply. 순서: " + cli.MIGRATE_ORDER),
    (["--apply"], True, "다음: `registry migrate review-payloads --apply`"),
])
def test_cli_migrate_parts(monkeypatch: pytest.MonkeyPatch, settings: Settings, args: list[str], applied: bool,
                           hint: str) -> None:
    seen: dict[str, Any] = {}

    def fake(client: Any, *, apply: bool) -> PartMigration:
        seen["apply"] = apply
        return PartMigration(applied=apply, seed=["P-00000000001"])

    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "Neo4jClient", FakeClient)
    monkeypatch.setattr(part_migration, "migrate_parts", fake)
    result = CliRunner().invoke(cli.app, ["migrate", "parts", *args])
    assert result.exit_code == 0, result.output
    assert seen["apply"] is applied
    assert "record_origin=seed P-00000000001" in result.stdout and hint in result.stdout


def test_migrate_order_is_one_line_everywhere() -> None:
    """운영 순서는 하나(D11): migrate 그룹 도움말과 네 명령의 도움말이 같은 순서를 적는다."""
    assert cli.MIGRATE_ORDER is ops_commands.MIGRATE_ORDER
    assert cli.MIGRATE_ORDER == ("registry migrate schema --apply → "  # CR-009 G29: 운영 DB 스키마가 맨 앞
                                 "registry migrate reservations --apply → registry migrate parts --apply → "
                                 "registry migrate review-payloads --apply → registry migrate review-queue --apply → "
                                 "registry migrate sources --apply → registry reconcile --apply")
    # CR-004 D12: review-queue를 정합 확인 앞에. CR-006 H40: 원본 보관 키(sources)를 review-queue 다음, 정합 확인 앞에
    assert cli.migrate_app.info.help is not None and cli.MIGRATE_ORDER in str(cli.migrate_app.info.help)
    for command in (cli.migrate_schema, cli.migrate_reservations, cli.migrate_parts, cli.migrate_review_payloads, cli.migrate_review_queue,
                    cli.migrate_sources, cli.reconcile):
        assert command.__doc__ is not None and cli.MIGRATE_ORDER in " ".join(command.__doc__.split()), command


def test_ops_commands_are_shared_by_api_and_cli() -> None:
    """운영 명령 문자열은 ops_commands 하나다. API 오류 안내와 CLI가 같은 객체를 쓰고 형식은 `registry …`다."""
    assert routes_parts.MIGRATE_PARTS is ops_commands.MIGRATE_PARTS
    assert routes_drafts.MIGRATE_REVIEW_PAYLOADS is ops_commands.MIGRATE_REVIEW_PAYLOADS
    commands = [ops_commands.MIGRATE_SCHEMA, ops_commands.MIGRATE_RESERVATIONS, ops_commands.MIGRATE_PARTS,
                ops_commands.MIGRATE_REVIEW_PAYLOADS, ops_commands.MIGRATE_REVIEW_QUEUE, ops_commands.MIGRATE_SOURCES,
                ops_commands.RECONCILE]
    assert all(c.startswith("registry ") and c.endswith(" --apply") for c in commands)
    assert ops_commands.MIGRATE_ORDER.split(" → ") == commands
    registered = {c.name for c in cli.migrate_app.registered_commands}
    assert {c.split()[2] for c in commands[:6]} <= registered  # 안내하는 하위 명령이 실제로 있다
