"""날짜 범위 해석(KAN-118, PRD-chatbot 6절 '날짜 처리'): period 전부, 날짜 직접 지정, 경계(월말·연말·DST), 검증 실패, 현지 표시."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from registry.chat.period import (
    PERIOD_NAMES, PERIODS, DateRange, PeriodError, check_period_args, format_local, parse_utc, resolve_period, today_item,
)

SEOUL = ZoneInfo("Asia/Seoul")
NEW_YORK = ZoneInfo("America/New_York")
NOW = datetime(2026, 11, 10, 9, 0, tzinfo=UTC)  # 서울 2026-11-10(화) 18:00


def span(r: DateRange, tz: ZoneInfo = SEOUL) -> tuple[str, str]:
    """범위의 처음·끝(제외) 시각을 현지 시각으로."""
    return r.start_utc.astimezone(tz).strftime("%Y-%m-%d %H:%M"), r.end_utc_exclusive.astimezone(tz).strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- period 전부(오늘은 서울 2026-11-10 화요일)

CASES = {
    "today": (("2026-11-10", "2026-11-11"), "2026-11-10(오늘)", "오늘(2026-11-10)"),
    "yesterday": (("2026-11-09", "2026-11-10"), "2026-11-09(어제)", "어제(2026-11-09)"),
    "last_7_days": (("2026-11-04", "2026-11-11"), "2026-11-04 ~ 2026-11-10", "최근 7일(2026-11-04 ~ 2026-11-10)"),
    "last_30_days": (("2026-10-12", "2026-11-11"), "2026-10-12 ~ 2026-11-10", "최근 30일(2026-10-12 ~ 2026-11-10)"),
    "this_week": (("2026-11-09", "2026-11-11"), "2026-11-09 ~ 2026-11-10", "이번 주(2026-11-09 ~ 2026-11-10)"),
    "last_week": (("2026-11-02", "2026-11-09"), "2026-11-02 ~ 2026-11-08", "지난주(2026-11-02 ~ 2026-11-08)"),
    "this_month": (("2026-11-01", "2026-11-11"), "2026-11-01 ~ 2026-11-10", "이번 달(2026-11-01 ~ 2026-11-10)"),
    "last_month": (("2026-10-01", "2026-11-01"), "2026-10-01 ~ 2026-10-31", "지난달(2026-10-01 ~ 2026-10-31)"),
}


def test_every_period_is_covered_and_named() -> None:
    assert set(CASES) == set(PERIODS) == set(PERIOD_NAMES)


@pytest.mark.parametrize("period", PERIODS)
def test_each_period_resolves_to_local_midnight_boundaries(period: str) -> None:
    (first, after), label, phrase = CASES[period]
    r = resolve_period(period, None, None, NOW, SEOUL)
    assert span(r) == (f"{first} 00:00", f"{after} 00:00")
    assert (r.label_text, r.phrase) == (label, phrase)
    assert r.start_utc.tzinfo is not None and r.start_utc.utcoffset() == timedelta(0)  # UTC로 바꿔 비교한다


def test_local_day_is_not_the_utc_day() -> None:
    """서울 어제(11-09)는 UTC로 11-08 15:00 ~ 11-09 15:00이다. UTC 날짜로 자르면 한나절이 어긋난다."""
    r = resolve_period("yesterday", None, None, NOW, SEOUL)
    assert (r.start_utc, r.end_utc_exclusive) == (datetime(2026, 11, 8, 15, tzinfo=UTC), datetime(2026, 11, 9, 15, tzinfo=UTC))
    late = datetime(2026, 11, 9, 16, 30, tzinfo=UTC)  # 서울은 이미 11-10 01:30 = '오늘'
    assert resolve_period("today", None, None, late, SEOUL).label_text == "2026-11-10(오늘)"


def test_contains_is_start_inclusive_and_end_exclusive() -> None:
    r = resolve_period("yesterday", None, None, NOW, SEOUL)
    assert r.contains(r.start_utc) and not r.contains(r.end_utc_exclusive)
    assert not r.contains(r.start_utc - timedelta(seconds=1)) and r.contains(r.end_utc_exclusive - timedelta(seconds=1))
    assert r.contains_iso("2026-11-09T14:59:59+00:00") is True and r.contains_iso("2026-11-09T15:00:00Z") is False
    assert r.contains_iso("2026-11-09T10:00:00+09:00") is True  # 시간대가 붙은 값도 UTC로 바꿔 본다
    assert r.contains_iso("어제") is None  # 읽을 수 없으면 맞는다고 추측하지 않는다


# ---------------------------------------------------------------- 주·월 경계

@pytest.mark.parametrize(("today", "this_week", "last_week"), [
    (date(2026, 11, 9), ("2026-11-09", "2026-11-09"), ("2026-11-02", "2026-11-08")),   # 월요일: 이번 주는 오늘 하루
    (date(2026, 11, 15), ("2026-11-09", "2026-11-15"), ("2026-11-02", "2026-11-08")),  # 일요일: 아직 이번 주
    (date(2026, 11, 16), ("2026-11-16", "2026-11-16"), ("2026-11-09", "2026-11-15")),  # 다음 월요일
])
def test_weeks_start_on_monday(today: date, this_week: tuple[str, str], last_week: tuple[str, str]) -> None:
    now = datetime.combine(today, datetime.min.time(), tzinfo=SEOUL).replace(hour=12)

    def days(period: str) -> tuple[str, str]:
        r = resolve_period(period, None, None, now, SEOUL)
        return r.start_utc.astimezone(SEOUL).date().isoformat(), (r.end_utc_exclusive.astimezone(SEOUL).date() - timedelta(days=1)).isoformat()

    assert days("this_week") == this_week and days("last_week") == last_week


def test_year_and_month_boundaries() -> None:
    jan = datetime(2027, 1, 1, 10, tzinfo=SEOUL)
    assert span(resolve_period("last_month", None, None, jan, SEOUL)) == ("2026-12-01 00:00", "2027-01-01 00:00")
    assert span(resolve_period("yesterday", None, None, jan, SEOUL)) == ("2026-12-31 00:00", "2027-01-01 00:00")
    assert resolve_period("last_week", None, None, jan, SEOUL).label_text == "2026-12-21 ~ 2026-12-27"  # 2027-01-01은 금요일
    mar = datetime(2026, 3, 31, 10, tzinfo=SEOUL)  # 지난달(2월)은 28일까지
    assert resolve_period("last_month", None, None, mar, SEOUL).label_text == "2026-02-01 ~ 2026-02-28"
    leap = datetime(2028, 3, 5, 10, tzinfo=SEOUL)
    assert resolve_period("last_month", None, None, leap, SEOUL).label_text == "2028-02-01 ~ 2028-02-29"


# ---------------------------------------------------------------- DST

def test_dst_days_are_23_and_25_hours_long() -> None:
    spring = resolve_period(None, "2026-03-08", None, datetime(2026, 3, 20, tzinfo=UTC), NEW_YORK)  # 뉴욕 봄 전환일
    autumn = resolve_period(None, "2026-11-01", None, datetime(2026, 11, 20, tzinfo=UTC), NEW_YORK)  # 가을 전환일
    assert spring.end_utc_exclusive - spring.start_utc == timedelta(hours=23)
    assert autumn.end_utc_exclusive - autumn.start_utc == timedelta(hours=25)
    assert spring.start_utc == datetime(2026, 3, 8, 5, tzinfo=UTC)  # 0시는 UTC-5
    assert spring.end_utc_exclusive == datetime(2026, 3, 9, 4, tzinfo=UTC)  # 다음 0시는 UTC-4(서머타임)


def test_period_across_dst_uses_each_boundary_offset() -> None:
    now = datetime(2026, 3, 10, 12, tzinfo=UTC)  # 뉴욕 3-10 08:00(서머타임)
    week = resolve_period("last_7_days", None, None, now, NEW_YORK)
    assert week.start_utc == datetime(2026, 3, 4, 5, tzinfo=UTC) and week.end_utc_exclusive == datetime(2026, 3, 11, 4, tzinfo=UTC)


# ---------------------------------------------------------------- 날짜 직접 지정

def test_date_from_alone_is_that_single_day_and_names_today_and_yesterday() -> None:
    r = resolve_period(None, "2026-11-05", None, NOW, SEOUL)
    assert span(r) == ("2026-11-05 00:00", "2026-11-06 00:00") and (r.label_text, r.phrase) == ("2026-11-05", "2026-11-05")
    assert resolve_period(None, "2026-11-09", None, NOW, SEOUL).phrase == "어제(2026-11-09)"
    assert resolve_period(None, "2026-11-10", "2026-11-10", NOW, SEOUL).label_text == "2026-11-10(오늘)"


def test_date_range_includes_both_ends() -> None:
    r = resolve_period(None, "2026-11-03", "2026-11-09", NOW, SEOUL)
    assert span(r) == ("2026-11-03 00:00", "2026-11-10 00:00") and r.label_text == r.phrase == "2026-11-03 ~ 2026-11-09"


@pytest.mark.parametrize(("period", "date_from", "date_to"), [
    ("yesterday", "2026-11-09", None), ("today", None, "2026-11-09"), ("today", "2026-11-09", "2026-11-10"),  # 함께 줌
    (None, None, "2026-11-09"),                                                    # date_to만
    (None, "2026-02-30", None), (None, "2026-13-01", None), (None, "2026-11-31", None),  # 없는 달력 날짜
    (None, "2026-11-09", "2026-02-30"), (None, "2026-11-10", "2026-11-09"),         # 거꾸로
    (None, "2026/11/09", None), (None, "11-09", None), (None, "2026-11-9", None), (None, "어제", None), (None, "", None),  # 형식
    ("yesteday", None, None),                                                        # 모르는 기간
])
def test_invalid_arguments_are_refused(period: str | None, date_from: str | None, date_to: str | None) -> None:
    with pytest.raises(PeriodError):
        check_period_args(period, date_from, date_to)
    with pytest.raises(PeriodError):
        resolve_period(period, date_from, date_to, NOW, SEOUL)


def test_error_messages_do_not_echo_the_input() -> None:
    with pytest.raises(PeriodError) as caught:
        resolve_period(None, "2026-02-30", None, NOW, SEOUL)
    assert "2026-02-30" not in str(caught.value)


def test_no_period_at_all_is_not_resolvable_but_is_not_an_argument_error() -> None:
    assert check_period_args(None, None, None) is None
    with pytest.raises(PeriodError):
        resolve_period(None, None, None, NOW, SEOUL)  # 기간 없음은 호출 쪽(스킬)이 정한다


def test_naive_now_is_read_as_utc() -> None:
    assert resolve_period("today", None, None, datetime(2026, 11, 10, 9, 0), SEOUL) == resolve_period("today", None, None, NOW, SEOUL)


# ---------------------------------------------------------------- 시각 읽기·표시

def test_parse_utc_accepts_offsets_z_and_naive() -> None:
    assert parse_utc("2026-11-10T00:00:00+09:00") == datetime(2026, 11, 9, 15, tzinfo=UTC)
    assert parse_utc("2026-11-10T00:00:00Z") == datetime(2026, 11, 10, tzinfo=UTC)
    assert parse_utc("2026-11-10T00:00:00") == datetime(2026, 11, 10, tzinfo=UTC)
    assert parse_utc("n/a") is None and parse_utc("") is None


def test_format_local_shows_local_time_and_the_year_only_when_not_this_year() -> None:
    assert format_local("2026-11-09T05:32:00+00:00", NOW, SEOUL) == "11-09 14:32"
    assert format_local("2026-11-09T15:30:00Z", NOW, SEOUL) == "11-10 00:30"  # 날짜가 현지로 넘어간다
    assert format_local("2025-12-31T20:00:00Z", NOW, SEOUL) == "01-01 05:00"  # 현지로는 올해이므로 연도를 뺀다
    assert format_local("2026-12-31T20:00:00Z", NOW, SEOUL) == "2027-01-01 05:00"  # 현지로 내년이면 연도를 붙인다
    assert format_local("2025-06-01T00:00:00Z", NOW, SEOUL) == "2025-06-01 09:00"
    assert format_local("읽을 수 없음", NOW, SEOUL) == "읽을 수 없음"


def test_today_item_for_the_plan_prompt() -> None:
    assert today_item(NOW, SEOUL, "Asia/Seoul") == {"today": "2026-11-10", "weekday": "화", "timezone": "Asia/Seoul"}
    assert today_item(datetime(2026, 11, 9, 16, tzinfo=UTC), SEOUL, "Asia/Seoul")["today"] == "2026-11-10"  # 현지 날짜다
    assert [today_item(datetime(2026, 11, 9 + i, 3, tzinfo=UTC), SEOUL, "Asia/Seoul")["weekday"] for i in range(7)] == list("월화수목금토일")
