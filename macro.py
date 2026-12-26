"""GDP release tracking and observed market moves on the Flask dashboard."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from http.client import HTTPException
import logging
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

from flask import Blueprint, jsonify, request

from index_comparison import _close_series
import macro_sources as source


macro_bp = Blueprint("macro", __name__)
AREAS = {
    "us": {
        "name": "United States", "basis": "Real GDP · annualized quarter over quarter",
        "publisher": "U.S. Bureau of Economic Analysis",
        "calendar": "https://www.bea.gov/news/schedule",
        "market": "S&P 500", "ticker": "^GSPC", "currency": "USD",
        "zone": "America/New_York", "close": time(16),
    },
    "euro": {
        "name": "Eurozone", "basis": "Real GDP · quarter over quarter",
        "publisher": "Eurostat",
        "calendar": "https://ec.europa.eu/eurostat/news/euro-indicators/release-calendar",
        "market": "Euro Stoxx 50", "ticker": "^STOXX50E", "currency": "EUR",
        "zone": "Europe/Paris", "close": time(17, 30),
    },
    "tw": {
        "name": "Taiwan", "basis": "Real GDP · year over year",
        "publisher": "Taiwan DGBAS",
        "calendar": "https://eng.stat.gov.tw/News_NoticeCalendar_EN.aspx",
        "market": "TAIEX", "ticker": "^TWII", "currency": "TWD",
        "zone": "Asia/Taipei", "close": time(13, 30),
    },
}
RELEASE_READERS = {"us": source.us_releases, "euro": source.euro_releases, "tw": source.taiwan_releases}
_pool = ThreadPoolExecutor(max_workers=8)
_cache = {}
_locks = {}
_cache_lock = Lock()
logger = logging.getLogger(__name__)


def cached(key, seconds, reader):
    """Share refresh work between visitors and keep the last good observation."""
    with _cache_lock:
        lock = _locks.setdefault(key, Lock())
    with lock:
        deadline, checked, value, stale = _cache.get(key, (0, None, None, False))
        if deadline > monotonic():
            return value, checked, stale
        try:
            latest = reader()
            if not latest:
                raise ValueError("Empty source response")
        except (OSError, HTTPException, ValueError, KeyError, TypeError, ET.ParseError) as error:
            # This runs in a pool shared by Flask requests, so log via the module logger.
            logger.warning("Macro source %s unavailable: %s", key, error)
            _cache[key] = (monotonic() + 90, checked, value, True)
            return value, checked, True
        checked = datetime.now(timezone.utc).isoformat()
        _cache[key] = (monotonic() + seconds, checked, latest, False)
        return latest, checked, False


def release_panel(area):
    config = AREAS[area]
    result, checked, stale = cached("gdp-" + area, 900, RELEASE_READERS[area])
    releases, upcoming, latest = result if result else ([], None, None)
    ordered = sorted(releases, key=lambda event: event["date"], reverse=True)
    with_revisions = []
    for index, event in enumerate(ordered):
        prior = next((item for item in ordered[index + 1:] if item["period"] == event["period"]), None)
        with_revisions.append({
            **event,
            "prior_print": prior["value"] if prior else None,
            "prior_print_date": prior["date"] if prior else None,
        })
    return {
        "area": area, "country": config["name"], "basis": config["basis"], "publisher": config["publisher"],
        "calendar": config["calendar"], "benchmark": config["market"], "checked_at": checked, "stale": stale,
        "upcoming": upcoming, "dataset_latest": latest, "releases": with_revisions,
    }


@macro_bp.get("/api/macro/releases")
def releases():
    regions = list(_pool.map(release_panel, AREAS))
    return jsonify(areas=regions)


def month_points(reader, start, end):
    points = {}
    month = start.replace(day=1)
    while month <= end:
        points.update(reader(month.strftime("%Y%m")))
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    return {day: value for day, value in points.items() if start.isoformat() <= day <= end.isoformat()}


def equity_points(area, start, end):
    if area == "tw":
        return month_points(source.twse_points, start, end)
    close, error = _close_series(AREAS[area]["ticker"], start.isoformat(), (end + timedelta(days=1)).isoformat())
    if close is None:
        raise ValueError(error)
    return {day.date().isoformat(): float(value) for day, value in close.items() if value > 0}


def close_time(area, day):
    config = AREAS[area]
    return datetime.combine(date.fromisoformat(day), config["close"], ZoneInfo(config["zone"]))


def reaction_window(area, release, observations, now):
    published = release.get("published_at")
    closes = [(day, level) for day, level in sorted(observations.items()) if close_time(area, day) <= now]
    if published:
        release_time = datetime.fromisoformat(published)
        before = [(day, level) for day, level in closes if close_time(area, day) < release_time]
        after = [(day, level) for day, level in closes if close_time(area, day) >= release_time]
    else:
        before = [(day, level) for day, level in closes if day <= release["date"]]
        after = [(day, level) for day, level in closes if day > release["date"]]
    if not before or not after:
        return None
    start, first = before[-1]
    end, last = after[0]
    return {"start": start, "end": end, "change": round((last / first - 1) * 100, 2)}


@macro_bp.get("/api/macro/reaction")
def reaction():
    area = request.args.get("area")
    if area not in AREAS:
        return jsonify(error="Choose a supported economy."), 400
    day = request.args.get("date")
    event = next((entry for entry in release_panel(area)["releases"] if entry["date"] == day), None)
    if event is None:
        return jsonify(error="GDP release is unavailable."), 404
    today = datetime.now(ZoneInfo(AREAS[area]["zone"])).date()
    release_day = date.fromisoformat(day)
    start = release_day - timedelta(days=8)
    end = min(today, release_day + timedelta(days=8))
    # A fixed archive window needs refreshing only until the post-release session completes.
    history_key = f"reaction-{area}-{day}"
    points, _checked, stale = cached(history_key, 86400 if end < today else 300,
                                     lambda: equity_points(area, start, end))
    observation = reaction_window(area, event, points or {}, datetime.now(timezone.utc))
    return jsonify(
        benchmark=AREAS[area]["market"], currency=AREAS[area]["currency"],
        source="Taiwan Stock Exchange" if area == "tw" else "Yahoo Finance",
        method="Release window" if event["published_at"] else "Next session · publication time unavailable",
        observation=observation, stale=stale,
    )


def daily_observation(label, points, unit, publisher, url, mode, decimals=2):
    # Filter once and use the exact last two published observations.
    dated = sorted(points.items())
    if len(dated) < 2:
        return None
    (prior_day, prior), (day, value) = dated[-2:]
    change = (value - prior) * 100 if mode == "bp" else (value / prior - 1) * 100
    return {
        "label": label, "value": round(value, decimals), "unit": unit,
        "change": round(change, 2), "change_unit": "bp" if mode == "bp" else "%",
        "date": day, "prior_date": prior_day, "source": publisher, "url": url,
    }


def equity_daily(area):
    config = AREAS[area]
    now = datetime.now(ZoneInfo(config["zone"]))
    end = now.date() if now.time() >= config["close"] else now.date() - timedelta(days=1)
    points = equity_points(area, end - timedelta(days=12), end)
    twse = area == "tw"
    return [daily_observation(config["market"], points, "pts",
                              "Taiwan Stock Exchange" if twse else "Yahoo Finance",
                              source.TWSE if twse else f"https://finance.yahoo.com/quote/{config['ticker']}/",
                              "relative")]


def yield_daily():
    end = datetime.now(ZoneInfo(AREAS["us"]["zone"])).date()
    points = month_points(source.treasury_points, end - timedelta(days=12), end)
    return [
        daily_observation(label, {day: values[i] for day, values in points.items()},
                          "%", "U.S. Treasury", source.TREASURY, "bp")
        for i, label in enumerate(("US 2-year yield", "US 10-year yield"))
    ]


DAILY = {
    "us-index": ("S&P 500", lambda: equity_daily("us")),
    "euro-index": ("Euro Stoxx 50", lambda: equity_daily("euro")),
    "taiwan-index": ("TAIEX", lambda: equity_daily("tw")),
    "treasury": ("US Treasury yields", yield_daily),
    "ecb-fx": ("EUR/USD", lambda: [daily_observation(
        "EUR/USD", source.ecb_points(), "", "ECB reference rate", source.ECB, "relative", 4)]),
    "cbc-fx": ("USD/TWD", lambda: [daily_observation(
        "USD/TWD", source.cbc_points(), "", "Taiwan central bank", source.CBC, "relative", 3)]),
}


def daily_panel(key):
    label, reader = DAILY[key]
    rows, checked, stale = cached(key, 300, lambda: [row for row in reader() if row])
    return {"label": label, "rows": rows or [], "stale": stale, "checked_at": checked}


@macro_bp.get("/api/macro/pulse")
def pulse():
    return jsonify(feeds=list(_pool.map(daily_panel, DAILY)))
