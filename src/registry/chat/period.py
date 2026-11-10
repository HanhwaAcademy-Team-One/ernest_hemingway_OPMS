"""날짜 범위 해석(PRD-chatbot 6절 '날짜 처리'). 날짜 계산은 LLM이 아니라 이 순수 함수가 한다.

- 스킬 입력은 period(enum) 또는 date_from·date_to(ISO YYYY-MM-DD, 양끝 포함)다. 둘을 함께 주면 거절한다.
- 경계는 설정(chat_settings.yaml timezone)의 현지 날짜 0시다. 현지 날짜 경계를 UTC로 바꿔 서버 시각(UTC ISO 문자열)과 비교한다.
- 주는 월요일에 시작한다. 라벨은 사람이 읽는 해요체 문맥용 문자열이다("2026-11-09(어제)", "2026-11-03 ~ 2026-11-09").
- 시각은 UTC로 읽고 표시는 현지 시간("11-09 14:32", 올해가 아니면 연도 포함)이다. 읽을 수 없는 문자열은 그대로 둔다(추측하지 않는다).
- 이 모듈은 저장소·웹 층을 모른다(import 경계).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Literal, get_args

Period = Literal["today", "yesterday", "last_7_days", "last_30_days", "this_week", "last_week", "this_month", "last_month"]
PERIODS: tuple[str, ...] = get_args(Period)
ISO_DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
ISO_DATE = re.compile(ISO_DATE_PATTERN)
LAST_7_DAYS, LAST_30_DAYS = 7, 30  # 오늘을 포함한 최근 일수
DAYS_PER_WEEK = 7
WEEKDAY_NAMES = ("월", "화", "수", "목", "금", "토", "일")  # date.weekday()의 월요일(0) 순서
# 기간 이름(헤드라인·라벨용). 키가 Period와 같음은 시험이 고정한다
PERIOD_NAMES: dict[str, str] = {
    "today": "오늘", "yesterday": "어제", "last_7_days": "최근 7일", "last_30_days": "최근 30일",
    "this_week": "이번 주", "last_week": "지난주", "this_month": "이번 달", "last_month": "지난달",
}
RANGE_SEPARATOR = " ~ "
UNIT = timedelta(days=1)


class PeriodError(ValueError):
    """기간 인자가 맞지 않는다(둘을 함께 줬거나, 없는 날짜이거나, 순서가 거꾸로다). 메시지에 입력 값 원문을 싣지 않는다."""


@dataclass(frozen=True)
class DateRange:
    """[start_utc, end_utc_exclusive) 시각 범위와 사람이 읽는 문구. 모든 시각은 UTC다."""

    start_utc: datetime
    end_utc_exclusive: datetime
    label_text: str  # 예: "2026-11-09(어제)", "2026-11-03 ~ 2026-11-09"
    phrase: str  # 문장 앞머리용. 예: "어제(2026-11-09)", "2026-11-03 ~ 2026-11-09"

    def contains(self, moment: datetime) -> bool:
        """moment(시간대 있는 시각)가 범위 안이면 True."""
        return self.start_utc <= moment < self.end_utc_exclusive

    def contains_iso(self, text: str) -> bool | None:
        """ISO 문자열 시각이 범위 안인가. 읽을 수 없으면 None(맞는다고 추측하지 않는다)."""
        moment = parse_utc(text)
        return None if moment is None else self.contains(moment)


def parse_utc(text: str) -> datetime | None:
    """서버가 준 ISO 8601 문자열을 UTC 시각으로. 시간대가 없으면 UTC로 본다. 읽을 수 없으면 None."""
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return (moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)).astimezone(UTC)


def parse_iso_date(text: str) -> date:
    """YYYY-MM-DD를 실제 달력 날짜로. 형식이 아니거나 없는 날짜(2월 30일)면 PeriodError."""
    if not ISO_DATE.fullmatch(text):
        raise PeriodError("날짜는 YYYY-MM-DD 형식이어야 합니다")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise PeriodError("달력에 없는 날짜입니다") from None


def local_midnight_utc(day: date, tz: tzinfo) -> datetime:
    """현지 날짜 day의 0시를 UTC 시각으로."""
    return datetime.combine(day, time.min, tzinfo=tz).astimezone(UTC)


def local_today(now: datetime, tz: tzinfo) -> date:
    return now.astimezone(tz).date()


def month_start(day: date) -> date:
    return day.replace(day=1)


def period_days(period: str, today: date) -> tuple[date, date]:
    """period가 가리키는 현지 날짜 범위(처음·끝 날짜, 양끝 포함). 이번 주·이번 달은 오늘까지다."""
    if period == "today":
        return today, today
    if period == "yesterday":
        return today - UNIT, today - UNIT
    if period == "last_7_days":
        return today - (LAST_7_DAYS - 1) * UNIT, today
    if period == "last_30_days":
        return today - (LAST_30_DAYS - 1) * UNIT, today
    if period == "this_week":
        return today - today.weekday() * UNIT, today
    if period == "last_week":
        this_monday = today - today.weekday() * UNIT
        return this_monday - DAYS_PER_WEEK * UNIT, this_monday - UNIT
    if period == "this_month":
        return month_start(today), today
    if period == "last_month":
        this_first = month_start(today)
        last_day = this_first - UNIT
        return month_start(last_day), last_day
    raise PeriodError("알 수 없는 기간입니다")


def day_text(first: date, last: date) -> str:
    return first.isoformat() if first == last else f"{first.isoformat()}{RANGE_SEPARATOR}{last.isoformat()}"


def texts_for(first: date, last: date, name: str | None, in_label: bool) -> tuple[str, str]:
    """(label_text, phrase). 이름이 있으면 문장 앞머리는 '이름(날짜)'이고, 라벨은 in_label일 때만 '날짜(이름)'이다."""
    days = day_text(first, last)
    if name is None:
        return days, days
    return (f"{days}({name})" if in_label else days), f"{name}({days})"


def check_period_args(period: str | None, date_from: str | None, date_to: str | None) -> tuple[date, date] | None:
    """인자 조합과 날짜를 검사한다. 날짜를 줬으면 (처음, 끝) 날짜를, period만(또는 아무것도 없으면) None을 돌려준다.

    period와 날짜를 함께 줬거나, date_to만 줬거나, 없는 달력 날짜이거나, 끝이 처음보다 앞서면 PeriodError.
    """
    if period is not None and (date_from is not None or date_to is not None):
        raise PeriodError("period와 date_from·date_to를 함께 쓸 수 없습니다")
    if date_from is None:
        if date_to is not None:
            raise PeriodError("date_to만 줄 수 없습니다. date_from도 함께 주세요")
        if period is not None and period not in PERIODS:
            raise PeriodError("알 수 없는 기간입니다")
        return None
    first = parse_iso_date(date_from)
    last = first if date_to is None else parse_iso_date(date_to)
    if last < first:
        raise PeriodError("date_to가 date_from보다 앞섭니다")
    return first, last


def resolve_period(period: str | None, date_from: str | None, date_to: str | None, now: datetime, tz: tzinfo) -> DateRange:
    """period 또는 date_from·date_to를 현지 날짜 경계의 UTC 범위로 바꾼다.

    - 인자 조합 오류는 check_period_args와 같다. 아무것도 주지 않아도 PeriodError(기간 없음은 호출 쪽이 정한다).
    - 하루짜리(오늘·어제)는 날짜를 직접 줘도 이름을 붙인다("2026-11-09(어제)"). 여러 날은 날짜 범위만 라벨이다.
    - now는 시간대 있는 시각이다(naive면 UTC로 본다).
    """
    days = check_period_args(period, date_from, date_to)
    today = local_today(now if now.tzinfo is not None else now.replace(tzinfo=UTC), tz)
    name: str | None
    if period is not None:
        first, last = period_days(period, today)
        name = PERIOD_NAMES[period]
    elif days is not None:
        first, last = days
        name = PERIOD_NAMES["today"] if first == last == today else PERIOD_NAMES["yesterday"] if first == last == today - UNIT else None
    else:
        raise PeriodError("기간을 정하려면 period 또는 date_from이 필요합니다")
    label, phrase = texts_for(first, last, name, in_label=first == last)
    return DateRange(local_midnight_utc(first, tz), local_midnight_utc(last + UNIT, tz), label, phrase)


def format_local(text: str, now: datetime, tz: tzinfo) -> str:
    """UTC ISO 문자열을 현지 시각 'MM-DD HH:MM'으로. 올해가 아니면 'YYYY-MM-DD HH:MM'. 읽을 수 없으면 원문 그대로."""
    moment = parse_utc(text)
    if moment is None:
        return text
    local = moment.astimezone(tz)
    this_year = local_today(now if now.tzinfo is not None else now.replace(tzinfo=UTC), tz).year
    return local.strftime("%m-%d %H:%M" if local.year == this_year else "%Y-%m-%d %H:%M")


def today_item(now: datetime, tz: tzinfo, tz_name: str) -> dict[str, str]:
    """계획 프롬프트의 <today> 블록 원소. 오늘 날짜(현지)와 요일, 시간대 이름."""
    day = local_today(now if now.tzinfo is not None else now.replace(tzinfo=UTC), tz)
    return {"today": day.isoformat(), "weekday": WEEKDAY_NAMES[day.weekday()], "timezone": tz_name}
