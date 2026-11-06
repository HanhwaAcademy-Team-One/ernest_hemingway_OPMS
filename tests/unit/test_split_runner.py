"""분할 확인 대기와 실행기·자동 시작(CR-012 3.4절 흐름 3~7, 6.3절, 7.1절 '자동 시작'·'분할 확인 ①').

동기 실행기라 스레드를 띄우지 않고 feed_once()와 run()을 테스트가 부르는 순서대로 돌린다(sleep 없음).
문서는 품명 칸 없이 속성 머리글만 있는 표라 운영 파서에 품명 단어를 넘기지 않는 api_util 조립에서도 같은 분할이 나온다.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest

from registry import service
from registry.api.auto_start import AutoStarter
from registry.config import AutoStartSettings
from registry.split import SplitDecision
from tests.api_util import Api, ApiFactory, api_factory
from tests.fakes import FakeLLM

PART_TABLE = "| 규격 | 길이 | 재질 |\n| --- | --- | --- |\n| M10 | 50 | SUS304 |\n| M8 | 30 | SUS304 |\n| M6 | 20 | SUS304 |\n"
ONE_SPEC = "# spec\n"  # 애매함 없는 하나짜리 문서


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def starter(api: Api, max_waiting: int = 2) -> AutoStarter:
    return AutoStarter(api.services, AutoStartSettings(enabled=True, max_waiting=max_waiting, retry_seconds=30))


def upload(api: Api, name: str, content: str) -> str:
    res = api.upload(name, data=content.encode())
    assert res.status_code == 201, res.text
    return str(res.json()["review_id"])


def status_of(api: Api, review_id: str) -> str:
    task = api.ops.get_review_task(review_id)
    assert task is not None
    return task["status"]


def doc_id_of(api: Api, review_id: str) -> str:
    task = api.ops.get_review_task(review_id)
    assert task is not None
    return task["doc_id"]


def candidates(api: Api, review_id: str) -> list[str]:
    return [t["review_id"] for t in api.ops.tasks_of_doc(doc_id_of(api, review_id))]


def test_pending_job_ends_without_a_stage_and_the_review_stays_uploaded(make: ApiFactory,
                                                                         caplog: pytest.LogCaptureFixture) -> None:
    stages: list[str] = []
    api = make(llm=FakeLLM.from_gold("spec_03_bom_sts"), on_stage=lambda _rid, stage: stages.append(stage))
    review_id = upload(api, "parts.md", PART_TABLE)
    with caplog.at_level(logging.INFO, logger="registry.api.runner"):
        assert starter(api).feed_once() == 1
        assert api.run() == 1
    task = api.ops.get_review_task(review_id)
    assert task is not None and (task["status"], task["current_stage"]) == ("uploaded", None)
    assert stages == []  # 어떤 노드도 시작하지 않았고, 결과 상태 uploaded는 처리 단계를 쓰지 않는다
    assert any("작업 끝" in r.message and "결과 uploaded" in r.message for r in caplog.records)
    assert api.services.runner.pending == 0
    doc = api.ops.get_source_doc(task["doc_id"])
    assert doc is not None and doc["plan_status"] == "proposed" and len(candidates(api, review_id)) == 1


def test_auto_start_skips_a_pending_document_but_starts_the_others(make: ApiFactory) -> None:
    api = make(llm=FakeLLM.from_gold("spec_03_bom_sts"))
    pending = upload(api, "parts.md", PART_TABLE)
    assert starter(api).feed_once() == 1 and api.run() == 1  # 후보 1이 분할 확인 대기로 돌아왔다
    assert status_of(api, pending) == "uploaded"
    assert starter(api).feed_once() == 0  # 확인 대기 문서의 후보 1은 꺼내지 않는다
    other = upload(api, "other.md", ONE_SPEC)
    assert starter(api).feed_once() == 1  # 다른 문서만 시작한다
    assert (status_of(api, pending), status_of(api, other)) == ("uploaded", "processing")


def test_confirmation_makes_auto_start_take_the_candidates_in_number_order(make: ApiFactory) -> None:
    api = make(llm=FakeLLM.from_gold("spec_03_bom_sts"))
    first = upload(api, "parts.md", PART_TABLE)
    assert starter(api).feed_once() == 1 and api.run() == 1
    service.confirm_split(api.services.ctx, doc_id_of(api, first), SplitDecision(action="split"), decided_by="김담당")
    ids = candidates(api, first)
    assert len(ids) == 3 and ids[0] == first
    assert [status_of(api, r) for r in ids] == ["uploaded"] * 3
    assert starter(api, max_waiting=2).feed_once() == 2  # 자리 둘: 후보 1, 2 (후보 번호 순)
    assert [status_of(api, r) for r in ids] == ["processing", "processing", "uploaded"]
    assert api.run() == 2
    assert all(status_of(api, r) != "processing" for r in ids[:2])
    assert starter(api, max_waiting=2).feed_once() == 1  # 남은 후보 3
    assert status_of(api, ids[2]) == "processing"
    assert api.run() == 1
    assert [api.ops.get_review_task(r)["candidate_no"] for r in ids] == [1, 2, 3]  # type: ignore[index]


def test_confirmed_first_candidate_runs_the_graph_in_the_runner(make: ApiFactory) -> None:
    """확인 뒤 후보 1의 작업은 계획 단계를 지나 기록된 계획으로 그래프를 돈다(다시 확인 대기가 되지 않는다)."""
    stages: list[str] = []
    api = make(llm=FakeLLM.from_gold("spec_03_bom_sts"), on_stage=lambda _rid, stage: stages.append(stage))
    first = upload(api, "parts.md", PART_TABLE)
    starter(api).feed_once()
    api.run()
    service.confirm_split(api.services.ctx, doc_id_of(api, first), SplitDecision(action="no_split"), decided_by="김담당")
    assert starter(api).feed_once() == 1 and api.run() == 1
    assert status_of(api, first) in {"in_review", "needs_review"} and stages[:1] == ["parse"]
