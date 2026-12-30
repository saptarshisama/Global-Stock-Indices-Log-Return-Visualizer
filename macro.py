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
import macro_eurostat as comparison
import macro_national as national
import macro_gap_sources as fresh
import macro_world as world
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
CORE_AREAS = tuple(AREAS)
AREAS.update(world.regional_markets())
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
    if area not in CORE_AREAS:
        code = AREAS[area]["code"]
        if kind == "rates" and code in world.EURO_MEMBERS:
            return calendars.ECB_CAL
        return fresh.source_calendar(code, kind) or national.schedule_url(code, kind)
    if kind == "rates":
        return {"us": calendars.FED_CAL, "euro": calendars.ECB_CAL, "tw": calendars.CBC_NEWS}[area]
    if area == "us":
        return calendars.BEA_CAL if kind == "gdp" else calendars.BLS_CAL[kind]
    return calendars.EURO_CAL if area == "euro" else calendars.TAIWAN_CAL


def new_release_details(code, kind):
    source_names = {"GBR": "Office for National Statistics", "JPN": "Statistics Bureau of Japan",
                    "CHN": "National Bureau of Statistics of China", "IND": "India NSO / MoSPI",
                    "CAN": "Statistics Canada", "NZL": "Stats NZ", "AUS": "Australian Bureau of Statistics"}
    if kind == "rates":
        if code in fresh.POLICY_FRAMEWORKS:
            return fresh.POLICY_FRAMEWORKS[code][:3]
        if code in world.EURO_MEMBERS:
            return RELEASE_DETAILS["rates"]["euro"]
        return {
            "GBR": ("Bank Rate", "Bank of England", "%"),
            "CHN": ("One-year loan prime rate fixing", "National Interbank Funding Center", "%"),
            "JPN": ("Uncollateralized overnight call rate target", "Bank of Japan", "%"),
            "IND": ("Policy repo rate", "Reserve Bank of India", "%"),
            "SGP": ("Singapore dollar policy band", "Monetary Authority of Singapore", "%"),
            "ARE": ("Overnight Deposit Facility base rate", "Central Bank of the UAE", "%"),
        }.get(code, ("Central bank policy rate", "BIS", "%"))
    publisher = source_names.get(code, "Eurostat" if code in world.EURO_MEMBERS else "OECD")
    if kind == "gdp":
        if code == "JPN":
            publisher = "Economic and Social Research Institute, Cabinet Office"
        basis = "Real GDP · year over year" if code in ("CHN", "IND") else "Real GDP · quarter over quarter"
    elif kind == "inflation":
        basis = "Headline HICP · year over year" if code in world.EURO_MEMBERS else "Headline CPI · year over year"
    else:
        basis = {"CHN": "Surveyed urban unemployment rate", "IND": "Unemployment rate · current weekly status",
                 "GBR": "Unemployment rate · seasonally adjusted, three-month average",
                 "MYS": "Unemployment rate", "IDN": "Unemployment rate"}.get(
                     code, "Unemployment rate · seasonally adjusted")
    return basis, publisher, "%"


def euro_country_release(area, code, kind, schedule):
    feed, _, _ = cached("eurostat-comparison-feed", 900, comparison.feed_entries)
    editions, _, _ = cached(f"eurostat-comparisons-{kind}", 900, lambda: (
        comparison.comparison_releases(kind, feed or []),))
    country = AREAS[area]["name"]
    reports, following = comparison.records_for_country(kind, country, editions[0] if editions else [])
    if kind == "jobs" and not reports:
        reports, following = comparison.saved_jobs_comparison(country)
    result = []
    latest = None
    try:
        points, dataset = world.euro_country_series(code, kind)
        url = "https://ec.europa.eu/eurostat/databrowser/view/" + dataset + "/default/table"
        # Country CPI and labour calendars can refer to a differently defined national measure.
        # Attribute HICP and harmonized unemployment figures only to the bulletin carrying them.
        if kind == "gdp":
            result, _, latest = world.series_from_calendar(points, schedule, url, "Eurostat")
        elif points:
            period = max(points)
            latest = {"period": period, "value": points[period], "url": url}
    except world.SOURCE_ERRORS:
        pass
    by_date = {item["date"]: item for item in [*result, *reports]}
    if latest:
        latest["basis"] = {
            "gdp": "Real GDP · quarter over quarter", "inflation": "Headline HICP · year over year",
            "jobs": "Unemployment rate · Eurostat harmonized series",
        }[kind]
    return sorted(by_date.values(), key=lambda item: item["date"], reverse=True)[:3], following, latest


def release_reader(area, kind, schedule):
    if area not in CORE_AREAS:
        code = AREAS[area]["code"]
        if kind == "rates" and code in world.EURO_MEMBERS:
            return events.rate_releases("euro")
        if kind == "rates" and code in fresh.POLICY_FRAMEWORKS:
            return [], None, None
        try:
            international = international_release(area, code, kind, schedule)
        except world.SOURCE_ERRORS:
            if (code, kind) not in fresh.ARCHIVE and (code, kind) not in fresh.UNDATED:
                raise
            international = [], None, None
        return fresh.with_archive(code, kind, international)
    if kind == "gdp":
        return RELEASE_READERS[area]()
    if kind == "rates":
        return events.rate_releases(area)
    if area == "euro":
        entries, _, _ = cached("eurostat-comparison-feed", 900, comparison.feed_entries)
        try:
            readings, upcoming, latest = events.euro_statistics(kind, entries or [])
        except world.SOURCE_ERRORS:
            if kind != "jobs":
                raise
            readings, upcoming, latest = [], None, None
        if kind == "jobs" and not readings:
            readings, upcoming = comparison.saved_jobs_comparison("Eurozone")
        return readings, upcoming, latest
    return {"us": events.us_statistics, "tw": events.taiwan_statistics}[area](kind)


def international_release(area, code, kind, schedule):
    try:
        specific = (fresh.brazil_releases(kind, schedule) if code == "BRA" and kind in fresh.SIDRA_SERIES
                    else national.national_release(code, kind))
    except world.SOURCE_ERRORS:
        if code in ("GBR", "JPN", "CHN", "IND", "NZL"):
            raise
        specific = None
    if specific and (specific[0] or specific[2]):
        return specific
    if kind == "rates":
        return world.bis_policy(code, schedule)
    if code in ("CHN", "IND"):
        # A harmonized quarterly estimate or unemployment series has a different basis here.
        return [], None, None
    if code in comparison.COMPARISON_COUNTRIES and (kind != "inflation" or code in world.EURO_MEMBERS):
        described = euro_country_release(area, code, kind, schedule)
        if described[0] or described[2]:
            return described
    data_sources = {
        "gdp": [(lambda: world.oecd_series(code, kind), world.OECD_DOC, "OECD", None),
                (lambda: world.gem_series(code, kind), world.WORLD_BANK_GEM, "World Bank", None)],
        "inflation": [(lambda: world.prices_bis(code), "https://data.bis.org/topics/CPI", "BIS", None),
                      (lambda: world.gem_series(code, kind), world.WORLD_BANK_GEM, "World Bank", None)],
        "jobs": [(lambda: world.oecd_series(code, kind), world.OECD_DOC, "OECD", None),
                 (lambda: world.gem_series(code, kind), world.WORLD_BANK_GEM, "World Bank", None),
                 (lambda: world.labour_ilo(code, schedule), "https://ilostat.ilo.org/data/", "ILOSTAT",
                  "Unemployment rate · national survey")],
    }[kind]
    available = []
    exact_periods = {event.get("period") for event in schedule if not event.get("date_basis") and event["date"] <= date.today().isoformat()}
    for reader, url, publisher, basis in data_sources:
        try:
            points = reader()
        except world.SOURCE_ERRORS:
            continue
        if points:
            # Prefer the latest available observation. Prefer an exact dated match on ties.
            period = max(points)
            available.append((period, period in exact_periods, points, url, publisher, basis))
            if period in exact_periods:
                break
    if not available:
        return [], None, None
    _, _, points, url, publisher, basis = max(available, key=lambda result: result[:2])
    records, upcoming, latest = world.series_from_calendar(points, schedule, url, publisher)
    for record in records:
        record.update(basis=basis)
    return records, upcoming, {**latest, "publisher": publisher, "basis": basis}


def release_panel(area, kind="gdp"):
    config = AREAS[area]
    label = RELEASE_KINDS[kind]
    if kind == "rates" and area in ("sgp", "arg"):
        label = "Policy decision"
    elif kind == "rates" and area == "chn":
        label = "Lending rate fixing"
    basis, publisher, unit = RELEASE_DETAILS.get(kind, {}).get(
        area, (config.get("basis"), config.get("publisher"), "%"))
    calendar = event_calendar(area, kind)
    schedule = []
    if area not in CORE_AREAS:
        code = config["code"]
        basis, publisher, unit = new_release_details(code, kind)
        if kind == "rates" and code in world.EURO_MEMBERS:
            calendar_reader = lambda: calendars.calendar_entries("euro", "rates")
        else:
            def calendar_reader():
                official = fresh.official_schedule(code, kind)
                try:
                    return [*national.economic_schedule(code, kind), *official]
                except world.SOURCE_ERRORS:
                    return official
        # An empty official schedule can mean no date is published. Cache that result too.
        schedules, _when, _stale = cached(f"schedule-{area}-{kind}", 3600, lambda: (calendar_reader(),))
        schedule = schedules[0] if schedules else []
    elif area != "us" or kind != "gdp":
        schedule, _when, _stale = cached(f"schedule-{area}-{kind}", 3600,
                                       lambda: calendars.calendar_entries(area, kind))
    schedule = schedule or []
    result, checked, stale = cached(f"release-{area}-{kind}", 900, lambda: release_reader(area, kind, schedule))
    releases, upcoming, latest = result if result else ([], None, None)
    if upcoming:
        if isinstance(upcoming, dict):
            schedule = [*schedule, upcoming]
        elif area == "chn" and kind == "rates":
            schedule = [*schedule, {**calendars.scheduled(upcoming, calendar, "09:00", "Asia/Shanghai"),
                                     "provisional": True}]
        else:
            schedule = [*schedule, calendars.scheduled(upcoming, calendar)]
    now = datetime.now(ZoneInfo(config["zone"]))
    release_dates = {event["date"] for event in releases}
    future = [event for event in schedule if event["date"] not in release_dates
              and event.get("end_date", event["date"]) >= now.date().isoformat()
              and (not event["scheduled_at"] or datetime.fromisoformat(event["scheduled_at"]) >= now)]
    next_event = min(future, key=lambda event: (event["date"], not bool(event["scheduled_at"])), default=None)
    ordered = sorted(releases, key=lambda event: event["date"], reverse=True)
    with_revisions = []
    for index, event in enumerate(ordered):
        prior = next((item for item in ordered[index + 1:] if item["period"] == event["period"]), None)
        older = ordered[index + 1] if index + 1 < len(ordered) else None
        if (area == "tw" or area not in CORE_AREAS) and event["published_at"] is None:
            schedule_match = next((entry for entry in schedule if entry["date"] == event["date"]
                                   and entry["scheduled_at"] and event.get("window_basis") != "effective"), None)
            if schedule_match:
                event = {**event, "published_at": schedule_match["scheduled_at"], "time_basis": "scheduled"}
        policy_change = event.get("announced_move_bp")
        if kind == "rates" and policy_change is None and older and event["value"] is not None and older["value"] is not None:
            policy_change = round((event["value"] - older["value"]) * 100, 2)
        with_revisions.append({
            **event,
            "prior_print": prior["value"] if prior and event["value"] is not None else None,
            "prior_print_date": prior["date"] if prior else None,
            "policy_change_bp": policy_change,
        })
    if with_revisions and with_revisions[0].get("basis"):
        basis = with_revisions[0]["basis"]
    elif latest and latest.get("basis"):
        basis = latest["basis"]
    if latest and latest.get("publisher"):
        publisher = latest["publisher"]
    return {
        "area": area, "kind": kind, "label": label, "unit": unit, "country": config["name"],
        "basis": basis, "publisher": publisher, "calendar": calendar,
        "benchmark": config["market"], "zone": config["zone"], "checked_at": checked, "stale": stale,
        "coverage_note": ("The MAS sets policy through the Singapore dollar exchange-rate band."
                          if area == "sgp" and kind == "rates"
                          else fresh.POLICY_FRAMEWORKS[config["code"]][3]
                          if area == "arg" and kind == "rates" else None),
        "upcoming": next_event["date"] if next_event else None, "next_event": next_event,
        "dataset_latest": latest, "releases": with_revisions,
    }


@macro_bp.get("/api/macro/releases")
def releases():
    area = request.args.get("area")
    kind = request.args.get("kind", "gdp")
    if kind not in RELEASE_KINDS or (area and area not in AREAS):
        return jsonify(error="Choose a supported economy and release type."), 400
    regions = [release_panel(area, kind)] if area else list(_pool.map(lambda key: release_panel(key, kind), CORE_AREAS))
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
    ticker = AREAS[area]["ticker"]
    return yahoo_points(ticker, start, end) if ticker else {}


def close_time(area, day):
    config = AREAS[area]
    return datetime.combine(date.fromisoformat(day), config["close"], ZoneInfo(config.get("market_zone", config["zone"])))


def reaction_window(area, release, observations, now, clock=None, basis="relative"):
    published = release.get("published_at")
    if clock is None:
        clock = lambda day: close_time(area, day)
    closes = [(day, level) for day, level in sorted(observations.items()) if clock(day) <= now]
    if published:
        release_time = datetime.fromisoformat(published)
        before = [(day, level) for day, level in closes if clock(day) < release_time]
        after = [(day, level) for day, level in closes if clock(day) > release_time]
    elif release.get("window_basis") == "effective":
        before = [(day, level) for day, level in closes if day < release["date"]]
        after = [(day, level) for day, level in closes if day >= release["date"]]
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
    if area not in instruments:
        currency = AREAS[area].get("fx")
        if currency in {"EUR", "CAD", "BRL", "MXN", "GBP", "CHF", "SEK", "DKK", "TRY", "ILS", "ZAR", "NOK",
                        "PLN", "JPY", "CNY", "HKD", "INR", "KRW", "SGD", "IDR", "MYR", "AUD", "NZD", "THB", "PHP"}:
            if currency == "EUR":
                reader = lambda: source.ecb_points(start, end)
                label = "EUR/USD"
            else:
                reader = lambda: source.ecb_series("EXR", f"D.{currency}.EUR.SP00.A", start, end)
                label = f"EUR/{currency}"
            instruments[area] = [(label, "%", "ECB reference rate", local_clock("Europe/Berlin", 14, 10), reader)]
        elif currency:
            instruments[area] = [(f"USD/{currency}", "%", "Yahoo Finance",
                                  local_clock("America/New_York", 17),
                                  lambda: yahoo_points(f"{currency}=X", start, end))]
    for label, unit, publisher, clock, reader in instruments.get(area, ()):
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
        benchmark_available=bool(AREAS[area].get("ticker")),
        method=("Release window" if event["published_at"] else
                "Effective date window" if event.get("window_basis") == "effective" else
                "Next session · publication time unavailable"),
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
