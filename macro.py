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
import macro_calendars as calendars
import macro_events as events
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
RELEASE_KINDS = {
    "gdp": "GDP", "inflation": "Inflation", "jobs": "Jobs", "rates": "Rate decision",
}
RELEASE_DETAILS = {
    "inflation": {
        "us": ("Headline CPI · year over year", "U.S. Bureau of Labor Statistics", "%"),
        "euro": ("Headline HICP · year over year", "Eurostat", "%"),
        "tw": ("Headline CPI · year over year", "Taiwan DGBAS", "%"),
    },
    "jobs": {
        "us": ("Nonfarm payrolls · monthly change", "U.S. Bureau of Labor Statistics", "k"),
        "euro": ("Unemployment rate · seasonally adjusted", "Eurostat", "%"),
        "tw": ("Unemployment rate · seasonally adjusted", "Taiwan DGBAS", "%"),
    },
    "rates": {
        "us": ("Federal funds target range", "Federal Reserve", "%"),
        "euro": ("Deposit facility rate", "European Central Bank", "%"),
        "tw": ("Discount rate", "Taiwan central bank", "%"),
    },
}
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


def event_calendar(area, kind):
    if kind == "rates":
        return {"us": calendars.FED_CAL, "euro": calendars.ECB_CAL, "tw": calendars.CBC_NEWS}[area]
    if area == "us":
        return calendars.BEA_CAL if kind == "gdp" else calendars.BLS_CAL[kind]
    return calendars.EURO_CAL if area == "euro" else calendars.TAIWAN_CAL


def release_reader(area, kind):
    if kind == "gdp":
        return RELEASE_READERS[area]()
    if kind == "rates":
        return events.rate_releases(area)
    return {"us": events.us_statistics, "euro": events.euro_statistics, "tw": events.taiwan_statistics}[area](kind)


def release_panel(area, kind="gdp"):
    config = AREAS[area]
    label = RELEASE_KINDS[kind]
    basis, publisher, unit = RELEASE_DETAILS.get(kind, {}).get(
        area, (config["basis"], config["publisher"], "%"))
    result, checked, stale = cached(f"release-{area}-{kind}", 900, lambda: release_reader(area, kind))
    releases, upcoming, latest = result if result else ([], None, None)
    calendar = event_calendar(area, kind)
    schedule = []
    if area != "us" or kind != "gdp":
        schedule, _when, _stale = cached(f"schedule-{area}-{kind}", 3600,
                                       lambda: calendars.calendar_entries(area, kind))
    schedule = schedule or []
    if upcoming:
        schedule = [*schedule, calendars.scheduled(upcoming, calendar)]
    now = datetime.now(ZoneInfo(config["zone"]))
    future = [event for event in schedule if event["date"] >= now.date().isoformat()
              and (not event["scheduled_at"] or datetime.fromisoformat(event["scheduled_at"]) >= now)]
    next_event = min(future, key=lambda event: event["date"], default=None)
    ordered = sorted(releases, key=lambda event: event["date"], reverse=True)
    with_revisions = []
    for index, event in enumerate(ordered):
        prior = next((item for item in ordered[index + 1:] if item["period"] == event["period"]), None)
        older = ordered[index + 1] if index + 1 < len(ordered) else None
        if area == "tw" and event["published_at"] is None:
            schedule_match = next((entry for entry in schedule if entry["date"] == event["date"]
                                   and entry["scheduled_at"]), None)
            if schedule_match:
                event = {**event, "published_at": schedule_match["scheduled_at"], "time_basis": "scheduled"}
        policy_change = event.get("announced_move_bp")
        if kind == "rates" and policy_change is None and older:
            policy_change = round((event["value"] - older["value"]) * 100, 2)
        with_revisions.append({
            **event,
            "prior_print": prior["value"] if prior else None,
            "prior_print_date": prior["date"] if prior else None,
            "policy_change_bp": policy_change,
        })
    return {
        "area": area, "kind": kind, "label": label, "unit": unit, "country": config["name"],
        "basis": basis, "publisher": publisher, "calendar": calendar,
        "benchmark": config["market"], "checked_at": checked, "stale": stale,
        "upcoming": next_event["date"] if next_event else None, "next_event": next_event,
        "dataset_latest": latest, "releases": with_revisions,
    }


@macro_bp.get("/api/macro/releases")
def releases():
    area = request.args.get("area")
    kind = request.args.get("kind", "gdp")
    if kind not in RELEASE_KINDS or (area and area not in AREAS):
        return jsonify(error="Choose a supported economy and release type."), 400
    regions = [release_panel(area, kind)] if area else list(_pool.map(lambda key: release_panel(key, kind), AREAS))
    return jsonify(areas=regions)


def month_points(reader, start, end):
    points = {}
    month = start.replace(day=1)
    while month <= end:
        points.update(reader(month.strftime("%Y%m")))
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    return {day: value for day, value in points.items() if start.isoformat() <= day <= end.isoformat()}


def yahoo_points(ticker, start, end):
    close, error = _close_series(ticker, start.isoformat(), (end + timedelta(days=1)).isoformat())
    if close is None:
        raise ValueError(error)
    return {day.date().isoformat(): float(value) for day, value in close.items() if value > 0}


def equity_points(area, start, end):
    if area == "tw":
        return month_points(source.twse_points, start, end)
    return yahoo_points(AREAS[area]["ticker"], start, end)


def close_time(area, day):
    config = AREAS[area]
    return datetime.combine(date.fromisoformat(day), config["close"], ZoneInfo(config["zone"]))


def reaction_window(area, release, observations, now, clock=None, basis="relative"):
    published = release.get("published_at")
    if clock is None:
        clock = lambda day: close_time(area, day)
    closes = [(day, level) for day, level in sorted(observations.items()) if clock(day) <= now]
    if published:
        release_time = datetime.fromisoformat(published)
        before = [(day, level) for day, level in closes if clock(day) < release_time]
        after = [(day, level) for day, level in closes if clock(day) > release_time]
    else:
        before = [(day, level) for day, level in closes if day <= release["date"]]
        after = [(day, level) for day, level in closes if day > release["date"]]
    if not before or not after:
        return None
    start, first = before[-1]
    end, last = after[0]
    change = (last - first) * 100 if basis == "bp" else (last / first - 1) * 100
    return {"start": start, "end": end, "change": round(change, 2)}


def local_clock(zone, hour, minute=0):
    tz = ZoneInfo(zone)
    return lambda day: datetime.combine(date.fromisoformat(day), time(hour, minute), tz)


def reaction_markets(area, event, start, end, ttl):
    instruments = {
        "us": [("US 2-year yield", "bp", "U.S. Treasury", local_clock("America/New_York", 15, 30),
                lambda: {day: rates[0] for day, rates in month_points(source.treasury_points, start, end).items()})],
        "euro": [("EUR/USD", "%", "ECB reference rate", local_clock("Europe/Berlin", 14, 10),
                  lambda: source.ecb_points(start, end))],
        "tw": [("USD/TWD", "%", "Taiwan central bank", local_clock("Asia/Taipei", 16),
                lambda: {day: value for day, value in source.cbc_points().items()
                         if start.isoformat() <= day <= end.isoformat()})],
    }
    observations = []
    now = datetime.now(timezone.utc)
    for label, unit, publisher, clock, reader in instruments[area]:
        points, _checked, stale = cached(f"reaction-secondary-{area}-{event['date']}", ttl, reader)
        result = reaction_window(area, event, points or {}, now, clock, unit)
        observations.append({"label": label, "unit": unit, "source": publisher, "observation": result, "stale": stale})
    return observations


@macro_bp.get("/api/macro/reaction")
def reaction():
    area = request.args.get("area")
    kind = request.args.get("kind", "gdp")
    if area not in AREAS or kind not in RELEASE_KINDS:
        return jsonify(error="Choose a supported economy and release type."), 400
    day = request.args.get("date")
    event = next((entry for entry in release_panel(area, kind)["releases"] if entry["date"] == day), None)
    if event is None:
        return jsonify(error="This release is unavailable."), 404
    today = datetime.now(ZoneInfo(AREAS[area]["zone"])).date()
    release_day = date.fromisoformat(day)
    start = release_day - timedelta(days=8)
    end = min(today, release_day + timedelta(days=8))
    # A fixed archive window needs refreshing only until the post-release session completes.
    history_key = f"reaction-{area}-{day}"
    ttl = 86400 if end < today else 300
    points, _checked, stale = cached(history_key, ttl,
                                     lambda: equity_points(area, start, end))
    observation = reaction_window(area, event, points or {}, datetime.now(timezone.utc))
    return jsonify(
        benchmark=AREAS[area]["market"], currency=AREAS[area]["currency"],
        source="Taiwan Stock Exchange" if area == "tw" else "Yahoo Finance",
        method="Release window" if event["published_at"] else "Next session · publication time unavailable",
        observation=observation, stale=stale, secondary=reaction_markets(area, event, start, end, ttl),
    )


def daily_observation(label, points, unit, publisher, url, mode, decimals=2):
    # Filter once and use the exact last two published observations.
    dated = sorted(points.items())
    if len(dated) < 2:
        return None
    (prior_day, prior), (day, value) = dated[-2:]

    def difference(previous):
        if mode == "bp":
            return (value - previous) * 100
        if mode == "points":
            return value - previous
        return (value / previous - 1) * 100
    week = dated[-6] if len(dated) > 5 else None
    return {
        "label": label, "value": round(value, decimals), "unit": unit,
        "change": round(difference(prior), 2), "change_unit": {"bp": "bp", "points": "pts"}.get(mode, "%"),
        "five_change": round(difference(week[1]), 2) if week else None,
        "five_date": week[0] if week else None,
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


def yahoo_daily(ticker, label, unit, mode):
    end = datetime.now(timezone.utc).date() - timedelta(days=1)
    points = yahoo_points(ticker, end - timedelta(days=16), end)
    return [daily_observation(label, points, unit, "Yahoo Finance",
                              f"https://finance.yahoo.com/quote/{ticker}/", mode)]


def euro_yield_daily(tenor):
    label = f"Euro area AAA {tenor}-year yield"
    return [daily_observation(label, source.ecb_yield(tenor), "%", "ECB yield curve", source.ECB_CURVE, "bp", 3)]


EXTENDED = {
    "ecb-2y": ("Euro area AAA 2-year yield", lambda: euro_yield_daily(2)),
    "ecb-10y": ("Euro area AAA 10-year yield", lambda: euro_yield_daily(10)),
    **{
        key: (label, lambda spec=(ticker, label, unit, mode): yahoo_daily(*spec))
        for key, ticker, label, unit, mode in (
            ("dollar", "DX-Y.NYB", "US Dollar Index", "pts", "relative"),
            ("vix", "^VIX", "VIX", "pts", "points"),
            ("wti", "CL=F", "WTI crude futures", "USD", "relative"),
            ("brent", "BZ=F", "Brent crude futures", "USD", "relative"),
            ("gold", "GC=F", "Gold futures", "USD", "relative"),
            ("btc", "BTC-USD", "Bitcoin", "USD", "relative"),
            ("eth", "ETH-USD", "Ethereum", "USD", "relative"),
            ("doge", "DOGE-USD", "Dogecoin", "USD", "relative"),
        )
    },
}


def daily_panel(key):
    label, reader = (DAILY if key in DAILY else EXTENDED)[key]
    rows, checked, stale = cached(key, 300, lambda: [row for row in reader() if row])
    return {"label": label, "rows": rows or [], "stale": stale, "checked_at": checked}


@macro_bp.get("/api/macro/pulse")
def pulse():
    scope = EXTENDED if request.args.get("scope") == "extended" else DAILY
    return jsonify(feeds=list(_pool.map(daily_panel, scope)))
