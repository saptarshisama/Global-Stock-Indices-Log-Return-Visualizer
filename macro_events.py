"""Official inflation, labour market and central-bank releases."""
import csv
from datetime import datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from io import StringIO
import json
import re
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

import macro_calendars as dates
from macro_sources import ATOM, EURO_ATOM, TAIWAN_NEWS, download, number, official_link, plain_text, release


FED_RSS = "https://www.federalreserve.gov/feeds/press_monetary.xml"
ECB_RSS = "https://www.ecb.europa.eu/rss/press.html"
BLS_API = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
FRED = "https://fred.stlouisfed.org/"
US_SERIES = {"inflation": ("CUUR0000SA0", "CPIAUCNS"), "jobs": ("CES0000000001", "PAYEMS")}
US_SOURCE_ERRORS = (OSError, HTTPException, ValueError, KeyError, IndexError, TypeError)
BLS_ARTICLES = {"inflation": "https://www.bls.gov/news.release/cpi.htm",
                "jobs": "https://www.bls.gov/news.release/empsit.htm"}
EURO_DATA = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
EURO_SERIES = {
    "inflation": "prc_hicp_minr?geo=EA21&coicop18=TOTAL&unit=RCH_A&lastTimePeriod=2",
    "jobs": "une_rt_m?geo=EA21&sex=T&age=TOTAL&s_adj=SA&unit=PC_ACT&lastTimePeriod=2",
}


def bls_series(identifier):
    payload = json.loads(download(BLS_API + identifier))
    if payload["status"] != "REQUEST_SUCCEEDED":
        raise ValueError("BLS series unavailable")
    rows = payload["Results"]["series"][0]["data"]
    return {row["year"] + "-" + row["period"][1:]: value for row in rows
            if re.fullmatch(r"M(?:0[1-9]|1[0-2])", row["period"]) and (value := number(row["value"])) is not None}


def fred_series(identifier):
    data = download(FRED + "graph/fredgraph.csv?id=" + identifier, headers={"Accept": "text/csv"})
    rows = csv.DictReader(StringIO(data))
    return {row["observation_date"][:7]: value for row in rows
            if (value := number(row.get(identifier))) is not None}


def us_statistics(kind):
    bls_id, fred_id = US_SERIES[kind]
    url = BLS_ARTICLES[kind]
    via_fred = False
    try:
        history = bls_series(bls_id)
        if not history:
            raise ValueError("BLS series has no observations")
    except US_SOURCE_ERRORS:
        history = fred_series(fred_id)
        url = FRED + "series/" + fred_id
        via_fred = True
    lag = -12 if kind == "inflation" else -1
    values = {}
    for period, value in history.items():
        baseline = history.get(dates.shift_month(period, lag))
        if baseline is not None:
            values[period] = round((value / baseline - 1) * 100, 1) if kind == "inflation" else value - baseline
    if not values:
        raise ValueError("BLS series has no comparable periods")
    schedule = dates.bls_schedule(kind)
    results = []
    unemployment = {}
    if kind == "jobs":
        try:
            unemployment = fred_series("UNRATE") if via_fred else bls_series("LNS14000000")
        except US_SOURCE_ERRORS:
            pass
    for period in sorted(values, reverse=True):
        event = schedule.get(period)
        if not event:
            continue
        report = release(period, values[period], "Latest BLS series", url, event["date"],
                         event["scheduled_at"], values.get(dates.shift_month(period, -1)))
        report["time_basis"] = "scheduled"
        if via_fred:
            report["publisher"] = "U.S. Bureau of Labor Statistics via FRED"
        if kind == "jobs" and period in unemployment:
            report["secondary"] = {"label": "Unemployment rate", "value": unemployment[period], "unit": "%"}
        results.append(report)
        if len(results) == 3:
            break
    latest = max(values)
    return results, None, {"period": latest, "value": values[latest], "url": url}


def euro_monthly_value(kind, title, summary):
    if kind == "inflation" and re.match(r"(?:Euro area )?annual inflation\b", title, re.I):
        matched = re.search(r"\b(?:to|at)\s+([\d.−-]+)%", title, re.I)
        if not matched:
            matched = re.search(r"\b(?:be|was)\s+([\d.−-]+)%", summary, re.I)
    elif kind == "jobs" and re.match(r"Euro area unemployment\b", title, re.I):
        matched = re.search(r"\bat\s+([\d.−-]+)%", title, re.I)
    else:
        return None
    return number(matched[1]) if matched else None


def euro_statistics(kind, entries=None):
    latest = None
    try:
        data = json.loads(download(EURO_DATA + EURO_SERIES[kind]))
        periods = data["dimension"]["time"]["category"]["index"]
        month = max(period for period, index in periods.items() if str(index) in data["value"])
        latest = {"period": month, "value": number(data["value"][str(periods[month])]),
                  "url": "https://ec.europa.eu/eurostat/databrowser/view/" + EURO_SERIES[kind].split("?")[0] + "/default/table"}
    except (OSError, ValueError, KeyError):
        pass
    if entries is None:
        feed = ET.fromstring(download(EURO_ATOM))
        entries = feed.findall(f"{ATOM}entry")
    results = []
    for event in entries:
        title = event.findtext(f"{ATOM}title", "")
        summary = plain_text(event.findtext(f"{ATOM}summary", ""))
        value = euro_monthly_value(kind, title, summary)
        period = dates.month_period(summary)
        if value is None or not period:
            continue
        stamp = datetime.fromisoformat(event.findtext(f"{ATOM}published").replace("Z", "+00:00"))
        url = official_link(EURO_ATOM, event.find(f"{ATOM}link").attrib["href"])
        stage = "Flash estimate" if kind == "inflation" and "expected" in summary.lower() else "Published release"
        results.append(release(period, value, stage, url, stamp.date().isoformat(), stamp.isoformat()))
        if len(results) == 3:
            break
    if not results and not latest:
        raise ValueError("Eurostat has no usable monthly release")
    return results, None, latest


def taiwan_monthly_value(kind, text):
    if kind == "jobs":
        match = re.search(r"seasonally adjusted unemployment rate[^%;]{0,105}?\b(?:to|at|was|of)\s+([\d.]+)\s*%", text, re.I)
        return number(match[1]) if match else None
    match = re.search(
        r"\bCPI\b.{0,260}?\b(increased|decreased|rose|fell|declined)\s+(?:by\s+)?([\d.]+)%\s*"
        r"(?:compared (?:with|to) the same month|from the same month|year on year|year-on-year)",
        text, re.I,
    )
    if not match:
        return None
    return (-1 if match[1].lower() in {"decreased", "fell", "declined"} else 1) * float(match[2])


def taiwan_statistics(kind):
    category = "892" if kind == "inflation" else "893"
    listing = BeautifulSoup(download(f"https://eng.dgbas.gov.tw/News.aspx?n=4438&sms=10854&_CSN={category}"),
                            "html.parser")
    prefix = "the price indices" if kind == "inflation" else "manpower survey results"
    results = []
    for row in listing.select("tr"):
        link = row.select_one('td[data-title="Title"] a')
        published = row.select_one('td[data-title="PostDate"]')
        if not link or not published:
            continue
        title = link.get_text(" ", strip=True)
        period = dates.month_period(title)
        if not title.lower().startswith(prefix) or not period:
            continue
        url = official_link(TAIWAN_NEWS, link["href"])
        value = taiwan_monthly_value(kind, plain_text(download(url)))
        if value is not None:
            results.append(release(period, value, "Published release", url, published.get_text(strip=True)))
        if len(results) == 2:
            break
    if not results:
        raise ValueError("DGBAS has no usable monthly release")
    return results, None, None


DASHES = str.maketrans({"−": "-", "–": "-", "—": "-", "‑": "-", " ": " ", "¼": "-1/4",
                       "½": "-1/2", "¾": "-3/4"})
RATE = r"\d+(?:\.\d+|(?:[- ]\d+)?/\d+)?"


def rate_number(token):
    if "/" not in token:
        return float(token)
    match = re.fullmatch(r"(?:(\d+)[- ])?(\d+)/(\d+)", token)
    return int(match[1] or 0) + int(match[2]) / int(match[3])


def fed_range(text):
    sentence = re.search(r"\btarget range for the federal funds rate\b([^;.]*?(?:\.\d+[^;.]*?)*?)\s+percent\b",
                         text.translate(DASHES), re.I)
    if not sentence:
        return None
    match = re.search(rf"({RATE})\s*(?:\bto\b|\s-\s)\s*({RATE})\s*$", sentence[1], re.I)
    return tuple(rate_number(part) for part in match.groups()) if match else None


def ecb_rate(text):
    values = re.search(
        r"interest rates? on the deposit facility,?\s*(?:the )?main refinancing operations,?\s*and\s*"
        r"(?:the )?marginal lending facility.{0,180}?\b(?:at|to)\s+([-−\d.]+)\s*%",
        text, re.I,
    )
    if values:
        return number(values[1])
    # ECB also lists MRO and marginal lending before deposit in hold decisions.
    reversed_order = re.search(
        r"interest rates? on the main refinancing operations,?\s*(?:the )?marginal lending facility,?\s*and\s*"
        r"(?:the )?deposit facility.{0,160}?\b(?:to|at)\s+[-−\d.]+%\s*,\s*[-−\d.]+%\s*(?:,?\s*and)\s*([-−\d.]+)%",
        text, re.I,
    )
    return number(reversed_order[1]) if reversed_order else None


def cbc_rate(text):
    match = re.search(r"(?:the Board decided to|will)\s+(raise|lower|reduce|increase|retain|keep|maintain)\s+"
                      r"the (?:Bank.s )?discount rate(.{0,360}?)\b(?:to|at)\s+([\d.]+)\s*%",
                      text, re.I)
    return number(match[3]) if match else None


def announced_move(text):
    statement = re.search(
        rf"\bdecided to (raise|increase|cut|lower|reduce)\b[^.;]{{0,250}}?\bby\s+({RATE})\s*"
        r"(percentage point|basis point)", text.translate(DASHES), re.I,
    )
    if not statement:
        return None
    value = rate_number(statement[2]) * (100 if statement[3].lower() == "percentage point" else 1)
    return round(value if statement[1].lower() in ("raise", "increase") else -value, 2)


def rate_releases(area):
    results = []
    if area == "tw":
        soup = BeautifulSoup(download(dates.CBC_NEWS), "html.parser")
        for row in soup.select("li"):
            anchor, published = row.find("a", href=True), row.find("time")
            if not anchor or not published or "Monetary Policy Decision" not in anchor.get_text():
                continue
            day = published.get_text(strip=True)
            url = official_link(dates.CBC_NEWS, anchor["href"])
            text = plain_text(download(url))
            value = cbc_rate(text)
            if value is not None:
                results.append({**release(day, value, "Policy decision", url, day),
                                "announced_move_bp": announced_move(text)})
            if len(results) == 2:
                break
    else:
        feed_url = FED_RSS if area == "us" else ECB_RSS
        expected = "federal reserve issues fomc statement" if area == "us" else "monetary policy decisions"
        feed = ET.fromstring(download(feed_url))
        for item in feed.findall("./channel/item"):
            if item.findtext("title", "").strip().lower() != expected:
                continue
            url = official_link(feed_url, item.findtext("link", ""))
            # ECB RSS items sometimes contain a double slash before the path.
            url = re.sub(r"(?<=\.eu)//+", "/", url)
            text = plain_text(download(url))
            limits = fed_range(text) if area == "us" else None
            value = (limits[1] if limits else None) if area == "us" else ecb_rate(text)
            if value is None:
                continue
            stamp = parsedate_to_datetime(item.findtext("pubDate"))
            day = stamp.date().isoformat()
            record = release(day, value, "Policy decision", url, day,
                             stamp.isoformat() if stamp.utcoffset() is not None else None)
            record["announced_move_bp"] = announced_move(text)
            if limits:
                record["range_low"] = limits[0]
            results.append(record)
            if len(results) == 2:
                break
    if not results:
        raise ValueError("No policy decision found in the official archive")
    return results, None, None
