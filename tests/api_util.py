"""웹 API 테스트 도구: 동기 실행기 + 임시 SQLite·InMemorySaver + 메모리 제품 저장소로 만든 TestClient.

동기 실행기라 작업은 client.run()을 부를 때 테스트 스레드에서 돈다. 요청 스레드는 체크포인터를 만지지 않는다.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from httpx import Response
from langgraph.checkpoint.memory import InMemorySaver

from registry.api.app import create_app
from registry.api.deps import ApiServices
from registry.api.gates import ConcurrencyGate
from registry.api.runner import Runner
from registry.config import PROJECT_ROOT, Settings, load_settings
from registry.context import RegistryContext, close_context, memory_ontology_versions
from registry.graph import build_graph
from registry.llm.client import LLM, CallBudget
from registry.ontology.compare import OntologyVersionDeps
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.sources.local import LocalSourceStore
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.product_repo import ProductRepo
from tests.conftest import TEST_ENV, part_no_format, with_auto_confirm
from tests.fakes import FakeGraphBuilder, proposal_deps

SPECS = PROJECT_ROOT / "data" / "specs"
ONTOLOGY = FileOntologySource(PROJECT_ROOT / "ontology")


@dataclass
class Api:
    client: TestClient
    services: ApiServices

    @property
    def ops(self) -> SqlOpsRepo:
        ops = self.services.ctx.ops
        assert isinstance(ops, SqlOpsRepo)
        return ops

    def run(self) -> int:
        """쌓인 작업을 지금 이 스레드에서 돌린다."""
        return self.services.runner.run_pending()

    def upload(self, name: str, *, data: bytes | None = None, as_name: str | None = None, **form: str) -> Response:
        content = (SPECS / name).read_bytes() if data is None else data
        return self.client.post("/api/v1/documents", files={"file": (as_name or name, content)}, data=form)

    def process(self, doc_id: str) -> Response:
        return self.client.post(f"/api/v1/documents/{doc_id}/process")

    def draft(self, review_id: str) -> dict[str, Any]:
        res = self.client.get(f"/api/v1/drafts/{review_id}")
        assert res.status_code == 200, res.text
        return res.json()

    def post(self, review_id: str, kind: str, **body: Any) -> Response:
        return self.client.post(f"/api/v1/drafts/{review_id}/{kind}", json=body)

    def action(self, action_id: str) -> dict[str, Any]:
        res = self.client.get(f"/api/v1/actions/{action_id}")
        assert res.status_code == 200, res.text
        return res.json()

    def start(self, name: str, **form: str) -> dict[str, Any]:
        """업로드 → 처리 → 실행. 첫 검토 초안을 돌려준다."""
        doc = self.upload(name, **form)
        assert doc.status_code == 201, doc.text
        assert self.process(doc.json()["doc_id"]).status_code == 202
        self.run()
        return self.draft(doc.json()["review_id"])


def settings(*, auto_confirm: bool = False, resolve_ambiguous: bool = False) -> Settings:
    """auto_confirm: 애매함 없는 분할의 자동 확정(11/09)을 켠다. resolve_ambiguous: 애매한 분할도 규칙의 추천대로 넘긴다(auto_confirm이
    켜져 있어야 뜻이 있다). 기본은 둘 다 끈 수동 확인 경로다(tests/conftest.with_auto_confirm)."""
    return with_auto_confirm(load_settings(environ=TEST_ENV, dotenv_path=None), enabled=auto_confirm,
                             resolve_ambiguous=resolve_ambiguous)


@dataclass
class ApiFactory:
    work_dir: Path
    opened: list[RegistryContext]

    def __call__(self, llm: LLM | None = None, *, products: ProductRepo | None = None, max_queue: int = 20,
                 on_stage: Callable[[str, str], None] | None = None,
                 node_overrides: dict[str, Any] | None = None,
                 ontology_versions: OntologyVersionDeps | None = None, auto_confirm: bool = False,
                 resolve_ambiguous: bool = False, ontology: FileOntologySource = ONTOLOGY) -> Api:
        """ontology는 기본이 실제 원본(ONTOLOGY). 제안 흐름 테스트는 너트 없는 기준 사본을 준다(tests/proposal_util)."""
        conf = settings(auto_confirm=auto_confirm, resolve_ambiguous=resolve_ambiguous)
        ctx = RegistryContext(
            settings=conf, ontology=ontology, parsers=build_parsers(conf.upload, conf.split),
            ops=SqlOpsRepo(f"sqlite:///{(self.work_dir / f'ops-{len(self.opened)}.sqlite').as_posix()}"),
            products=products or InMemoryProductRepo.from_seed(ontology.compiled, PROJECT_ROOT / "data" / "seed",
                                                               fmt=part_no_format()),
            llm=llm, llm_budget=CallBudget(conf.llm.max_calls_per_invocation),
            sources=LocalSourceStore(self.work_dir / f"sources-{len(self.opened)}"),
        )
        self.opened.append(ctx)
        graph = build_graph(node_overrides).compile(checkpointer=InMemorySaver())
        proposals = proposal_deps(ctx.ops)  # 제안을 쓰는 테스트는 생성 함수를 바꿔 끼운다(test_api.with_proposals)
        runner = Runner(ctx, lambda: nullcontext(graph), max_queue=max_queue, sync=True, on_stage=on_stage,
                        proposals=proposals)
        # 온톨로지 버전 열람은 기본으로 ONTOLOGY 한 버전(데모와 같은 조립). 여러 버전은 test_api_ontology가 넣는다
        versions = ontology_versions or memory_ontology_versions(conf, ontology.compiled)
        svc = ApiServices(ctx=ctx, runner=runner, settings=conf, proposals=proposals, ontology_versions=versions,
                          download_gate=ConcurrencyGate(conf.api.max_concurrent_downloads),
                          batch_gate=ConcurrencyGate(conf.upload.batch.max_concurrent),
                          search_gate=ConcurrencyGate(conf.part_search.max_concurrent),
                          proposal_graphs=FakeGraphBuilder())
        return Api(client=TestClient(create_app(svc)), services=svc)


def api_factory(work_dir: Path) -> Iterator[ApiFactory]:
    factory = ApiFactory(work_dir, [])
    yield factory
    for ctx in factory.opened:
        close_context(ctx)
