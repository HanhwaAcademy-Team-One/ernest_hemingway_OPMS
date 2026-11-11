"""날짜 조건 스킬의 공통 도구(PRD-chatbot 5·6절 '날짜 처리'): 기간 인자 모델, 범위 해석, 문서 목록 훑기.

- PeriodArgs: period(enum) 또는 date_from·date_to(ISO). 둘을 함께 주거나 없는 날짜를 주면 인자 검증이 거절한다(SkillArgsInvalid).
  날짜 계산은 LLM이 아니라 chat/period.py가 한다.
- scan_documents: 문서 목록을 최신 업로드순으로 쪽을 넘기며 읽는다. 읽는 행 수는 settings.skills.filter_scan_rows까지이고,
  상한에 닿아 다 읽지 못했으면 complete=False다(0건이어도 '없다'고 단정하지 않는다). stop이 참이면 이어지는 행은 조건에 맞을 수 없어 멈춘다.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, model_validator

from registry.chat.period import ISO_DATE_PATTERN, DateRange, Period, PeriodError, check_period_args, resolve_period
from registry.chat.skills.base import SkillContext
from registry.chat.skills.common import SOURCE_PAGE_SIZE_MAX, page_size
from registry.contracts import PAGE_MAX, DocumentView

PERIOD_DESCRIPTION = (
    "기간(현지 날짜 기준). today=오늘, yesterday=어제, last_7_days=최근 일주일·최근 7일(오늘 포함), last_30_days=최근 한 달·최근 30일(오늘 포함), "
    "this_week=이번 주(월요일부터), last_week=지난주, this_month=이번 달, last_month=지난달. 날짜를 직접 계산하지 말고 가능하면 이 값을 쓴다. "
    "date_from·date_to와 함께 쓰지 않는다."
)
DATE_FROM_DESCRIPTION = (
    "기간의 처음 날짜(YYYY-MM-DD, 포함). 연도 없이 말한 날짜('11월 9일')는 <today>의 연도로 채운다. date_to 없이 주면 그 하루만이다. "
    "period와 함께 쓰지 않는다."
)
DATE_TO_DESCRIPTION = "기간의 마지막 날짜(YYYY-MM-DD, 포함). 반드시 date_from과 함께 준다(date_from보다 앞서면 안 된다)."


class PeriodArgs(BaseModel):
    """기간 조건. 셋 다 생략하면 기간 조건이 없다(스킬이 정한 기본으로 간다)."""

    model_config = ConfigDict(extra="forbid")

    period: Period | None = Field(default=None, description=PERIOD_DESCRIPTION)
    date_from: str | None = Field(default=None, pattern=ISO_DATE_PATTERN, description=DATE_FROM_DESCRIPTION)
    date_to: str | None = Field(default=None, pattern=ISO_DATE_PATTERN, description=DATE_TO_DESCRIPTION)

    @model_validator(mode="after")
    def _period_or_dates(self) -> PeriodArgs:
        """period와 날짜를 함께 줬거나 없는 달력 날짜(2월 30일)·거꾸로 된 순서·date_to만 있는 것을 거절한다."""
        try:
            check_period_args(self.period, self.date_from, self.date_to)
        except PeriodError as exc:
            raise ValueError(str(exc)) from None
        return self

    @property
    def has_period(self) -> bool:
        return self.period is not None or self.date_from is not None


def range_of(args: PeriodArgs, ctx: SkillContext) -> DateRange | None:
    """기간 조건이 있으면 현지 날짜 경계의 UTC 범위, 없으면 None. 시계와 시간대는 SkillContext가 준다."""
    if not args.has_period:
        return None
    return resolve_period(args.period, args.date_from, args.date_to, ctx.now(), ctx.timezone)


@dataclass(frozen=True)
class DocumentScan:
    """문서 목록을 훑은 결과. rows는 읽은 행(stop이 참이 된 행부터는 뺀다), complete는 조건에 맞을 수 있는 행을 빠짐없이 읽었는가."""

    rows: list[DocumentView]
    complete: bool
    scanned: int
    total: int


def scan_documents(ctx: SkillContext, *, status: str | None, plan_state: str | None,
                   stop: Callable[[DocumentView], bool] | None = None) -> DocumentScan:
    """ctx.source.documents를 최신 업로드순으로 쪽을 넘기며 읽는다(상한은 ctx.filter_scan_rows, 없으면 한 쪽).

    stop(doc)이 참이면 그 행과 이어지는 행은 조건에 맞을 수 없어(업로드순 정렬) 여기서 멈추고 complete=True로 본다.
    읽기 상한에 닿았는데 아직 행이 남았으면 complete=False다(호출 쪽이 '일부만 조회했어요'를 알려야 한다).
    """
    limit = ctx.filter_scan_rows if ctx.filter_scan_rows is not None else page_size(ctx)
    read_size = min(limit, SOURCE_PAGE_SIZE_MAX)
    rows: list[DocumentView] = []
    scanned = total = 0
    for source_page in range(1, PAGE_MAX + 1):
        page = ctx.source.documents(status=status, plan_state=plan_state, page=source_page, size=read_size)
        total = page.total
        for doc in page.items[:limit - scanned]:
            if stop is not None and stop(doc):
                return DocumentScan(rows=rows, complete=True, scanned=scanned, total=total)
            rows.append(doc)
            scanned += 1
        if not page.items or scanned >= total:
            return DocumentScan(rows=rows, complete=True, scanned=scanned, total=total)
        if scanned >= limit:
            break
    return DocumentScan(rows=rows, complete=False, scanned=scanned, total=total)


def failed_document(ctx: SkillContext, review_id: str) -> DocumentView | None:
    """초안(payload) 없이 실패한 검토 건(분류 단계 실패 등)의 문서 행. 실패 문서만 훑어(상한 filter_scan_rows) 검토 건 id로 찾는다.
    review_outcome과 review_detail이 함께 쓴다(KAN-135). 상한 안에서 못 찾으면 None이다."""
    scan = scan_documents(ctx, status="failed", plan_state=None)
    return next((d for d in scan.rows if d.review_id == review_id), None)
