"""Read-only sources used by both the information tools and the daily report."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from html import unescape
import xml.etree.ElementTree as ET

from services.info_sources.models import InfoSourceResult


async def get(url, params=None, *, xml=False):
    import aiohttp

    headers = {"User-Agent": "Live2D-Suzu/1.0 (information sources)"}
    async with aiohttp.ClientSession(
        headers=headers, timeout=aiohttp.ClientTimeout(total=8)
    ) as session:
        async with session.get(url, params=params) as response:
            response.raise_for_status()
            if xml:
                return ET.fromstring(await response.read())
            return await response.json(content_type=None)


class PublicSource:
    def __init__(self, name, handlers):
        self.name = name
        self.handlers = handlers

    def list_capabilities(self):
        return list(self.handlers)

    def is_available(self, capability):
        return capability in self.handlers

    async def fetch(self, capability, **params):
        return await self.handlers[capability](capability, **params)


async def weather(
    capability, *, city="", day=None, lat=None, lon=None, province="", **options
):
    if lat is not None and lon is not None:
        location = {"latitude": float(lat), "longitude": float(lon), "timezone": "auto"}
        name = city or f"{lat}, {lon}"
    elif city:
        places = await get(
            "https://geocoding-api.open-meteo.com/v1/search",
            {
                "name": f"{city}, {province}" if province else city,
                "count": 5,
                "language": "zh",
                "format": "json",
            },
        )
        matches = places.get("results") or []
        if not matches:
            raise ValueError(f"找不到城市 {city}，请补充城市或省份。")
        place = matches[0]
        location = {k: place[k] for k in ("latitude", "longitude")}
        location["timezone"] = place.get("timezone") or "auto"
        name = place["name"]
    else:
        return InfoSourceResult(
            False, capability, "open_meteo", error="请提供城市名或经纬度。"
        )
    forecast = capability == "weather_7d"
    fields = (
        {
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": 7,
        }
        if forecast
        else {"current": "temperature_2m,relative_humidity_2m,weather_code"}
    )
    raw = await get("https://api.open-meteo.com/v1/forecast", {**location, **fields})
    meta = {"timezone": raw["timezone"], "source_url": "https://open-meteo.com/"}
    if forecast:
        daily = raw["daily"]
        rows = [
            {
                "date": stamp,
                "condition": weather_condition(daily["weather_code"][i]),
                "low_c": daily["temperature_2m_min"][i],
                "high_c": daily["temperature_2m_max"][i],
                "rain_probability": daily["precipitation_probability_max"][i],
            }
            for i, stamp in enumerate(daily["time"])
        ]
        if day in ("today", "tomorrow", "day_after"):
            offset = {"today": 0, "tomorrow": 1, "day_after": 2}[day]
            rows = rows[offset : offset + 1]
        if not rows or (day == "week" and len(rows) < 7):
            raise ValueError("数据源没有所请求日期的预报")
        data = {"city": name, "days": rows}
        parts = []
        for row in rows:
            detail = (
                f"{row['date']} {row['condition']}，{row['low_c']}～{row['high_c']}℃"
            )
            if row["rain_probability"] is not None:
                detail += f"，降水概率 {row['rain_probability']}%"
            parts.append(detail)
        summary = f"{name}天气预报\n" + "\n".join(parts)
    else:
        now = raw["current"]
        data = {
            "city": name,
            "time": now["time"],
            "temperature_c": now["temperature_2m"],
            "humidity": now.get("relative_humidity_2m"),
            "condition": weather_condition(now["weather_code"]),
        }
        summary = (
            f"{name} {data['time']}，{data['condition']}，{data['temperature_c']}℃"
        )
    return InfoSourceResult(
        True,
        capability,
        "open_meteo",
        data,
        summary + "\n来源：Open-Meteo（https://open-meteo.com/）",
        meta=meta,
    )


CONDITIONS = {
    0: "晴",
    1: "大致晴朗",
    2: "多云",
    3: "阴",
    **dict.fromkeys((45, 48), "雾"),
    **dict.fromkeys((51, 53, 55, 56, 57), "毛毛雨"),
    **dict.fromkeys((61, 63, 65, 66, 67), "雨"),
    **dict.fromkeys((71, 73, 75, 77, 85, 86), "雪"),
    **dict.fromkeys((80, 81, 82), "阵雨"),
    **dict.fromkeys((95, 96, 99), "雷暴"),
}


def weather_condition(code):
    return CONDITIONS.get(code, "天气状况未知")


CHINA_TZ = timezone(timedelta(hours=8))


async def anime(capability, *, limit=50):
    calendar = await get("https://api.bgm.tv/calendar")
    weekday = datetime.now(CHINA_TZ).isoweekday()
    items = next((d["items"] for d in calendar if d["weekday"]["id"] == weekday), [])
    rows = []
    for item in items:
        title = item.get("name_cn") or item.get("name")
        images = item.get("images") or {}
        image = images.get("medium") or images.get("common")
        if title and image:
            rows.append({"title": title, "image": image})
    return InfoSourceResult(bool(rows), capability, "bangumi", rows[:limit])


async def hotwords(capability):
    payload = await get("https://s.search.bilibili.com/main/hotword")
    titles = [
        row.get("show_name") or row.get("keyword") for row in payload.get("list", [])
    ]
    return InfoSourceResult(
        payload.get("code") == 0 and any(titles),
        capability,
        "bilibili",
        list(filter(None, titles)),
    )


async def tech_news(capability):
    root = await get("https://www.ithome.com/rss/", xml=True)
    titles = [
        " ".join(unescape(t.text).split())
        for t in root.findall("./channel/item/title")
        if t.text
    ]
    return InfoSourceResult(bool(titles), capability, "ithome", titles)


async def _holiday_year(year):
    import aiohttp

    origins = (
        "https://fastly.jsdelivr.net/gh/NateScarlet/holiday-cn@master/",
        "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/",
    )
    errors = []
    for origin in origins:
        try:
            return await get(f"{origin}{year}.json")
        except (aiohttp.ClientError, OSError, TimeoutError) as exc:
            errors.append(exc)
    if any(getattr(exc, "status", None) == 404 for exc in errors):
        return {"days": []}
    raise ValueError(f"{year} 年节假日数据源连接失败") from errors[-1]


async def holiday(capability):
    today = datetime.now(CHINA_TZ).date()
    years = [today.year, today.year + 1]
    replies = await asyncio.gather(
        *(_holiday_year(year) for year in years),
        return_exceptions=True,
    )
    days, papers = {}, []
    for payload in replies:
        if isinstance(payload, Exception):
            continue
        papers.extend(payload.get("papers", []))
        for row in payload["days"]:
            if row["date"] >= today.isoformat():
                days[row["date"]] = {
                    "date": row["date"],
                    "name": row["name"],
                    "is_off_day": int(row["isOffDay"]),
                }
    fetch_error = next(
        (str(item) for item in replies if isinstance(item, Exception)), ""
    )
    return InfoSourceResult(
        bool(days),
        capability,
        "holiday_cn",
        [days[k] for k in sorted(days)],
        error="" if days else (fetch_error or "暂无已公布的后续放假调休数据"),
        meta={"source_urls": papers},
    )


async def exchange_rate(capability, *, base, target):
    row = await get(f"https://api.frankfurter.dev/v2/rate/{base}/{target}")
    if row["base"].upper() != base or row["quote"].upper() != target:
        raise ValueError("汇率来源返回的货币对不匹配")
    return InfoSourceResult(
        True,
        capability,
        "frankfurter",
        {"base": base, "target": target, "rate": row["rate"], "date": row["date"]},
    )


async def quote(capability):
    row = await get("https://v1.hitokoto.cn/", {"encode": "json"})
    return InfoSourceResult(bool(row.get("hitokoto")), capability, "hitokoto", row)


def public_sources():
    return [
        PublicSource("open_meteo", {"weather_now": weather, "weather_7d": weather}),
        PublicSource("bangumi", {"today_anime": anime}),
        PublicSource("bilibili", {"bili_hot": hotwords}),
        PublicSource("ithome", {"it_news": tech_news}),
        PublicSource("holiday_cn", {"holiday": holiday}),
        PublicSource("frankfurter", {"exchange_rate": exchange_rate}),
        PublicSource("hitokoto", {"hitokoto": quote}),
    ]
