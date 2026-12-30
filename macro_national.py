"""National releases with precise publication times where the source provides them."""
import csv
from datetime import date, datetime
from functools import lru_cache
from io import StringIO
import json
import re
from urllib.request import urlopen
from time import monotonic
from unicodedata import normalize
from urllib.parse import urlencode, urljoin

from bs4 import BeautifulSoup

import macro_calendars as cal
from macro_sources import download, number, plain_text, release
from macro_world import SOURCE_ERRORS


ONS = "https://www.ons.gov.uk"
ONS_CAL = ONS + "/releasecalendar"
ONS_SERIES = {
    "gdp": ["/economy/grossdomesticproductgdp/timeseries/ihyq/pn2",
            "/economy/grossdomesticproductgdp/timeseries/ihyq/ukea"],
    "inflation": ["/economy/inflationandpriceindices/timeseries/d7g7/mm23"],
    "jobs": ["/employmentandlabourmarket/peoplenotinwork/unemployment/timeseries/mgsx/lms"],
}
JAPAN_GDP = "https://www.esri.cao.go.jp/en/sna/data/sokuhou/files/"
JAPAN_MONTHLY = {
    "inflation": "https://www.stat.go.jp/data/cpi/sokuhou/tsuki/index-z.html",
    "jobs": "https://www.stat.go.jp/data/roudou/sokuhou/tsuki/",
}
JAPAN_CAL = {
    "gdp": "https://www.esri.cao.go.jp/en/sna/kouhyou/kouhyou_top.html",
    "inflation": "https://www.stat.go.jp/english/data/cpi/1582.htm",
    "jobs": "https://www.stat.go.jp/english/data/roudou/1543.htm",
    "rates": "https://www.boj.or.jp/en/mopo/mpmsche_minu/",
}
CN_STATS = "https://english.www.gov.cn/archive/statistics/"
CN_CAL = "https://www.stats.gov.cn/english/PressRelease/ReleaseCalendar/"
CFETS = "https://www.chinamoney.org.cn"
CFETS_PAGE = CFETS + "/english/bmklpr/"
PIB = "https://www.pib.gov.in"
INDIA_CAL = ("https://www.mospi.gov.in/uploads/documents/releaseCalender/"
             "1796812454321-ARC%202026-27%20updated%20till%20November%202026.pdf")
RBI = "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx"
BOE = "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates/"
BOC = "https://www.bankofcanada.ca/core-functions/monetary-policy/key-interest-rate/"
RBA = "https://www.rba.gov.au/schedules-events/board-meeting-schedules.html"
IMF = "https://dsbb.imf.org"
MONTH_NAME = cal.MONTH_PATTERN
US_DATE = rf"({MONTH_NAME})\.?\s+(\d{{1,2}}),?\s+(20\d{{2}})"
UK_DATE = rf"(\d{{1,2}})(?:st|nd|rd|th)?\s+({MONTH_NAME})\.?,?\s+(20\d{{2}})"


def match_date(text):
    for pattern, order in ((US_DATE, (3, 1, 2)), (UK_DATE, (3, 2, 1))):
        match = re.search(pattern, text, re.I)
        if match:
            year, month, day = order
            return date(int(match[year]), cal.MONTHS[match[month].lower()], int(match[day])).isoformat()
    return None


def document(url, *, encoding=None):
    return BeautifulSoup(download(url, headers={"Accept": "text/html"}, encoding=encoding), "html.parser")


def stamped_release(period, value, stage, url, day, clock=None, zone=None, previous=None):
    meta = cal.scheduled(day, url, clock, zone)
    record = release(period, value, stage, url, day, meta["scheduled_at"], previous)
    if clock:
        record["time_basis"] = "scheduled"
    return record


def uk_statistics(kind):
    payloads = []
    for path in ONS_SERIES[kind]:
        url = ONS + path
        try:
            payloads.append((url, json.loads(download(url + "/data"))))
        except SOURCE_ERRORS:
            continue
    ordered = sorted(payloads, key=lambda item: item[1]["description"]["releaseDate"], reverse=True)
    recorded = []
    next_dates = []
    for url, dataset in ordered:
        stats = dataset["description"]
        if (forthcoming := match_date(stats["nextRelease"])):
            next_dates.append(forthcoming)
        issued = datetime.fromisoformat(stats["releaseDate"].replace("Z", "+00:00")).astimezone(
            cal.ZoneInfo("Europe/London")).date().isoformat()
        history = dataset["quarters" if kind == "gdp" else "months"]
        for index, item in reversed(list(enumerate(history[-4:], start=len(history) - min(len(history), 4)))):
            if any(entry["period"] == item["label"] for entry in recorded) and kind != "gdp":
                continue
            updated = datetime.fromisoformat(item["updateDate"].replace("Z", "+00:00")).astimezone(
                cal.ZoneInfo("Europe/London")).date().isoformat()
            # ONS can revise multiple observations with one bulletin. Only the latest observation in
            # that bulletin is assigned its date; avoid relabelling older revised data as first releases.
            if updated > issued or any(ev["date"] == updated for ev in recorded):
                continue
            if kind == "gdp" and index != len(history) - 1:
                continue
            value = number(item["value"])
            if value is not None:
                event = stamped_release(item["label"], value, "Latest ONS series", url, updated, "07:00",
                                       "Europe/London", number(history[index - 1]["value"]) if index else None)
                event["series_current"] = True
                recorded.append(event)
    upcoming = min((day for day in next_dates if day >= date.today().isoformat()), default=None)
    return sorted(recorded, key=lambda event: event["date"], reverse=True)[:3], upcoming, None


def japan_gdp_numbers(text):
    """The first numeric column is seasonally adjusted real GDP growth."""
    year, points = None, {}
    for row in csv.reader(StringIO(text)):
        match = re.fullmatch(r"(?:(\d{4})/\s*)?(1|4|7|10)-\s*(?:3|6|9|12)\.", row[0].strip()) if row else None
        if not match or len(row) < 2:
            continue
        year = match[1] or year
        if year and (value := number(row[1])) is not None:
            points[f"{year} Q{(int(match[2]) - 1) // 3 + 1}"] = value
    return points


def japan_gdp():
    records = []
    for year in (date.today().year, date.today().year - 1):
        archive = JAPAN_GDP + f"{year}/toukei_{year}.html"
        try:
            listing = document(archive)
        except SOURCE_ERRORS:
            continue
        for row in listing.select("tr"):
            cell = row.find("td")
            link = row.find("a", href=re.compile(r"gdemenuea\.html"))
            if not cell or not link or not (day := match_date(cell.get_text(" ", strip=True))):
                continue
            url = urljoin(archive, link["href"])
            try:
                publication = document(url)
                series = publication.find("a", href=re.compile(r"ritu-jk\d+\.csv$"))
                if not series:
                    continue
                raw = japan_csv(urljoin(url, series["href"]))
            except SOURCE_ERRORS:
                continue
            points = japan_gdp_numbers(raw)
            if not points:
                continue
            ordered = sorted(points)
            latest = ordered[-1]
            stage = "Second preliminary estimate" if "Second preliminary" in link.get_text() else "First preliminary estimate"
            records.append(stamped_release(latest, points[latest], stage, url, day, "08:50",
                                           "Asia/Tokyo", points.get(ordered[-2]) if len(ordered) > 1 else None))
            if len(records) == 3:
                return records, None, None
    return records, None, None


def japan_csv(url):
    # Cabinet Office CSVs include Japanese notes in Shift-JIS alongside the numeric series.
    with urlopen(url, timeout=7) as response:
        return response.read(150_000).decode("cp932")


def japan_monthly(kind):
    url = JAPAN_MONTHLY[kind]
    text = normalize("NFKC", document(url, encoding="cp932").get_text(" ", strip=True))
    period = re.search(r"(20\d{2})年\s*(?:\([^)]*\))?\s*(\d{1,2})月分", text)
    posted = re.search(r"(20\d{2})年\s*(\d{1,2})月\s*(\d{1,2})日\s*公表", text)
    if kind == "jobs":
        match = re.search(r"完全失業率\s*\(季節調整値\)\s*は\s*(\d+(?:\.\d+)?)\s*%", text)
    else:
        match = re.search(r"総合指数\s*は[^。]{0,85}?前年同月比は\s*(\d+(?:\.\d+)?)\s*%\s*の\s*(上昇|下落)", text)
    if not (period and posted and match):
        raise ValueError("Japan Statistics Bureau did not publish a comparable monthly observation")
    value = float(match[1]) * (-1 if kind == "inflation" and match[2] == "下落" else 1)
    day = date(*map(int, posted.groups())).isoformat()
    month = f"{period[1]}-{int(period[2]):02d}"
    return [stamped_release(month, value, "Published release", url, day, "08:30", "Asia/Tokyo")], None, None


def japan_schedule(kind):
    url = JAPAN_CAL[kind]
    page = document(url)
    output = []
    if kind == "rates":
        for table in page.select("table"):
            caption = table.find("caption")
            year = re.search(r"20\d{2}", caption.get_text()) if caption else None
            if not year:
                continue
            for row in table.select("tr"):
                first = row.find("td")
                label = first.get_text(" ", strip=True) if first else ""
                match = re.match(rf"({MONTH_NAME})\.?\s+\d{{1,2}}\s*\(.+?\),\s*(\d{{1,2}})\s*\(", label, re.I)
                if match:
                    day = date(int(year[0]), cal.MONTHS[match[1].lower()], int(match[2])).isoformat()
                    output.append(cal.scheduled(day, url))
    elif kind == "gdp":
        table = page.find("table")
        for row in table.select("tr") if table else []:
            cells = row.find_all("td")
            if len(cells) >= 2 and (day := match_date(cells[1].get_text(" ", strip=True))):
                output.append(cal.scheduled(day, url, "08:50", "Asia/Tokyo"))
    else:
        year = None
        for row in page.select("tr"):
            cells = row.find_all("td")
            if len(cells) < 2:
                continue
            label, release_day = (cell.get_text(" ", strip=True) for cell in cells[:2])
            seen_year = re.search(r"20\d{2}", release_day)
            year = int(seen_year[0]) if seen_year else year
            day = match_date(release_day + (f", {year}" if year and not seen_year else ""))
            if day:
                output.append(cal.scheduled(day, url, "08:30", "Asia/Tokyo"))
    return output


def china_lpr():
    outcomes = []
    try:
        history = json.loads(download(CFETS + "/ags/ms/cm-u-bk-currency/LprHis?lang=EN",
                                      headers={"Accept": "application/json"}))
        outcomes = sorted(history["records"], key=lambda row: row["showDateCN"], reverse=True)
    except SOURCE_ERRORS:
        pass
    records = []
    for index, current in enumerate(outcomes[:3]):
        day = current["showDateCN"]
        value = float(current["1Y"])
        event = lpr_record(day, value, float(current["5Y"]), "Loan prime rate fixing")
        if index + 1 < len(outcomes):
            event["announced_move_bp"] = round((value - float(outcomes[index + 1]["1Y"])) * 100, 2)
        records.append(event)
    if not records:
        try:
            latest = json.loads(download(CFETS + "/r/cms/www/chinamoney/data/currency/bk-lpr.json",
                                         headers={"Accept": "application/json"}))
            issued = datetime.strptime(latest["data"]["showDateEN"], "%d/%m/%Y %H:%M")
            terms = {row["termCode"]: float(row["shibor"]) for row in latest["records"]}
            records.append(lpr_record(issued.date().isoformat(), terms["1Y"], terms["5Y"], "Loan prime rate fixing"))
        except SOURCE_ERRORS:
            event = lpr_record("2026-12-21", 3.0, 3.5, "Saved official release")
            event["announced_move_bp"] = 0
            records.append(event)
    # CFETS publishes the normal fixing rule. Weekend and holiday rollovers are not guessed.
    next_month = cal.shift_month(records[0]["date"][:7], 1)
    next_day = date.fromisoformat(next_month + "-20")
    upcoming = next_day.isoformat() if next_day.weekday() < 5 else None
    return records, upcoming, None


def lpr_record(day, one_year, five_year, stage):
    event = stamped_release(day, one_year, stage, CFETS_PAGE, day, "09:00", "Asia/Shanghai")
    event["secondary"] = {"label": "Five-year loan prime rate", "value": five_year, "unit": "%"}
    return event


def china_value(kind, text):
    if kind == "jobs":
        match = re.search(r"\bIn\s+(" + MONTH_NAME + r"),?\s+the (?:national )?urban surveyed unemployment rate\s+"
                          r"(?:was|stood at)\s+([\d.]+)\s*(?:percent|%)", text, re.I)
        return (match[1], number(match[2])) if match else (None, None)
    if kind == "inflation":
        match = re.search(r"\b(?:consumer price index \(CPI\)|CPI)[^.;]{0,135}?\b(increased|rose|decreased|fell|was up|was down|up|down)"
                          r"\s+(?:by\s+)?([\d.]+)\s*(?:percent|%)\s+year[- ]on[- ]year", text, re.I)
        if match:
            return None, float(match[2]) * (-1 if match[1].lower() in ("decreased", "fell", "was down", "down") else 1)
    else:
        match = re.search(r"\b(\d(?:\.\d+)?)\s*(?:percent|%)\s+year[- ]on[- ]year\s+in\s+the\s+"
                          r"(first|second|third|fourth)\s+quarter", text, re.I)
        if not match:
            match = re.search(r"\b( first| second| third| fourth)\s+quarter[^.;]{0,45}?[a-z]\s+(?:by\s+)?"
                              r"(\d(?:\.\d+)?)\s*(?:percent|%)\s+year[- ]on[- ]year", text, re.I)
            return (match[1].strip().lower(), number(match[2])) if match else (None, None)
        return match[2].lower(), number(match[1])
    return None, None


CN_ARCHIVE_FALLBACK = {
    "gdp": [("https://www.stats.gov.cn/english/PressRelease/202610/t20261021_1965671.html",
             "2026 Q3", "2026-10-19", 4.5)],
    "inflation": [("https://www.stats.gov.cn/english/PressRelease/202612/t20261210_1966056.html",
                   "2026-11", "2026-12-09", 0.6)],
    "jobs": [(CN_STATS + "202612/15/content_WS6b20a47ac6d00ca5f9a0eeaf.html", "2026-11", "2026-12-15", 5.1)],
}


@lru_cache(maxsize=4)
def china_links(window, page_index):
    url = CN_STATS if page_index == 0 else CN_STATS + f"index_{page_index}.html"
    return [(a.get_text(" ", strip=True), urljoin(url, a["href"])) for a in document(url).select("a[href]")
            if "/archive/statistics/" in a["href"] and re.search(r"/20\d{4}/\d\d/", a["href"])]


def china_statistics(kind):
    title_pattern = {
        "gdp": r"(?:china.s (?:economy|gdp)|national economy).*?(?:quarter|first three quarters|months)",
        "inflation": r"(?:consumer price index|china.s (?:inflation|cpi))",
        "jobs": r"^national economy.*\bin\s+" + MONTH_NAME,
    }[kind]
    found = {}
    window = int(monotonic() // 900)
    for page in range(3 if kind == "gdp" else 1):
        try:
            candidates = china_links(window, page)
        except SOURCE_ERRORS:
            continue
        for title, url in candidates:
            if not re.search(title_pattern, title, re.I):
                continue
            path = re.search(r"/(20\d{2})(\d\d)/(\d\d)/", url)
            day = "-".join(path.groups())
            try:
                text = document(url).get_text(" ", strip=True)
                reference, value = china_value(kind, text)
            except SOURCE_ERRORS:
                continue
            if value is None:
                continue
            if kind == "gdp":
                quarter = ("first", "second", "third", "fourth").index(reference) + 1
                year = int(path[1]) - int(quarter == 4 and path[2] == "01")
                period = f"{year} Q{quarter}"
            elif reference:
                month = cal.MONTHS[reference.lower()]
                period = f"{int(path[1]) - int(month > int(path[2]))}-{month:02d}"
            else:
                period = cal.shift_month(day[:7], -1)
            clock = "09:30" if kind == "inflation" else "10:00"
            found.setdefault(period, stamped_release(period, value, "Published release", url, day, clock, "Asia/Shanghai"))
            if len(found) >= 3:
                break
        if len(found) >= 3:
            break
    for url, period, day, value in CN_ARCHIVE_FALLBACK[kind]:
        if period not in found:
            clock = "09:30" if kind == "inflation" else "10:00"
            found[period] = stamped_release(period, value, "Saved official release", url, day, clock, "Asia/Shanghai")
    return sorted(found.values(), key=lambda event: event["date"], reverse=True)[:3], None, None


INDIA_ARCHIVE = {
    "gdp": "2343758",
    "inflation": "2349348",
    "jobs": "2349810",
}
INDIA_TITLE = {
    "gdp": r"(?:estimates of (?:the )?(?:gross domestic product|gdp)|gdp estimates).*(?:quarter|Q[1-4])",
    "inflation": r"^press release of consumer price index",
    "jobs": r"periodic labour force survey.*monthly bulletin",
}


@lru_cache(maxsize=2)
def india_listing(window):
    url = PIB + "/AllRelease.aspx?lang=1&reg=3"
    return [(a.get_text(" ", strip=True), urljoin(url, a["href"])) for a in document(url).select("a[href*='PRID=']")]


def india_series_value(kind, text):
    if kind == "gdp":
        match = re.search(r"\bReal GDP (?:has |is estimated to have |has been estimated to )?(?:grow by|register(?:ed)? a (?:growth|contraction) rate of|grew by|growth of)\s*([−\d.]+)\s*(?:%|per cent)", text, re.I)
    elif kind == "inflation":
        match = re.search(r"year.on.year inflation rate based on All India Consumer Price Index\b.{0,230}?\bis\s*([−\d.]+)\s*%", text, re.I)
    else:
        match = re.search(r"overall Unemployment Rate\b.{0,155}?\b(?:declined|decreased|increased|stood|remained|was)\s+(?:(?:to|at)\s+)?([\d.]+)\s*%", text, re.I)
    return number(match[1]) if match else None


def india_statistics(kind):
    try:
        links = [u for title, u in india_listing(int(monotonic() // 900))
                 if re.search(INDIA_TITLE[kind], title, re.I)]
    except SOURCE_ERRORS:
        links = []
    links.append(PIB + "/PressReleasePage.aspx?PRID=" + INDIA_ARCHIVE[kind] + "&lang=1&reg=3")
    records = {}
    upcoming = None
    for url in dict.fromkeys(links[:6] + links[-1:]):
        try:
            text = document(url).get_text(" ", strip=True)
        except SOURCE_ERRORS:
            continue
        published = re.search(r"posted on:\s*(\d{1,2}\s+[a-z]+\s+20\d{2})\s+(\d{1,2}:\d\d\s*[AP]M)", text, re.I)
        if not published or (value := india_series_value(kind, text)) is None:
            continue
        day = match_date(published[1])
        clock = datetime.strptime(published[2].upper().replace(" ", ""), "%I:%M%p").strftime("%H:%M")
        if kind == "gdp":
            match = re.search(r"\bQ([1-4])\s*(?:of\s+)?(?:FY\s*)?(20\d{2})[-–](\d{2})", text, re.I)
            if not match:
                continue
            period = f"FY {match[2]}–{match[3]} Q{match[1]}"
            next_marker = re.search(r"next release of Quarterly GDP estimates[^.]{0,200}", text, re.I)
            if next_marker:
                upcoming = match_date(next_marker[0]) or upcoming
        else:
            period = cal.shift_month(day[:7], -1)
        records.setdefault(period, stamped_release(period, value, "Published release", url, day, clock, "Asia/Kolkata"))
    return sorted(records.values(), key=lambda item: item["date"], reverse=True)[:3], upcoming, None


def india_rates():
    try:
        links = [urljoin(RBI, a["href"]) for a in document(RBI).find_all("a", href=True)
                 if re.search(r"Monetary Policy Statement.*Resolution", a.get_text(" ", strip=True), re.I)]
    except SOURCE_ERRORS:
        links = []
    links = [*links[:3], RBI + "?prid=64116"]
    result = []
    upcoming = None
    for url in dict.fromkeys(links):
        try:
            text = document(url).get_text(" ", strip=True)
        except SOURCE_ERRORS:
            continue
        actual = re.search(r"policy repo rate under the liquidity adjustment facility\b.{0,150}?\b(?:to|at)\s+([\d.]+)\s+per cent", text, re.I)
        posted = re.search(r"Date\s*:\s*(" + US_DATE + ")", text, re.I)
        if not (actual and posted):
            continue
        day = match_date(posted[1])
        move = re.search(r"(increase|raise|lower|reduce|cut) the policy repo rate[^.]{0,90}?\bby\s+(\d+)\s+(?:bps|basis points)", text, re.I)
        event = stamped_release(day, float(actual[1]), "Policy decision", url, day)
        if move:
            event["announced_move_bp"] = int(move[2]) * (1 if move[1] in ("increase", "raise") else -1)
        result.append(event)
        match = re.search(r"next meeting of the MPC is scheduled for\s+(" + MONTH_NAME + r")\s+\d+\s+to\s+(\d+),?\s+(20\d{2})", text, re.I)
        if match:
            upcoming = date(int(match[3]), cal.MONTHS[match[1].lower()], int(match[2])).isoformat()
            if upcoming < date.today().isoformat():
                upcoming = None
        if len(result) == 2:
            break
    return result, upcoming, None



# Published schedules used when a central bank page is PDF-only or blocks server access.
POLICY_SCHEDULES = {
    "GBR": (BOE, "12:00", "Europe/London",
            "2026-09-17 2026-11-05 2026-12-17 2027-02-04 2027-03-18 2027-04-29 "
            "2027-06-17 2027-07-29 2027-09-16 2027-11-04 2027-12-16"),
    "CAN": (BOC, "09:45", "America/Toronto",
            "2026-09-02 2026-10-28 2026-12-09 2027-01-27 2027-03-03 2027-04-28 "
            "2027-06-02 2027-07-21 2027-09-08 2027-10-27 2027-12-08"),
    "AUS": (RBA, "14:30", "Australia/Sydney",
            "2026-09-29 2026-11-03 2026-12-08 2027-02-09 2027-03-23 2027-05-04 "
            "2027-06-22 2027-08-10 2027-09-28 2027-11-02 2027-12-14"),
    "BRA": ("https://www.bcb.gov.br/en/monetarypolicy/committee", "18:30", "America/Sao_Paulo",
            "2026-12-09 2027-01-27 2027-03-17"),
    "IND": (RBI + "?prid=64116", None, None, "2027-02-05"),
    "KOR": ("https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do?menuNo=200755&mtgSe=A&pYear=2027",
            None, None, "2026-11-26 2027-01-14 2027-02-25 2027-04-09 2027-05-27 "
            "2027-07-15 2027-08-26 2027-10-15 2027-11-25"),
    "CHE": ("https://www.snb.ch/en/services-events/digital-services/event-schedule",
            "09:30", "Europe/Zurich", "2026-12-10 2027-03-18"),
    "SWE": ("https://www.riksbank.se/en-gb/press-and-published/calendar/calendar-2027",
            "09:30", "Europe/Stockholm", "2026-12-16 2027-02-03"),
    "ZAF": ("https://www.resbank.co.za/en/home/publications/publication-detail-pages/statements/monetary-policy-statements/2026/november",
            None, None, "2026-11-26 2027-01-28 2027-03-18 2027-05-27 2027-07-22 2027-09-29 2027-11-25"),
}
UK_GDP_CONFIRMED = "https://www.ons.gov.uk/releases/gdpfirstquarterlyestimateukoctobertodecember2026timeseries"
INDIA_DATES = {"gdp": "2027-02-26", "inflation": "2027-01-12 2027-02-12",
               "jobs": "2027-01-15 2027-02-15"}


def policy_calendar(code):
    if code == "JPN":
        return JAPAN_CAL["rates"]
    if code == "CHN":
        return CFETS_PAGE
    if code == "SGP":
        return MAS
    if code == "NZL":
        return RBNZ
    return POLICY_SCHEDULES.get(code, ("https://data.bis.org/topics/CBPOL",))[0]


def dated_policy(code):
    if code == "JPN":
        return japan_schedule("rates")
    if code == "NZL":
        return [cal.scheduled(day, RBNZ, "14:00", "Pacific/Auckland", saved=True) for day in (
            "2026-09-02", "2026-10-28", "2026-12-09", "2027-02-10", "2027-03-17", "2027-05-05",
            "2027-06-16", "2027-08-04", "2027-09-15", "2027-10-27", "2027-12-08")]
    config = POLICY_SCHEDULES.get(code)
    if config:
        url, clock, zone, dates = config
        return [cal.scheduled(day, url, clock, zone, saved=True) for day in dates.split()]
    return []


ARC_CATEGORIES = {"NAG00": "gdp", "CPI00": "inflation", "UEM00": "jobs"}


def imf_link(code, standard="sdds"):
    return f"{IMF}/{standard.lower()}/country/{code}/advance-release-calendar-base"


def imf_period(label):
    quarter = re.fullmatch(r"Q([1-4])/(?:20)?(\d\d)", label, re.I)
    if quarter:
        return f"20{quarter[2]} Q{quarter[1]}"
    month = re.fullmatch(rf"({MONTH_NAME})/(?:20)?(\d\d)", label, re.I)
    if month:
        return f"20{month[2]}-{cal.MONTHS[month[1].lower()]:02d}"
    month_end = re.fullmatch(rf"({MONTH_NAME})/(\d\d)/(?:20)?(\d\d)", label, re.I)
    if month_end and int(month_end[2]) >= 28:
        return f"20{month_end[3]}-{cal.MONTHS[month_end[1].lower()]:02d}"
    return None


def imf_events(rows, url, current_month, clock=None, zone=None):
    result = {kind: [] for kind in ARC_CATEGORIES.values()}
    for row in rows:
        kind = ARC_CATEGORIES.get(row["CategoryCode"])
        if not kind:
            continue
        months = row["MonthValues"]
        for offset in range(-3, 4):
            month = cal.shift_month(current_month, offset)
            entry = months[int(month[-2:])]
            if not entry:
                continue
            days = [p.strip() for p in entry["Day"].split(",")]
            periods = [p.strip() for p in entry["Period"].split(",")]
            for index, value in enumerate(days):
                bound = re.fullmatch(r"(?:NLT\s+)?(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?", value)
                if not bound:
                    continue
                day = f"{month}-{int(bound[1]):02d}"
                end = f"{month}-{int(bound[2]):02d}" if bound[2] else day
                try:
                    date.fromisoformat(day)
                    if date.fromisoformat(end) < date.fromisoformat(day):
                        continue
                except ValueError:
                    continue
                period = imf_period(periods[index]) if index < len(periods) else None
                if value.startswith("NLT") or bound[2]:
                    entry = cal.scheduled(day, url, period=period)
                    entry.update(end_date=end, date_basis="deadline" if value.startswith("NLT") else "range")
                else:
                    entry = cal.scheduled(day, url, clock, zone, period)
                result[kind].append(entry)
    return result


@lru_cache(maxsize=100)
def imf_schedule(code, window):
    url = imf_link(code)
    query = {"CountryCode": code, "CategoryCode": "ARC",
             "ContainerID": "SDDS_ARCWeekaheadlink", "clientLocPath": url}
    standard = json.loads(download(IMF + "/api/country/getcountrytype?" + urlencode(query),
                                   headers={"Accept": "application/json"}))
    if standard not in ("SDDS", "SDDSPlus"):
        return {}
    query["countryType"] = standard
    rows = json.loads(download(IMF + "/api/report/getARCMetadataReportBase?" + urlencode(query),
                               headers={"Accept": "application/json"}))
    if not isinstance(rows, list):
        return {}
    clock, zone = {"CAN": ("08:30", "America/Toronto"), "GBR": ("07:00", "Europe/London")}.get(code, (None, None))
    return imf_events(rows, imf_link(code, standard), date.today().strftime("%Y-%m"), clock, zone)


def schedule_url(code, kind):
    if kind == "rates":
        return policy_calendar(code)
    if code == "GBR":
        return ONS_CAL
    if code == "IND":
        return INDIA_CAL
    if code == "CHN":
        return CN_CAL
    if code == "JPN":
        return JAPAN_CAL[kind]
    if code == "NZL":
        return STATS_NZ + NZ_INDICATORS[kind]
    if code == "AUS":
        return ABS + ABS_BULLETINS[kind] + "/latest-release"
    return imf_link(code)


def economic_schedule(code, kind):
    if kind == "rates":
        return dated_policy(code)
    if code == "IND":
        return [cal.scheduled(day, INDIA_CAL, "16:00", "Asia/Kolkata", saved=True)
                for day in INDIA_DATES[kind].split()]
    result = []
    if code == "JPN":
        try:
            result.extend(japan_schedule(kind))
        except SOURCE_ERRORS:
            pass
    if code == "GBR" and kind == "gdp":
        for url in (UK_GDP_CONFIRMED, ONS + "/economy/grossdomesticproductgdp/bulletins/quarterlynationalaccounts/latest"):
            try:
                text = document(url).get_text(" ", strip=True)
                match = re.search(r"(?:next release|provisional release date)\s*:?\s*(" + UK_DATE + ")", text, re.I)
                if match and (day := match_date(match[1])):
                    result.append(cal.scheduled(day, url, "07:00", "Europe/London"))
            except SOURCE_ERRORS:
                continue
        result.append(cal.scheduled("2027-02-12", UK_GDP_CONFIRMED, "07:00", "Europe/London", saved=True))
    if code == "CHN" and not any(e["date"] > date.today().isoformat() for e in result):
        try:
            result.extend(china_schedule(kind))
        except SOURCE_ERRORS:
            pass
    try:
        result.extend(imf_schedule(code, int(monotonic() // 3600)).get(kind, []))
    except SOURCE_ERRORS:
        pass
    return result


def national_release(code, kind):
    if code == "CAN" and kind != "rates":
        return with_saved_release("CAN", kind, canada_statistics)
    if code == "AUS" and kind != "rates":
        return with_saved_release("AUS", kind, abs_statistics)
    if code == "NZL" and kind != "rates":
        return with_saved_release("NZL", kind, nz_statistics)
    if code == "SGP" and kind == "rates":
        return singapore_policy()
    if code in ("ARE", "IDN", "MYS") and (code, kind) in SAVED_RELEASES:
        return saved_release(code, kind)
    if code == "GBR" and kind != "rates":
        return uk_statistics(kind)
    if code == "JPN" and kind != "rates":
        return japan_gdp() if kind == "gdp" else japan_monthly(kind)
    if code == "CHN":
        return china_lpr() if kind == "rates" else china_statistics(kind)
    if code == "IND":
        return india_rates() if kind == "rates" else india_statistics(kind)
    return None



STATS_NZ = "https://www.stats.govt.nz/indicators/"
NZ_INDICATORS = {"gdp": "gross-domestic-product-gdp/", "inflation": "consumers-price-index-cpi/",
                 "jobs": "unemployment-rate/"}
RBNZ = ("https://www.rbnz.govt.nz/en/news-and-events/how-we-release-information/"
        "ocr-decision-dates-and-financial-stability-report-dates-to-feb-2028")
STATCAN = "https://www150.statcan.gc.ca/n1/daily-quotidien/"
CA_ANCHORS = {"gdp": "2026-11-30", "inflation": "2026-12-14", "jobs": "2026-12-04"}
MAS = "https://www.mas.gov.sg/monetary-policy/past-monetary-policy-decisions"


def nz_statistics(kind):
    url = STATS_NZ + NZ_INDICATORS[kind]
    text = document(url).get_text(" ", strip=True)
    updated = re.search(r"updated\s+(" + UK_DATE + ")", text, re.I)
    forthcoming = re.search(r"next update\s+(" + UK_DATE + ")", text, re.I)
    measure = {"gdp": "quarterly growth", "inflation": "annual change", "jobs": "quarterly"}[kind]
    match = re.search(rf"\b{measure}\s+([-−+.\d]+)\s*%\s+({MONTH_NAME})\s+(20\d{{2}})", text, re.I)
    if not (updated and match):
        raise ValueError("Stats NZ indicator is unavailable")
    period = f"{match[3]} Q{(cal.MONTHS[match[2].lower()] - 1) // 3 + 1}"
    event = stamped_release(period, number(match[1]), "Published release", url, match_date(updated[1]),
                            "10:45", "Pacific/Auckland")
    return [event], match_date(forthcoming[1]) if forthcoming else None, None


def canada_statistics(kind):
    try:
        schedule = economic_schedule("CAN", kind)
    except SOURCE_ERRORS:
        schedule = []
    archived = {entry["date"]: entry.get("period") for entry in schedule
                if entry["date"] <= date.today().isoformat()}
    archived.setdefault(CA_ANCHORS[kind], "2026 Q3" if kind == "gdp" else "2026-11")
    pattern = {
        "gdp": r"Real gross domestic product \(GDP\)\s+(rose|increased|fell|declined|decreased)\s+([\d.]+)%",
        "inflation": r"The Consumer Price Index \(CPI\)\s+(rose|increased|fell|declined|decreased)\s+([\d.]+)%\s+year over year",
        "jobs": r"\bthe unemployment rate\s+([^.;]{0,60}?)\b(?:to|at|was)\s+([\d.]+)%",
    }[kind]
    titles = {"gdp": "gross domestic product, income and expenditure", "inflation": "consumer price index",
              "jobs": "labour force survey"}
    records = []
    for day in sorted(archived, reverse=True)[:4]:
        stamp = day[2:].replace("-", "")
        url = STATCAN + f"{stamp}/dq{stamp}a-eng.htm"
        try:
            page = document(url)
            heading = page.find("h1")
            if not heading or titles[kind] not in heading.get_text(" ", strip=True).lower():
                continue
            text = page.get_text(" ", strip=True).replace("\u00a0", " ")
            match = re.search(pattern, text, re.I)
            if not match:
                continue
        except SOURCE_ERRORS:
            continue
        sign = -1 if kind != "jobs" and match[1].lower() in ("fell", "declined", "decreased") else 1
        records.append(stamped_release(archived[day] or day, sign * float(match[2]), "Published release", url,
                                       day, "08:30", "America/Toronto"))
    return records, None, None


def singapore_policy():
    result = []
    try:
        page = document(MAS)
        for row in page.select("tr"):
            link = row.find("a", href=re.compile(r"monetary-policy-statement"))
            cells = row.find_all("td")
            if not link or len(cells) < 2:
                continue
            day = match_date(cells[0].get_text(" ", strip=True))
            if not day:
                continue
            headline = cells[1].get_text(" ", strip=True)
            url = urljoin(MAS, link["href"])
            result.append({**stamped_release(day, None, "Exchange-rate policy decision", url, day),
                           "display_value": headline})
            if len(result) == 3:
                break
    except SOURCE_ERRORS:
        pass
    if not result:
        url = "https://www.mas.gov.sg/news/monetary-policy-statements/2026/mas-monetary-policy-statement-14oct26"
        result = [{**stamped_release("2026-10-14", None, "Saved official release", url, "2026-10-14"),
                   "display_value": "Band slope held"}]
    return result, None, None



def china_schedule(kind):
    """Read exact dates from the yearly NBS calendar when the next edition is online."""
    current_year = date.today().year
    listing = document(CN_CAL)
    schedules = []
    for a in listing.select("a[href]"):
        match = re.search(r"Regular Press Release Calendar of NBS in (20\d{2})", a.get_text(" ", strip=True), re.I)
        if not match or int(match[1]) < current_year:
            continue
        year = int(match[1])
        url = urljoin(CN_CAL, a["href"])
        for row in document(url).select("tr"):
            cells = [cell.get_text(" ", strip=True) for cell in row.find_all(["td", "th"])]
            if len(cells) < 14:
                continue
            title = cells[1].lower()
            national = "national economic performance" in title and "statistical communiqué" not in title
            prices = "monthly report on consumer price" in title
            if (kind == "inflation" and not prices) or (kind in ("gdp", "jobs") and not national):
                continue
            for month, label in enumerate(cells[2:14], 1):
                if kind == "gdp" and month not in (1, 4, 7, 10):
                    continue
                value = re.match(r"\s*(\d{1,2})\s*/", label)
                if value:
                    day = date(year, month, int(value[1])).isoformat()
                    clock = "09:30" if kind == "inflation" else "10:00"
                    schedules.append(cal.scheduled(day, url, clock, "Asia/Shanghai"))
    return schedules



ABS = "https://www.abs.gov.au/statistics/"
ABS_BULLETINS = {
    "gdp": "economy/national-accounts/australian-national-accounts-national-income-expenditure-and-product",
    "inflation": "economy/price-indexes-and-inflation/consumer-price-index-australia",
    "jobs": "labour/employment-and-unemployment/labour-force-australia",
}


def abs_statistics(kind):
    url = ABS + ABS_BULLETINS[kind] + "/latest-release"
    text = document(url).get_text(" ", strip=True)
    released = re.search(r"\bReleased\s+(\d{1,2}/\d{1,2}/20\d{2})", text, re.I)
    timeframe = re.search(r"Reference period\s+(" + MONTH_NAME + r")\s+(?:quarter\s+)?(20\d{2})", text, re.I)
    next_release = re.search(r"Next Release\s+(\d{1,2}/\d{1,2}/20\d{2})", text, re.I)
    if kind == "gdp":
        match = re.search(r"The Australian economy\s+(rose|grew|fell|declined|contracted)\s+([\d.]+)%\s+in seasonally adjusted", text, re.I)
    elif kind == "inflation":
        match = re.search(r"(?:rose|increased|fell|decreased)\s+([\d.]+)%\s+(?:in|over)\s+the\s+12 months", text, re.I)
        if match:
            value = float(match[1]) * (-1 if text[match.start():].lower().startswith(("fell", "decreased")) else 1)
    else:
        match = re.search(r"the unemployment rate\s+[^.;]{0,70}?\b(?:to|at|was)\s+([\d.]+)%", text, re.I)
    if not (released and timeframe and match):
        raise ValueError("ABS release format is unavailable")
    day = datetime.strptime(released[1], "%d/%m/%Y").date().isoformat()
    upcoming = datetime.strptime(next_release[1], "%d/%m/%Y").date().isoformat() if next_release else None
    month = cal.MONTHS[timeframe[1].lower()]
    if kind == "gdp":
        period = f"{timeframe[2]} Q{(month - 1) // 3 + 1}"
        value = float(match[2]) * (-1 if match[1].lower() in ("fell", "declined", "contracted") else 1)
    else:
        period = f"{timeframe[2]}-{month:02d}"
        if kind == "jobs":
            value = float(match[1])
    return [stamped_release(period, value, "Published release", url, day, "11:30", "Australia/Sydney")], upcoming, None



# Official bulletin fallbacks for publisher endpoints that can be unavailable to the backend.
# The release card always labels these as saved and retains the original publication date.
SAVED_RELEASES = {
    ("CAN", "gdp"): ("2026 Q3", "2026-11-30", 0.5, STATCAN + "261130/dq261130a-eng.htm", "08:30", "America/Toronto", None),
    ("CAN", "inflation"): ("2026-11", "2026-12-14", 2.4, STATCAN + "261214/dq261214a-eng.htm", "08:30", "America/Toronto", None),
    ("CAN", "jobs"): ("2026-11", "2026-12-04", 6.4, STATCAN + "261204/dq261204a-eng.htm", "08:30", "America/Toronto", None),
    ("AUS", "gdp"): ("2026 Q3", "2026-12-02", 0.3, ABS + ABS_BULLETINS["gdp"] + "/sep-2026", "11:30", "Australia/Sydney", "2027-03-03"),
    ("AUS", "inflation"): ("2026-10", "2026-11-25", 4.9, ABS + ABS_BULLETINS["inflation"] + "/oct-2026", "11:30", "Australia/Sydney", "2027-01-06"),
    ("AUS", "jobs"): ("2026-11", "2026-12-17", 4.8, ABS + ABS_BULLETINS["jobs"] + "/nov-2026", "11:30", "Australia/Sydney", "2027-01-21"),
    ("NZL", "gdp"): ("2026 Q3", "2026-12-17", 0.3, "https://www.stats.govt.nz/information-releases/gross-domestic-product-september-2026-quarter/", "10:45", "Pacific/Auckland", "2027-03-18"),
    ("NZL", "inflation"): ("2026 Q3", "2026-10-22", 3.7, "https://www.stats.govt.nz/information-releases/consumers-price-index-september-2026-quarter/", "10:45", "Pacific/Auckland", "2027-01-27"),
    ("NZL", "jobs"): ("2026 Q3", "2026-11-04", 5.7, "https://www.stats.govt.nz/information-releases/labour-market-statistics-september-2026-quarter/", "10:45", "Pacific/Auckland", "2027-02-03"),
    ("ARE", "rates"): ("2026-12-09", "2026-12-09", 4.15, "https://centralbank.ae/en/news-and-publications/news-and-insights/press-release/cbuae-raises-the-base-rate-by-25-basis-points-2/", None, None, None),
    ("MYS", "jobs"): ("2026-10", "2026-12-11", 3.0, "https://www.dosm.gov.my/portal-main/release-content/labour-force-statistics-oct2026", None, None, "2027-01-11"),
}


def saved_release(code, kind):
    period, day, value, url, clock, zone, upcoming = SAVED_RELEASES[code, kind]
    event = stamped_release(period, value, "Saved official release", url, day, clock, zone)
    metadata = {"ARE": "Central Bank of the UAE", "MYS": "Department of Statistics Malaysia"}
    if code in metadata:
        event["publisher"] = metadata[code]
    if code == "ARE":
        event["announced_move_bp"] = 25
    return [event], upcoming, None


def with_saved_release(code, kind, reader):
    try:
        result = reader(kind)
    except SOURCE_ERRORS:
        return saved_release(code, kind)
    return result if result[0] else saved_release(code, kind)
