"""registry CLI(typer)."""

from __future__ import annotations

import dataclasses
import io
import json
import sys
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, NoReturn, cast

import typer
from langchain_core.runnables import RunnableConfig, RunnableLambda
from langchain_core.tracers.langchain import wait_for_all_tracers
from pydantic import TypeAdapter, ValidationError

from registry import service, split_report
from registry.cli_auth import auth_app  # KAN-124
from registry.config import PROJECT_ROOT, Settings, get_settings
from registry.context import (
    Backend, RegistryContext, build_backend, build_context, open_graph, require,
)
from registry.contracts import COMMENT_MAX_LEN, REVIEWER_MAX_LEN, Comment, ReviewDecisionIn, Reviewer
from registry.ops_commands import (
    MIGRATE_ORDER, MIGRATE_PARTS, MIGRATE_RESERVATIONS, MIGRATE_REVIEW_PAYLOADS, MIGRATE_REVIEW_QUEUE, MIGRATE_SCHEMA,
    PROPOSAL_MARK_SYNCED,
    PROPOSAL_REGRESSION, PROPOSAL_RESET, PROPOSAL_REVERT, RECONCILE,
)
from registry.ops_commands import MIGRATE_SOURCES, RECONCILE_VERIFY_SOURCES  # CR-006
from registry.ops_commands import PROPOSAL_ACCEPTED_QUEUE  # CR-010
from registry.ontology.compiled import CompiledOntology
from registry.part_no import PartNoExhausted, PartNoFormatMismatch, PartNoFormatUnrecorded
from registry.proposals.records import DecisionAudit, DecisionRecord, ProposalRecord
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.ops_repo import AmbiguousDisplayNo, SourceDocRecord, SqlOpsRepo, TaskStatus
from registry.sources.audit import SourceFindings
from registry.split import InvalidSplitDecision, SplitDecision, SplitTooFew
from registry.split.model import SplitUse
from registry.stores.doc_plan import PLAN_CONFIRMED
from registry.stores.job_store import JobFindings  # CR-009 검사 13
from registry.stores.plan_audit import PlanFindings  # CR-012 검사 15
from registry.stores.registry_audit import ProvenanceFindings, SupplyFindings
from registry.uploads import policy

if TYPE_CHECKING:
    from registry.proposals.apply import ApplyEnv, ApplyResult

PING_SPEC = PROJECT_ROOT / "data" / "specs" / "spec_03_bom_sts.txt"  # ping이 그래프에 넣는 사양서(가장 짧은 것)

app = typer.Typer(no_args_is_help=True, help="온톨로지 기반 부품 등록 자동화")
contracts_app = typer.Typer(no_args_is_help=True, help="검토·웹 API 계약(contracts/)")
app.add_typer(contracts_app, name="contracts")
ontology_app = typer.Typer(no_args_is_help=True, help="온톨로지 원본(ontology/) → 컴파일 → Neo4j")
app.add_typer(ontology_app, name="ontology")
proposal_app = typer.Typer(no_args_is_help=True, help=(
    "온톨로지 제안(CR-003): 목록·조회·반영·되돌리기·반려·초기화·sync 뒤 표시. 서버와 같은 DATABASE_URL로 실행한다"))
ontology_app.add_typer(proposal_app, name="proposal")
seed_app = typer.Typer(no_args_is_help=True, help="시드 제품(data/seed/)")
app.add_typer(seed_app, name="seed")
supplier_app = typer.Typer(no_args_is_help=True, help="협력사(:Supplier). 문서에서 읽은 협력사·단가를 받으려면 먼저 만든다")
app.add_typer(supplier_app, name="supplier")
export_app = typer.Typer(no_args_is_help=True, help="ERP가 읽어 갈 내보내기(읽기 전용. 전송·읽음 표시는 없다)")
app.add_typer(export_app, name="export")
eval_app = typer.Typer(no_args_is_help=True, help="평가 전용 Neo4j(NEO4J_EVAL_URI)")
app.add_typer(eval_app, name="eval")
# 이전 운영 순서(CR-002 D11)는 ops_commands에 하나로 고정해 도움말·안내 문구와 API 오류 안내가 모두 같은 줄을 쓴다
migrate_app = typer.Typer(no_args_is_help=True, help=f"저장된 데이터 모델 이전(Neo4j·운영 DB). 순서: {MIGRATE_ORDER}")
app.add_typer(migrate_app, name="migrate")
prompts_app = typer.Typer(no_args_is_help=True, help="LLM 프롬프트(src/registry/llm/prompts/)")
app.add_typer(prompts_app, name="prompts")
agent_app = typer.Typer(no_args_is_help=True, help="검토 에이전트(CR-013). 판정과 담당자 결정 비교")
app.add_typer(agent_app, name="agent")


class SplitUseChoice(str, Enum):
    """split confirm --use의 선택지. 값은 split.model.SplitUse와 같다(Typer가 검사한다, 테스트가 get_args로 비교한다)."""

    proposal = "proposal"
    alternative = "alternative"


split_app = typer.Typer(no_args_is_help=True, help="분할 확인(CR-012): 한 문서에 부품이 여럿일 수 있을 때 나눌지 확인한다")
app.add_typer(split_app, name="split")
app.add_typer(auth_app, name="auth")  # KAN-124 로그인 계정


@app.callback()
def main() -> None:
    """registry 명령 모음."""
    # 파이프로 받을 때 Windows 기본 인코딩(cp949)이 아니라 UTF-8 JSON을 내보낸다
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")


def _echo(data: Any) -> None:
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2))


@contextmanager
def _pipeline() -> Iterator[tuple[service.Graph, RegistryContext]]:
    """운영 체크포인터(context.open_graph: PostgreSQL 운영 DB면 같은 DB의 langgraph 스키마, 아니면 data/checkpoints.sqlite.
    체크포인터를 여는 곳은 context.open_graph_at 하나, CR-008 P13·CR-009 G18)로 compile한 그래프와 context. CLI 풀·registry-cli로 연다.
    끝나면 trace 전송을 기다리고 context(운영 DB 엔진·Neo4j 드라이버)를 닫는다. open_graph가 실패해도(SchemaOutdated 등) 닫는다
    (C9-U2 db 검토 사소 3, _backend와 같은 모양). 원본 보관 위치(SOURCE_STORE_DIR)를 먼저 검증한다(CR-006 H3, 위반이면 ValueError로 시작 거부)."""
    from registry.context import close_context

    settings = get_settings()
    ctx = build_context(settings, check_sources=True)
    try:
        with open_graph(settings) as graph:
            try:
                yield graph, ctx
            finally:
                wait_for_all_tracers()
    finally:
        close_context(ctx)


@contextmanager
def _backend() -> Iterator[tuple[service.Graph, Backend]]:
    """조립 결과(build_backend)와 그 체크포인터로 compile한 그래프. 끝나면 닫고 trace 전송을 기다린다.
    reconcile은 제품 저장소와 짝이 맞는 예약 검사(Backend.audit)가 필요해 context만 주는 _pipeline 대신 이것을 쓴다.
    CLI 조립이라 server를 넘기지 않는다(CLI 풀·registry-cli, CR-009 G10)."""
    backend = build_backend(get_settings())
    try:
        with backend.open_graph() as graph:
            yield graph, backend
    finally:
        backend.close()
        wait_for_all_tracers()


# 품번 형식·용량 오류(CR-001 #runtime). 노드 오류로 끝나 검토 건은 failed로 남는다. 원인을 고친 뒤 retry로 이어 간다
PART_NO_RUN_ERRORS = (PartNoFormatMismatch, PartNoFormatUnrecorded, PartNoExhausted)
# seed load가 :Sequence 형식 판단에서 내는 오류
PART_NO_SEED_ERRORS = (PartNoFormatMismatch, PartNoFormatUnrecorded)
RUN_FAILED_HINT = "검토 건은 실패(failed)로 기록됐다. 원인을 고친 뒤 `registry retry <review_id|review_no>`로 이어 간다"


@contextmanager
def _part_no_errors() -> Iterator[None]:
    """run·resume·retry: 품번 형식·용량 오류는 traceback 대신 안내 메시지와 종료 코드 1로 끝낸다."""
    try:
        yield
    except PART_NO_RUN_ERRORS as exc:
        typer.echo(f"{exc}\n{RUN_FAILED_HINT}", err=True)
        raise typer.Exit(1) from exc


def _report(result: service.RunResult) -> None:
    _echo({"review_id": result.review_id, "review_no": result.review_no, "status": result.status,
           "part_no": result.state.get("part_no"), "payload": result.payload})


@app.command()
def run(
    path: Path,
    supplier: Annotated[str | None, typer.Option(help="data/seed/suppliers.yaml의 협력사 코드")] = None,
    supplier_part_no: Annotated[str | None, typer.Option(help="협력사 품번")] = None,
) -> None:
    """사양서 하나를 처리한다. interrupt에서 멈추면 payload를 기록하고 출력한다.
    여러 부품일 수 있는 문서(CR-012)는 분할 확인 대기로 멈춘다: 분할안 표와 다음 명령(registry split confirm)을 출력하고 종료 코드 0.
    애매함 없이 나뉜 문서는 확인 없이 자동 확정하고(settings.split.auto_confirm) 후보 표와 다음 명령(registry split run)을 출력한다.
    웹 업로드와 같은 정책(확장자 md·txt·xlsx·csv·pdf, upload.max_bytes·max_name_chars)을 거쳐 원본을 보관소(SOURCE_STORE_DIR)에 복사한 뒤
    처리한다(CR-006 H9). 그래서 원본 파일을 고치거나 옮겨도 retry는 보관본을 읽는다."""
    if not path.is_file():
        raise typer.BadParameter(f"파일이 없습니다: {path}")
    with _pipeline() as (graph, ctx):
        name, ext, data = _read_upload(path, require(ctx.settings, "settings"))  # 아무것도 기록하기 전에 본다
        try:
            supplier = service.check_supplier(ctx, supplier)  # 웹 업로드(422)와 같은 규칙. 아무것도 기록하기 전에 본다
        except service.UnknownSupplier as exc:
            raise typer.BadParameter(str(exc), param_hint="--supplier") from exc
        with _part_no_errors():
            review_id, _ = service.register_upload(ctx, data, ext=ext, filename=name, supplier=supplier,
                                                   supplier_part_no=supplier_part_no or None, status="uploaded")
            try:  # 서버 자동 시작(KAN-96)과 같은 조건부 전이로 먼저 진입한다. 지면 서버가 이 문서를 처리한다
                service.claim_review(ctx, review_id, from_={"uploaded"})
            except service.ReviewBusy as exc:
                typer.echo(f"검토 건 {review_id}은(는) 서버가 먼저 처리를 시작했습니다(지금 {exc.status}). "
                           "문서 현황에서 확인하세요", err=True)
                raise typer.Exit(1) from exc
            _finish(ctx, service.start_document(graph, ctx, review_id))


def _finish(ctx: RegistryContext, result: service.RunResult) -> None:
    """run·retry의 출력. 분할 확인 대기(CR-012)로 끝났으면 그래프를 돌리지 않았으므로 payload 대신 분할안 표와 다음 명령을
    보인다(종료 코드 0: 오류가 아니라 사람의 확인을 기다리는 정상 상태다). 분할을 자동 확정했으면(애매함 없는 분할, 또는 애매했지만 규칙의 추천대로 넘김, 11/09) 확정 안내와
    후보 표를 보인다(종료 코드 0, 후보는 uploaded)."""
    if not result.plan_pending:
        _report(result)
        return
    ops = require(ctx.ops, "ops")
    task = ops.get_review_task(result.review_id)
    doc = ops.get_source_doc(task["doc_id"]) if task else None
    plan = ops.doc_plan(doc["doc_id"]) if doc else None
    if doc is None or plan is None or not plan.get("plan_proposal"):
        raise RuntimeError(f"검토 건 {result.review_id}의 분할안을 운영 DB에서 읽을 수 없다")
    if result.plan_auto_confirmed:
        lines = split_report.auto_confirmed_lines(doc, plan, ops.tasks_of_doc(doc["doc_id"]))
    else:
        lines = split_report.proposal_lines(doc, plan)
    for line in lines:
        typer.echo(line)


def _read_upload(path: Path, settings: Settings) -> tuple[str, str, bytes]:
    """업로드 정책(uploads.policy, 웹 A-01과 같은 함수·순서: 표시 이름 정리 → 이름 검사 → 내용). 위반이면 BadParameter
    (종료 코드 2). (표시 이름, 확장자, 내용)."""
    name = policy.display_name(path.name)
    try:
        policy.check_name(name, settings.upload)
        with path.open("rb") as fh:
            data = policy.read_capped(fh, settings.upload.max_bytes, name)
        return name, policy.check_document(name, data, settings.upload), data
    except policy.UploadRejected as exc:
        raise typer.BadParameter(str(exc), param_hint="PATH") from exc


# CLI의 '처리 중' 진입(CR-008 P18). 서버(웹 실행기)와 같은 운영 DB 조건부 전이라 한쪽만 이긴다.
# 재개는 lifecycle.RESUME_FROM(service·requests와 같은 상수, B2-FIX S1)에 '그래프가 멈춤'을 더한다(service.claim_resume)
RESUME_FROM: frozenset[TaskStatus] = service.RESUME_FROM
RETRY_FROM: frozenset[TaskStatus] = frozenset({"failed"})
RETRY_FROM_PROCESSING: frozenset[TaskStatus] = RETRY_FROM | {"processing"}
FROM_PROCESSING_WARNING = ("경고: --from-processing은 processing으로 남은 건(서버 재시작 등)을 이어 간다. "
                           "서버(웹 실행기)가 이 건을 돌리고 있지 않을 때만 쓴다. 돌고 있으면 같은 thread가 둘이 된다")
# 영속 작업 큐(PostgreSQL 운영 DB, CR-009 G27 ③)에서는 서버가 돌리는 건(임대가 살아 있는 작업)을 거부하고, 대기 중·임대가 끝난
# 서버 작업은 같은 트랜잭션에서 넘겨받는다. 노드가 멈춘 채 살아 있는 서버가 그 작업 하나만 쥐었으면 구별하지 못한다(25 R2)
FROM_PROCESSING_DURABLE_NOTE = ("--from-processing: 서버가 이 건을 돌리는 중이면 거부하고, 대기 중이거나 임대가 끝난 서버 작업은 "
                                "넘겨받아(failed(superseded_by_cli)) 서버가 다시 꺼내지 않게 한다. 서버가 켜져 있고 이 건의 "
                                "노드가 멈춘 것이면 서버를 끈 뒤(또는 다시 켠 뒤) 실행한다")
# ServerBusy 사유별 다음 행동(25 S2)
SERVER_BUSY_HINTS: dict[str, str] = {
    "running": "서버 작업이 끝나거나 임대가 끝난 뒤 다시 시도하세요",
    "retaken": "방금 서버가 이 건을 다시 꺼냈습니다. 서버가 처리하게 두고, 필요하면 잠시 뒤 상태를 확인하세요",
    "alive": "이 건을 쥔 서버 프로세스가 살아 있습니다. 서버를 끄거나 다시 켠 뒤 시도하세요(재시작이 그 작업을 회수합니다)",
}


def _uses_durable_queue(ctx: RegistryContext) -> bool:
    """이 설정의 서버가 영속 작업 큐를 쓰는가(context.uses_durable_queue, CR-009 G21). 판정은 CLI가 연 context의 설정으로 한다
    (같은 설정이 운영 DB를 정한다). 테스트가 바꿔 끼운다."""
    from registry.context import uses_durable_queue

    return uses_durable_queue(require(ctx.settings, "settings"))


def _durable_claim(ctx: RegistryContext, review_id: str) -> service.Claim:
    """영속 큐의 CLI 진입(B3-FIX-B, 25 D1): job_store.supersede_for_cli가 쓰기 세션 하나에서 그 검토 건의 작업 행 확인(신선한
    running·살아 있는 서버 프로세스면 ServerBusy) → claim → queued·만료 running 넘겨받기를 한다. resume·retry 모두 이것이다."""
    from registry.stores.job_store import supersede_for_cli
    from registry.stores.ops_repo import SqlOpsRepo

    ops = require(ctx.ops, "ops")
    if not isinstance(ops, SqlOpsRepo):
        raise TypeError("영속 작업 큐의 넘겨받기는 SqlOpsRepo 운영 DB에서만 한다")
    job_settings = require(ctx.settings, "settings").job

    def claim(from_: Collection[TaskStatus]) -> None:
        taken = supersede_for_cli(ops, review_id, from_=from_, settings=job_settings)
        if taken:
            typer.echo(f"서버 작업 {taken}건을 넘겨받았다", err=True)

    return claim


def _claim(ctx: RegistryContext, review: str, from_: frozenset[TaskStatus], *, paused: bool = False) -> str:
    """review_id|review_no → review_id. 처리 중 진입(service.claim_review, paused면 service.claim_resume)에 지면 지금 상태를
    보이고 종료 코드 1. 진 경우 운영 DB·체크포인트는 바뀌지 않는다.
    영속 작업 큐(PostgreSQL 운영 DB)면 진입이 _durable_claim(supersede_for_cli)이다(B3-FIX-B): 서버가 이 건을 돌리는 중이면
    ServerBusy로 거부하고, 남은 대기·만료 작업 행은 같은 쓰기 세션에서 넘겨받는다(그 행을 재시작이 회수해 CLI의 processing에
    들어가지 않게, 25 D1).
    이긴 뒤 실행 함수가 _drive에 들어가기 전에 예외가 나면(예: 그래프·운영 DB 오류) 검토 건이 processing으로 남을 수 있다.
    그때는 서버가 그 건을 돌리지 않는 것을 확인하고 `registry retry --from-processing`으로 잇는다(B2-FIX S6)."""
    from registry.stores.job_store import ServerBusy

    try:
        review_id = service.resolve(ctx, review)
        claim = _durable_claim(ctx, review_id) if _uses_durable_queue(ctx) else None
        if paused:
            service.claim_resume(ctx, review_id, claim=claim)
        elif claim is not None:
            claim(from_)
        else:
            service.claim_review(ctx, review_id, from_=from_)
    except service.ReviewNotFound as exc:
        typer.echo(f"검토 건을 찾을 수 없습니다: {review}", err=True)
        raise typer.Exit(1) from exc
    except AmbiguousDisplayNo as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    except ServerBusy as exc:
        typer.echo(f"검토 건 {review}: {exc}. {SERVER_BUSY_HINTS[exc.reason]}", err=True)
        raise typer.Exit(1) from exc
    except service.ReviewNotPaused as exc:
        typer.echo(f"검토 건 {review}은(는) 아직 이번 라운드의 검토 화면을 기록하는 중이라(그래프가 멈추기 전) 시작하지 "
                   "않습니다. 잠시 뒤 다시 시도하세요", err=True)
        raise typer.Exit(1) from exc
    except service.ReviewBusy as exc:
        allowed = ", ".join(sorted(from_))
        typer.echo(f"검토 건 {review}은(는) 지금 {exc.status} 상태라 시작하지 않습니다({allowed}일 때만). "
                   "다른 요청·프로세스(서버 포함)가 처리 중이면 끝난 뒤 다시 시도하세요", err=True)
        raise typer.Exit(1) from exc
    return review_id


# 웹 요청 모델과 같은 입력 상한(CR-004 D19). 그래프 계약(ReviewDecisionIn)에는 두지 않으므로 CLI 경계에서 검사한다
_REVIEWER: TypeAdapter[str] = TypeAdapter(Reviewer)
_COMMENT: TypeAdapter[str] = TypeAdapter(Comment)


def _checked(adapter: TypeAdapter[str], value: str) -> str:
    """맞지 않으면 BadParameter. 메시지에는 검증 오류 문장만 싣고 입력 원문은 싣지 않는다."""
    try:
        return adapter.validate_python(value)
    except ValidationError as exc:
        raise typer.BadParameter("; ".join(str(e["msg"]) for e in exc.errors())) from exc


def _check_reviewer(value: str) -> str:
    return _checked(_REVIEWER, value)


def _check_comment(value: str) -> str:
    return _checked(_COMMENT, value)


@app.command()
def resume(
    review: Annotated[str, typer.Argument(help="review_id 또는 review_no(rv-0001)")],
    action: Annotated[str, typer.Option(help="approve|edit|set_class|reject|recheck(중복 다시 확인: 값은 그대로 두고 "
                                             "중복만 다시 판정)")],
    reviewer: Annotated[str, typer.Option(callback=_check_reviewer, help=f"검토자 이름(1~{REVIEWER_MAX_LEN}자)")] = "cli",
    edits: Annotated[str | None, typer.Option(help='JSON. 예: {"material": "SUS304"}')] = None,
    link_to: Annotated[str | None, typer.Option()] = None,
    accept_conflicts: Annotated[bool, typer.Option()] = False,
    confirm_doc_supplier_part_no: Annotated[bool, typer.Option()] = False,
    quote_edits: Annotated[str | None, typer.Option(help='JSON. 견적 값 수정. 예: {"currency": "KRW"} (키: unit_price·currency·quantity·amount)')] = None,
    confirm_doc_supplier: Annotated[bool, typer.Option(help="문서에서 읽은 협력사를 확인했고 그 협력사의 단가를 저장해도 됨")] = False,
    accept_price_change: Annotated[bool, typer.Option(help="같은 (협력사, 부품)의 다른 단가를 알고 바꿔도 됨(price_conflict 뒤)")] = False,
    class_code: Annotated[str | None, typer.Option()] = None,
    reject_reason: Annotated[str | None, typer.Option(help="KEY_PROPERTY_GAP|LOW_QUALITY|NOT_PART|DUPLICATE_DOC|OTHER")] = None,
    review_round: Annotated[int | None, typer.Option(help="생략하면 현재 라운드")] = None,
    comment: Annotated[str, typer.Option(callback=_check_comment, help=f"메모({COMMENT_MAX_LEN}자 이하)")] = "",
) -> None:
    """검토 결정을 넣어 재개한다. 다시 멈추면 payload를 기록하고 출력한다."""
    decision: dict[str, Any] = {"action": action, "reviewer": reviewer}
    optional = {"edits": json.loads(edits) if edits else None, "quote_edits": json.loads(quote_edits) if quote_edits else None,
                "link_to": link_to, "class_code": class_code, "reject_reason": reject_reason, "review_round": review_round}
    decision |= {k: v for k, v in optional.items() if v is not None}
    decision |= {k: v for k, v in {"accept_conflicts": accept_conflicts,
                                    "confirm_doc_supplier_part_no": confirm_doc_supplier_part_no,
                                    "confirm_doc_supplier": confirm_doc_supplier, "accept_price_change": accept_price_change,
                                    "comment": comment}.items() if v}
    ReviewDecisionIn.model_validate(decision)  # 상태를 바꾸기 전에 형식부터 거른다(잘못된 입력이 processing을 남기지 않게)
    with _pipeline() as (graph, ctx), _part_no_errors():
        review_id = _claim(ctx, review, RESUME_FROM, paused=True)
        _report(service.resume_run(graph, ctx, review_id, decision))


@app.command()
def retry(
    review: Annotated[str, typer.Argument(help="review_id 또는 review_no(rv-0001)")],
    from_processing: Annotated[bool, typer.Option(
        "--from-processing", help="processing으로 남은 건도 이어 간다(서버가 이 건을 돌리고 있지 않을 때만)")] = False,
) -> None:
    """실패한 검토 건을 같은 thread에서 입력 없이 다시 실행한다(thread가 없으면 문서 입력으로 처음부터). failed일 때만 시작한다.
    --from-processing은 processing으로 남은 건도 잇는다. 서버가 영속 작업 큐(PostgreSQL 운영 DB)면 resume·retry 모두 서버가 이 건을
    돌리는 중일 때 거부하고, 대기 중·임대가 끝난 서버 작업을 넘겨받는다(CR-009 G27 ③, B3-FIX-B)."""
    with _pipeline() as (graph, ctx), _part_no_errors():
        if from_processing:
            typer.echo(FROM_PROCESSING_DURABLE_NOTE if _uses_durable_queue(ctx) else FROM_PROCESSING_WARNING, err=True)
        review_id = _claim(ctx, review, RETRY_FROM_PROCESSING if from_processing else RETRY_FROM)
        _finish(ctx, service.retry_run(graph, ctx, review_id))


# ---------------------------------------------------------------- 분할 확인(CR-012 3.4·4.3절)


def _split_doc(ctx: RegistryContext, document: str) -> SourceDocRecord:
    """doc_no(doc-0001) 또는 doc_id → 문서. 표시 번호는 찾기에만 쓴다(원칙 13). 없거나 모호하면 안내와 종료 코드 1."""
    ops = require(ctx.ops, "ops")
    try:
        doc_id = ops.resolve_doc_id(document)
    except AmbiguousDisplayNo as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    doc = ops.get_source_doc(doc_id) if doc_id else None
    if doc is None:
        typer.echo(f"문서를 찾을 수 없습니다: {_esc(document)}", err=True)
        raise typer.Exit(1)
    return doc


@split_app.command("show")
def split_show(document: Annotated[str, typer.Argument(help="doc_id 또는 doc_no(doc-0001)")]) -> None:
    """분할안(권고, 이유, 후보 번호·표시 이름·자기 블록 수)을 보인다. 확인했으면 결정도 보인다."""
    with _pipeline() as (_graph, ctx):
        doc = _split_doc(ctx, document)
        plan = require(ctx.ops, "ops").doc_plan(doc["doc_id"])
        if plan is None or not plan.get("plan_proposal"):
            typer.echo(f"문서 {doc['doc_no']}에는 분할안이 없습니다(확인이 필요 없었거나 아직 계획하지 않았다)", err=True)
            raise typer.Exit(1)
        for line in split_report.proposal_lines(doc, plan):
            typer.echo(line)


def _exclude_numbers(value: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in value.split(",") if part.strip())
    except ValueError as exc:
        raise typer.BadParameter("쉼표로 구분한 후보 번호여야 합니다(예: 3,5)", param_hint="--exclude") from exc


@split_app.command("confirm")
def split_confirm(
    document: Annotated[str, typer.Argument(help="doc_id 또는 doc_no(doc-0001)")],
    reviewer: Annotated[str, typer.Option(callback=_check_reviewer, help=f"확인하는 사람 이름(1~{REVIEWER_MAX_LEN}자)")],
    no_split: Annotated[bool, typer.Option("--no-split", help="나누지 않는다(문서 전체가 후보 1개)")] = False,
    use: Annotated[SplitUseChoice, typer.Option(help="규칙이 물러난 안으로 나누려면 alternative")] = SplitUseChoice.proposal,
    exclude: Annotated[str, typer.Option(help="나누는 안에서 뺄 후보 번호(쉼표). 뺀 후보의 블록은 모든 후보의 공통 블록이 된다")] = "",
    run: Annotated[bool, typer.Option("--run", help="확정한 뒤 이 문서의 uploaded 검토 건을 후보 번호 순으로 바로 처리한다")] = False,
) -> None:
    """분할안을 확인한다: 이대로 나누기(기본) / 나누지 않기(--no-split) / 후보 빼기(--exclude).

    확정하면 형제 검토 건이 uploaded로 생긴다. 서버 자동 시작이 켜져 있으면 서버가 이어서 처리하고, --run이면 이 명령이
    후보 번호 순으로 직접 처리한다(서버가 먼저 잡은 건은 건너뛴다)."""
    decision = SplitDecision(action="no_split" if no_split else "split", use=cast(SplitUse, use.value),
                             exclude=_exclude_numbers(exclude))
    with _pipeline() as (graph, ctx), _part_no_errors():
        doc = _split_doc(ctx, document)
        try:
            service.confirm_split(ctx, doc["doc_id"], decision, decided_by=reviewer)
        except service.SplitNotPending as exc:
            typer.echo(f"{exc} (이미 확인했거나, 후보 1이 처리 중이거나, 분할 확인이 필요하지 않은 문서입니다)", err=True)
            raise typer.Exit(1) from exc
        except SplitTooFew as exc:
            typer.echo(f"{exc}. 나누지 않으려면 --no-split을 쓰세요", err=True)
            raise typer.Exit(1) from exc
        except InvalidSplitDecision as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from exc
        failed = _run_candidates(graph, ctx, doc["doc_id"]) if run else 0
        for line in split_report.candidate_lines(require(ctx.ops, "ops").tasks_of_doc(doc["doc_id"])):
            typer.echo(line)
        if failed:
            raise typer.Exit(1)


@split_app.command("run")
def split_run(document: Annotated[str, typer.Argument(help="doc_id 또는 doc_no(doc-0001)")]) -> None:
    """확정된 문서의 uploaded 검토 건을 후보 번호 순으로 처리한다(자동 확정된 문서를 서버 없이 처리할 때, split confirm --run과 같다).
    확인 대기 문서는 먼저 split confirm으로 확정해야 한다. 서버가 먼저 잡은 건은 건너뛴다."""
    with _pipeline() as (graph, ctx), _part_no_errors():
        doc = _split_doc(ctx, document)
        if doc["plan_status"] != PLAN_CONFIRMED:
            typer.echo(f"문서 {doc['doc_no']}의 분할이 확정되지 않았습니다(계획 전이거나 확인 대기). split confirm으로 먼저 확정하세요", err=True)
            raise typer.Exit(1)
        failed = _run_candidates(graph, ctx, doc["doc_id"])
        for line in split_report.candidate_lines(require(ctx.ops, "ops").tasks_of_doc(doc["doc_id"])):
            typer.echo(line)
        if failed:
            raise typer.Exit(1)


def _run_candidates(graph: service.Graph, ctx: RegistryContext, doc_id: str) -> int:
    """확정한 문서의 uploaded 검토 건을 후보 번호 순으로 claim_review → start_document 한다(run과 같은 진입). 서버가 먼저 잡은
    건은 건너뛰고 알린다. 한 후보가 실패해도(그 검토 건은 failed로 기록된다) 다음 후보를 돌린다. 실패한 후보 수를 돌려준다."""
    failed = 0
    for task in require(ctx.ops, "ops").tasks_of_doc(doc_id):
        if task["status"] != "uploaded":
            continue
        try:
            service.claim_review(ctx, task["review_id"], from_={"uploaded"})
        except service.ReviewBusy as exc:
            typer.echo(f"{task['review_no']}: 서버가 먼저 처리를 시작했습니다(지금 {exc.status}). 건너뜁니다", err=True)
            continue
        try:
            service.start_document(graph, ctx, task["review_id"])
        except Exception as exc:  # 그 검토 건은 _drive가 failed로 기록했다. 다음 후보를 이어 돌린다
            failed += 1
            typer.echo(f"{task['review_no']}: 처리 실패 {type(exc).__name__}: {_esc(str(exc))[:200]} "
                       f"(`registry retry {task['review_no']}`로 이어 간다)", err=True)
    return failed


@app.command()
def reconcile(apply: Annotated[bool, typer.Option(
        "--apply", help=("등록 기록이 빠진 건을 다시 쓰고, 종료된 검토 건의 active 예약을 폐기하고(T8), "
                         "sync로 반영됐는데 approved로 남은 제안을 applied로 표시한다"))] = False,
              verify_sources: Annotated[bool, typer.Option(
        "--verify-sources", help="보관 원본 전체를 읽어 SHA-256을 기록과 비교한다(검사 10b'. 기본은 크기만)")] = False) -> None:
    """Neo4j와 운영 DB가 어긋난 건을 찾는다(등록 기록 누락, 품번 예약 검사 1~5, 품목 출처 검사 6~8, 온톨로지 제안 검사 9,
    원본 보관 검사 10, 표시 번호 중복 검사 11, 작업 없는 processing 검사 12, 작업 큐 검사 13(영속 큐일 때),
    웹 판단 기록 검사 14, 문서 계획 검사 15(보고만, 분할 확인 대기가 오래된 문서는 정보), 협력사 단가 출처 검사 16(보고만)).

    이전 데이터가 있으면 순서대로 돌린다: registry migrate schema --apply → registry migrate reservations --apply →
    registry migrate parts --apply →
    registry migrate review-payloads --apply → registry migrate review-queue --apply →
    registry migrate sources --apply → registry reconcile --apply.
    --apply가 고치는 것은 등록 기록 누락, 예약 검사 1(종료된 검토 건의 active 예약), 검사 9의 'sync로 반영됐는데 approved로
    남은 제안'(applied로 표시. 새 코드가 겹치는 approved끼리의 충돌은 빼고)뿐이고 나머지는 보고만 한다.
    원본 보관 검사 10은 --apply에서도 아무것도 고치지 않는다(--verify-sources면 해시까지 본다).
    """
    with _backend() as (graph, backend):
        report = service.reconcile(graph, backend.ctx, audit=backend.audit, proposals=backend.proposals.store,
                                   apply=apply, verify_sources=verify_sources, jobs=backend.jobs)
    found, origin = report.reservations, report.provenance
    _echo({"mismatched": report.mismatched, "applied": report.applied, "unknown_in_this_ops_db": report.unknown,
           "reservations": {"ended_active": found.ended_active, "voided": report.voided,
                            "stale_active": found.stale_active, "parts_without_used": found.parts_without_used,
                            "reserved_copy_mismatch": found.reserved_copy_mismatch,
                            "rejected_not_recorded": found.rejected_not_recorded},
           "provenance": {"missing_origin": origin.missing_origin,
                          "review_without_creator": origin.review_without_creator,
                          "creator_without_review": origin.creator_without_review,
                          "reservation_mismatch": origin.reservation_mismatch},
           "proposals": {"synced_not_marked": report.proposals.synced_not_marked,
                         "marked_applied": report.marked_applied, "in_flight": report.proposals.in_flight,
                         "stale_approved": report.proposals.stale_approved,
                         "conflicts": report.proposals.conflicts},
           "sources": _sources_json(report.sources),
           "display_numbers": report.display_numbers, "idle_processing": report.idle_processing,
           "jobs": _jobs_json(report.jobs),
           "proposal_decisions": _decisions_json(report.proposal_decisions),
           "doc_plans": _doc_plans_json(report.doc_plans),
           "supplies": {"missing_review": report.supplies.missing_review,
                        "unknown_review": report.supplies.unknown_review}})
    for line in _reconcile_lines(report, apply):
        typer.echo(line)


def _reconcile_lines(report: service.ReconcileReport, apply: bool) -> list[str]:
    found = report.reservations
    if not report.problems:
        return ["어긋난 건 없음", *_waiting_lines(report.proposal_decisions), *_stale_plan_lines(report.doc_plans)]
    lines = [f"어긋난 건 {report.problems}건"]
    if report.mismatched:
        lines.append(f"- 등록 기록 누락 {len(report.mismatched)}건" + (f", 다시 기록 {len(report.applied)}건" if apply else
                                                                    " (--apply로 다시 기록)"))
    if found.ended_active:
        lines.append(f"- 1 종료된 검토 건의 active 예약 {len(found.ended_active)}건" +
                     (f", 폐기 {len(report.voided)}건" if apply else " (--apply로 폐기)"))
    if found.stale_active:
        lines.append(f"- 2 오래된 active 예약 {len(found.stale_active)}건(보고만. 검토를 마치면 정리된다)")
    if found.parts_without_used:
        lines.append(f"- 3 used 예약이 없는 현재 형식의 품목 {len(found.parts_without_used)}건(보고만. "
                     f"이전 데이터면 `{MIGRATE_RESERVATIONS}`)")
    if found.reserved_copy_mismatch:
        lines.append(f"- 4 운영 DB 예약 사본이 마지막 예약과 다름 {len(found.reserved_copy_mismatch)}건(보고만)")
    if found.rejected_not_recorded:
        nos = ", ".join(row["review_no"] for row in found.rejected_not_recorded)
        lines.append(f"- 5 반려 폐기 뒤 운영 DB 기록이 빠진 검토 건 {len(found.rejected_not_recorded)}건({nos}). "
                     "`registry retry <review_no>`로 이어 간다")
    return (lines + _provenance_lines(report.provenance) + _proposal_lines(report, apply)
            + _source_lines(report.sources) + _display_number_lines(report) + _processing_lines(report)
            + _job_lines(report) + _decision_lines(report.proposal_decisions) + _plan_lines(report.doc_plans)
            + _supply_lines(report.supplies) + _waiting_lines(report.proposal_decisions)
            + _stale_plan_lines(report.doc_plans))


def _supply_lines(found: SupplyFindings) -> list[str]:
    """협력사 단가 검사 16(KAN-supplier-price 6절). 모두 보고만 한다(--apply도 고치지 않는다)."""
    lines = []
    if found.missing_review:
        lines.append(f"- 16 검토 건 출처(review_id)가 없는 협력사 단가 {len(found.missing_review)}건(보고만)")
    if found.unknown_review:
        lines.append(f"- 16 이 운영 DB에 검토 건이 없는 협력사 단가 {len(found.unknown_review)}건(보고만. 운영 DB를 새로 만들었거나 "
                     "다른 운영 DB의 건일 수 있다)")
    return lines


def _doc_plans_json(found: PlanFindings) -> dict[str, Any]:
    return {"count_mismatch": found.count_mismatch, "numbering": found.numbering, "missing_blocks": found.missing_blocks,
            "proposed_shape": found.proposed_shape, "stale_proposals": found.stale_proposals}


def _doc_nos(rows: list[dict[str, Any]]) -> str:
    return ", ".join(_esc(row["doc_no"]) for row in rows)


def _plan_lines(found: PlanFindings) -> list[str]:
    """문서 계획 검사 15a~15d(CR-012). 모두 보고만 한다(--apply도 고치지 않는다. 사람이 판단한다)."""
    lines = []
    if found.count_mismatch:
        lines.append(f"- 15 확정 문서의 검토 건 수가 후보 수와 다름 {len(found.count_mismatch)}건({_doc_nos(found.count_mismatch)}). "
                     "보고만 한다. 형제를 만드는 쓰기는 한 트랜잭션이라 정상 흐름에서는 생기지 않는다")
    if found.numbering:
        lines.append(f"- 15 확정 문서의 후보 번호가 1..N이 아님 {len(found.numbering)}건({_doc_nos(found.numbering)}). 보고만 한다")
    if found.missing_blocks:
        lines.append(f"- 15 여러 부품 문서인데 후보 블록이 빈 검토 건이 있음 {len(found.missing_blocks)}건"
                     f"({_doc_nos(found.missing_blocks)}). 보고만 한다")
    if found.proposed_shape:
        lines.append(f"- 15 분할 확인 대기 문서의 모양이 다름(검토 건이 하나가 아니거나 후보 1이 uploaded가 아님) "
                     f"{len(found.proposed_shape)}건({_doc_nos(found.proposed_shape)}). 보고만 한다")
    return lines


def _stale_plan_lines(found: PlanFindings) -> list[str]:
    """검사 15e: 확인을 잊은 문서(정보. 어긋남 수에 넣지 않는다)."""
    if not found.stale_proposals:
        return []
    shown = ", ".join(f"{_esc(row['doc_no'])}({row['days']}일)" for row in found.stale_proposals)
    return [f"정보: 분할 확인 대기가 오래된 문서 {len(found.stale_proposals)}건({shown}). `registry split show <문서>`로 보고 "
            "`registry split confirm`으로 확인한다"]


def _decisions_json(audit: DecisionAudit) -> dict[str, Any]:
    return {"problems": [dataclasses.asdict(p) for p in audit.problems], "accepted_waiting_total": audit.waiting_total,
            "accepted_waiting": list(audit.waiting), "other_digest_version": audit.other_digest_version}


DECISION_PROBLEM_LABELS: dict[str, str] = {  # 검사 14의 어긋남 종류(records.DecisionProblemKind) → 보고 문장
    "no_decision": "① 웹 판단 상태(accepted·declined)인데 판단 기록이 없는 제안",
    "status_mismatch": "① 마지막 판단의 도착 상태가 지금 상태와 다른 제안",
    "bad_value": "② 판단 기록의 값(decision·channel·상태)이나 짝이 틀린 판단",
    "orphan": "② 제안 행이 없는 판단 기록",
    "digest_changed": "③ 웹 등록 승인 뒤 내용이 바뀐 accepted 제안",
}


def _decision_lines(audit: DecisionAudit) -> list[str]:
    """웹 판단 기록 검사 14(CR-010 X9). 모두 보고만 한다(--apply도 고치지 않는다)."""
    lines = []
    for kind, label in DECISION_PROBLEM_LABELS.items():
        ids = [p.proposal_id for p in audit.problems if p.kind == kind]
        if ids:
            lines.append(f"- 14 {label} {len(ids)}건(보고만): {', '.join(_esc(i) for i in ids)}")
    if audit.other_digest_version:
        lines.append(f"- 14 지문 판이 달라 비교하지 않은 accepted {audit.other_digest_version}건(정보)")
    return lines


def _waiting_lines(audit: DecisionAudit) -> list[str]:
    """검사 14 ④: 웹 등록 승인(accepted) 반영 대기(정보. 어긋남 수에 넣지 않는다)."""
    if not audit.waiting_total:
        return []
    more = f" 외 {audit.waiting_total - len(audit.waiting)}건" if audit.waiting_total > len(audit.waiting) else ""
    return [f"정보: 웹 등록 승인 반영 대기 {audit.waiting_total}건({', '.join(_esc(i) for i in audit.waiting)}{more}). "
            f"`{PROPOSAL_ACCEPTED_QUEUE}`"]


def _sources_json(found: SourceFindings) -> dict[str, Any]:
    return {"missing": found.missing, "size_mismatch": found.size_mismatch, "hash_mismatch": found.hash_mismatch,
            "verified": found.verified, "orphans": found.orphans, "leftovers": found.leftovers,
            "not_stored": found.not_stored, "incomplete_batches": found.incomplete_batches}


def _source_lines(found: SourceFindings) -> list[str]:
    """원본 보관 검사 10(CR-006 H38). 모두 보고만 한다(--apply도 고치지 않는다)."""
    lines = []
    if found.missing:
        lines.append(f"- 10 원본 파일 없음 {len(found.missing)}건(보고만. 키는 있는데 보관소에 파일이 없다)")
    if found.size_mismatch:
        lines.append(f"- 10 원본 크기가 기록과 다름 {len(found.size_mismatch)}건(보고만)")
    if found.hash_mismatch:
        lines.append(f"- 10 원본 해시가 기록과 다름 {len(found.hash_mismatch)}건(보고만)")
    if found.orphans:
        lines.append(f"- 10 보관소에만 있는 파일 {len(found.orphans)}건(보고만. 업로드 중이거나 같은 보관 폴더를 쓰는 "
                     "다른 운영 DB의 파일일 수 있음)")
    if found.leftovers:
        lines.append(f"- 10 보관소에 남은 임시 파일 {len(found.leftovers)}건(보고만. 업로드 중이면 곧 사라진다. 수정 시각이 "
                     "오래된 것은 쓰기 도중 멈췄거나 지우지 못한 것이라 서버를 멈춘 뒤 사람이 정리한다)")
    if found.not_stored:
        lines.append(f"- 10 원본을 보관하지 않은 문서 {len(found.not_stored)}건(`{MIGRATE_SOURCES}`. 그 뒤에도 남으면 "
                     "원본 파일을 잃은 문서다)")
    if found.incomplete_batches:
        lines.append(f"- 10 등록 도중 멈춘 묶음 업로드 {len(found.incomplete_batches)}건(보고만. 등록된 문서는 각자 온전하고, "
                     "다시 올리면 새 묶음이 된다)")
    if not found.verified and (found.missing or found.size_mismatch):
        lines.append(f"  해시까지 확인하려면 `{RECONCILE_VERIFY_SOURCES}`")
    return lines


def _provenance_lines(origin: ProvenanceFindings) -> list[str]:
    """출처 검사 6·7·8(CR-002 D15). 모두 보고만 한다."""
    lines = []
    if origin.missing_origin:
        lines.append(f"- 6 출처 기록(record_origin)이 없는 품목 {len(origin.missing_origin)}건(보고만. 이전 전 데이터면 "
                     f"`{MIGRATE_PARTS}`. 그 뒤에도 남으면 created_by_review를 분류하지 못한 품목이라 사람이 판단한다)")
    if origin.review_without_creator:
        lines.append(f"- 7 검토 건 출처인데 created_by_review가 없는 품목 {len(origin.review_without_creator)}건(보고만)")
    if origin.creator_without_review:
        lines.append(f"- 7 시드·들여온 출처인데 created_by_review가 있는 품목 {len(origin.creator_without_review)}건(보고만. "
                     f"옛 표지값 'seed'면 `{MIGRATE_PARTS}`가 지운다)")
    if origin.reservation_mismatch:
        lines.append(f"- 8 품목 출처와 같은 번호의 used 예약 출처가 다름 {len(origin.reservation_mismatch)}건(보고만)")
    return lines


def _proposal_lines(report: service.ReconcileReport, apply: bool) -> list[str]:
    """제안 검사 9(CR-003). --apply는 sync 뒤 표시가 빠진 approved만 applied로 바꾼다(충돌은 빼고)."""
    found, lines = report.proposals, []
    if found.synced_not_marked:
        lines.append(f"- 9 반영됐는데 approved로 남은 제안 {len(found.synced_not_marked)}건" +
                     (f", applied로 표시 {len(report.marked_applied)}건" if apply else
                      f" (--apply 또는 `{PROPOSAL_MARK_SYNCED}`)"))
    if found.in_flight:
        lines.append(f"- 9 queued·running인 제안 {len(found.in_flight)}건(보고만. 서버가 멈춘 뒤 남은 것이면 "
                     f"`{PROPOSAL_RESET}`. 서버가 다시 시작하면 failed로 정리된다)")
    if found.stale_approved:
        lines.append(f"- 9 목표 버전보다 현재 버전이 높은데 새 코드가 없는 approved 제안 {len(found.stale_approved)}건"
                     f"(보고만. 커밋하지 않은 반영이면 `{PROPOSAL_REVERT}`)")
    if found.conflicts:
        ids = ", ".join(row["proposal_id"] for row in found.conflicts)
        lines.append(f"- 9 충돌: 새 코드가 서로 겹치는 approved 제안 {len(found.conflicts)}건({ids}). 보고만 하고 "
                     f"applied·superseded로 자동 표시하지 않는다(`{PROPOSAL_MARK_SYNCED}`·--apply 모두). "
                     "어느 제안이 반영됐는지 git 기록으로 확인한다")
    return lines


def _display_number_lines(report: service.ReconcileReport) -> list[str]:
    """표시 번호 검사 11(BUG-004, CR-008 P20). 보고만 한다."""
    lines = []
    for column, key, label in (("review_no", "review_id", "검토 건"), ("doc_no", "doc_id", "문서")):
        rows = report.display_numbers.get(column, [])
        if not rows:
            continue
        groups: dict[str, list[str]] = {}
        for row in rows:
            groups.setdefault(row["no"], []).append(row[key])
        shown = "; ".join(f"{no}: {', '.join(ids)}" for no, ids in groups.items())
        lines.append(f"- 11 같은 표시 번호를 가진 {label} {len(groups)}개 번호({shown}). 보고만 한다. "
                     f"키({key})가 달라 데이터는 그대로이고 번호 정리는 사람이 한다. 그동안 CLI에는 {key}를 넘긴다")
    return lines


def _jobs_json(found: JobFindings | None) -> dict[str, Any] | None:
    """검사 13(CR-009 G27 ②) JSON. 메모리 큐(SQLite 운영 DB)면 None."""
    if found is None:
        return None
    return {"expired_running": found.expired_running, "uncleaned": found.uncleaned,
            "orphan_proposals": list(found.orphans.proposal_ids), "orphan_actions": list(found.orphans.action_ids),
            "queued": found.queued, "exhausted_total": found.exhausted_total}


def _job_lines(report: service.ReconcileReport) -> list[str]:
    """검사 13(작업 큐). 모두 보고만 한다(--apply도 고치지 않는다. 서버가 켜지면 회수·시작 정리가 한다)."""
    found = report.jobs
    if found is None or not found.count:
        return []
    lines: list[str] = []
    if found.expired_running:
        shown = ", ".join(f"{_esc(r['review_id'])}({r['kind']}, {r['heartbeat_at']})" for r in found.expired_running)
        lines.append(f"- 13 임대가 끝난 running 작업 {len(found.expired_running)}건({shown}). 보고만 한다. "
                     "서버가 꺼져 있었으면 켜면 회수해 잇고, 켜져 있으면 그 서버의 작업이 멈춘 것이다(다시 시작하면 회수한다)")
    if found.uncleaned:
        shown = ", ".join(f"{_esc(r['review_id'])}({r['kind']}, {r['error']})" for r in found.uncleaned)
        lines.append(f"- 13 꺼냄 상한으로 실패한 작업의 정리가 빠짐 {len(found.uncleaned)}건({shown}). 보고만 한다. "
                     "processing이면 `registry retry <review_no> --from-processing`으로 잇는다")
    if found.orphans.count:
        lines.append(f"- 13 작업 행 없이 진행 중인 제안 {len(found.orphans.proposal_ids)}건·웹 재개 작업 "
                     f"{len(found.orphans.action_ids)}건(보고만. 서버를 다시 시작하면 failed로 정리한다)")
    lines.append(f"- 13 대기 중인 작업 {found.queued}건, 꺼냄 상한으로 실패한 작업 누계 {found.exhausted_total}건(정보)")
    return lines


def _processing_lines(report: service.ReconcileReport) -> list[str]:
    """검사 12(B2-FIX). 보고만 한다(서버 시작 때도 일괄 정리하지 않는다). 영속 큐면 '살아 있는 작업 행 없음'(CR-009 G27 ①)."""
    rows = report.idle_processing
    if not rows:
        return []
    shown = ", ".join(f"{row['review_no']}({row['current_stage'] or '-'}, {row['updated_at']})" for row in rows)
    what = ("대기 중·실행 중인 서버 작업(작업 행)" if report.jobs is not None
            else "진행 중인 웹 재개 작업(api_action queued·running)")
    return [f"- 12 processing인데 {what}이 없는 검토 건 {len(rows)}건({shown}). "
            "보고만 한다. 서버·CLI가 지금 돌리는 처리일 수 있으니 마지막 갱신 시각을 보고, 돌리고 있지 않으면(서버 재시작 등) "
            "`registry retry <review_no> --from-processing`으로 잇는다"]


@app.command()
def ping(
    llm: Annotated[bool, typer.Option("--llm", help="모델에 1회 호출해 본다(API 비용)")] = False,
) -> None:
    """운영·평가 Neo4j에 ping하고 운영 DB(PostgreSQL이면 연결·스키마 개정·로캘·표지 표, CR-009)를 점검하고 현재 규칙 버전과
    사양서 파싱을 확인한다(LangSmith trace 1건). 기본은 LLM을 부르지 않는다."""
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

    from registry import schema

    result["ops_db"] = schema.ops_db_status(settings.DATABASE_URL, settings.postgres)  # CR-009 G29
    ok = ok and bool(result["ops_db"]["ok"])

    ctx = build_context(settings)
    config: RunnableConfig = {"run_name": "registry:ping", "tags": [settings.APP_ENV], "metadata": {"command": "ping"}}
    try:
        result["checks"] = RunnableLambda(lambda _: _ping_checks(ctx, llm)).invoke(None, config)
    except Exception as exc:  # 확인 실패 내용을 그대로 보여 준다
        ok = False
        result["checks"] = {"error": f"{type(exc).__name__}: {exc}"}
    result["langsmith_tracing"] = settings.LANGSMITH_TRACING
    wait_for_all_tracers()

    _echo(result)
    raise typer.Exit(0 if ok else 1)


def _ping_checks(ctx: RegistryContext, call_llm: bool) -> dict[str, Any]:
    from registry.llm.client import SettingsChatModel, load_prompt, structured
    from registry.llm.render import blocks_json, candidates_table
    from registry.llm.schemas import ClassMappingOutput
    from registry.nodes.map_class import rank_candidates

    ontology = require(ctx.ontology, "ontology")
    version = ontology.current_version()
    snapshot = ontology.load(version)
    blocks = require(ctx.parsers, "parsers").parse(PING_SPEC)
    out: dict[str, Any] = {"ontology_version": version, "spec": PING_SPEC.name, "blocks": len(blocks)}
    if call_llm:
        model = require(ctx.llm, "llm")
        settings = require(ctx.settings, "settings")
        messages = load_prompt("class_mapping").chat().format_messages(
            candidates=candidates_table(snapshot, rank_candidates(snapshot, blocks, settings.mapping.max_candidates)),
            blocks_json=blocks_json(blocks))
        mapped = structured(model, ClassMappingOutput).invoke(messages)
        out["llm"] = {"model": settings.LLM_MODEL, "class_code": mapped.class_code,
                      "dropped_settings": model.dropped if isinstance(model, SettingsChatModel) else []}
    return out


def _compiled_source(src: Path | None) -> tuple[Path, Any]:
    from registry.ontology.compile import CompileError, compile_ontology
    from registry.ontology.spec import SourceError

    settings = get_settings()
    src_dir = src or PROJECT_ROOT / settings.ONTOLOGY_DIR
    try:
        compiled = compile_ontology(src_dir, issue_levels=settings.issue_levels)
    except (CompileError, SourceError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc
    for warning in compiled.warnings:
        typer.echo(f"경고: {warning}", err=True)
    return src_dir, compiled


@ontology_app.command("diff")
def ontology_diff(src: Annotated[Path | None, typer.Option(help="원본 디렉터리(기본 ONTOLOGY_DIR)")] = None) -> None:
    """Neo4j의 현재 버전과 비교해 바뀔 것, 영향받는 품목, 필요한 버전 올림 수준을 보인다. 쓰지 않는다."""
    from registry.ontology import loader

    _, compiled = _compiled_source(src)
    with Neo4jClient.from_conn(get_settings().neo4j_conn("main")) as client:
        report = loader.diff(client, compiled)
    typer.echo("\n".join(report.lines()))
    raise typer.Exit(1 if report.problems else 0)


@ontology_app.command("sync")
def ontology_sync(
    src: Annotated[Path | None, typer.Option(help="원본 디렉터리(기본 ONTOLOGY_DIR)")] = None,
    applied_by: Annotated[str | None, typer.Option(help="적용한 사람(기본 OS 사용자)")] = None,
    allow_dirty: Annotated[bool, typer.Option(help="커밋하지 않은 변경으로 sync(APP_ENV=dev만)")] = False,
) -> None:
    """원본을 컴파일해 Neo4j에 버전별 스냅샷과 온톨로지 그래프로 반영한다(PRD 10.4절)."""
    import getpass

    from registry.ontology import loader

    src_dir, compiled = _compiled_source(src)
    settings = get_settings()
    git = loader.git_state([src_dir, Path(loader.__file__).parent], PROJECT_ROOT)
    with Neo4jClient.from_conn(settings.neo4j_conn("main")) as client:
        try:
            report = loader.sync(client, compiled, git=git, applied_by=applied_by or getpass.getuser(),
                                 allow_dirty=allow_dirty, app_env=settings.APP_ENV)
        except loader.SyncRefused as exc:
            typer.echo(f"sync하지 않음:\n{exc}", err=True)
            raise typer.Exit(1) from exc
    typer.echo("\n".join(report.lines()))
    if not report.unchanged:
        typer.echo(f"반영: {compiled.version} ({compiled.hash}, git {git.commit or '-'}{' dirty' if git.dirty else ''})")
    if allow_dirty:  # 커밋하지 않은 반영을 운영 기록(applied)으로 남기지 않는다(E40)
        typer.echo("--allow-dirty sync라 온톨로지 제안을 applied로 표시하지 않았다", err=True)
        return
    _mark_synced_after_sync(settings)


def _mark_synced_after_sync(settings: Settings) -> None:
    """sync 성공 뒤 같은 프로세스에서 mark-synced(4.5절, E40). 실패해도 sync는 끝났으므로 경고만 낸다(reconcile 9가 나중에 맞춘다)."""
    from registry.proposals.synced import mark_synced

    try:
        with _proposal_backend() as backend:
            report = mark_synced(backend.proposals.store, _current_snapshot(backend))
    except Exception as exc:  # 표시 실패가 sync 결과를 바꾸지 않는다
        typer.echo(f"경고: 온톨로지 제안 표시(mark-synced)에 실패했다({type(exc).__name__}). sync는 끝났다. "
                   f"`{PROPOSAL_MARK_SYNCED}` 또는 `{RECONCILE}`로 맞춘다\n운영 DB: {_ops_db(settings)}", err=True)
        return
    typer.echo("\n".join([*report.lines(), f"운영 DB: {_ops_db(settings)}"]))


# ---------------------------------------------------------------- 온톨로지 제안(CR-003 4.3~4.5절)
# 제안 문자열(LLM·문서·요청자 입력)은 draft.escape_text(기본 모드)를 거쳐 보인다. show는 json.dumps(ensure_ascii=True)다.
# 제안 검사가 만든 메시지(check_result)는 만들 때 이미 escape_text를 거쳤고, 다시 keep_printable로 거른다(E42).


def _ops_db(settings: Settings) -> str:
    """메시지에 보이는 운영 DB(E39). 비밀번호는 가리고, SQLite 상대 경로면 실행 폴더 기준임을 알린다."""
    from registry import dburl

    url = dburl.parse(settings.DATABASE_URL)
    if url.drivername != "sqlite":
        return dburl.shown(settings.DATABASE_URL)
    shown = f"{url.drivername}:///{url.database or ''}"  # 경로를 그대로(render_as_string은 ':'를 %3A로 바꾼다)
    if url.database and not Path(url.database).is_absolute():
        shown += f" (상대 경로라 실행 폴더 {Path.cwd()} 기준이다. 서버와 같은 DB인지 확인하고 절대 경로를 권장한다)"
    return shown


def _fail(message: str, settings: Settings) -> NoReturn:
    typer.echo(f"{message}\n운영 DB: {_ops_db(settings)}", err=True)
    raise typer.Exit(1)


@contextmanager
def _proposal_backend() -> Iterator[Backend]:
    """제안 명령의 조립(build_backend 한 곳: 운영 DB·Neo4j·제안 묶음). 그래프는 열지 않는다."""
    backend = build_backend(get_settings())
    try:
        yield backend
    finally:
        backend.close()


@contextmanager
def _proposal_errors(settings: Settings) -> Iterator[None]:
    """반영 거부·저장소 오류는 traceback 대신 안내와 운영 DB 경로, 종료 코드 1."""
    from neo4j.exceptions import DriverError, Neo4jError
    from sqlalchemy.exc import SQLAlchemyError

    from registry.ontology.source import OntologyVersionNotFound
    from registry.proposals.apply import ApplyError
    from registry.proposals.draft import escape_text

    try:
        yield
    except ApplyError as exc:
        _fail(f"반영하지 않음: {exc}", settings)
    except (SQLAlchemyError, Neo4jError, DriverError, OntologyVersionNotFound, OSError) as exc:
        _fail(f"{type(exc).__name__}: {escape_text(str(exc), 300, keep_printable=True)}", settings)


def _current_snapshot(backend: Backend) -> CompiledOntology:
    """Neo4j(데모는 파일) 현재 버전의 스냅샷."""
    ontology = require(backend.ctx.ontology, "ontology")
    snapshot = ontology.load(ontology.current_version())
    if not isinstance(snapshot, CompiledOntology):
        raise TypeError(f"현재 스냅샷이 CompiledOntology가 아니다: {type(snapshot).__name__}")
    return snapshot


def _operator(decided_by: str | None) -> str | None:
    """승인·반려한 사람. 넘기지 않으면 OS 사용자(알 수 없으면 None, 부르는 쪽이 거부한다)."""
    import getpass

    if decided_by is not None:
        return decided_by
    try:
        return getpass.getuser()
    except Exception:  # 사용자 환경 변수·계정 정보가 없는 환경(getpass는 OSError·KeyError 등을 낸다)
        return None


def _esc(text: str | None) -> str:
    from registry.proposals.draft import escape_text

    return escape_text(text or "", None)


def _proposal_record(backend: Backend, settings: Settings, proposal_id: str) -> ProposalRecord:
    record = backend.proposals.store.get(proposal_id)
    if record is None:
        _fail(f"제안 {_esc(proposal_id)}이(가) 이 운영 DB에 없다", settings)
    return record


# CLI reject의 출발 상태(CR-010 4.5절). 웹 판단(accepted·declined)도 관리자가 반려로 닫는다
REJECTABLE: frozenset[str] = frozenset({"draft", "invalid", "accepted", "declined"})
UNVERIFIED = "(본인 확인 안 됨)"  # 웹 판단 이름 표기(J9). 로그인이 없어 화면에 입력한 이름 그대로다


def _web_decision_text(decided: DecisionRecord) -> str:
    """마지막 웹 판단 한 줄: 판단 · 이름(본인 확인 안 됨) · 시각 · 메모. 이름은 escape_text, 메모는 json.dumps(E42)."""
    text = f"판단 {decided.decision} · {_esc(decided.reviewer)}{UNVERIFIED} · {_esc(decided.decided_at)}"
    return text + (f" · 메모 {json.dumps(decided.comment, ensure_ascii=True)}" if decided.comment else "")


@proposal_app.command("list")
def proposal_list(
    status: Annotated[list[str] | None, typer.Option("--status", help="이 상태만(여러 번 줄 수 있다)")] = None,
) -> None:
    """온톨로지 제안 목록(최신 먼저). 목표 클래스·새 코드로 묶어 보인다. 줄 끝에 마지막 웹 판단(이름은 본인 확인 안 됨).

    웹에서 등록 승인한 반영 대기열은 --status accepted(CR-010 J12)."""
    from registry.proposals.records import STATUSES, target_of

    settings = get_settings()
    wanted = set(status or [])
    unknown = sorted(wanted - set(STATUSES))
    if unknown:
        raise typer.BadParameter(f"알 수 없는 상태 {unknown}(가능: {', '.join(STATUSES)})", param_hint="--status")
    with _proposal_backend() as backend, _proposal_errors(settings):
        records = backend.proposals.store.list(wanted or None)  # type: ignore[arg-type]  # STATUSES로 검사했다
        decided = backend.proposals.store.last_decisions([r.proposal_id for r in records])
        ops = require(backend.ctx.ops, "ops")
        review_no = {r.review_id: (ops.get_review_task(r.review_id) or {}).get("review_no") for r in records}
    if not records:  # 다른 운영 DB를 보고 있을 수 있어 경로를 같이 보인다(E39, U7 R5)
        typer.echo(f"제안 없음\n운영 DB: {_ops_db(settings)}")
        return
    groups: dict[tuple[str, tuple[str, ...]], list[ProposalRecord]] = {}
    for r in records:
        groups.setdefault((target_of(r) or "-", r.new_codes), []).append(r)
    for (target, codes), items in groups.items():
        typer.echo(f"[{_esc(target)}] {', '.join(_esc(c) for c in codes) or '(새 코드 없음)'}")
        for r in items:
            extra = f" 목표 {_esc(r.target_version)}" if r.target_version else ""
            extra += f" 반영 {_esc(r.applied_version)}" if r.applied_version else ""
            last = decided.get(r.proposal_id)
            extra += f" {_web_decision_text(last)}" if last else ""
            typer.echo(f"  {_esc(r.proposal_id)} {r.status} {_esc(review_no.get(r.review_id) or r.review_id)} "
                       f"r{r.review_round} 기준 {_esc(r.base_version)} 요청 {_esc(r.requested_by)}({r.request_count}회) "
                       f"{_esc(r.requested_at)}{extra}")
    typer.echo(f"운영 DB: {_ops_db(settings)}")


@proposal_app.command("show")
def proposal_show(proposal_id: Annotated[str, typer.Argument(help="proposal_id")]) -> None:
    """제안 행 전부를 JSON으로 보인다(ensure_ascii라 한글·제어 문자는 \\u로 이스케이프된다).

    content_digest(지금 내용 지문)와 웹 판단 이력(decisions, 최신 먼저 proposal_review.max_decisions_shown건, 이름은 본인 확인
    안 됨. same_digest는 그 판단의 지문이 지금 지문과 같은가)을 함께 싣는다(CR-010 4.8절)."""
    from registry.proposals.digest import content_digest

    settings = get_settings()
    with _proposal_backend() as backend, _proposal_errors(settings):
        record = _proposal_record(backend, settings, proposal_id)
        history = backend.proposals.store.decisions(proposal_id, settings.proposal_review.max_decisions_shown)
    digest = content_digest(record)
    shown = {**dataclasses.asdict(record), "content_digest": digest,
             "decisions": [{**dataclasses.asdict(d), "reviewer_verified": False, "same_digest": d.content_digest == digest}
                           for d in history]}
    typer.echo(json.dumps(shown, ensure_ascii=True, indent=2))


def _apply_env(backend: Backend, settings: Settings, src: Path | None) -> ApplyEnv:
    from registry.proposals.apply import ApplyEnv, git_changes

    src_dir = src or PROJECT_ROOT / settings.ONTOLOGY_DIR
    ontology = require(backend.ctx.ontology, "ontology")
    return ApplyEnv(src_dir=src_dir, store=backend.proposals.store, history=backend.proposals.history,
                    current=_current_snapshot(backend), current_version=ontology.current_version, settings=settings,
                    changed_files=lambda: git_changes(src_dir))


def _apply_lines(result: ApplyResult, settings: Settings) -> list[str]:
    head = {"applied": "원본에 덧붙이고 approved로 기록했다",
            "recorded": "원본에는 이미 덧붙여져 있어 운영 DB에만 기록했다(재실행)",
            "unchanged": "이미 approved다(변화 없음)",
            "reverted": "덧붙인 조각을 걷어 내고 draft로 되돌렸다"}[result.mode]
    lines = [f"제안 {_esc(result.proposal_id)}: {head} ({result.base_version} → {result.target_version})",
             f"파일: {', '.join(result.files)}"]
    lines += [f"변경: {c}" for c in result.changes] + [f"영향: {i}" for i in result.impacts]
    lines += [f"경고: {w}" for w in result.warnings]
    lines.append(f"웹 판단(이름은 본인 확인 안 됨): {_web_decision_text(result.web_decision) if result.web_decision else '없음'}")
    lines += [f"경고: {w}. 그래도 반영했다(웹 판단은 반영 조건이 아니다)" for w in result.web_warnings]
    lines.append(f"운영 DB: {_ops_db(settings)}")
    if result.mode == "reverted":
        return [*lines, "git status로 ontology/에 남은 변경이 없는지 확인한다"]
    return [*lines, f"커밋하지 않았다. 다음: {PROPOSAL_REGRESSION}", "커밋 메시지:", result.commit_message]


def _run_apply(proposal_id: str, *, revert: bool, edited: Path | None = None, decided_by: str | None = None,
               src: Path | None = None) -> None:
    from registry.proposals.apply import apply_proposal, revert_proposal

    settings = get_settings()
    edited_data = None
    if edited is not None:
        try:
            edited_data = json.loads(edited.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            _fail(f"수정본 {edited}을(를) JSON으로 읽지 못했다({type(exc).__name__})", settings)
    with _proposal_backend() as backend, _proposal_errors(settings):
        env = _apply_env(backend, settings, src)
        result = revert_proposal(env, proposal_id) if revert else apply_proposal(
            env, proposal_id, decided_by=_operator(decided_by), edited=edited_data)
    typer.echo("\n".join(_apply_lines(result, settings)))


@proposal_app.command("apply")
def proposal_apply(
    proposal_id: Annotated[str, typer.Argument(help="proposal_id")],
    edited: Annotated[Path | None, typer.Option(
        "--edited", help="관리자 수정본 JSON(정규형 ProposalDraft). 검사를 다시 돌리고 새 코드·목표 클래스를 다시 쓴다")] = None,
    revert: Annotated[bool, typer.Option(
        "--revert", help=("커밋 전 취소(revert와 같다): 덧붙인 조각을 걷어 내고 approved → draft. 조각 밖 변경이 있거나 "
                          "이미 커밋했으면 거부(커밋한 반영은 git revert)"))] = False,
    decided_by: Annotated[str | None, typer.Option(help=(
        "승인자(기본 OS 사용자). 비었거나 200자를 넘거나 출력할 수 없는 문자가 있으면 거부"))] = None,
    src: Annotated[Path | None, typer.Option(help="원본 디렉터리(기본 ONTOLOGY_DIR)")] = None,
) -> None:
    """승인한 제안을 원본에 덧붙이고(version minor 올림) draft → approved로 기록한다. 커밋하지 않고 커밋 메시지를 보인다.

    YAML·CSV에는 덧붙이기만 하고(바이트 접두·파싱·컴파일 해시 검증, 하나라도 어긋나면 이번에 쓴 파일을 원복),
    ontology/.proposal.lock으로 같은 작업 폴더 안의 동시 실행을 막는다. 기록 직전에 Neo4j 현재 버전을 다시 읽어 바뀌었으면
    기록하지 않는다. 파일은 썼는데 운영 DB 기록만 실패했으면 다시 실행해 기록만 한다(멱등. --edited로 반영했으면 같은 수정본을
    다시 넘긴다).
    """
    if revert and edited is not None:
        raise typer.BadParameter("--revert와 --edited는 함께 쓰지 않는다", param_hint="--edited")
    _run_apply(proposal_id, revert=revert, edited=edited, decided_by=decided_by, src=src)


@proposal_app.command("revert")
def proposal_revert(
    proposal_id: Annotated[str, typer.Argument(help="proposal_id")],
    src: Annotated[Path | None, typer.Option(help="원본 디렉터리(기본 ONTOLOGY_DIR)")] = None,
) -> None:
    """커밋하기 전에 반영을 취소한다(apply --revert와 같다). 조각을 걷어 내고 approved → draft.

    대상 파일이 모두 커밋하지 않은 변경이고 그 밖에는 변경이 없을 때만 한다. 이미 커밋했으면 git revert로 되돌린다.
    """
    _run_apply(proposal_id, revert=True, src=src)


@proposal_app.command("reject")
def proposal_reject(
    proposal_id: Annotated[str, typer.Argument(help="proposal_id")],
    reason: Annotated[str, typer.Option("--reason", help="반려 사유")],
    decided_by: Annotated[str | None, typer.Option(help=(
        "반려한 사람(기본 OS 사용자). 비었거나 200자를 넘거나 출력할 수 없는 문자가 있으면 거부"))] = None,
) -> None:
    """draft·invalid·accepted·declined 제안을 반려한다(rejected, 종결). 원본(ontology/)은 건드리지 않는다.
    웹 판단(accepted·declined)도 관리자가 확정해 닫는다(CR-010 J2)."""
    from registry.proposals.apply import ApplyError, now_iso, require_operator

    settings = get_settings()
    if not reason.strip():
        raise typer.BadParameter("반려 사유가 비어 있다", param_hint="--reason")
    try:
        operator = require_operator(_operator(decided_by))
    except ApplyError as exc:
        _fail(str(exc), settings)
    with _proposal_backend() as backend, _proposal_errors(settings):
        record = _proposal_record(backend, settings, proposal_id)
        done = backend.proposals.store.transition(proposal_id, from_=set(REJECTABLE), to="rejected",
                                                  decided_by=operator, decided_at=now_iso(),
                                                  decision_reason=reason.strip())
        if not done:
            _fail(f"제안 상태가 {record.status}라 반려하지 않았다(draft·invalid·accepted·declined만)", settings)
    typer.echo(f"제안 {_esc(proposal_id)}: rejected (처리 {_esc(operator)})")


@proposal_app.command("reset")
def proposal_reset(proposal_id: Annotated[str, typer.Argument(help="proposal_id")]) -> None:
    """queued·running으로 남은 제안을 failed(reset)로 바꾼다. 사용자는 화면에서 다시 요청할 수 있다."""
    from registry.proposals.records import ERROR_MESSAGES

    settings = get_settings()
    with _proposal_backend() as backend, _proposal_errors(settings):
        record = _proposal_record(backend, settings, proposal_id)
        done = backend.proposals.store.transition(proposal_id, from_={"queued", "running"}, to="failed",
                                                  error_code="reset", error=ERROR_MESSAGES["reset"])
        if not done:
            _fail(f"제안 상태가 {record.status}라 초기화하지 않았다(queued·running만)", settings)
    typer.echo(f"제안 {_esc(proposal_id)}: failed(reset)")


@proposal_app.command("mark-synced")
def proposal_mark_synced() -> None:
    """현재 온톨로지 버전의 코드로 approved → applied, 겹치는 나머지 → superseded로 표시한다(멱등).

    registry ontology sync가 성공한 뒤 같은 함수를 부른다(--allow-dirty면 부르지 않는다). 표시가 빠졌을 때 단독으로 쓴다.
    새 코드가 서로 겹치는 approved가 둘 이상이면 그 제안들은 표시하지 않는다(reconcile 검사 9가 충돌로 보고한다).
    """
    from registry.proposals.synced import mark_synced

    settings = get_settings()
    with _proposal_backend() as backend, _proposal_errors(settings):
        report = mark_synced(backend.proposals.store, _current_snapshot(backend))
    typer.echo("\n".join([*report.lines(), f"운영 DB: {_ops_db(settings)}"]))


@eval_app.command("prepare")
def eval_prepare(
    src: Annotated[Path | None, typer.Option(help="원본 디렉터리(기본 ONTOLOGY_DIR)")] = None,
    seed_dir: Annotated[Path, typer.Option(help="시드 디렉터리")] = PROJECT_ROOT / "data" / "seed",
    allow_dirty: Annotated[bool, typer.Option(help="커밋하지 않은 온톨로지 변경으로 sync(APP_ENV=dev만)")] = False,
) -> None:
    """평가 전용 Neo4j(NEO4J_EVAL_URI)를 비우고 sync + seed load 한다(PRD 12절). (:EvalMarker)가 있거나 빈 DB에서만 비운다.

    EVAL_DATABASE_URL이 있으면 평가 PostgreSQL도 비우고 HEAD + 체크포인터 표 + 표지 registry_eval_marker로 맞춘다(CR-009 G32).
    PostgreSQL이어야 하고 운영 DATABASE_URL과 다른 DB여야 하며, 운영 표지 registry_ops_marker가 있으면 무조건, 평가 표지 없이 표가
    있으면 거부한다(종료 코드 1). 거부 여부는 Neo4j를 비우기 전에 먼저 본다. 운영 DB는 어떤 경우에도 지우지 않는다.
    """
    import getpass

    from registry import eval_db
    from registry.ontology import loader

    src_dir, compiled = _compiled_source(src)
    settings = get_settings()
    git = loader.git_state([src_dir, Path(loader.__file__).parent], PROJECT_ROOT)
    try:
        with_ops_db = eval_db.preflight_ops_db(settings)
    except eval_db.EvalRefused as exc:
        typer.echo(f"평가 DB를 준비하지 않음(평가 PostgreSQL): {exc}", err=True)
        raise typer.Exit(1) from exc
    with Neo4jClient.from_conn(settings.neo4j_conn("eval")) as client:
        try:
            report = eval_db.prepare(client, settings, compiled, seed_dir, git=git, applied_by=getpass.getuser(),
                                     allow_dirty=allow_dirty)
        except (eval_db.EvalRefused, loader.SyncRefused) as exc:
            typer.echo(f"평가 DB를 준비하지 않음: {exc}", err=True)
            raise typer.Exit(1) from exc
    typer.echo("\n".join(report.lines()))
    if not with_ops_db:
        typer.echo("평가 PostgreSQL: EVAL_DATABASE_URL이 비어 있어 건너뜀(평가 target은 임시 SQLite)")
        return
    try:
        ops_report = eval_db.prepare_ops_db(settings)
    except eval_db.EvalRefused as exc:
        typer.echo(f"평가 PostgreSQL을 준비하지 않음: {exc}", err=True)
        typer.echo(EVAL_DBS_OUT_OF_STEP, err=True)
        raise typer.Exit(1) from exc
    assert ops_report is not None
    typer.echo("\n".join(ops_report.lines()))
    if ops_report.problems:
        typer.echo(EVAL_DBS_OUT_OF_STEP, err=True)
        raise typer.Exit(1)


# eval prepare가 Neo4j 평가 DB를 비운 뒤 평가 PostgreSQL에서 거부됐다(잠금 안 재확인·잠금 대기 시한, db R4). 평가 DB끼리라 손실은 없다
EVAL_DBS_OUT_OF_STEP = ("Neo4j 평가 DB는 이미 새로 준비했지만 평가 PostgreSQL은 준비하지 못해 평가 DB 둘의 상태가 서로 맞지 않는다. "
                        "원인을 고친 뒤 registry eval prepare를 다시 실행한다(두 평가 DB를 다시 맞춘다)")


@migrate_app.command("schema")
def migrate_schema(
    apply: Annotated[bool, typer.Option(help="실제로 쓴다(기본은 dry run)")] = False,
) -> None:
    """운영 DB(PostgreSQL) 스키마를 코드의 개정(HEAD)으로 올리고 체크포인터 표·표지 표를 만든다(CR-009 G29). SQLite면 할 일이 없다.

    기본은 dry run(현재 개정·적용할 개정·체크포인터 표 개정·표지 표를 보인다), --apply면 Alembic upgrade head(쓰기 잠금 아래
    한 트랜잭션) → 스키마 langgraph와 체크포인터 setup(별도 연결) → 표지 표 registry_ops_marker 순서로 한다.
    데이터베이스 로캘이 builtin C.UTF-8이 아니거나 다른 표지(평가 DB)가 있으면 아무것도 하지 않는다(종료 코드 1).
    체크포인터 INVALID 인덱스가 남으면 종료 코드 1(관리자가 지우고 다시 실행).
    서버·CLI를 끄고 실행한다. 다시 돌리면 할 일이 없다.
    순서: registry migrate schema --apply → registry migrate reservations --apply → registry migrate parts --apply →
    registry migrate review-payloads --apply → registry migrate review-queue --apply →
    registry migrate sources --apply → registry reconcile --apply.
    """
    from registry import schema

    settings = get_settings()
    seconds = settings.postgres.lock_timeout_ms / 1000
    typer.echo(schema.MIGRATE_SCHEMA_NOTE.format(seconds=seconds))
    typer.echo(schema.MIGRATE_SCHEMA_INVALID_NOTE.format(seconds=seconds))
    run = schema.apply if apply else schema.plan
    report = run(settings.DATABASE_URL, settings.postgres)
    typer.echo("\n".join(report.lines()))
    if report.problems:
        raise typer.Exit(1)
    typer.echo(f"다음: `{MIGRATE_RESERVATIONS}`(예약 모델 이전)" if apply else f"쓰려면 --apply. 순서: {MIGRATE_ORDER}")


@migrate_app.command("reservations")
def migrate_reservations(
    apply: Annotated[bool, typer.Option(help="실제로 쓴다(기본은 dry run)")] = False,
) -> None:
    """예약 노드를 번호마다 하나로 옮기고(D20) CR-001 모양으로 맞춘다(origin 채우기 T10, 등록이 끝난 active를 used로 T9).

    기본은 dry run(아무것도 쓰지 않음), --apply면 스키마를 맞춘 뒤 한 트랜잭션으로 이전한다. 다시 돌리면 0건이다.
    순서: registry migrate schema --apply → registry migrate reservations --apply → registry migrate parts --apply →
    registry migrate review-payloads --apply → registry migrate review-queue --apply →
    registry migrate sources --apply → registry reconcile --apply.
    품번 형식은 기록하지 않는다. 형식 기록이 없고 발급 이력이 있는 DB는 초기화한 뒤 시드를 다시 적재한다.
    """
    from registry.stores.reservation_migration import migrate_reservations as run

    with Neo4jClient.from_conn(get_settings().neo4j_conn("main")) as client:
        report = run(client, apply=apply)
    typer.echo("\n".join(report.lines()))
    typer.echo(f"다음: `{MIGRATE_PARTS}`(품목 출처 이전)" if apply else
               f"쓰려면 --apply. 순서: {MIGRATE_ORDER}")


@migrate_app.command("parts")
def migrate_parts(
    apply: Annotated[bool, typer.Option(help="실제로 쓴다(기본은 dry run)")] = False,
) -> None:
    """품목 출처를 기록하고 옛 표지값 'seed'를 지운다(CR-002 D11).

    record_origin이 없는 :Part를 created_by_review로 분류해 채우고, 출처가 이미 seed인 :Part에 남은
    created_by_review='seed'와 시드 협력사 품번 연결(REFERS_TO)의 review_id='seed'를 지운다.
    기본은 dry run(아무것도 쓰지 않음), --apply면 한 트랜잭션으로 다시 읽고 분류한 뒤 쓴다. 다시 돌리면 0건이다.
    'seed'는 seed, ULID는 review로 채운다. 그 밖의 값(null, rv-0001 같은 표시 번호)은 쓰지 않고 보고만 한다(사람이 판단).
    순서: registry migrate schema --apply → registry migrate reservations --apply → registry migrate parts --apply →
    registry migrate review-payloads --apply → registry migrate review-queue --apply →
    registry migrate sources --apply → registry reconcile --apply.
    """
    from registry.stores.part_migration import migrate_parts as run

    with Neo4jClient.from_conn(get_settings().neo4j_conn("main")) as client:
        report = run(client, apply=apply)
    typer.echo("\n".join(report.lines()))
    typer.echo(f"다음: `{MIGRATE_REVIEW_PAYLOADS}`(저장된 검토 payload의 계약 버전)" if apply else
               f"쓰려면 --apply. 순서: {MIGRATE_ORDER}")


@migrate_app.command("review-payloads")
def migrate_review_payloads(
    apply: Annotated[bool, typer.Option(help="실제로 쓴다(기본은 dry run)")] = False,
) -> None:
    """운영 DB에 저장된 검토 payload(review_payload)의 계약 버전을 현재 버전으로 올린다.

    contract_version이 현재보다 낮은 행만 대상이고, 버전 값만 바꾼 결과가 현재 계약으로 검증될 때만 올린다.
    검증에 실패한 행과 버전을 읽을 수 없거나 현재보다 높은 행은 쓰지 않고 보고만 한다(사람이 판단).
    기본은 dry run(아무것도 쓰지 않음), --apply면 한 트랜잭션으로 쓴다. 다시 돌리면 0건이다.
    순서: registry migrate schema --apply → registry migrate reservations --apply → registry migrate parts --apply →
    registry migrate review-payloads --apply → registry migrate review-queue --apply →
    registry migrate sources --apply → registry reconcile --apply.
    """
    from registry.payload_migration import migrate_review_payloads as run

    with _migration_ops(get_settings(), apply=apply) as ops:
        report = run(ops, apply=apply)
    typer.echo("\n".join(report.lines()))
    typer.echo(f"다음: `{MIGRATE_REVIEW_QUEUE}`(검토 대기 묶음)" if apply else f"쓰려면 --apply. 순서: {MIGRATE_ORDER}")


@migrate_app.command("review-queue")
def migrate_review_queue(
    apply: Annotated[bool, typer.Option(help="실제로 쓴다(기본은 dry run)")] = False,
) -> None:
    """검토 대기 건(in_review)의 묶음(review_task.queue_group)을 현재 payload로 다시 계산해 채운다(CR-004 D12).

    다른 건만 고친다. 기본은 dry run(아무것도 쓰지 않음), --apply면 건마다 한 트랜잭션으로, 읽은 라운드가 그대로인 건만 쓴다.
    다시 돌리면 0건이다. 묶음 규칙(review_queue.group_of, issues.py의 kind, 승인 차단 판단, 에이전트 판정)을 바꾸면 배포 때 --apply가 필수다.
    dedupe 범위·워터마크는 채우지 않는다(기존 대기 건은 다음 중복 재판정 뒤부터 재확인 표시가 생긴다).
    순서: registry migrate schema --apply → registry migrate reservations --apply → registry migrate parts --apply →
    registry migrate review-payloads --apply → registry migrate review-queue --apply →
    registry migrate sources --apply → registry reconcile --apply.
    """
    from registry.queue_migration import migrate_review_queue as run

    with _migration_ops(get_settings(), apply=apply) as ops:
        report = run(ops, apply=apply)
    typer.echo("\n".join(report.lines()))
    typer.echo(f"다음: `{MIGRATE_SOURCES}`(원본 보관 키)" if apply else f"쓰려면 --apply. 순서: {MIGRATE_ORDER}")


@migrate_app.command("sources")
def migrate_sources(
    apply: Annotated[bool, typer.Option(help="실제로 쓴다(기본은 dry run)")] = False,
) -> None:
    """원본 보관 키(source_doc.storage_key)가 없는 문서의 원본을 보관소(SOURCE_STORE_DIR)에 두고 키를 채운다(CR-006 H39).

    보관소의 그 키에 파일이 이미 있으면(업로드 폴더의 기존 파일) 해시가 같을 때 키만 채운다. 없으면 행의 path(그대로, 상대 경로면
    프로젝트 루트 기준도)를 찾아 해시가 같을 때 복사한 뒤 채운다. 파일이 없거나 해시가 다르거나 형식 밖이면 보고만 한다.
    path는 바꾸지 않는다. 기본은 dry run(아무것도 쓰지 않음), --apply면 행마다 따로 커밋한다. 다시 돌리면 0건이다.
    이미 시작한 검토 건의 retry는 체크포인트의 원래 위치를 읽는다(보관본은 내려받기·원문 보기·처리 시작 전 문서에 쓰인다).
    순서: registry migrate schema --apply → registry migrate reservations --apply → registry migrate parts --apply →
    registry migrate review-payloads --apply → registry migrate review-queue --apply →
    registry migrate sources --apply → registry reconcile --apply.
    """
    from registry.context import check_source_store_dir
    from registry.sources.local import LocalSourceStore
    from registry.stores.source_migration import migrate_sources as run

    settings = get_settings()
    store = LocalSourceStore(check_source_store_dir(settings))  # 보관 위치 검증(H3, 위반이면 시작 거부)
    with _migration_ops(settings, apply=apply) as ops:
        report = run(ops, store, apply=apply)
    typer.echo("\n".join(report.lines()))
    typer.echo(f"다음: `{RECONCILE}`" if apply else f"쓰려면 --apply. 순서: {MIGRATE_ORDER}")


@contextmanager
def _migration_ops(settings: Settings, *, apply: bool) -> Iterator[SqlOpsRepo]:
    """context.migration_ops_repo. dry run에서 운영 DB 파일이 없으면 만들지 않고 종료 코드 1."""
    from registry.context import OpsDbMissing, migration_ops_repo

    try:
        with migration_ops_repo(settings, apply=apply) as ops:
            yield ops
    except OpsDbMissing as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


@migrate_app.command("ops-db")
def migrate_ops_db(
    source: Annotated[str, typer.Option("--from", help="원본 SQLite 운영 DB(sqlite:///<경로> 또는 경로). 읽기만 한다")],
    apply: Annotated[bool, typer.Option(help="실제로 쓴다(기본은 dry run)")] = False,
) -> None:
    """SQLite 운영 DB를 비어 있는 PostgreSQL 운영 DB(DATABASE_URL)로 한 번 옮긴다(CR-009 G30). 운영 순서와 별개인 일회성 이전이다.

    대상은 `registry migrate schema --apply`를 마친(HEAD, 표지 표 registry_ops_marker) 빈 운영 DB여야 한다. 기본은 dry run(표마다 행 수,
    진행 중인 건·고아 행·표시 번호 중복·길이 초과·NUL 같은 문제). 문제가 하나라도 있으면 --apply를 거부한다(종료 코드 1).
    --apply는 한 트랜잭션으로 옮기고 표마다 행 수·해시를 원본과 비교한다(다르면 롤백). 다시 돌리면 '대상이 비어 있지 않음'으로 거부한다.
    인자 오류(원본이 SQLite 파일이 아님, 대상이 PostgreSQL이 아님)는 종료 코드 2.
    순서: registry migrate ops-db --from … --apply → registry migrate checkpoints --from … --apply → registry reconcile.
    서버는 두 이전 명령을 마친 뒤 켠다.
    """
    from registry.ops_commands import MIGRATE_CHECKPOINTS, MIGRATE_FROM_SQLITE
    from registry.stores.ops_db_migration import MIGRATE_NOTE
    from registry.stores.ops_db_migration import migrate_ops_db as run

    settings = get_settings()
    typer.echo(MIGRATE_NOTE)
    with _migration_errors(settings.DATABASE_URL):
        report = run(source, settings.DATABASE_URL, settings.postgres, apply=apply)
    typer.echo("\n".join(report.lines()))
    if report.problems:
        raise typer.Exit(1)
    typer.echo(f"다음: `{MIGRATE_CHECKPOINTS}`(체크포인트)" if apply else f"쓰려면 --apply. 순서: {MIGRATE_FROM_SQLITE}")


@migrate_app.command("checkpoints")
def migrate_checkpoints(
    source: Annotated[str, typer.Option("--from", help="원본 SQLite 체크포인트 파일 경로(예: data/checkpoints.sqlite). 읽기만 한다")],
    apply: Annotated[bool, typer.Option(help="실제로 쓴다(기본은 dry run)")] = False,
) -> None:
    """SQLite 체크포인트를 PostgreSQL 체크포인터(DATABASE_URL의 스키마 langgraph)로 옮긴다(CR-009 G31). 일회성 이전이다.

    기본은 dry run(thread·체크포인트 수, 옮길 것·완료·부분 이전). 대상에 같은 thread가 있으면 원본과 비교해 같으면 완료, 다르면 부분 이전으로
    보고하고 --apply를 거부한다(종료 코드 1, 관리자 SQL로 지운 뒤 다시). --apply는 옮길 thread를 옮긴 뒤 다시 비교한다.
    인자 오류는 종료 코드 2. 순서: registry migrate ops-db → registry migrate checkpoints → registry reconcile.
    서버는 두 이전 명령을 마친 뒤 켠다.
    """
    from registry.checkpoint_migration import MIGRATE_NOTE
    from registry.checkpoint_migration import migrate_checkpoints as run
    from registry.ops_commands import MIGRATE_FROM_SQLITE, RECONCILE_REPORT

    settings = get_settings()
    typer.echo(MIGRATE_NOTE)
    with _migration_errors(settings.DATABASE_URL):
        report = run(source, settings.DATABASE_URL, settings.postgres, apply=apply)
    typer.echo("\n".join(report.lines()))
    if report.problems:
        raise typer.Exit(1)
    typer.echo(f"다음: `{RECONCILE_REPORT}`, 그다음 서버를 켠다" if apply else f"쓰려면 --apply. 순서: {MIGRATE_FROM_SQLITE}")


@contextmanager
def _migration_errors(url: str) -> Iterator[None]:
    """이전 명령의 오류: 인자 오류(MigrationArgError)는 종료 코드 2, DB 오류(연결 실패, 스키마 개정 불일치 등)는 비밀번호 없는 한 줄과
    종료 코드 1(G36). 대상 트랜잭션은 이미 롤백됐다."""
    from sqlite3 import Error as SqliteError

    from psycopg import Error as PsycopgError
    from sqlalchemy.exc import SQLAlchemyError

    from registry import schema
    from registry.stores.ops_db_migration import MigrationArgError
    from registry.stores.ops_repo import SchemaOutdated

    try:
        yield
    except MigrationArgError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc
    except (SQLAlchemyError, PsycopgError, SqliteError, SchemaOutdated, OSError) as exc:
        typer.echo(f"이전하지 않음: {schema._safe_error(exc, url)}", err=True)
        raise typer.Exit(1) from exc


@agent_app.command("report")
def agent_report(
    show_all: Annotated[bool, typer.Option("--all", help="건별 비교를 모두 보인다(기본은 심각한 불일치·놓친 후보만)")] = False,
) -> None:
    """에이전트 판정(첫 라운드 payload를 지금 규칙으로 다시 판정)과 담당자 첫 결정을 비교한다. 운영 DB를 읽기만 한다.

    신규 판정 → 수정 없이 신규 승인·등록이면 일치, 값 수정·기존 품번 연결·클래스 지정·반려면 심각한 불일치.
    사람 검토 판정인데 첫 라운드에 수정 없이 승인했으면 놓친 후보. 자동 등록(REVIEW_MODE=agent)한 건은 따로 센다.
    자동 등록을 켜는 기준(대상 수, 허용 불일치)은 팀이 정한다(CR-013).
    """
    from registry.agent_report import compare
    from registry.stores.agent_report_rows import first_round_rows

    with _migration_ops(get_settings(), apply=False) as ops:
        rows = first_round_rows(ops)
    typer.echo("\n".join(compare(rows).lines(show_all=show_all)))


@seed_app.command("load")
def seed_load(
    seed_dir: Annotated[Path, typer.Option(help="시드 디렉터리")] = PROJECT_ROOT / "data" / "seed",
) -> None:
    """시드 제품을 Neo4j 현재 온톨로지 버전으로 검사한 뒤 MERGE한다(멱등, PRD 10.4절 7번)."""
    from registry.ontology import loader
    from registry.ontology.source import Neo4jOntologySource, OntologyVersionNotFound
    from registry.stores.seed import SeedError

    settings = get_settings()
    with Neo4jClient.from_conn(settings.neo4j_conn("main")) as client:
        source = Neo4jOntologySource(client)
        try:
            snapshot = source.load(source.current_version())
            plan = loader.seed_load(client, snapshot, seed_dir, fmt=settings.part_no.to_format())
        except (OntologyVersionNotFound, SeedError, *PART_NO_SEED_ERRORS) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from exc
    for warning in plan.warnings:
        typer.echo(f"경고: {warning}", err=True)
    links = sum(len(p.supplier_parts) for p in plan.parts)
    typer.echo(f"시드 적재: 품목 {len(plan.parts)}건, 협력사 {len(plan.suppliers)}곳, 협력사 품번 {links}건 "
               f"(온톨로지 {snapshot.version})")


@contextmanager
def _supplier_backend() -> Iterator[Backend]:
    """협력사 명령의 조립(build_backend 한 곳, 그래프는 열지 않는다). 끝나면 닫는다."""
    backend = build_backend(get_settings())
    try:
        yield backend
    finally:
        backend.close()


@supplier_app.command("add")
def supplier_add(code: Annotated[str, typer.Argument(help="협력사 코드(공백·'|' 없이. 협력사 품번 비교 키에 쓰인다)")],
                 name: Annotated[str, typer.Argument(help="협력사 이름")]) -> None:
    """협력사를 만든다(문서에서 읽은 협력사·단가를 받으려면 마스터에 먼저 있어야 한다). 같은 코드·같은 이름이면 그대로 둔다(멱등).
    같은 코드가 다른 이름으로 있으면 덮어쓰지 않고 실패한다. suppliers.yaml의 seed load도 이미 있는 이름은 덮어쓰지 않는다."""
    from registry.stores.product_repo import SupplierNameConflict
    from registry.supply import InvalidSupplyValue

    with _supplier_backend() as backend:
        try:
            created = require(backend.ctx.products, "products").create_supplier(code, name)
        except (InvalidSupplyValue, SupplierNameConflict) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from exc
    typer.echo(f"협력사 {code}({name.strip()})을(를) " + ("만들었습니다" if created else "이미 있습니다(변경 없음)"))


@supplier_app.command("list")
def supplier_list() -> None:
    """협력사 목록(코드순)."""
    with _supplier_backend() as backend:
        rows = require(backend.ctx.products, "products").list_suppliers()
    from registry.proposals.draft import escape_text

    for row in rows:  # 이름은 사람이 넣은 값이라 보이지 않는 문자만 이스케이프하고 한글은 그대로 보인다
        typer.echo(f"{escape_text(row['code'], None, keep_printable=True)}	{escape_text(row['name'], None, keep_printable=True)}")
    if not rows:
        typer.echo("협력사 없음")


@export_app.command("events")
def export_events(
    since: Annotated[str | None, typer.Option(help="이 event_id(ULID) 다음부터. 받은 마지막 event_id를 ERP가 들고 있다가 다시 준다")] = None,
    limit: Annotated[int | None, typer.Option(min=1, help="한 번에 낼 이벤트 수. 생략하면 --since 다음 전부")] = None,
    event_type: Annotated[str | None, typer.Option("--type", help="이벤트 종류 하나만(supplier.created·supply.created·supply.price_changed)")] = None,
) -> None:
    """ERP 연동용 outbox 이벤트(KAN-supplier-price 7절)를 JSON Lines로 stdout에 낸다(한 줄에 이벤트 하나, event_id 순).
    아무것도 쓰지 않는다: 읽음 표시나 확인 응답이 없고 커서는 ERP가 들고 있다. 같은 event_id가 다시 오면 ERP가 무시한다(멱등 키).
    같은 시각에 다른 트랜잭션이 만든 이벤트가 늦게 커밋될 수 있으니 ERP는 마지막 커서에서 조금 겹치게 다시 읽는다."""
    import sys

    from registry.outbox import InvalidOutboxRead, check_event_id

    try:
        cursor = None if since is None else check_event_id(since)
        with _supplier_backend() as backend:
            rows = require(backend.ctx.products, "products").list_outbox_events(
                cursor, sys.maxsize if limit is None else limit, event_type)  # 상한을 새로 정하지 않는다. 없으면 전부
    except InvalidOutboxRead as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    for row in rows:  # ensure_ascii라 줄바꿈·제어·보이지 않는 문자와 한글이 모두 \uXXXX로 나가 한 줄 JSON이 깨지지 않는다
        typer.echo(json.dumps({k: row[k] for k in ("event_id", "type", "occurred_at", "record_origin", "payload")},
                              ensure_ascii=True, sort_keys=True, separators=(",", ":")))


@contracts_app.command("export")
def contracts_export() -> None:
    """contracts.py에서 JSON Schema와 예시를 만든다. 다음은 pnpm --dir web gen:types."""
    from registry.contract_export import CONTRACTS_DIR, export

    for path in export():
        typer.echo(path.relative_to(CONTRACTS_DIR.parent).as_posix())


@prompts_app.command("lock")
def prompts_lock() -> None:
    """프롬프트 version·본문 해시를 versions.lock에 쓴다. 본문만 바꾸고 version을 올리지 않았으면 거부한다."""
    from registry.llm.client import write_lock

    try:
        _echo(write_lock())
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
