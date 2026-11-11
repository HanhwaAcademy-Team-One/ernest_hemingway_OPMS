"""부하 확인(CR-008 U5·P22·P23). 데모 백엔드 + 실행기 작업 스레드 N개로 사양서 8건 × 3 = 24건을 동시에 돌린다.

기본 실행에서 빠진다: pyproject.toml의 testpaths에 tests/load가 없어 `uv run pytest -q`·`-m "not neo4j"`에 들어가지 않는다.
실행은 `uv run pytest -q -m load tests/load`. LLM·Docker·네트워크 없이 돈다(GoldLibrary, InMemoryProductRepo, 임시 폴더의
SQLite 파일 운영 DB와 SqliteSaver, 실제 스레드 모드 실행기).

실제 스레드 경합이라 순서를 단언하지 않는다(순서는 U1~U3의 결정적 테스트가 맡는다). 순서와 무관한 결과만 본다:
- 1단계(A-01·A-02 동시): failed 0, 모든 첫 검토 payload가 같은 사양서의 gold 실행과 같다, review_no·doc_no 고유, 검토 건마다 체크포인트
- 2단계(승인 동시, 새 실행기): failed 0, 사양서별 결과의 묶음(연결 품번·신규·stale 수)이 같은 흐름을 차례로(동기 실행기) 돌린 결과와 같다,
  신규 품번은 서로 다르다, stale(duplicate_appeared)이 나온 사양서는 신규 등록이 정확히 하나다, 연결은 모두 그 확정 중복 품번이다
어느 사본이 이기는지는 단언하지 않는다. 소요 시간은 로그(INFO)로 남긴다. 가짜 LLM이라 실제 지연(LLM I/O 대기)은 재지 않는다(F6).
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from registry.api.app import create_app
from registry.api.deps import ApiServices
from registry.api.gates import ConcurrencyGate
from registry.api.runner import Runner
from registry.config import MAX_RUNNER_WORKERS, Settings, load_settings
from registry.context import Backend, build_backend
from registry.contracts import DraftView, ReviewPayload
from tests.api_util import Api
from tests.conftest import TEST_ENV
from tests.gold.conftest import REVIEW_SPECS, load_gold, run_gold

pytestmark = pytest.mark.load

log = logging.getLogger(__name__)

GOLD_ENV = {**TEST_ENV, "REGISTRY_BACKEND": "gold"}
COPIES = 3  # 사양서마다 올리는 사본 수(같은 부품 문서의 동시 처리, 6.4절)
IDS = ("review_id", "review_no", "doc_id", "doc_no")
DRAFT_ONLY = set(DraftView.model_fields) - set(ReviewPayload.model_fields)  # A-04가 payload에 더하는 필드
REVIEWER = "load"
Outcome = tuple[str, ...]  # 검토 건 하나의 결과(순서와 무관하게 셀 수 있는 모양)


@dataclass(frozen=True)
class Doc:
    stem: str
    review_id: str
    doc_id: str


def demo_settings(workers: int) -> Settings:
    base = load_settings(environ=GOLD_ENV, dotenv_path=None)
    return base.model_copy(update={"api": base.api.model_copy(update={"runner_workers": workers})})


@contextmanager
def serving(backend: Backend, settings: Settings, *, max_queue: int, sync: bool) -> Iterator[Api]:
    """실행기 하나와 그것을 쓰는 앱. 나가면 runner.close()(남은 작업을 모두 돌리고 끝난다)."""
    runner = Runner(backend.ctx, backend.open_graph, max_queue=max_queue, proposals=backend.proposals,
                    workers=settings.api.runner_workers, sync=sync)
    runner.start()
    svc = ApiServices(ctx=backend.ctx, runner=runner, settings=settings, proposals=backend.proposals,
                      ontology_versions=backend.ontology_versions,
                      download_gate=ConcurrencyGate(settings.api.max_concurrent_downloads),
                      batch_gate=ConcurrencyGate(settings.upload.batch.max_concurrent),
                      search_gate=ConcurrencyGate(settings.part_search.max_concurrent),
                      proposal_graphs=backend.proposal_graphs)
    try:
        yield Api(client=TestClient(create_app(svc)), services=svc)
    finally:
        runner.close()


def fan_out[T, R](workers: int, items: list[T], fn: Callable[[T], R]) -> list[R]:
    """요청 스레드 workers개로 동시에 보낸다(FastAPI def 라우트의 스레드 풀과 같은 모양). 결과는 items 순서다."""
    if workers == 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="load-client") as pool:
        return list(pool.map(fn, items))


def upload_and_process(api: Api, stem: str) -> Doc:
    gold = load_gold(stem)
    res = api.upload(gold["source"], **{k: v for k, v in gold["inputs"].items() if v})
    assert res.status_code == 201, res.text
    body = res.json()
    assert api.process(body["doc_id"]).status_code == 202
    return Doc(stem=stem, review_id=body["review_id"], doc_id=body["doc_id"])


def approve_body(draft: dict[str, Any]) -> dict[str, Any] | None:
    """승인할 수 있는 건(approve_blockers 없음, approve 허용)의 승인 본문. 확정 중복이 있으면 그 품번에 연결한다."""
    if draft["approve_blockers"] or "approve" not in draft["allowed_actions"]:
        return None
    body: dict[str, Any] = {"reviewer": REVIEWER, "review_round": draft["review_round"]}
    confirmed = sorted(d["part_no"] for d in draft["duplicates"] if d["verdict"] == "confirmed")
    if confirmed:
        body["link_to"] = confirmed[0]
    return body


def outcome(api: Api, doc: Doc, body: dict[str, Any] | None) -> Outcome:
    """('linked', 품번) / ('new',) / ('stale', 이슈 코드…) / (상태,). 신규 품번 값은 순서에 따라 달라서 넣지 않는다."""
    task = api.ops.get_review_task(doc.review_id)
    assert task is not None
    status = task["status"]
    if body is not None and status == "registered":
        return ("linked", str(task["part_no"])) if body.get("link_to") else ("new",)
    if body is not None:
        codes = sorted(i["code"] for i in api.draft(doc.review_id)["issues"] if i["stage"] == "register")
        return ("stale", *codes) if codes else (status,)
    return (status,)


def first_payload(api: Api, doc: Doc) -> dict[str, Any]:
    return {k: v for k, v in api.draft(doc.review_id).items() if k not in {*DRAFT_ONLY, *IDS}}


@dataclass
class Run:
    docs: list[Doc]
    first: dict[str, dict[str, Any]]  # review_id → 첫 검토 초안
    bodies: dict[str, dict[str, Any] | None]  # review_id → 승인 본문(승인하지 않으면 None)
    outcomes: dict[str, Outcome]
    new_part_nos: list[str]
    seconds: tuple[float, float]


def run_load(backend: Backend, settings: Settings, *, sync: bool) -> Run:
    """1단계: 24건 A-01·A-02 → 실행기 close. 2단계: 새 실행기로 승인 → close. sync면 같은 흐름을 차례로(기준 결과)."""
    workers = settings.api.runner_workers
    stems = [stem for _ in range(COPIES) for stem in REVIEW_SPECS]
    began = time.monotonic()
    with serving(backend, settings, max_queue=len(stems), sync=sync) as api:
        docs = fan_out(workers, stems, lambda stem: upload_and_process(api, stem))
        if sync:
            api.run()
    first_seconds = time.monotonic() - began
    with serving(backend, settings, max_queue=len(stems), sync=sync) as api:
        first = {d.review_id: api.draft(d.review_id) for d in docs}
        bodies = {d.review_id: approve_body(first[d.review_id]) for d in docs}
        todo = [(d.review_id, body) for d in docs if (body := bodies[d.review_id]) is not None]
        began = time.monotonic()
        replies = fan_out(workers, todo, lambda item: api.post(item[0], "approve", **item[1]))
        assert [r.status_code for r in replies] == [202] * len(todo), [r.text for r in replies if r.status_code != 202]
        if sync:
            api.run()
    second_seconds = time.monotonic() - began
    with serving(backend, settings, max_queue=1, sync=True) as api:  # 조회만(작업 없음)
        actions = [api.action(r.json()["action_id"]) for r in replies]
        assert [a["status"] for a in actions] == ["done"] * len(actions), actions
        outcomes = {d.review_id: outcome(api, d, bodies[d.review_id]) for d in docs}
        new_part_nos = [str(t["part_no"]) for d in docs if outcomes[d.review_id] == ("new",)
                        if (t := api.ops.get_review_task(d.review_id)) is not None]
        _assert_first_phase(api, backend, docs, first)
    return Run(docs=docs, first=first, bodies=bodies, outcomes=outcomes, new_part_nos=new_part_nos,
               seconds=(first_seconds, second_seconds))


def _assert_first_phase(api: Api, backend: Backend, docs: list[Doc], first: dict[str, dict[str, Any]]) -> None:
    """1단계 단언: 첫 검토가 모두 interrupt에서 멈췄고(failed 아님), 표시 번호가 고유하고, 체크포인트가 있다."""
    assert all(first[d.review_id]["review_round"] == 1 for d in docs)
    review_nos = [first[d.review_id]["review_no"] for d in docs]
    doc_nos = [first[d.review_id]["doc_no"] for d in docs]
    assert len(set(review_nos)) == len(docs) and len(set(doc_nos)) == len(docs)
    assert api.ops.duplicate_display_numbers() == {"review_no": [], "doc_no": []}
    with backend.open_graph() as graph:  # 실행기를 닫은 뒤 테스트 스레드에서만 연다(요청 스레드가 아니다)
        for d in docs:
            snap = graph.get_state({"configurable": {"thread_id": d.review_id}})
            assert snap.values and snap.values.get("review_id") == d.review_id, d


def by_stem(run: Run) -> dict[str, Counter[Outcome]]:
    found: dict[str, Counter[Outcome]] = {}
    for d in run.docs:
        found.setdefault(d.stem, Counter())[run.outcomes[d.review_id]] += 1
    return found


@pytest.fixture(scope="module")
def expected_first(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict[str, Any]]:
    """사양서별 gold 실행의 첫 검토 payload(gold test와 같은 비교, ID 제외)."""
    found: dict[str, dict[str, Any]] = {}
    for stem in REVIEW_SPECS:
        payload = run_gold(stem, tmp_path_factory.mktemp(stem)).payload
        assert payload is not None
        found[stem] = {k: v for k, v in payload.items() if k not in IDS}
    return found


@pytest.fixture(scope="module")
def reference() -> dict[str, Counter[Outcome]]:
    """같은 흐름을 작업 스레드 하나·동기 실행기로 차례로 돌린 사양서별 결과 묶음(기준)."""
    backend = build_backend(demo_settings(1))
    try:
        run = run_load(backend, demo_settings(1), sync=True)
        log.info("부하 확인 기준(동기, 작업 스레드 하나) 문서 %d건: 첫 검토까지 %.2f초, 승인 %.2f초", len(run.docs), *run.seconds)
        return by_stem(run)
    finally:
        backend.close()


@pytest.mark.parametrize("workers", [2, MAX_RUNNER_WORKERS])
def test_parallel_runner_matches_sequential(workers: int, expected_first: dict[str, dict[str, Any]],
                                            reference: dict[str, Counter[Outcome]]) -> None:
    settings = demo_settings(workers)
    backend = build_backend(settings)  # 데모: 임시 폴더의 SQLite 파일 운영 DB(조립 검사 P9를 지난다)
    try:
        run = run_load(backend, settings, sync=False)
    finally:
        backend.close()
    log.info("부하 확인 workers=%d 문서 %d건: 첫 검토까지 %.2f초, 승인 %d건 %.2f초", workers, len(run.docs),
             run.seconds[0], sum(b is not None for b in run.bodies.values()), run.seconds[1])
    assert len(run.docs) == COPIES * len(REVIEW_SPECS)
    for d in run.docs:  # 첫 검토 payload가 같은 사양서의 gold 실행과 같다
        assert {k: v for k, v in run.first[d.review_id].items() if k not in {*DRAFT_ONLY, *IDS}} == expected_first[d.stem], d
    assert all(o != ("failed",) for o in run.outcomes.values())
    assert by_stem(run) == reference  # 사양서별 결과 묶음이 차례로 돌린 것과 같다(어느 사본이 이기는지는 보지 않는다)
    assert len(set(run.new_part_nos)) == len(run.new_part_nos)  # 신규 품번은 모두 다르다
    for stem, counts in by_stem(run).items():
        if any(o[0] == "stale" for o in counts):  # 같은 부품 사본끼리: 하나만 신규, 나머지는 duplicate_appeared로 되돌아온다
            assert counts[("new",)] == 1 and all(o == ("stale", "duplicate_appeared") for o in counts if o[0] == "stale"), stem
    for d in run.docs:  # 연결은 모두 첫 검토의 확정 중복 품번이다
        body = run.bodies[d.review_id]
        if body is not None and body.get("link_to"):
            assert run.outcomes[d.review_id] == ("linked", body["link_to"]), d


def test_reference_has_new_stale_and_linked_outcomes(reference: dict[str, Counter[Outcome]]) -> None:
    """기준 결과가 확인할 거리를 담고 있다: 신규 등록, 사본끼리의 stale, 확정 중복 연결이 모두 있다(빈 비교가 아니다)."""
    kinds = {o[0] for counts in reference.values() for o in counts}
    assert {"new", "stale", "linked"} <= kinds
    assert all(sum(counts.values()) == COPIES for counts in reference.values())
