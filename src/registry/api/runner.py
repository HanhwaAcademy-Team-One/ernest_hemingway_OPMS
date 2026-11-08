"""단일 프로세스 실행기(PRD 9.2절 '실행기'). 작업 스레드 api.runner_workers개와 대기열(JobQueue, CR-008).

process·apply·approve·reject·class 요청은 모두 작업(Job)으로 넣고 라우트는 바로 202를 돌려준다. 작업 본체는 CLI와 같은
service 함수다. 노드가 시작될 때마다 9.2절 단계 이름으로 review_task.current_stage를 기록한다.

병렬(CR-008 P1·P3): 병렬의 단위는 문서(검토 건)다. 같은 review_id의 작업은 종류와 상관없이 동시에 돌지 않는다(I1,
대기열이 지킨다). 그래서 한 thread_id에 그래프가 둘 돌지 않고, 실행기가 한 검토 건의 운영 DB 행을 동시에 쓰지 않는다.

대기열(CR-009 G21): 조립이 넘긴다(Runner(queue=…)). 없으면 MemoryJobQueue(테스트·데모·SQLite 운영 DB). PostgreSQL 운영 DB면
영속 큐(stores/job_store.SqlJobQueue)이고 꺼낸 작업은 임대다. 실행기는 쓰기 앞마다 펜스(queue.assert_held(job))를 부른다:
첫 쓰기(api_action running) 앞, service 실행 함수의 fence 인자(노드 시작·payload·결과·실패 기록 앞), 결과 뒤 자기 쓰기 앞,
실패 기록(_record_failure·update_action(failed)) 앞. LeaseLost는 실패가 아니라 포기다(G42): 아무것도 쓰지 않고
queue.done(job, abandoned=True)만 부른다. 다른 예외로 끝났더라도 실패 기록 앞의 펜스가 LeaseLost를 내면 같은 포기다.
다시 꺼낸 작업(attempt ≥ 2, 회수·포기 뒤)은 job_recovery.plan이 정한 대로 돌린다. 그래프가 이미 review interrupt에서 멈춘
start·retry는 다시 돌리지 않는다(settle, B3-FIX-B). 회수된 파이프라인 작업은 모두 먼저 queue.enter_recovered로 쓰기 세션
하나에서 펜스·'같은 검토 건에 나중에 넣은 살아 있는 작업 없음'·'다른 진행 중 api_action 없음'·{in_review, processing} →
processing 조건부 진입을 한다(G25 ④. 지면 시작하지 않는다). settle은 그 진입 뒤 빠진 payload를 체크포인트에서 채우고 자기
processing을 in_review(결과 필드)로 되돌린다(b3-fc, 25 B3-FIX-B 확인 D1: 넣을 때 processing을 잡은 retry가 그것을 남겼다).
진입하지 않은 재개 작업의 api_action은 바로 failed(RECOVERY_SKIPPED)로 쓴다(25 사소 S1). propose는 다시 돌리지 않고 제안을
failed(server_restarted)로 바꾼다. propose도 제안 행을 쓰기 앞마다 펜스를 부른다(25 R1).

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
in_review·registered로 끝냈으면 덮지 않는다. RunAlreadyStarted(이미 시작된 thread)도 같다. 첫 쓰기(api_action running)의 실패도
같은 실패 기록을 탄다. 그래프가 끝난 뒤 실행기 자신의 쓰기(처리 단계·저장분·api_action done)가 실패하면 검토 건 상태는 결과
그대로 두고 api_action만 failed로 쓴다(재개 결과는 GET /actions로만 판정한다). 실패 기록마저 쓰지 못하면(UNRECORDED) 작업 행을
done으로 끝내지 않고 포기처럼 돌려놓는다(영속 큐는 회수가 잇는다).

온톨로지 제안(propose, CR-003 E21)은 파이프라인 작업이 아니다. review_task·api_action·current_stage를 쓰지 않고 그래프·체크포인터를
쓰지 않는다. 쓰기는 제안 행의 상태 전이 두 번(queued → running, running → 결과)뿐이다. 같은 검토 건의 파이프라인 작업과는
대기열이 직렬로 돌린다(P3). 파이프라인 작업이 검토 대기로 끝나면 작업 행을 끝낸 뒤 subscribe_review로 건 함수를 부른다.
제안 자동 요청(api/auto_propose.py, KAN-88)이 그 자리에서 propose를 넣는다(실행기는 판단하지 않는다).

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

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver

from registry import job_recovery, service
from registry.context import RegistryContext, require
from registry.issues import ISSUE_CODES, issue_kind
from registry.jobs import PIPELINE_KINDS, Job, JobKind, JobQueue, LeaseLost, MemoryJobQueue, QueueClosed, QueueFull
from registry.ops_commands import PROPOSAL_RESET
from registry.proposals.records import ERROR_MESSAGES, GenerateFailed, ProposalDeps, ProposalErrorCode, ProposalStatus
from registry.service import Graph, RunResult
from registry.stores.ops_repo import OpsRepo, TaskStatus

log = logging.getLogger(__name__)

# Job·JobKind·QueueFull·QueueClosed·PIPELINE_KINDS는 registry/jobs.py에 있다(CR-009 G20). 여기서 다시 내보낸다
# (requests.py 등의 import 경로 유지). PIPELINE_KINDS: 그래프를 돌리고 review_task를 processing으로 바꾸는 작업(propose 제외, E21)
__all__ = ["ABANDONED", "DISCARDS_DRAFTS", "GIVEN_UP", "PIPELINE_KINDS", "RESULT_STATUSES", "STAGE_AFTER",
           "STAGE_OF_NODE", "UNRECORDED", "Job", "JobKind", "QueueClosed", "QueueFull", "Runner", "action_result",
           "returned_issues"]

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
ABANDONED = "abandoned"  # 임대를 잃어 포기한 작업의 결과(P12 로그, CR-009 G42). 실행기는 done(job, abandoned=True)를 부른다
# 결과도 실패도 운영 DB에 쓰지 못한 작업(실패 기록마저 DB 오류). 끝난 작업 행이면 검토 건 processing·api_action queued가 남아도
# 아무도 다시 꺼내지 않으므로, 포기처럼 done(job, abandoned=True)로 돌려놓아 회수(job_recovery.plan·enter_recovered)가 잇는다.
# 메모리 큐는 abandoned와 상관없이 같은 done이다(다시 꺼내지 않는다. 남은 것은 시작 정리 fail_stale가 정리한다)
UNRECORDED = "unrecorded"
GIVEN_UP: frozenset[str] = frozenset({ABANDONED, UNRECORDED})  # done(job, abandoned=True)로 끝내는 결과
SKIPPED = "skipped"  # 시작하지 않은 작업(진입에 짐, 또는 나중에 넣은 살아 있는 작업이 그 검토 건을 쥠)
# 회수된 start·retry인데 그래프가 이미 review interrupt에서 멈춰 있었다(B3-FIX-B): 다시 돌리지 않았다(진입했으면 빠진 기록을
# 채우고 in_review로 되돌렸다, 진입에 졌으면 아무것도 쓰지 않았다)
SETTLED = "settled"
# 회수된 재개 작업이 진입하지 않았을 때 그 api_action의 error(25 사소 S1). 다시 요청하면 된다
RECOVERY_SKIPPED = "recovery_skipped"
# 회수된 파이프라인 작업의 진입 출발 상태(G25 ④): 첫 시도의 stage_review가 interrupt 전에 in_review를 쓴 뒤 죽었을 수 있다
RECOVERED_FROM: frozenset[TaskStatus] = frozenset({"in_review", "processing"})
# 검토 대기로 끝난 파이프라인 작업의 결과(subscribe_review를 부른다, KAN-88). settled는 회수된 작업이 이미 멈춘 thread를 맞춘 것
REVIEW_OUTCOMES: frozenset[str] = frozenset({"in_review", SETTLED})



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
                 on_stage: Callable[[str, str], None] | None = None, queue: JobQueue | None = None) -> None:
        if workers < 1:
            raise ValueError("작업 스레드는 하나 이상이다")
        self.ctx = ctx
        self.open_graph = open_graph
        self.proposals = proposals  # 제안 묶음(CR-003). propose 작업의 저장·생성 함수
        self.max_queue = max_queue
        self.workers = workers  # 작업 스레드 수(settings.api.runner_workers). 동기 모드에서는 쓰지 않는다
        self.sync = sync
        self.on_stage = on_stage  # (review_id, stage). 테스트가 작업 중간에 조회할 때 쓴다
        self._queue: JobQueue = queue if queue is not None else MemoryJobQueue(max_queue)  # CR-009 G21
        self._threads: list[threading.Thread] = []
        self._stack = ExitStack()  # 그래프(체크포인터). 스레드 모드는 start(), 동기 모드는 첫 파이프라인 작업 때 연다
        self._graph: Graph | None = None
        self._listeners: list[Callable[[], None]] = []  # 자리가 났거나 시작 대기 문서가 생겼을 때 부를 함수(KAN-96)
        self._review_listeners: list[Callable[[str], None]] = []  # 파이프라인 작업이 검토 대기로 끝났을 때(review_id, KAN-88)
        self._proposal_listeners: list[Callable[[str], None]] = []  # 제안(propose) 작업이 끝났을 때(review_id, CR-012 중복 요청 방지)

    # ------------------------------------------------------------ 넣기

    @property
    def pending(self) -> int:
        """대기 중인 작업 수(돌고 있는 작업은 빼고, 자리를 잡은 작업은 넣는다)."""
        return self._queue.pending

    @property
    def queue(self) -> JobQueue:
        """주입받은 대기열(테스트·관찰용)."""
        return self._queue

    @property
    def worker_names(self) -> tuple[str, ...]:
        """살아 있는 작업 스레드 이름(start 전·close 뒤·동기 모드는 빈 값)."""
        return tuple(t.name for t in self._threads if t.is_alive())
    
    def subscribe(self, listener: Callable[[], None]) -> None:
        """notify 때 부를 함수를 더한다. 자동 시작(api/auto_start.py)이 깨우기에 쓴다(KAN-96). 가볍고 막히지 않아야 한다."""
        self._listeners.append(listener)

    def notify(self) -> None:
        """작업이 끝났거나(_loop) 업로드가 문서를 기록했다(A-01·A-26). 듣는 함수의 예외는 로그만 남긴다."""
        for listener in self._listeners:
            try:
                listener()
            except Exception:
                log.exception("실행기 알림 처리 실패")

    def subscribe_review(self, listener: Callable[[str], None]) -> None:
        """파이프라인 작업이 검토 대기로 끝났을 때(결과 in_review 또는 settled) review_id로 부를 함수를 더한다. 온톨로지 제안
        자동 요청(api/auto_propose.py)이 쓴다(KAN-88). 작업 행을 끝낸(done) 뒤 그 작업 스레드에서 부르므로 임대·펜스 밖이다.
        듣는 함수는 상태를 스스로 다시 읽어야 한다(그사이 다른 작업이 상태를 바꿀 수 있다)."""
        self._review_listeners.append(listener)

    def subscribe_proposal(self, listener: Callable[[str], None]) -> None:
        """제안(propose) 작업이 어떤 결과로든 끝났을 때 그 review_id로 부를 함수를 더한다. 같은 문서의 다른 후보 제안 자동 요청을
        다시 시도하는 데 쓴다(api/auto_propose.py, CR-012 중복 요청 방지). subscribe_review와 같은 자리(작업 행을 끝낸 뒤 그 작업
        스레드, 임대·펜스 밖)에서 부르고, 듣는 함수가 상태를 스스로 다시 읽는다."""
        self._proposal_listeners.append(listener)

    def _after(self, job: Job, outcome: str) -> None:
        """작업 행을 끝낸 뒤. 검토 대기로 끝난 파이프라인 작업이면 검토 대기 듣는 함수를, 제안 작업이면 제안 듣는 함수를 부른다.
        예외는 로그만 남긴다(작업 스레드를 멈추지 않는다)."""
        if job.kind in PIPELINE_KINDS:
            listeners, what = (self._review_listeners, "검토 대기") if outcome in REVIEW_OUTCOMES else ([], "")
        else:
            listeners, what = self._proposal_listeners, "제안 작업 끝"
        for listener in listeners:
            try:
                listener(job.review_id)
            except Exception:
                log.exception("%s 알림 처리 실패: %s %s", what, job.kind, job.review_id)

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
            outcome = "error"
            try:
                outcome = self.execute(self._graph, job)  # 예외를 밖으로 내지 않는다
            finally:
                self._queue.done(job, abandoned=outcome in GIVEN_UP)  # 실패해도 그 검토 건의 다음 작업이 막히지 않게
            self._after(job, outcome)  # 검토 대기로 끝났으면 제안 자동 요청(KAN-88)
            self.notify()  # 작업 스레드가 비었다(자동 시작이 다음 문서를 넣는다, KAN-96)

    def run_pending(self) -> int:
        """동기 모드: 쌓인 작업을 이 스레드에서 차례로 돌린다(같은 검토 건은 넣은 순서). 돌린 수를 돌려준다.
        그래프(체크포인터)는 파이프라인 작업이 처음 올 때 연다(propose만 돌면 열지 않는다)."""
        if not self.sync:
            raise RuntimeError("run_pending은 동기 모드에서만 쓴다")
        count = 0
        while (job := self._queue.take(block=False)) is not None:
            outcome = "error"
            try:
                if job.kind in PIPELINE_KINDS and self._graph is None:
                    self._graph = self._stack.enter_context(self.open_graph())
                outcome = self.execute(self._graph, job)
            finally:
                self._queue.done(job, abandoned=outcome in GIVEN_UP)
            self._after(job, outcome)  # 자동 요청이 넣은 propose도 이 반복이 이어서 돌린다
            count += 1
        return count

    def execute(self, graph: Graph | None, job: Job) -> str:
        """작업 하나. 시작·끝 로그(P12: 종류, review_id, 작업 스레드, 대기·실행 시간, 결과)를 남긴다. 문서 내용은 남기지 않는다.
        결과(로그용)를 돌려준다. GIVEN_UP(ABANDONED: 임대를 잃어 포기, UNRECORDED: 결과도 실패도 쓰지 못함)이면 부르는 쪽이
        done(job, abandoned=True)를 부른다."""
        began = time.monotonic()
        thread = threading.current_thread().name
        log.info("작업 시작: %s %s 스레드 %s 대기 %.3f초 꺼냄 %d회", job.kind, job.review_id, thread,
                 began - job.enqueued_at, job.attempt)
        outcome = "error"
        try:
            if job.kind in PIPELINE_KINDS:
                if graph is None:
                    raise RuntimeError("파이프라인 작업에 그래프가 없다")
                outcome = self._execute(graph, job)
            else:
                outcome = self._execute_proposal(job)
        except LeaseLost as exc:  # 포기(G42): 아무것도 쓰지 않았다
            log.warning("임대를 잃어 작업을 포기한다(아무것도 쓰지 않음): %s %s %s", job.kind, job.review_id, exc)
            outcome = ABANDONED
        except Exception:  # 기록 단계의 실패도 작업 스레드를 멈추지 않는다
            log.exception("작업 기록 실패(결과도 실패도 쓰지 못함, 작업을 돌려놓는다): %s %s", job.kind, job.review_id)
            outcome = UNRECORDED
        finally:
            log.info("작업 끝: %s %s 스레드 %s 대기 %.3f초 실행 %.3f초 결과 %s", job.kind, job.review_id, thread,
                     began - job.enqueued_at, time.monotonic() - began, outcome)
        return outcome

    def _execute(self, graph: Graph, job: Job) -> str:
        """파이프라인 작업. 결과 상태(검토 건 status, 실패면 failed, 시작하지 않았으면 skipped)를 돌려준다.
        LeaseLost는 잡지 않고 올린다(execute가 포기로 처리한다)."""
        ops = require(self.ctx.ops, "ops")

        def fence() -> None:
            self._queue.assert_held(job)

        fence()
        how: job_recovery.Plan | None = None
        if job.attempt > 1:  # 회수·포기 뒤 다시 꺼낸 작업(G25 ④)
            how = job_recovery.plan(job.kind, self._recovery_facts(graph, job))
            if not self._queue.enter_recovered(job, RECOVERED_FROM):  # 펜스·나중 작업 확인·진입이 쓰기 세션 하나
                task_row = ops.get_review_task(job.review_id)
                log.warning("회수한 작업을 시작하지 않음(진입에 짐 또는 다른 작업이 쥠, 지금 %s): %s %s",
                            task_row["status"] if task_row else None, job.kind, job.review_id)
                self._fail_skipped_action(ops, job, fence)
                return SETTLED if how == "settle" else SKIPPED
            if how == "settle":  # 그래프가 이미 검토 대기로 멈췄다: 다시 돌리지 않고 자기 processing을 맞춘다
                return self._settle(graph, ops, job, fence)
            log.warning("회수한 작업을 %s(으)로 잇는다: %s %s 꺼냄 %d회", how, job.kind, job.review_id, job.attempt)

        def on_node(name: str) -> None:
            stage = STAGE_OF_NODE.get(name)
            if stage is None:
                return
            ops.update_review_task(job.review_id, current_stage=stage)
            if self.on_stage is not None:
                self.on_stage(job.review_id, stage)

        try:
            if job.action_id:  # 첫 쓰기도 작업의 일이다: 실패하면 아래에서 진입한 processing·api_action을 실패로 끝낸다
                ops.update_action(job.action_id, status="running")
            result = self._run(graph, job, on_node, fence, how)
        except LeaseLost:
            raise
        except Exception as exc:  # RunAlreadyStarted 포함. 작업 하나의 실패가 실행기를 멈추지 않는다
            try:
                fence()  # 실패 기록 앞(G42 ②). 임대를 잃었으면 새 소유자의 상태를 덮지 않는다
            except LeaseLost:
                log.warning("임대를 잃은 뒤의 작업 예외라 실패를 쓰지 않는다(원래 예외 %s: %s): %s %s",
                            type(exc).__name__, exc, job.kind, job.review_id)
                raise
            log.exception("작업 실패: %s %s", job.kind, job.review_id)
            reason = f"{type(exc).__name__}: {exc}"
            self._record_failure(ops, job, reason)
            if job.action_id:
                ops.update_action(job.action_id, status="failed", error=reason)
            return "failed"
        fence()  # 결과 뒤 자기 쓰기(처리 단계·저장분·api_action) 앞
        try:
            self._record_result(ops, job, result)
        except LeaseLost:
            raise
        except Exception as exc:  # 그래프 결과(검토 건 상태·payload)는 이미 썼다. api_action이 running으로 남지 않게 한다
            try:
                fence()  # 실패 기록 앞(G42 ②)
            except LeaseLost:
                log.warning("임대를 잃은 뒤의 결과 기록 예외라 실패를 쓰지 않는다(원래 예외 %s: %s): %s %s",
                            type(exc).__name__, exc, job.kind, job.review_id)
                raise
            log.exception("작업 결과 기록 실패(검토 건은 결과 %s 그대로): %s %s", result.status, job.kind, job.review_id)
            if job.action_id:
                ops.update_action(job.action_id, status="failed", error=f"{type(exc).__name__}: {exc}")
            return "failed"
        return result.status

    @staticmethod
    def _record_result(ops: OpsRepo, job: Job, result: RunResult) -> None:
        """그래프가 끝난 뒤 실행기 자신의 쓰기: 처리 단계, 버릴 저장분(A-07·A-13), api_action done."""
        stage = STAGE_AFTER.get(result.status)
        if stage is not None:
            ops.update_review_task(job.review_id, current_stage=stage)
        if job.action_id and job.kind in DISCARDS_DRAFTS:
            ops.discard_draft_edits(job.review_id, job.action_id)
        if job.action_id:
            ops.update_action(job.action_id, status="done", result=action_result(result))

    def _settle(self, graph: Graph, ops: OpsRepo, job: Job, fence: Callable[[], None]) -> str:
        """enter_recovered로 processing에 들어간 뒤 부른다(b3-fc). 빠진 payload를 채우고 processing → in_review(결과 필드).
        실패하면 다른 예외와 같이 펜스 뒤 실패를 기록한다(진입한 processing을 작업 없이 남기지 않는다)."""
        try:
            wrote = service.settle_paused(graph, self.ctx, job.review_id, fence=fence)
        except LeaseLost:
            raise
        except Exception as exc:
            fence()  # 실패 기록 앞(G42 ②)
            log.exception("회수한 작업의 검토 대기 맞추기 실패: %s %s", job.kind, job.review_id)
            self._record_failure(ops, job, f"{type(exc).__name__}: {exc}")
            return "failed"
        log.warning("회수한 작업은 이미 검토 대기로 멈춘 thread라 다시 돌리지 않는다(빠진 payload %s): %s %s 꺼냄 %d회",
                    "채움" if wrote else "없음", job.kind, job.review_id, job.attempt)
        return SETTLED

    @staticmethod
    def _fail_skipped_action(ops: OpsRepo, job: Job, fence: Callable[[], None]) -> None:
        """진입하지 않은 재개 작업의 api_action이 아직 진행 중(queued·running)이면 failed(RECOVERY_SKIPPED)로(25 사소 S1).
        첫 시도가 이미 끝낸(done·failed) 기록은 덮지 않는다. 이 api_action은 이 작업만 쓴다."""
        if not job.action_id:
            return
        action = ops.get_action(job.action_id)
        if action is None or action["status"] not in service.IN_FLIGHT_ACTIONS:
            return
        fence()
        ops.update_action(job.action_id, status="failed", error=RECOVERY_SKIPPED)

    def _recovery_facts(self, graph: Graph, job: Job) -> job_recovery.RecoveryFacts:
        """회수 판정의 사실(G25 ④): 체크포인터에 thread가 있는가, 그래프가 멈춘 interrupt의 라운드, 재개 작업의 라운드.
        작업 스레드에서만 부른다(API 요청 스레드는 체크포인터를 읽지 않는다)."""
        config: RunnableConfig = {"configurable": {"thread_id": job.review_id}}
        saver = graph.checkpointer
        has_thread = isinstance(saver, BaseCheckpointSaver) and saver.get_tuple(config) is not None
        paused: int | None = None
        if has_thread:
            interrupts = graph.get_state(config).interrupts
            value = interrupts[0].value if interrupts else None
            if isinstance(value, dict) and "review_round" in value:
                paused = int(value["review_round"])
        job_round: int | None = None
        if job.action_id:
            action = require(self.ctx.ops, "ops").get_action(job.action_id)
            job_round = int(action["review_round"]) if action else None
        if job_round is None and job.decision.get("review_round") is not None:
            job_round = int(job.decision["review_round"])
        return job_recovery.RecoveryFacts(has_thread=has_thread, paused_round=paused, job_round=job_round)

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
        if job.attempt > 1 and job_recovery.plan(job.kind, job_recovery.RecoveryFacts(has_thread=False)) == "fail_proposal":
            return self._fail_recovered_proposal(job, pid)
        self._queue.assert_held(job)  # 첫 쓰기 앞(G42)
        if not self.proposals.store.transition(pid, from_={"queued"}, to="running"):
            log.warning("제안 작업을 시작하지 않음(이미 다른 상태): %s 검토 %s", pid, job.review_id)
            return SKIPPED
        try:
            return self._finish_proposal(job, pid)
        except LeaseLost:  # 포기(G42): 새 소유자의 running을 failed로 덮지 않는다
            raise
        except Exception:  # 행이 running에 갇히지 않게 한다(BUG-002)
            log.exception("제안 작업 기록 중 예외: %s 검토 %s", pid, job.review_id)
            try:
                self._fail_proposal(job, "internal")
            except LeaseLost:
                raise
            except Exception:
                log.exception("제안 실패도 쓰지 못함. 서버 시작 정리나 `%s`로 정리한다: %s 검토 %s",
                              PROPOSAL_RESET, pid, job.review_id)
            return "failed"

    def _fail_recovered_proposal(self, job: Job, pid: str) -> str:
        """회수된 제안 작업은 다시 돌리지 않는다(G25 ④): queued·running → failed(server_restarted). 사용자가 다시 요청한다
        (failed → queued, A-17). 이미 다른 상태면 시작하지 않는다."""
        self._queue.assert_held(job)
        if self.proposals.store.transition(pid, from_={"queued", "running"}, to="failed", error_code="server_restarted",
                                           error=ERROR_MESSAGES["server_restarted"]):
            log.warning("회수한 제안 작업을 다시 돌리지 않고 failed(server_restarted)로 바꿨다: %s 검토 %s", pid, job.review_id)
            return "failed"
        return SKIPPED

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
        self._queue.assert_held(job)  # 결과 전이 앞(25 R1): 회수 뒤 다시 요청된 새 실행의 running을 이기지 않는다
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
        self._queue.assert_held(job)  # 실패 기록 앞(G42 ②, 25 R1)
        if not self.proposals.store.transition(job.proposal_id, from_={"running"}, to="failed", error_code=code,
                                               error=ERROR_MESSAGES[code]):
            log.warning("제안 실패를 쓰지 않음(reset·시작 정리에 짐): %s 검토 %s", job.proposal_id, job.review_id)

    # ------------------------------------------------------------ 파이프라인

    def _run(self, graph: Graph, job: Job, on_node: service.OnNode, fence: service.Fence,
             how: job_recovery.Plan | None = None) -> RunResult:
        """how: 회수된 작업의 실행 방식(job_recovery.plan). None이면 작업 종류대로(start·retry, 그 밖은 재개)."""
        how = how or ("start" if job.kind == "start" else "retry" if job.kind == "retry" else "resume")
        if how == "start":
            return service.start_document(graph, self.ctx, job.review_id, on_node=on_node, fence=fence)
        if how == "retry":
            return service.retry_run(graph, self.ctx, job.review_id, on_node=on_node, fence=fence)
        if how == "resume":
            return service.resume_run(graph, self.ctx, job.review_id, job.decision, on_node=on_node, fence=fence)
        raise RuntimeError(f"파이프라인 작업의 실행 방식이 아니다: {how}")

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
