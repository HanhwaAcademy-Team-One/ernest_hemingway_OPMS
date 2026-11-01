"""단일 프로세스 실행기(PRD 9.2절 '실행기'). 작업 스레드 하나와 대기열.

process·apply·approve·reject·class 요청은 모두 작업(Job)으로 넣고 라우트는 바로 202를 돌려준다. 작업 본체는 CLI와 같은
service 함수다. 그래프와 체크포인터는 작업 스레드 안에서만 연다(API 요청 스레드는 체크포인터에 접근하지 않는다.
SQLite 연결의 스레드 문제를 구조로 피한다). 노드가 시작될 때마다 9.2절 단계 이름으로 review_task.current_stage를 기록한다.

온톨로지 제안(propose, CR-003 E21)은 파이프라인 작업이 아니다. review_task·api_action·current_stage를 쓰지 않고 그래프·체크포인터를
열지 않는다. 쓰기는 제안 행의 상태 전이 두 번(queued → running, running → 결과)뿐이다. Job.review_id는 로그용이다.

동기 모드(sync=True)는 테스트용이다. 작업은 대기열에 쌓이기만 하고, 테스트가 run_pending()을 부르는 때 그 스레드에서 돈다.
그래서 경합 테스트는 작업 순서를 테스트가 정한다(sleep에 기대지 않는다).
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal

from registry import service
from registry.context import RegistryContext, require
from registry.issues import ISSUE_CODES, issue_kind
from registry.ops_commands import PROPOSAL_RESET
from registry.proposals.records import ERROR_MESSAGES, GenerateFailed, ProposalDeps, ProposalErrorCode, ProposalStatus
from registry.service import Graph, RunResult

log = logging.getLogger(__name__)

JobKind = Literal["start", "retry", "apply", "approve", "reject", "class", "recheck", "propose"]
# 파이프라인 작업(그래프를 돌리고 review_task를 processing으로 바꾼다). propose는 여기 없다(E21).
# recheck(A-19, CR-004)는 다른 재개와 같이 service.resume_run으로 돈다
PIPELINE_KINDS: frozenset[JobKind] = frozenset({"start", "retry", "apply", "approve", "reject", "class", "recheck"})

# 노드 이름 → 9.2절 처리 단계. normalize는 validate로, 재추출은 extract로, stage_review는 review로, reserve_part_no는 register로
STAGE_OF_NODE: dict[str, str] = {
    "parse": "parse", "map_class": "map_class", "extract": "extract", "normalize": "validate", "validate": "validate",
    "dedupe": "dedupe", "stage_review": "review", "review": "review", "reserve_part_no": "register", "register": "register",
}
# 작업이 끝난 뒤의 상태 → 처리 단계(멈춘 곳)
STAGE_AFTER: dict[str, str] = {"in_review": "review", "needs_review": "review", "rejected": "review",
                               "registered": "register"}
# 생성 함수가 낼 수 있는 결과 상태(running → 이 상태). 그 밖이면 internal로 실패시킨다(R6)
RESULT_STATUSES: frozenset[ProposalStatus] = frozenset({"draft", "invalid"})
# 저장분을 버리고 review_action.payload에 남기는 작업(A-07·A-13)
DISCARDS_DRAFTS: frozenset[JobKind] = frozenset({"reject", "class"})


class QueueFull(RuntimeError):
    """대기열이 가득 찼다(settings.api.max_queue). 라우트는 429 QUEUE_FULL."""


@dataclass(frozen=True)
class Job:
    review_id: str
    kind: JobKind
    action_id: str | None = None  # 재개 작업(api_action)의 키. 처리 시작·다시 처리는 None
    decision: dict[str, Any] = field(default_factory=dict)  # 재개 값(ReviewDecisionIn 형식)
    proposal_id: str | None = None  # propose 작업의 제안 행. 이때 review_id는 로그용이다


def returned_issues(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """직전 요청이 안 된 이유: 새 payload의 feedback 이슈(issues.py 등록부). 재개 때 비워지므로 남은 것은 이번 작업이 만든 것이다."""
    return [i for i in (payload or {}).get("issues", []) if i["code"] in ISSUE_CODES and issue_kind(i["code"]) == "feedback"]


def action_result(result: RunResult) -> dict[str, Any]:
    payload = result.payload
    return {
        "review_status": result.status,
        "review_round": payload["review_round"] if payload else int(result.state.get("review_round") or 0),
        "part_no": result.state.get("part_no") if result.status == "registered" else None,
        "returned_issues": returned_issues(payload),
    }


class Runner:
    def __init__(self, ctx: RegistryContext, open_graph: Callable[[], AbstractContextManager[Graph]], *,
                 max_queue: int, proposals: ProposalDeps, sync: bool = False,
                 on_stage: Callable[[str, str], None] | None = None) -> None:
        self.ctx = ctx
        self.open_graph = open_graph
        self.proposals = proposals  # 제안 묶음(CR-003). propose 작업의 저장·생성 함수
        self.max_queue = max_queue
        self.sync = sync
        self.on_stage = on_stage  # (review_id, stage). 테스트가 작업 중간에 조회할 때 쓴다
        self._lock = threading.Lock()
        self._jobs: deque[Job] = deque()
        self._reserved = 0  # 자리를 잡았지만 아직 넣지 않은 작업
        self._wake = threading.Condition(self._lock)
        self._closed = False
        self._thread: threading.Thread | None = None
        self._stack = ExitStack()  # 동기 모드의 그래프(체크포인터)
        self._graph: Graph | None = None

    # ------------------------------------------------------------ 넣기

    @property
    def pending(self) -> int:
        """대기 중인 작업 수(돌고 있는 작업은 빼고, 자리를 잡은 작업은 넣는다)."""
        with self._lock:
            return len(self._jobs) + self._reserved

    @contextmanager
    def slot(self) -> Iterator[Callable[[Job], None]]:
        """대기열 자리를 먼저 잡는다(가득 차면 QueueFull). 안에서 운영 DB에 쓰고 submit(job)으로 넣는다.
        submit하지 않고 나가면(예외 포함) 자리를 돌려준다."""
        with self._lock:
            if self._closed:
                raise RuntimeError("실행기가 닫혔다")
            if len(self._jobs) + self._reserved >= self.max_queue:
                raise QueueFull(f"대기열이 가득 찼다({self.max_queue}건)")
            self._reserved += 1
        submitted = False

        def submit(job: Job) -> None:
            nonlocal submitted
            if submitted:
                raise RuntimeError("자리 하나에 작업 하나")
            # 파이프라인 작업을 넣는 순간 processing(9.2절 '상태'). 그래프가 interrupt에서 멈추면 service가 in_review로 되돌린다.
            # propose는 검토 건을 '처리 중'으로 바꾸지 않는다(E21)
            if job.kind in PIPELINE_KINDS:
                require(self.ctx.ops, "ops").update_review_task(job.review_id, status="processing", failed_reason=None)
            with self._lock:
                self._reserved -= 1
                self._jobs.append(job)
                submitted = True
                self._wake.notify()

        try:
            yield submit
        finally:
            if not submitted:
                with self._lock:
                    self._reserved -= 1

    # ------------------------------------------------------------ 돌리기

    def start(self) -> None:
        """작업 스레드를 띄운다(동기 모드에서는 띄우지 않는다)."""
        if self.sync or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="registry-runner", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        with self.open_graph() as graph:  # 체크포인터 연결은 이 스레드에서만 쓴다
            while True:
                with self._lock:
                    while not self._jobs and not self._closed:
                        self._wake.wait()
                    if self._closed and not self._jobs:
                        return
                    job = self._jobs.popleft()
                self.execute(graph, job)

    def run_pending(self) -> int:
        """동기 모드: 쌓인 작업을 이 스레드에서 차례로 돌린다. 돌린 수를 돌려준다.
        그래프(체크포인터)는 파이프라인 작업이 처음 올 때 연다(propose만 돌면 열지 않는다)."""
        if not self.sync:
            raise RuntimeError("run_pending은 동기 모드에서만 쓴다")
        done = 0
        while True:
            with self._lock:
                if not self._jobs:
                    return done
                job = self._jobs.popleft()
            if job.kind in PIPELINE_KINDS and self._graph is None:
                self._graph = self._stack.enter_context(self.open_graph())
            self.execute(self._graph, job)
            done += 1

    def execute(self, graph: Graph | None, job: Job) -> None:
        try:
            if job.kind in PIPELINE_KINDS:
                if graph is None:
                    raise RuntimeError("파이프라인 작업에 그래프가 없다")
                self._execute(graph, job)
            else:
                self._execute_proposal(job)
        except Exception:  # 기록 단계의 실패도 작업 스레드를 멈추지 않는다
            log.exception("작업 기록 실패: %s %s", job.kind, job.review_id)

    def _execute(self, graph: Graph, job: Job) -> None:
        ops = require(self.ctx.ops, "ops")
        if job.action_id:
            ops.update_action(job.action_id, status="running")

        def on_node(name: str) -> None:
            stage = STAGE_OF_NODE.get(name)
            if stage is None:
                return
            ops.update_review_task(job.review_id, current_stage=stage)
            if self.on_stage is not None:
                self.on_stage(job.review_id, stage)

        try:
            result = self._run(graph, job, on_node)
        except Exception as exc:  # 작업 하나의 실패가 실행기를 멈추지 않는다. 상태는 CLI와 같이 failed로 남긴다
            log.exception("작업 실패: %s %s", job.kind, job.review_id)
            reason = f"{type(exc).__name__}: {exc}"
            ops.update_review_task(job.review_id, status="failed", failed_reason=reason)
            if job.action_id:
                ops.update_action(job.action_id, status="failed", error=reason)
            return
        stage = STAGE_AFTER.get(result.status)
        if stage is not None:
            ops.update_review_task(job.review_id, current_stage=stage)
        if job.action_id and job.kind in DISCARDS_DRAFTS:
            ops.discard_draft_edits(job.review_id, job.action_id)
        if job.action_id:
            ops.update_action(job.action_id, status="done", result=action_result(result))

    # ------------------------------------------------------------ 온톨로지 제안(propose)

    def _execute_proposal(self, job: Job) -> None:
        """queued → running → draft·invalid(또는 failed). 전이에 지면(reset·시작 정리) 로그만 남긴다(E38).
        예외 원문은 로그에만 남기고 행에는 닫힌 오류 코드와 고정 문장만 쓴다(E42).
        running으로 바꾼 뒤의 예외(행 읽기·결과 기록의 운영 DB 오류 등)는 failed(internal)로 남긴다(BUG-002).
        그 실패 기록마저 실패하면 로그만 남긴다. 행은 시작 정리(fail_stale)나 reset 명령이 정리한다."""
        if job.proposal_id is None:
            raise RuntimeError(f"propose 작업에 proposal_id가 없다: {job}")
        pid = job.proposal_id
        if not self.proposals.store.transition(pid, from_={"queued"}, to="running"):
            log.warning("제안 작업을 시작하지 않음(이미 다른 상태): %s 검토 %s", pid, job.review_id)
            return
        try:
            self._finish_proposal(job, pid)
        except Exception:  # 행이 running에 갇히지 않게 한다(BUG-002)
            log.exception("제안 작업 기록 중 예외: %s 검토 %s", pid, job.review_id)
            try:
                self._fail_proposal(job, "internal")
            except Exception:
                log.exception("제안 실패도 쓰지 못함. 서버 시작 정리나 `%s`로 정리한다: %s 검토 %s",
                              PROPOSAL_RESET, pid, job.review_id)

    def _finish_proposal(self, job: Job, pid: str) -> None:
        """running인 제안 행을 읽어 생성하고 결과(draft·invalid 또는 failed)를 쓴다."""
        store, generate = self.proposals.store, self.proposals.generate
        record = store.get(pid)
        if record is None:
            log.error("제안 행이 없다: %s", pid)
            self._fail_proposal(job, "internal")
            return
        try:
            result = generate(record)
        except GenerateFailed as exc:
            log.warning("제안 생성 실패: %s 검토 %s %s %s", pid, job.review_id, exc.code, exc.detail)
            self._fail_proposal(job, exc.code)
            return
        except Exception:
            log.exception("제안 생성 중 예외: %s 검토 %s", pid, job.review_id)
            self._fail_proposal(job, "internal")
            return
        if result.status not in RESULT_STATUSES:  # 전이 거부(ValueError)를 reset 패배로 오해하는 로그를 막는다(R6)
            log.error("생성 함수가 결과 상태가 아닌 값을 냈다: %s 검토 %s %r", pid, job.review_id, result.status)
            self._fail_proposal(job, "internal")
            return
        written = store.transition(pid, from_={"running"}, to=result.status, draft=result.draft,
                                   check_result=result.check_result, llm_output=result.llm_output,
                                   new_codes=list(result.new_codes), target_class=result.target_class,
                                   trace_id=result.trace_id)
        if not written:
            log.warning("제안 결과를 쓰지 않음(reset·시작 정리에 짐): %s 검토 %s", pid, job.review_id)

    def _fail_proposal(self, job: Job, code: ProposalErrorCode) -> None:
        assert job.proposal_id is not None
        if not self.proposals.store.transition(job.proposal_id, from_={"running"}, to="failed", error_code=code,
                                               error=ERROR_MESSAGES[code]):
            log.warning("제안 실패를 쓰지 않음(reset·시작 정리에 짐): %s 검토 %s", job.proposal_id, job.review_id)

    # ------------------------------------------------------------ 파이프라인

    def _run(self, graph: Graph, job: Job, on_node: service.OnNode) -> RunResult:
        if job.kind == "start":
            return service.start_document(graph, self.ctx, job.review_id, on_node=on_node)
        if job.kind == "retry":
            return service.retry_run(graph, self.ctx, job.review_id, on_node=on_node)
        return service.resume_run(graph, self.ctx, job.review_id, job.decision, on_node=on_node)

    # ------------------------------------------------------------ 닫기

    def close(self) -> None:
        """남은 작업을 마저 돌리고 작업 스레드와 그래프(체크포인터 연결)를 닫는다."""
        with self._lock:
            self._closed = True
            self._wake.notify_all()
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        self._stack.close()
        self._graph = None
