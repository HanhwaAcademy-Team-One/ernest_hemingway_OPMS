"""Runtime context 조립(PRD 8절, 11절)."""

from __future__ import annotations

from dotenv import dotenv_values

from registry.config import PROJECT_ROOT, load_settings
from registry.context import build_context
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV


def test_studio_env_uses_dry_run_and_separate_ops_db() -> None:
    studio = {k: v for k, v in dotenv_values(PROJECT_ROOT / ".env.studio").items() if v is not None}
    default_ctx = build_context(load_settings(environ=TEST_ENV, dotenv_path=None))
    studio_ctx = build_context(load_settings(environ={**TEST_ENV, **studio}, dotenv_path=None))

    assert studio_ctx.register_mode == "dry_run"
    assert default_ctx.register_mode == "commit"
    assert isinstance(studio_ctx.ops, SqlOpsRepo) and isinstance(default_ctx.ops, SqlOpsRepo)
    assert studio_ctx.ops.url != default_ctx.ops.url
    assert studio_ctx.settings is not None and studio_ctx.settings.NEO4J_URI == studio_ctx.settings.NEO4J_EVAL_URI


def test_build_context_does_not_touch_disk(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = tmp_path / "nested" / "ops.sqlite"
    ctx = build_context(load_settings(environ={**TEST_ENV, "DATABASE_URL": f"sqlite:///{db.as_posix()}"},
                                      dotenv_path=None))
    assert ctx.ontology is not None and ctx.ops is not None
    assert not db.parent.exists()  # 엔진은 처음 쓸 때 만든다
    ctx.ops.next_display_no("rv")
    assert db.exists()
