"""날씨 판정 단위 테스트. 네트워크 없이 Open-Meteo 응답 모양의 값으로 확인한다."""

import pytest

from weather_api import condition_text, daily_metrics, evaluate, hit_text, pick_place

RAW = {
    "daily": {
        "time": ["2026-11-08", "2026-11-09", "2026-11-10"],
        "temperature_2m_min": [2.6, 3.9, None],
        "temperature_2m_max": [6.6, 14.4, 10.3],
        "relative_humidity_2m_max": [94, 69, 70],
        "precipitation_sum": [6.0, 0.0, 0.4],
    }
}


def test_daily_metrics_computes_range_and_keeps_missing_as_none() -> None:
    days = daily_metrics(RAW)
    assert [d["temp_range"] for d in days] == [4.0, 10.5, None]
    assert days[0]["humidity_max"] == 94


def test_evaluate_includes_threshold_and_skips_missing() -> None:
    days = daily_metrics(RAW)
    assert [h["date"] for h in evaluate("humidity_max", ">=", 70, days)] == ["2026-11-08", "2026-11-10"]
    # 값이 없는 날(11/10 일교차)은 걸리지도, 안 걸리지도 않은 것으로 두지 않고 판정에서 뺀다
    assert [h["date"] for h in evaluate("temp_range", ">=", 10, days)] == ["2026-11-09"]
    assert [h["date"] for h in evaluate("temp_min", "<=", 3, days)] == ["2026-11-08"]


def test_evaluate_rejects_unknown_factor_and_op() -> None:
    with pytest.raises(ValueError):
        evaluate("wind", ">=", 1, daily_metrics(RAW))
    with pytest.raises(ValueError):
        evaluate("humidity_max", ">", 1, daily_metrics(RAW))


def test_texts() -> None:
    assert condition_text("humidity_max", ">=", 70) == "하루 최고 습도 70% 이상"
    assert hit_text("precipitation_sum", [{"date": "2026-11-08", "value": 6.0}]) == ["11/08 6mm"]


def test_pick_place_prefers_largest_population() -> None:
    results = [
        {"name": "부산", "admin1": "충청북도", "country": "대한민국", "latitude": 37.0, "longitude": 128.0},
        {"name": "부산광역시", "admin1": "부산광역시", "country": "대한민국", "latitude": 35.1, "longitude": 129.0,
         "population": 3285147},
    ]
    place = pick_place(results)
    assert place is not None and place.name == "부산광역시"
    assert place.label() == "부산광역시 · 대한민국"
    assert pick_place([]) is None
