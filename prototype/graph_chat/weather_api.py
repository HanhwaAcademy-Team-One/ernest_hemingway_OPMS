"""날씨 예보를 가져와 보관 규칙과 비교한다. 실험 코드다.

예보는 Open-Meteo(키 없음)에서 가져온다. 바깥으로 나가는 값은 도시 영문 이름과 위도·경도뿐이고 질문 문장은 보내지 않는다.
규칙을 판정하는 것은 이 모듈의 코드다. LLM은 도시 이름만 고른다.
"""

from __future__ import annotations

import operator
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

import httpx

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
SOURCE = "Open-Meteo"
DEFAULT_CITY = "Seoul"  # 질문에 도시가 없을 때 쓰는 위치
FORECAST_DAYS = 3  # 오늘부터 며칠을 볼지
GEOCODE_CANDIDATES = 10  # 같은 이름 중 인구가 가장 많은 곳을 고른다(한글 이름 검색은 산·마을이 먼저 나와 영문으로 찾는다)
TIMEOUT_SECONDS = 5
DAILY_FIELDS = ("temperature_2m_min", "temperature_2m_max", "relative_humidity_2m_max", "precipitation_sum")
CURRENT_FIELDS = ("temperature_2m", "relative_humidity_2m", "precipitation")

# 규칙의 factor가 가리키는 날씨 값. 이름과 단위는 화면·답에 쓴다
FACTORS: dict[str, tuple[str, str]] = {
    "humidity_max": ("하루 최고 습도", "%"),
    "temp_range": ("일교차", "℃"),
    "temp_min": ("최저 기온", "℃"),
    "precipitation_sum": ("강수량", "mm"),
}
OPS: dict[str, tuple[Callable[[float, float], bool], str]] = {">=": (operator.ge, "이상"), "<=": (operator.le, "이하")}


class PlaceNotFound(ValueError):
    """도시 이름으로 위치를 찾지 못했다."""


@dataclass(frozen=True)
class Place:
    name: str
    region: str | None
    country: str | None
    latitude: float
    longitude: float

    def label(self) -> str:
        parts = [self.name] + [p for p in (self.region, self.country) if p and p != self.name]
        return " · ".join(parts)


def pick_place(results: list[dict[str, Any]]) -> Place | None:
    """검색 결과 중 인구가 가장 많은 곳. 인구가 같으면 앞의 것."""
    if not results:
        return None
    best = max(results, key=lambda r: r.get("population") or 0)
    return Place(name=best["name"], region=best.get("admin1"), country=best.get("country"),
                 latitude=best["latitude"], longitude=best["longitude"])


def daily_metrics(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """Open-Meteo 응답의 일별 값을 규칙이 보는 값(factor)으로 바꾼다. 빠진 값은 None으로 둔다."""
    daily = raw["daily"]
    days = []
    for i, date in enumerate(daily["time"]):
        low, high = daily["temperature_2m_min"][i], daily["temperature_2m_max"][i]
        days.append({
            "date": date,
            "temp_min": low,
            "temp_max": high,
            "temp_range": round(high - low, 1) if low is not None and high is not None else None,
            "humidity_max": daily["relative_humidity_2m_max"][i],
            "precipitation_sum": daily["precipitation_sum"][i],
        })
    return days


def condition_text(factor: str, op: str, threshold: float) -> str:
    name, unit = FACTORS[factor]
    return f"{name} {threshold:g}{unit} {OPS[op][1]}"


def evaluate(factor: str, op: str, threshold: float, days: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """규칙 조건에 걸리는 날과 그날의 값. 값이 없는 날은 판정하지 않는다."""
    if factor not in FACTORS:
        raise ValueError(f"모르는 factor: {factor}")
    if op not in OPS:
        raise ValueError(f"모르는 op: {op}")
    compare = OPS[op][0]
    return [{"date": d["date"], "value": d[factor]} for d in days if d[factor] is not None and compare(d[factor], threshold)]


def hit_text(factor: str, hits: list[dict[str, Any]]) -> list[str]:
    unit = FACTORS[factor][1]
    return [f"{h['date'][5:].replace('-', '/')} {h['value']:g}{unit}" for h in hits]


def weather_table(days: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """화면의 예보 표. 열 이름은 한국어로 둔다."""
    return [{"날짜": d["date"], "최저 기온(℃)": d["temp_min"], "최고 기온(℃)": d["temp_max"], "일교차(℃)": d["temp_range"],
             "최고 습도(%)": d["humidity_max"], "강수량(mm)": d["precipitation_sum"]} for d in days]


def geocode(client: httpx.Client, city_en: str) -> Place:
    response = client.get(GEOCODE_URL, params={"name": city_en, "count": GEOCODE_CANDIDATES, "language": "ko"})
    response.raise_for_status()
    place = pick_place(response.json().get("results") or [])
    if place is None:
        raise PlaceNotFound(f"도시를 찾지 못했다: {city_en}")
    return place


def fetch_forecast(client: httpx.Client, place: Place) -> dict[str, Any]:
    response = client.get(FORECAST_URL, params={
        "latitude": place.latitude, "longitude": place.longitude, "timezone": "auto", "forecast_days": FORECAST_DAYS,
        "daily": ",".join(DAILY_FIELDS), "current": ",".join(CURRENT_FIELDS)})
    response.raise_for_status()
    return response.json()


def get_weather(city_en: str | None) -> dict[str, Any]:
    """도시의 위치와 예보. 화면·답에 그대로 쓸 수 있는 모양으로 돌려준다."""
    query = city_en or DEFAULT_CITY
    with httpx.Client(timeout=TIMEOUT_SECONDS) as client:
        place = geocode(client, query)
        raw = fetch_forecast(client, place)
    current = raw.get("current") or {}
    return {
        "source": SOURCE,
        "query": query,
        "defaulted": city_en is None,
        "place": {**asdict(place), "label": place.label()},
        "current": {"time": current.get("time"), "temperature": current.get("temperature_2m"),
                    "humidity": current.get("relative_humidity_2m"), "precipitation": current.get("precipitation")},
        "days": daily_metrics(raw),
    }
