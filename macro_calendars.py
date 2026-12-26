"""Scheduled publication dates from agencies and central banks."""
import calendar
from datetime import date, datetime, time, timezone
from functools import lru_cache
import json
import re
from time import monotonic
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from macro_sources import download, official_link


BLS_ICS = "https://www.bls.gov/schedule/news_release/bls.ics"
EURO_ICS = "https://ec.europa.eu/eurostat/o/calendars/eventsIcal?theme=&category="
TAIWAN_CAL = "https://eng.stat.gov.tw/News_NoticeCalendar_EN.aspx"
FED_CAL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
ECB_CAL = "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"
CBC_NEWS = "https://www.cbc.gov.tw/en/lp-448-2.html"
BEA_CAL = "https://www.bea.gov/news/schedule"
BLS_CAL = {"inflation": "https://www.bls.gov/schedule/news_release/cpi.htm",
           "jobs": "https://www.bls.gov/schedule/news_release/empsit.htm"}
EURO_CAL = "https://ec.europa.eu/eurostat/news/euro-indicators/release-calendar"

# Public BLS release calendars, verified December 2026. The agency sometimes
# returns HTTP 403 on the downloadable calendar even when api.bls.gov works.
BLS_DATES = {
    "inflation": ("2026-11-10", "2026-12-10", "2027-01-13", "2027-02-11", "2027-03-10",
                  "2027-04-13", "2027-05-12", "2027-06-10", "2027-07-14", "2027-08-11",
                  "2027-09-14", "2027-10-14", "2027-11-10", "2027-12-10"),
    "jobs": ("2026-11-06", "2026-12-04", "2027-01-08", "2027-02-05", "2027-03-05",
             "2027-04-02", "2027-05-07", "2027-06-04", "2027-07-02", "2027-08-06",
             "2027-09-03", "2027-10-08", "2027-11-05", "2027-12-03"),
}
MONTHS = {label.lower(): index for index, label in enumerate(calendar.month_name) if label}
MONTHS.update({label.lower(): index for index, label in enumerate(calendar.month_abbr) if label})
MONTH_PATTERN = "(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + ")"


def month_period(text):
    match = re.search(rf"\b({MONTH_PATTERN})\.?\s+(20\d{{2}})\b", text, re.I)
    if match:
        return f"{match[2]}-{MONTHS[match[1].lower()]:02d}"
    return None


def shift_month(period, amount):
    year, month = map(int, period.split("-"))
    year, index = divmod(year * 12 + month - 1 + amount, 12)
    return f"{year:04d}-{index + 1:02d}"


def scheduled(day, url, clock=None, zone=None, period=None, saved=False):
    instant = None
    if clock and zone:
        instant = datetime.combine(date.fromisoformat(day), time.fromisoformat(clock), ZoneInfo(zone)).isoformat()
    return {"date": day, "scheduled_at": instant, "calendar": url, "period": period, "saved": saved}


def ical_items(text):
    """Read the fields published by BLS and Eurostat, including folded lines."""
    for entry in re.sub(r"\r?\n[ \t]", "", text).split("BEGIN:VEVENT")[1:]:
        fields = {}
        for line in entry.split("END:VEVENT", 1)[0].splitlines():
            name, sep, value = line.partition(":")
            if sep:
                fields[name.split(";")[0]] = (name, value.replace(r"\,", ","))
        if {"DTSTART", "SUMMARY"} <= fields.keys():
            yield fields["DTSTART"], fields["SUMMARY"][1]


def ical_schedule(start, url, period=None):
    field, raw = start
    day = datetime.strptime(raw[:8], "%Y%m%d").date().isoformat()
    event = scheduled(day, url, period=period)
    if "T" in raw:
        stamp = datetime.strptime(raw[:15], "%Y%m%dT%H%M%S")
        if raw.endswith("Z"):
            stamp = stamp.replace(tzinfo=timezone.utc)
        elif "TZID=" in field:
            name = field.split("TZID=", 1)[1].split(";")[0].strip('"')
            stamp = stamp.replace(tzinfo=ZoneInfo(name))
        if stamp.tzinfo:
            event["scheduled_at"] = stamp.isoformat()
    return event


@lru_cache(maxsize=4)
def _bls_schedule(window):
    result = {kind: {} for kind in BLS_CAL}
    try:
        for start, title in ical_items(download(BLS_ICS)):
            for kind, prefix in (("inflation", "Consumer Price Index"), ("jobs", "Employment Situation")):
                period = month_period(title)
                if title.startswith(prefix) and period:
                    event = ical_schedule(start, BLS_CAL[kind], period)
                    if event["scheduled_at"] is None:
                        event = scheduled(event["date"], BLS_CAL[kind], "08:30", "America/New_York", period)
                    result[kind][period] = event
    except (OSError, ValueError, KeyError):
        pass
    for kind, dates in BLS_DATES.items():
        for i, day in enumerate(dates):
            period = shift_month("2026-10", i)
            result[kind].setdefault(period, scheduled(day, BLS_CAL[kind], "08:30", "America/New_York", period, True))
    return result


def bls_schedule(kind):
    return _bls_schedule(int(monotonic() // 3600))[kind]


@lru_cache(maxsize=2)
def euro_schedule(window):
    result = {"gdp": [], "inflation": [], "jobs": []}
    for start, title in ical_items(download(EURO_ICS)):
        lower = title.lower()
        if lower.startswith("unemployment"):
            kind = "jobs"
        elif lower.startswith(("flash estimate inflation euro area", "inflation (hicp)")):
            kind = "inflation"
        elif "gdp" in lower and ("euro area" in lower or "main aggregates" in lower):
            kind = "gdp"
        else:
            continue
        result[kind].append(ical_schedule(start, EURO_CAL))
    return result


@lru_cache(maxsize=2)
def taiwan_schedule(window):
    page = download(TAIWAN_CAL + "?page=1&PageSize=100")
    match = re.search(r"var VueData\s*=\s*", page)
    if not match:
        raise ValueError("Taiwan release calendar unavailable")
    data, _ = json.JSONDecoder().raw_decode(page[match.end():])
    first = f'{data["year"]:04d}-{data["month"]:02d}'
    result = {"gdp": [], "inflation": [], "jobs": []}
    for row in data["list"]:
        title = row["name"].strip()
        if title.startswith("Labor force, number of employed persons"):
            kind = "jobs"
        elif title == "Consumer Price Indices":
            kind = "inflation"
        elif title.startswith(("Advance GDP Estimates", "Gross domestic product, national income")):
            kind = "gdp"
        else:
            continue
        for offset, releases in enumerate(row["timedatas"]):
            for entry in releases:
                if not entry["date"].isdigit():
                    continue
                day = f"{shift_month(first, offset)}-{int(entry['date']):02d}"
                clock = entry["time"] if re.fullmatch(r"\d{2}:\d{2}", entry["time"]) else None
                result[kind].append(scheduled(day, TAIWAN_CAL, clock, "Asia/Taipei",
                                              month_period(entry.get("notice", ""))))
    return result


def fed_schedule():
    soup = BeautifulSoup(download(FED_CAL), "html.parser")
    result = []
    for group in soup.select(".panel"):
        heading = group.select_one(".panel-heading")
        year = re.search(r"(20\d{2}) FOMC Meetings", heading.get_text(" ", strip=True)) if heading else None
        if not year:
            continue
        for meeting in group.select(".fomc-meeting"):
            month = meeting.select_one(".fomc-meeting__month").get_text(strip=True)
            days = meeting.select_one(".fomc-meeting__date").get_text(strip=True)
            part = month.split("/")[-1].strip(". ").lower()
            dates = re.findall(r"\d+", days)
            text = meeting.get_text(" ", strip=True).lower()
            if part in MONTHS and dates and not re.search(r"\bno (?:rate decision|policy statement|vote)\b", text):
                day = f"{year[1]}-{MONTHS[part]:02d}-{int(dates[-1]):02d}"
                result.append(scheduled(day, FED_CAL))
    return result


def ecb_schedule():
    soup = BeautifulSoup(download(ECB_CAL), "html.parser")
    result = []
    for day in soup.select("dt"):
        description = day.find_next_sibling()
        if not description or description.name != "dd":
            continue
        text = description.get_text(" ", strip=True).lower()
        raw = day.get_text(strip=True)
        if "monetary policy meeting" in text and "press conference" in text and "/" in raw:
            result.append(scheduled(datetime.strptime(raw, "%d/%m/%Y").date().isoformat(), ECB_CAL))
    return result


def cbc_schedule():
    soup = BeautifulSoup(download(CBC_NEWS), "html.parser")
    result = []
    for anchor in soup.select("a[href]"):
        year = re.search(r"Provisional Schedule of Monetary Policy Meetings for (20\d{2})",
                         anchor.get_text(" ", strip=True), re.I)
        if not year:
            continue
        url = official_link(CBC_NEWS, anchor["href"])
        notice = BeautifulSoup(download(url), "html.parser")
        for paragraph in notice.select("p"):
            day = re.fullmatch(rf"({MONTH_PATTERN}) (\d{{1,2}})", paragraph.get_text(" ", strip=True), re.I)
            if day:
                result.append(scheduled(f"{year[1]}-{MONTHS[day[1].lower()]:02d}-{int(day[2]):02d}", url))
        if result:
            break
    return result


def calendar_entries(area, kind):
    if kind == "rates":
        return {"us": fed_schedule, "euro": ecb_schedule, "tw": cbc_schedule}[area]()
    if area == "us":
        return list(bls_schedule(kind).values()) if kind in BLS_CAL else []
    reader = euro_schedule if area == "euro" else taiwan_schedule
    return reader(int(monotonic() // 3600))[kind]
