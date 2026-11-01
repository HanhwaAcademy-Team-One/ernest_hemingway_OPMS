"""단일 프로세스 실행기(PRD 9.2절 '실행기'). 작업 스레드 api.runner_workers개와 대기열(JobQueue, CR-008).

process·apply·approve·reject·class 요청은 모두 작업(Job)으로 넣고 라우트는 바로 202를 돌려준다. 작업 본체는 CLI와 같은
service 함수다. 노드가 시작될 때마다 9.2절 단계 이름으로 review_task.current_stage를 기록한다.

병렬(CR-008 P1·P3): 병렬의 단위는 문서(검토 건)다. 같은 review_id의 작업은 종류와 상관없이 동시에 돌지 않는다(I1,
MemoryJobQueue가 지킨다). 그래서 한 thread_id에 그래프가 둘 돌지 않고, 실행기가 한 검토 건의 운영 DB 행을 동시에 쓰지 않는다.

그래프·체크포인터(CR-008 P5): start()에서 한 번 열고 모든 작업 스레드가 같이 쓴다. 열기에 실패하면 start()가 그 예외를
그대로 올린다(앱 시작 실패, D8). SqliteSaver의 안내문은 '가벼운 동기용이고 여러 스레드로 확장되지 않는다(does not scale to
multiple threads)'고 한다. 이것은 성능 안내이고 정확성 문제가 아니라고 판단한다. 연결은 check_same_thread=False로 열리고,
모든 접근(get_tuple·put·put_writes, setup부터 커밋까지)이 cursor()의 self.lock 안에서 돈다. 그래서 여러 스레드가 같이 쓰면
잠금으로 직렬화된다. 체크포인트 쓰기는 작아 LLM 대기(문서당 약 9초)에 비하면 직렬화 비용은 무시할 만하다. 이 판단은 라이브러리
내부 구조에 기대므로 tests/unit/test_runner.py의 체크포인터 잠금 회귀 테스트가 langgraph-checkpoint-sqlite를 올릴 때마다
'cursor()가 잠금 안에서 돈다'를 확인한다. 체크포인터는 API 요청 스레드가 쓰지 않는다(CLAUDE.md).
SqliteSaver.lock은 재진입하지 않는 잠금(threading.Lock)이고 list()는 잠금을 쥔 채 결과를 하나씩 내준다(yield). 그래서
checkpointer.list·graph.get_state_history를 끝까지 읽지 않고 멈추는 호출(첫 개만 보기 등)은 금지다. 같은 스레드의 다음 접근과
다른 작업 스레드가 모두 그 잠금에서 멈춘다(교착).
PostgreSQL 운영 DB면 체크포인터는 같은 DB의 langgraph 스키마에 쓰는 PostgresSaver다(CR-009 G18·G19). 같은 판단이 선다:
PostgresSaver도 저장기 잠금(threading.Lock, 재진입 안 함) 하나를 두고, 모든 접근(_cursor)이 그 잠금을 쥔 채 psycopg 풀에서
연결을 빌려 자동 커밋으로 끝낸다(get_tuple·put·put_writes는 호출 하나가 잠금 안에서 끝난다). 그래서 작업 스레드가 저장기
하나를 같이 써도 잠금으로 직렬화되고, 풀(settings.postgres.checkpointer_pool_size)은 연결을 하나씩만 쓴다(나머지는 끊긴 연결
교체 여유). list()도 잠금을 쥔 채 yield하므로 위의 '끝까지 읽기' 규칙이 그대로다. 이 판단은
tests/postgres/test_checkpointer_pg.py의 잠금 회귀 테스트가 langgraph-checkpoint-postgres를 올릴 때마다 확인한다.

실패 기록(CR-008 P19): 작업이 예외로 끝나면 review_task를 processing일 때만 failed로 바꾼다. 다른 쪽(다른 작업·CLI)이 이미
in_review·registered로 끝냈으면 덮지 않는다. RunAlreadyStarted(이미 시작된 thread)도 같다.

온톨로지 제안(propose, CR-003 E21)은 파이프라인 작업이 아니다. review_task·api_action·current_stage를 쓰지 않고 그래프·체크포인터를
쓰지 않는다. 쓰기는 제안 행의 상태 전이 두 번(queued → running, running → 결과)뿐이다. 같은 검토 건의 파이프라인 작업과는
대기열이 직렬로 돌린다(P3).

동기 모드(sync=True)는 테스트용이다. 작업은 대기열에 쌓이기만 하고, 테스트가 run_pending()을 부르는 때 그 스레드에서 돈다.
그래서 경합 테스트는 작업 순서를 테스트가 정한다(sleep에 기대지 않는다). 동기 모드의 그래프는 첫 파이프라인 작업 때 연다.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from typing import Any

from registry import service
from registry.api.job_queue import Job, JobKind, JobQueue, MemoryJobQueue, QueueClosed, QueueFull
from registry.context import RegistryContext, require
from registry.issues import ISSUE_CODES, issue_kind
from registry.ops_commands import PROPOSAL_RESET
from registry.proposals.records import ERROR_MESSAGES, GenerateFailed, ProposalDeps, ProposalErrorCode, ProposalStatus
from registry.service import Graph, RunResult
from registry.stores.ops_repo import OpsRepo

log = logging.getLogger(__name__)

# Job·JobKind·QueueFull·QueueClosed는 api/job_queue.py에 있다. 여기서 다시 내보낸다(requests.py 등의 import 경로 유지)
__all__ = ["DISCARDS_DRAFTS", "PIPELINE_KINDS", "RESULT_STATUSES", "STAGE_AFTER", "STAGE_OF_NODE", "Job", "JobKind",
           "QueueClosed", "QueueFull", "Runner", "action_result", "returned_issues"]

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
                 max_queue: int, proposals: ProposalDeps, workers: int = 1, sync: bool = False,
                 on_stage: Callable[[str, str], None] | None = None) -> None:
        if workers < 1:
            raise ValueError("작업 스레드는 하나 이상이다")
        self.ctx = ctx
        self.open_graph = open_graph
        self.proposals = proposals  # 제안 묶음(CR-003). propose 작업의 저장·생성 함수
        self.max_queue = max_queue
        self.workers = workers  # 작업 스레드 수(settings.api.runner_workers). 동기 모드에서는 쓰지 않는다
        self.sync = sync
        self.on_stage = on_stage  # (review_id, stage). 테스트가 작업 중간에 조회할 때 쓴다
        self._queue: JobQueue = MemoryJobQueue(max_queue)
        self._threads: list[threading.Thread] = []
        self._stack = ExitStack()  # 그래프(체크포인터). 스레드 모드는 start(), 동기 모드는 첫 파이프라인 작업 때 연다
        self._graph: Graph | None = None

    # ------------------------------------------------------------ 넣기

    @property
    def pending(self) -> int:
        """대기 중인 작업 수(돌고 있는 작업은 빼고, 자리를 잡은 작업은 넣는다)."""
        return self._queue.pending

    @property
    def worker_names(self) -> tuple[str, ...]:
        """살아 있는 작업 스레드 이름(start 전·close 뒤·동기 모드는 빈 값)."""
        return tuple(t.name for t in self._threads if t.is_alive())

    @contextmanager
    def slot(self) -> Iterator[Callable[[Job], None]]:
        """대기열 자리를 먼저 잡는다(가득 차면 QueueFull, 닫혔으면 QueueClosed). 안에서 운영 DB에 쓰고 submit(job)으로 넣는다.
        submit하지 않고 나가면(예외 포함) 자리를 돌려준다.
        submit은 운영 DB에 쓰지 않는다(B2-FIX R2, 8.4절 규칙 6). 파이프라인 작업의 '처리 중' 진입은 넣는 쪽이 자리 안에서
        조건부 전이(service.claim_review, create_action(claim=…))로 먼저 이긴다. 넣기가 실패하면 그 진입을 되돌리는 것도
        넣는 쪽의 일이다(requests._submit_claimed). propose는 '처리 중'으로 바꾸지 않는다(E21)."""
        with self._queue.slot() as put:
            submitted = False

            def submit(job: Job) -> None:
                nonlocal submitted
                if submitted:
                    raise RuntimeError("자리 하나에 작업 하나")
                put(job)
                submitted = True

            yield submit

    # ------------------------------------------------------------ 돌리기

    def start(self) -> None:
        """그래프(체크포인터)를 한 번 열고 작업 스레드 workers개를 띄운다(P5). 열기 실패는 그대로 올린다(앱 시작 실패, D8).
        동기 모드에서는 아무것도 하지 않는다."""
        if self.sync or self._threads:
            return
        self._graph = self._stack.enter_context(self.open_graph())
        for index in range(self.workers):
            thread = threading.Thread(target=self._loop, name=f"registry-runner-{index + 1}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def _loop(self) -> None:
        while (job := self._queue.take(block=True)) is not None:
            try:
                self.execute(self._graph, job)  # 예외를 밖으로 내지 않는다
            finally:
                self._queue.done(job)  # 실패해도 그 검토 건의 다음 작업이 막히지 않게

    def run_pending(self) -> int:
        """동기 모드: 쌓인 작업을 이 스레드에서 차례로 돌린다(같은 검토 건은 넣은 순서). 돌린 수를 돌려준다.
        그래프(체크포인터)는 파이프라인 작업이 처음 올 때 연다(propose만 돌면 열지 않는다)."""
        if not self.sync:
            raise RuntimeError("run_pending은 동기 모드에서만 쓴다")
        count = 0
        while (job := self._queue.take(block=False)) is not None:
            try:
                if job.kind in PIPELINE_KINDS and self._graph is None:
                    self._graph = self._stack.enter_context(self.open_graph())
                self.execute(self._graph, job)
            finally:
                self._queue.done(job)
            count += 1
        return count

    def execute(self, graph: Graph | None, job: Job) -> None:
        """작업 하나. 시작·끝 로그(P12: 종류, review_id, 작업 스레드, 대기·실행 시간, 결과)를 남긴다. 문서 내용은 남기지 않는다."""
        began = time.monotonic()
        thread = threading.current_thread().name
        log.info("작업 시작: %s %s 스레드 %s 대기 %.3f초", job.kind, job.review_id, thread, began - job.enqueued_at)
        outcome = "error"
        try:
            if job.kind in PIPELINE_KINDS:
                if graph is None:
                    raise RuntimeError("파이프라인 작업에 그래프가 없다")
                outcome = self._execute(graph, job)
            else:
                outcome = self._execute_proposal(job)
        except Exception:  # 기록 단계의 실패도 작업 스레드를 멈추지 않는다
            log.exception("작업 기록 실패: %s %s", job.kind, job.review_id)
        finally:
            log.info("작업 끝: %s %s 스레드 %s 대기 %.3f초 실행 %.3f초 결과 %s", job.kind, job.review_id, thread,
                     began - job.enqueued_at, time.monotonic() - began, outcome)

    def _execute(self, graph: Graph, job: Job) -> str:
        """파이프라인 작업. 결과 상태(검토 건 status, 실패면 failed)를 돌려준다."""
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
        except Exception as exc:  # RunAlreadyStarted 포함. 작업 하나의 실패가 실행기를 멈추지 않는다
            log.exception("작업 실패: %s %s", job.kind, job.review_id)
            reason = f"{type(exc).__name__}: {exc}"
            self._record_failure(ops, job, reason)
            if job.action_id:
                ops.update_action(job.action_id, status="failed", error=reason)
            return "failed"
        stage = STAGE_AFTER.get(result.status)
        if stage is not None:
            ops.update_review_task(job.review_id, current_stage=stage)
        if job.action_id and job.kind in DISCARDS_DRAFTS:
            ops.discard_draft_edits(job.review_id, job.action_id)
        if job.action_id:
            ops.update_action(job.action_id, status="done", result=action_result(result))
        return result.status

    @staticmethod
    def _record_failure(ops: OpsRepo, job: Job, reason: str) -> None:
        """자기가 쥔 processing일 때만 failed(P19). 다른 쪽이 이미 in_review·registered로 끝냈으면 덮지 않는다.
        그래프 실행 중의 예외는 service._drive가 같은 조건으로 먼저 failed를 쓰므로, 이미 failed면 조용히 넘어간다."""
        if ops.transition_review_task(job.review_id, from_={"processing"}, to="failed", failed_reason=reason):
            return
        task = ops.get_review_task(job.review_id)
        status = task["status"] if task else None
        if status != "failed":
            log.warning("작업 실패를 상태에 쓰지 않음(이미 다른 상태 %s): %s %s", status, job.kind, job.review_id)

    # ------------------------------------------------------------ 온톨로지 제안(propose)

    def _execute_proposal(self, job: Job) -> str:
        """queued → running → draft·invalid(또는 failed). 전이에 지면(reset·시작 정리) 로그만 남긴다(E38).
        예외 원문은 로그에만 남기고 행에는 닫힌 오류 코드와 고정 문장만 쓴다(E42).
        running으로 바꾼 뒤의 예외(행 읽기·결과 기록의 운영 DB 오류 등)는 failed(internal)로 남긴다(BUG-002).
        그 실패 기록마저 실패하면 로그만 남긴다. 행은 시작 정리(fail_stale)나 reset 명령이 정리한다.
        돌려주는 값은 로그용 결과(P12): 결과 상태, failed, 시작하지 않았으면 skipped, 결과를 쓰지 못했으면 lost."""
        if job.proposal_id is None:
            raise RuntimeError(f"propose 작업에 proposal_id가 없다: {job}")
        pid = job.proposal_id
        if not self.proposals.store.transition(pid, from_={"queued"}, to="running"):
            log.warning("제안 작업을 시작하지 않음(이미 다른 상태): %s 검토 %s", pid, job.review_id)
            return "skipped"
        try:
            return self._finish_proposal(job, pid)
        except Exception:  # 행이 running에 갇히지 않게 한다(BUG-002)
            log.exception("제안 작업 기록 중 예외: %s 검토 %s", pid, job.review_id)
            try:
                self._fail_proposal(job, "internal")
            except Exception:
                log.exception("제안 실패도 쓰지 못함. 서버 시작 정리나 `%s`로 정리한다: %s 검토 %s",
                              PROPOSAL_RESET, pid, job.review_id)
            return "failed"

    def _finish_proposal(self, job: Job, pid: str) -> str:
        """running인 제안 행을 읽어 생성하고 결과(draft·invalid 또는 failed)를 쓴다."""
        store, generate = self.proposals.store, self.proposals.generate
        record = store.get(pid)
        if record is None:
            log.error("제안 행이 없다: %s", pid)
            self._fail_proposal(job, "internal")
            return "failed"
        try:
            result = generate(record)
        except GenerateFailed as exc:
            log.warning("제안 생성 실패: %s 검토 %s %s %s", pid, job.review_id, exc.code, exc.detail)
            self._fail_proposal(job, exc.code)
            return "failed"
        except Exception:
            log.exception("제안 생성 중 예외: %s 검토 %s", pid, job.review_id)
            self._fail_proposal(job, "internal")
            return "failed"
        if result.status not in RESULT_STATUSES:  # 전이 거부(ValueError)를 reset 패배로 오해하는 로그를 막는다(R6)
            log.error("생성 함수가 결과 상태가 아닌 값을 냈다: %s 검토 %s %r", pid, job.review_id, result.status)
            self._fail_proposal(job, "internal")
            return "failed"
        written = store.transition(pid, from_={"running"}, to=result.status, draft=result.draft,
                                   check_result=result.check_result, llm_output=result.llm_output,
                                   new_codes=list(result.new_codes), target_class=result.target_class,
                                   trace_id=result.trace_id)
        if not written:
            log.warning("제안 결과를 쓰지 않음(reset·시작 정리에 짐): %s 검토 %s", pid, job.review_id)
            return "lost"
        return result.status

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
        """대기열을 닫고, 모든 작업 스레드가 남은 작업을 마칠 때까지 기다린 뒤 그래프(체크포인터 연결)를 닫는다.
        닫는 순서는 실행기 → 그래프이고, 운영 DB·임시 폴더는 그 뒤에 조립(Backend.close)이 닫는다(CR-008 R7)."""
        self._queue.close()
        for thread in self._threads:
            thread.join()
        self._threads = []
        self._stack.close()
        self._graph = None
