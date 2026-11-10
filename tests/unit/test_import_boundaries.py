"""import 경계(CR-003 E41·E37). 웹 API와 실행기에는 온톨로지 원본을 바꾸는 경로(apply·synced)가 없고,
생성 서비스(service)는 주입받기만 한다(ProposalDeps.generate). api/·runner.py의 직접 import는 소스를 정적으로 읽어 막고,
간접 경로는 하위 프로세스에서 웹 앱을 import한 sys.modules로 본다: apply는 금지, synced(service.reconcile 경유)와
service(context.py 조립 경유)는 허용 목록에 있다(U5 R5)."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from registry.config import PROJECT_ROOT

API_DIR = PROJECT_ROOT / "src" / "registry" / "api"
FORBIDDEN = ("registry.proposals.apply", "registry.proposals.synced", "registry.proposals.service")


def imported(path: Path) -> set[str]:
    """파일이 import하는 모듈 이름 전부(from X import Y는 X와 X.Y 둘 다)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def api_files() -> list[Path]:
    files = sorted(API_DIR.rglob("*.py"))
    assert API_DIR / "runner.py" in files and API_DIR / "routes_proposals.py" in files
    return files


@pytest.mark.parametrize("path", api_files(), ids=lambda p: p.name)
def test_api_does_not_import_apply_synced_or_service(path: Path) -> None:
    bad = sorted(n for n in imported(path) if n.startswith(FORBIDDEN))
    assert not bad, f"{path.name}가 {bad}를 import한다(웹·실행기에서 자동 반영 경로 금지, 생성 함수는 주입)"


def test_checker_catches_forbidden_forms(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    for line in ("import registry.proposals.apply", "from registry.proposals import synced",
                 "from registry.proposals.service import ProposalService"):
        sample.write_text(line + "\n", encoding="utf-8")
        assert any(n.startswith(FORBIDDEN) for n in imported(sample)), line
    sample.write_text("from registry.proposals import followup, records\n", encoding="utf-8")
    assert not any(n.startswith(FORBIDDEN) for n in imported(sample))


# ---------------------------------------------------------------- 실제 import 그래프(U5 R5)

# 웹 앱을 import했을 때 올라와도 되는 제안 모듈. synced는 service.reconcile(검사 9)의 판정 경로로, service는 context.py
# (조립 지점)의 간접 경로로 허용한다. digest(CR-010 내용 지문, 순수 함수)는 stores/proposal_store.decide의 지문 대조 경로다.
# 제안 관계 그래프(CR-010 C10-1: graph_types·graph·graph_service·judgement)는 A-34·A-35가 쓴다(읽기와 판정뿐, 쓰기 없음).
# dedupe(CR-012 중복 요청 방지, 순수 판단)는 api/auto_propose.py가 쓴다.
# apply(원본을 바꾸는 유일한 경로)는 어떤 경로로도 올라오면 안 된다(E41)
ALLOWED_IN_API_PROCESS = frozenset({
    "registry.proposals", "registry.proposals.records", "registry.proposals.followup", "registry.proposals.draft",
    "registry.proposals.check", "registry.proposals.service", "registry.proposals.synced", "registry.proposals.digest",
    "registry.proposals.graph_types", "registry.proposals.graph", "registry.proposals.graph_service",
    "registry.proposals.judgement", "registry.proposals.dedupe",
})
NEVER_IN_API_PROCESS = frozenset({"registry.proposals.apply"})


DRIVERS = ("neo4j", "sqlalchemy")


@pytest.mark.parametrize("path", sorted(API_DIR.glob("routes_*.py")), ids=lambda p: p.name)
def test_routes_do_not_import_store_drivers(path: Path) -> None:
    """라우트는 service·requests·views와 계약 모델만 부른다. 저장소 드라이버는 stores/가 쓴다(CLAUDE.md 원칙 9, CR-004 A-21)."""
    assert imported(path)  # 검사가 실제로 파일을 읽었다
    bad = forbidden_imports(path, DRIVERS)
    assert not bad, f"{path.name}가 {bad}를 import한다"


def test_api_process_never_loads_apply() -> None:
    """하위 프로세스에서 registry.api.app을 import한 뒤 sys.modules를 본다(정적 검사가 놓치는 간접 import까지)."""
    code = ("import json, sys; import registry.api.app; "
            "print(json.dumps(sorted(m for m in sys.modules if m.startswith('registry.proposals'))))")
    out = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True,
                         env={**os.environ, "PYTHONUTF8": "1"})
    loaded = set(json.loads(out.stdout.strip().splitlines()[-1]))
    assert not loaded & NEVER_IN_API_PROCESS
    assert loaded <= ALLOWED_IN_API_PROCESS, sorted(loaded - ALLOWED_IN_API_PROCESS)
    assert "registry.proposals.records" in loaded  # 검사가 실제로 무언가를 보고 있다


# ---------------------------------------------------------------- apply를 import하는 곳(U7 R3)

SRC_DIR = PROJECT_ROOT / "src" / "registry"
APPLY_MODULE = "registry.proposals.apply"
APPLY_IMPORTERS = frozenset({SRC_DIR / "cli.py"})  # 원본(ontology/)을 바꾸는 유일한 경로를 부르는 곳


def imports_apply(path: Path) -> bool:
    """함수 안의 import와 TYPE_CHECKING 블록까지(ast.walk) 본다. `from registry.proposals import apply`도 잡는다."""
    return any(n == APPLY_MODULE or n.startswith(APPLY_MODULE + ".") for n in imported(path))


def test_only_cli_imports_apply() -> None:
    files = sorted(SRC_DIR.rglob("*.py"))
    assert SRC_DIR / "proposals" / "apply.py" in files and len(files) > 50  # 검사가 실제로 소스 전체를 본다
    importers = {p for p in files if p.name != "apply.py" and imports_apply(p)}
    assert importers == APPLY_IMPORTERS, sorted(str(p.relative_to(SRC_DIR)) for p in importers ^ APPLY_IMPORTERS)


def test_apply_checker_sees_nested_imports(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    for code in ("def f():\n    from registry.proposals.apply import apply_proposal\n",
                 "if True:\n    import registry.proposals.apply as a\n",
                 "def g():\n    from registry.proposals import apply\n"):
        sample.write_text(code, encoding="utf-8")
        assert imports_apply(sample), code
    sample.write_text("from registry.proposals import applyx, records\n", encoding="utf-8")
    assert not imports_apply(sample)


# ---------------------------------------------------------------- 정규화 순수 함수(CR-005 PS4·4.7절)

NORMALIZING = SRC_DIR / "normalizing.py"
# 노드(langgraph)와 검색(part_search)이 함께 쓰는 모듈이라 그래프 쪽 의존을 끌어오지 않는다(TYPE_CHECKING 블록까지 본다)
NORMALIZING_FORBIDDEN = ("langgraph", "registry.nodes", "registry.context", "registry.state", "registry.issues")


def forbidden_imports(path: Path, prefixes: tuple[str, ...]) -> list[str]:
    return sorted(n for n in imported(path) if any(n == p or n.startswith(p + ".") for p in prefixes))


def test_normalizing_does_not_import_graph_side_modules() -> None:
    assert imported(NORMALIZING)  # 검사가 실제로 파일을 읽었다
    bad = forbidden_imports(NORMALIZING, NORMALIZING_FORBIDDEN)
    assert not bad, f"normalizing.py가 {bad}를 import한다"


def test_normalizing_checker_catches_forbidden_forms(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    for code in ("from registry.state import PropValue\n", "from registry import issues\n",
                 "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from registry.issues import make_issue\n",
                 "import langgraph.runtime\n", "from registry.nodes.normalize import normalize\n"):
        sample.write_text(code, encoding="utf-8")
        assert forbidden_imports(sample, NORMALIZING_FORBIDDEN), code
    sample.write_text("from registry.config import NormalizeSettings\nimport registry.statex\n", encoding="utf-8")
    assert not forbidden_imports(sample, NORMALIZING_FORBIDDEN)


# ---------------------------------------------------------------- CR-006: 보관소·업로드 모듈 경계, 노드는 보관소를 읽지 않는다(25 R4)

SRC = PROJECT_ROOT / "src" / "registry"
NODES_DIR = SRC / "nodes"


def cr006_module_files() -> list[Path]:
    files = [*sorted((SRC / "sources").rglob("*.py")), *sorted((SRC / "uploads").rglob("*.py")),
             SRC / "parsing" / "zipdir.py"]
    assert SRC / "sources" / "local.py" in files and SRC / "uploads" / "policy.py" in files
    return files


@pytest.mark.parametrize("path", cr006_module_files(), ids=lambda p: f"{p.parent.name}/{p.name}")
def test_store_and_upload_modules_do_not_import_the_api(path: Path) -> None:
    bad = sorted(n for n in imported(path) if n.startswith("registry.api"))
    assert not bad, f"{path.name}가 {bad}를 import한다"


@pytest.mark.parametrize("name", ["api/body_limit.py", "parsing/zipdir.py"])
def test_stdlib_only_modules_import_nothing_from_registry_or_frameworks(name: str) -> None:
    names = imported(SRC / name)
    assert not [n for n in names if n.split(".")[0] in {"registry", "fastapi", "starlette", "sqlalchemy"}], names


def node_sources_uses(path: Path) -> list[str]:
    """노드 파일에서 보관소에 닿는 코드: '.sources' 속성 접근과 registry.sources import."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = [f"{path.name}:{n.lineno} .sources" for n in ast.walk(tree)
             if isinstance(n, ast.Attribute) and n.attr == "sources"]
    found += [f"{path.name} import {m}" for m in imported(path) if m.startswith("registry.sources")]
    return found


def test_nodes_never_touch_the_source_store() -> None:
    files = sorted(NODES_DIR.rglob("*.py"))
    assert NODES_DIR / "__init__.py" in files and len(files) > 5
    assert [use for path in files for use in node_sources_uses(path)] == []


def test_node_checker_catches_attribute_and_import(tmp_path: Path) -> None:
    sample = tmp_path / "node.py"
    for line in ("x = ctx.sources", "from registry.sources.store import doc_key", "import registry.sources.local"):
        sample.write_text(line + "\n", encoding="utf-8")
        assert node_sources_uses(sample), line
    sample.write_text("sources = 1\nprint(ctx.ops)\n", encoding="utf-8")
    assert node_sources_uses(sample) == []
# ---------------------------------------------------------------- 온톨로지 버전 열람(CR-007 V19)

LOADER = "registry.ontology.loader"  # sync·seed(Neo4j 쓰기)를 하는 모듈. 웹 API는 읽기 전용 카탈로그만 쓴다


@pytest.mark.parametrize("path", api_files(), ids=lambda p: p.name)
def test_api_does_not_import_ontology_loader(path: Path) -> None:
    bad = forbidden_imports(path, (LOADER,))
    assert not bad, f"{path.name}가 {bad}를 import한다(웹 API는 온톨로지를 쓰지 않는다, CR-007 V19)"


def test_loader_checker_catches_forbidden_forms(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    for code in ("from registry.ontology import loader\n", "import registry.ontology.loader\n",
                 "from registry.ontology.loader import sync\n"):
        sample.write_text(code, encoding="utf-8")
        assert forbidden_imports(sample, (LOADER,)), code
    sample.write_text("from registry.ontology import catalog, compare\n", encoding="utf-8")
    assert not forbidden_imports(sample, (LOADER,))


# ---------------------------------------------------------------- 검색 코어(CR-005 4.6절)

PART_SEARCH = SRC_DIR / "part_search.py"
# 판단 모듈이라 그래프·저장소 드라이버·웹 층에 기대지 않는다. 저장소는 ProductRepo Protocol(stores.product_repo)로만 받는다
PART_SEARCH_FORBIDDEN = ("registry.nodes", "registry.state", "registry.issues", "langgraph", "neo4j", "sqlalchemy",
                         "registry.api")


def test_part_search_does_not_import_graph_driver_or_web_modules() -> None:
    assert imported(PART_SEARCH)  # 검사가 실제로 파일을 읽었다
    bad = forbidden_imports(PART_SEARCH, PART_SEARCH_FORBIDDEN)
    assert not bad, f"part_search.py가 {bad}를 import한다"


def test_part_search_checker_catches_forbidden_forms(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    for code in ("import neo4j\n", "from sqlalchemy import select\n", "from registry.api.views import part_summary\n",
                 "from registry.state import PropValue\n", "from langgraph.runtime import Runtime\n"):
        sample.write_text(code, encoding="utf-8")
        assert forbidden_imports(sample, PART_SEARCH_FORBIDDEN), code
    sample.write_text("from registry.stores.product_repo import ProductRepo\nimport neo4jx\n", encoding="utf-8")
    assert not forbidden_imports(sample, PART_SEARCH_FORBIDDEN)


# ---------------------------------------------------------------- 제안 관계 그래프(CR-010 G15)

GRAPH_MODULES = ("graph.py", "graph_service.py", "graph_types.py", "digest.py", "judgement.py")
# 스냅샷은 카탈로그, 이력은 OntologyHistory, 제안은 운영 DB(Protocol)로만 받는다. 드라이버·YAML 쓰기·체크포인터·웹 층에 기대지 않는다
GRAPH_FORBIDDEN = ("neo4j", "sqlalchemy", LOADER, "langgraph", "registry.api", "registry.stores", "registry.proposals.apply",
                   "registry.proposals.synced", "registry.proposals.service")


@pytest.mark.parametrize("name", GRAPH_MODULES)
def test_graph_modules_do_not_import_drivers_loader_or_api(name: str) -> None:
    path = SRC / "proposals" / name
    assert imported(path)  # 검사가 실제로 파일을 읽었다
    bad = forbidden_imports(path, GRAPH_FORBIDDEN)
    assert not bad, f"{name}가 {bad}를 import한다(CR-010 G15)"


def test_graph_checker_catches_forbidden_forms(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    for code in ("import neo4j\n", "from sqlalchemy.orm import Session\n", "from registry.ontology import loader\n",
                 "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from neo4j import Driver\n",
                 "from langgraph.checkpoint.sqlite import SqliteSaver\n",
                 "from registry.api.ontology_views import change_view\n",
                 "from registry.stores.proposal_store import SqlProposalStore\n"):
        sample.write_text(code, encoding="utf-8")
        assert forbidden_imports(sample, GRAPH_FORBIDDEN), code
    sample.write_text("from registry.ontology.catalog import OntologyCatalog\nimport neo4jx\n", encoding="utf-8")
    assert not forbidden_imports(sample, GRAPH_FORBIDDEN)


# ---------------------------------------------------------------- CR-009 G17: 노드는 PostgreSQL 드라이버·Alembic·스키마 명령을 모른다

NODE_DB_FORBIDDEN = ("psycopg", "psycopg_pool", "alembic", "registry.migrations", "registry.schema", "registry.dburl",
                     "sqlalchemy", "neo4j")


def test_nodes_do_not_import_db_drivers_or_migrations() -> None:
    files = sorted(NODES_DIR.rglob("*.py"))
    assert NODES_DIR / "__init__.py" in files and len(files) > 5
    bad = {path.name: found for path in files if (found := forbidden_imports(path, NODE_DB_FORBIDDEN))}
    assert bad == {}


def test_node_db_checker_catches_forbidden_forms(tmp_path: Path) -> None:
    sample = tmp_path / "node.py"
    for code in ("import psycopg\n", "from alembic import op\n", "from registry.migrations import HEAD\n",
                 "import registry.schema\n", "from psycopg_pool import ConnectionPool\n"):
        sample.write_text(code, encoding="utf-8")
        assert forbidden_imports(sample, NODE_DB_FORBIDDEN), code
    sample.write_text("from registry.stores.ops_repo import OpsRepo\n", encoding="utf-8")
    assert not forbidden_imports(sample, NODE_DB_FORBIDDEN)


def test_importing_config_does_not_load_sqlalchemy() -> None:
    """원칙 9: registry.config(노드도 읽는다)를 import하는 것만으로 sqlalchemy가 실리지 않는다. dburl은 sqlalchemy를 함수 안에서 읽는다.
    하위 프로세스의 sys.modules로 간접 import까지 본다."""
    code = ("import json, sys; import registry.config, registry.dburl; "
            "print(json.dumps(sorted(m for m in sys.modules if m.split('.')[0] in ('sqlalchemy', 'psycopg', 'alembic'))))")
    out = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True,
                         env={**os.environ, "PYTHONUTF8": "1"})
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []


# ---------------------------------------------------------------- 챗봇(KAN-110, PRD-chatbot 2절 'import 경계')

CHAT_DIR = SRC / "chat"
# chat/은 저장소 드라이버·웹 층·그래프 노드·온톨로지 원본을 바꾸는 경로를 모른다. 읽기는 ChatReadSource Protocol로만 한다.
# 계약 모델은 registry.contracts에서 가져온다. 구현(api/chat_source.py)만 registry.api.requests·views를 쓴다
CHAT_FORBIDDEN = ("neo4j", "sqlalchemy", "registry.api", "registry.nodes", "registry.proposals.apply",
                  "registry.proposals.synced", "registry.proposals.service", LOADER)


def chat_files() -> list[Path]:
    files = sorted(CHAT_DIR.rglob("*.py"))
    assert CHAT_DIR / "errors.py" in files and CHAT_DIR / "skills" / "registry.py" in files  # 검사가 실제로 소스를 본다
    return files


@pytest.mark.parametrize("path", chat_files(), ids=lambda p: p.relative_to(CHAT_DIR).as_posix())
def test_chat_does_not_import_drivers_web_nodes_or_ontology_writers(path: Path) -> None:
    bad = forbidden_imports(path, CHAT_FORBIDDEN)
    assert not bad, f"{path.relative_to(CHAT_DIR)}가 {bad}를 import한다(챗봇 읽기 전용 경계, PRD-chatbot 2절)"


def test_chat_checker_catches_forbidden_forms(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    for code in ("import neo4j\n", "from neo4j import GraphDatabase\n", "from sqlalchemy import select\n",
                 "from registry.api.views import part_view\n", "from registry.api import requests\n",
                 "from registry.nodes.extract import extract\n", "import registry.proposals.apply\n",
                 "from registry.proposals import synced\n", "from registry.proposals.service import ProposalService\n",
                 "from registry.ontology import loader\n",
                 "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from neo4j import Driver\n"):
        sample.write_text(code, encoding="utf-8")
        assert forbidden_imports(sample, CHAT_FORBIDDEN), code
    sample.write_text("from registry.contracts import ChatAskOut\nfrom registry.config import Settings\nimport neo4jx\n"
                      "from registry.apix import y\nfrom registry.proposals import records\n", encoding="utf-8")
    assert not forbidden_imports(sample, CHAT_FORBIDDEN)


def test_importing_chat_does_not_load_drivers() -> None:
    """하위 프로세스에서 챗봇 기반 모듈을 import한 sys.modules로 간접 import까지 본다."""
    code = ("import json, sys; import registry.chat.settings, registry.chat.source, registry.chat.errors, "
            "registry.chat.skills.base, registry.chat.skills.registry; "
            "print(json.dumps(sorted(m for m in sys.modules if m.split('.')[0] in ('neo4j', 'sqlalchemy', 'psycopg', 'alembic') "
            "or m.startswith(('registry.api', 'registry.nodes')))))")
    out = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True,
                         env={**os.environ, "PYTHONUTF8": "1"})
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []
