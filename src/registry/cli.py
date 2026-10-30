"""registry CLI(typer)."""

from __future__ import annotations

import json
from typing import Any

import typer
from langchain_core.tracers.langchain import wait_for_all_tracers

from registry.config import get_settings
from registry.context import build_context
from registry.graph import build_graph
from registry.stores.neo4j_client import Neo4jClient

app = typer.Typer(no_args_is_help=True, help="온톨로지 기반 부품 등록 자동화")


@app.callback()
def main() -> None:
    """registry 명령 모음."""


@app.command()
def ping() -> None:
    """운영·평가 Neo4j에 ping하고 그래프를 1회 실행한다."""
    settings = get_settings()
    result: dict[str, Any] = {"neo4j": {}}
    ok = True
    for target in ("main", "eval"):
        conn = settings.neo4j_conn(target)
        try:
            with Neo4jClient.from_conn(conn) as client:
                client.ping()
            result["neo4j"][target] = {"uri": conn.uri, "ok": True}
        except Exception as exc:  # 연결 실패 내용을 그대로 보여 주고 계속 진행한다
            ok = False
            result["neo4j"][target] = {"uri": conn.uri, "ok": False, "error": f"{type(exc).__name__}: {exc}"}

    config = {"run_name": "registry:ping", "tags": [settings.APP_ENV], "metadata": {"command": "ping"}}
    result["graph"] = build_graph().compile().invoke({}, config=config, context=build_context(settings))
    result["langsmith_tracing"] = settings.LANGSMITH_TRACING
    wait_for_all_tracers()

    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
    raise typer.Exit(0 if ok else 1)
