"""Normalize public GDP releases and official daily observations."""
import csv
from datetime import datetime
from email.utils import parsedate_to_datetime
from html import unescape
from io import StringIO
import json
from math import isfinite
import re
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET


BEA_RSS = "https://apps.bea.gov/rss/rss.xml"
TAIWAN_NEWS = "https://eng.dgbas.gov.tw/News.aspx?_CSN=894&n=4438&sms=10854"
TAIWAN_GDP = "https://ws.dgbas.gov.tw/001/Upload/461/relfile/11525/230514/na8101a1q.xml"
EURO_GDP = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/namq_10_gdp"
EURO_NEWS = "https://ec.europa.eu/eurostat/news/euro-indicators"
EURO_PORTLET = "estatsearchportlet_WAR_estatsearchportlet_INSTANCE_OaTpFrwlabNK"
EURO_ATOM = EURO_NEWS + "?" + urlencode({
    "p_p_id": EURO_PORTLET, "p_p_lifecycle": 2, "p_p_state": "normal",
    "p_p_mode": "view", "p_p_resource_id": "atom", "p_p_cacheability": "cacheLevelPage",
    f"_{EURO_PORTLET}_collection": "CAT_PREREL", f"_{EURO_PORTLET}_pageNumber": 1,
    f"_{EURO_PORTLET}_pageSize": 35, f"_{EURO_PORTLET}_sort": "lastUpdateDate",
})
TREASURY = "https://home.treasury.gov/treasury-daily-interest-rate-xml-feed"
ECB = "https://data.ecb.europa.eu/data/datasets/EXR/EXR.D.USD.EUR.SP00.A"
ECB_CURVE = "https://www.ecb.europa.eu/stats/financial_markets_and_interest_rates/euro_area_yield_curves/html/index.en.html"
CBC = "https://www.cbc.gov.tw/en/lp-700-2-1-60.html"
TWSE = "https://www.twse.com.tw/en/trading/historical/fmtqik.html"
ATOM = "{http://www.w3.org/2005/Atom}"
MS_DATA = "{http://schemas.microsoft.com/ado/2007/08/dataservices}"


def download(url, *, headers=None, encoding=None):
    if headers is None:
        headers = {"User-Agent": "MarketReturnsDashboard/1.0"}
    request = Request(url, headers=headers)
    with urlopen(request, timeout=7) as response:
        content = response.read(2_000_001)
        if len(content) > 2_000_000:
            raise ValueError("Unexpected upstream response size")
        return content.decode(encoding or response.headers.get_content_charset() or "utf-8-sig")


def plain_text(markup):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", markup)).split())


def number(value):
    try:
        result = float(str(value).replace(",", "").replace("−", "-"))
    except ValueError:
        return None
    return result if isfinite(result) else None


def quarter(text):
    numeric = re.search(r"\b(20\d{2})-?Q([1-4])\b", text, re.I)
    if numeric:
        return f"{numeric[1]} Q{numeric[2]}"
    written = re.search(
        r"\b(first|second|third|fourth|[1-4](?:st|nd|rd|th)) quarter(?: of| and year)?[,\s]+(20\d{2})",
        text, re.I,
    )
    if written:
        part = written[1].lower()
        digit = {"first": "1", "second": "2", "third": "3", "fourth": "4"}.get(part, part[0])
        return f"{written[2]} Q{digit}"
    return None


def estimate(text):
    match = re.search(r"\b(preliminary flash|flash|advance|preliminary|second|third|updated|regular) estimate\b", text, re.I)
    return (match[0].capitalize() if match else "Estimate")


def official_link(base, link):
    if link.startswith(("www.", "eng.")):
        link = "https://" + link
    link = urljoin(base, link)
    if urlsplit(link).scheme != "https" or urlsplit(link).hostname != urlsplit(base).hostname:
        raise ValueError("Unexpected publisher link")
    return link


def release(period, value, stage, url, day, timestamp=None, previous=None):
    return {
        "period": period, "value": value, "stage": stage, "url": url,
        "date": day, "published_at": timestamp, "previous_quarter": previous,
    }


def bea_actual(text):
    actual = re.search(
        r"\breal gross domestic product \(GDP\)\s+(increased|decreased|rose|fell|declined)\s+"
        r"(?:at an annual rate of\s+|by\s+)?([0-9]+(?:\.[0-9]+)?)\s*(?:percent|%)",
        text, re.I,
    )
    if not actual:
        unchanged = re.search(r"\breal gross domestic product \(GDP\)\s+(?:was unchanged|held steady)", text, re.I)
        return 0.0 if unchanged else None
    sign = -1 if actual[1].lower() in ("decreased", "fell", "declined") else 1
    return sign * float(actual[2])


def next_date(text):
    match = re.search(r"\bnext release\s*:\s*([A-Za-z]+ \d{1,2}, \d{4})", text, re.I)
    if match:
        return datetime.strptime(match[1], "%B %d, %Y").date().isoformat()
    return None


def us_releases():
    entries = ET.fromstring(download(BEA_RSS)).findall("./channel/item")
    results, upcoming = [], None
    for entry in entries:
        title = entry.findtext("title", "")
        period = quarter(title)
        if not period or not re.match(r"(GDP|Gross Domestic Product)[ ,(]", title) or estimate(title) == "Estimate":
            continue
        url = official_link("https://www.bea.gov/", entry.findtext("link", ""))
        stamp = parsedate_to_datetime(entry.findtext("pubDate", ""))
        description = plain_text(entry.findtext("description", ""))
        value = bea_actual(description)
        # The original release supplies text and the next scheduled date if the feed summary is blank.
        if not results or value is None:
            article = plain_text(download(url))
            upcoming = upcoming or next_date(article)
            if value is None:
                value = bea_actual(article)
            if not description:
                description = article
        if value is None:
            continue
        previous = re.search(r"\breal GDP (increased|decreased) ([-\d.]+) percent", description, re.I)
        previous = ((-1 if previous[1].lower() == "decreased" else 1) * float(previous[2])) if previous else None
        results.append(release(period, value, estimate(title), url, stamp.date().isoformat(),
                               stamp.isoformat() if stamp.utcoffset() is not None else None, previous))
        if len(results) == 3:
            break
    if not results:
        raise ValueError("No national GDP releases in the BEA feed")
    return results, upcoming, None


def euro_gdp_latest(payload):
    times = payload["dimension"]["time"]["category"]["index"]
    observations = [(period, number(payload["value"].get(str(index))))
                    for period, index in times.items()]
    usable = [(period, value) for period, value in observations if value is not None]
    current_period, value = max(usable)
    return {"period": quarter(current_period), "value": value, "updated_at": payload.get("updated"),
            "url": "https://ec.europa.eu/eurostat/databrowser/view/namq_10_gdp/default/table?lang=en"}


def euro_release_value(summary):
    growth = re.search(r"\b(increased|decreased|grew|fell|rose|declined) by ([\d.]+)% in the euro area\b", summary, re.I)
    if growth:
        direction = -1 if growth[1].lower() in ("decreased", "fell", "declined") else 1
        return direction * float(growth[2])
    stable = re.search(r"\b(?:stable|unchanged) in the euro area\b", summary, re.I)
    return 0.0 if stable else None


def euro_releases():
    results = []
    try:
        latest = euro_gdp_latest(json.loads(download(EURO_GDP + "?" + urlencode({
            "lang": "en", "freq": "Q", "unit": "CLV_PCH_PRE", "s_adj": "SCA",
            "na_item": "B1GQ", "geo": "EA21", "lastTimePeriod": 3,
        }))))
    except (OSError, ValueError, KeyError):
        latest = None
    feed = ET.fromstring(download(EURO_ATOM))
    for row in feed.findall(f"{ATOM}entry"):
        title = row.findtext(f"{ATOM}title", "")
        if not re.match(r"GDP (up|down|stable)", title, re.I):
            continue
        summary = plain_text(row.findtext(f"{ATOM}summary", ""))
        period = quarter(summary)
        if not period or "previous quarter" not in summary:
            continue
        value = euro_release_value(summary)
        if value is None:
            continue
        link = row.find(f"{ATOM}link")
        stamp = datetime.fromisoformat(row.findtext(f"{ATOM}published", "").replace("Z", "+00:00"))
        url = official_link(EURO_NEWS, link.attrib["href"])
        results.append(release(period, value, estimate(summary), url, stamp.date().isoformat(), stamp.isoformat()))
        if len(results) == 3:
            break
    if not results:
        raise ValueError("No euro-area GDP releases in the Eurostat feed")
    return results, None, latest


def taiwan_actual(text):
    summary = re.search(
        r"(?:real gross domestic product \(GDP\)|real GDP)\s+(grew|increased|decreased|fell|declined)"
        r"\s+by\s*([\d.]+)%\s+(?:(?:from|compared (?:with|to)) the same period of (?:the )?previous year"
        r"|on a year-on-year basis)",
        text, re.I,
    )
    if summary:
        direction = -1 if summary[1].lower() in ("decreased", "fell", "declined") else 1
        return direction * float(summary[2])
    return None


def taiwan_gdp_latest(xml):
    usable = []
    for row in ET.fromstring(xml).findall("Obs"):
        if row.findtext("Item") != "經濟成長率(%)" or row.findtext("TYPE") != "原始值":
            continue
        period = quarter(row.findtext("TIME_PERIOD", ""))
        value = number(row.findtext("Item_VALUE"))
        if period and value is not None:
            usable.append((period, value))
    current, value = max(usable)
    return {"period": current, "value": value, "url": "https://data.gov.tw/en/datasets/6799"}


def taiwan_releases():
    listing = download(TAIWAN_NEWS)
    results = []
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", listing, re.I | re.S):
        link = re.search(r'<a\s[^>]*href="([^"]+)"[^>]*>([^<]*GDP:\s*[^<]+)</a>', row, re.I)
        if not link:
            continue
        period = quarter(link[2])
        day = re.search(r"\b20\d{2}-\d\d-\d\d\b", plain_text(row))
        if not period or not day:
            continue
        url = official_link(TAIWAN_NEWS, unescape(link[1]))
        value = taiwan_actual(plain_text(download(url)))
        if value is not None:
            results.append(release(period, value, estimate(link[2]), url, day[0]))
        if len(results) == 3:
            break
    if not results:
        raise ValueError("No Taiwan GDP releases on the official DGBAS listing")
    try:
        latest = taiwan_gdp_latest(download(TAIWAN_GDP))
    except (OSError, ValueError, ET.ParseError):
        latest = None
    return results, None, latest


def treasury_points(month):
    query = urlencode({"data": "daily_treasury_yield_curve", "field_tdr_date_value_month": month})
    feed = ET.fromstring(download("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?" + query))
    points = {}
    for entry in feed.findall(f"{ATOM}entry"):
        day = entry.findtext(f".//{MS_DATA}NEW_DATE", "")[:10]
        two = number(entry.findtext(f".//{MS_DATA}BC_2YEAR", ""))
        ten = number(entry.findtext(f".//{MS_DATA}BC_10YEAR", ""))
        if day and two is not None and ten is not None:
            points[day] = (two, ten)
    return points


def ecb_series(flow, key, start=None, end=None):
    query = {"format": "csvdata"}
    if start and end:
        query.update(startPeriod=start.isoformat(), endPeriod=end.isoformat())
    else:
        query["lastNObservations"] = 10
    text = download(f"https://data-api.ecb.europa.eu/service/data/{flow}/{key}?" + urlencode(query))
    return {row["TIME_PERIOD"]: value for row in csv.DictReader(StringIO(text))
            if (value := number(row["OBS_VALUE"])) is not None}


def ecb_points(start=None, end=None):
    return {day: rate for day, rate in ecb_series("EXR", "D.USD.EUR.SP00.A", start, end).items() if rate > 0}


def ecb_yield(tenor, start=None, end=None):
    return ecb_series("YC", f"B.U2.EUR.4F.G_N_A.SV_C_YM.SR_{tenor}Y", start, end)


def cbc_points():
    rows = re.findall(
        r'data-th="Date">\s*<span>(\d{4}/\d\d/\d\d)</span>\s*</td>\s*'
        r'<td\s+data-th="NTD/USD">\s*<span>([\d.]+)</span>',
        download(CBC),
    )
    return {day.replace("/", "-"): float(value) for day, value in rows if float(value) > 0}


def twse_points(month):
    query = urlencode({"date": month + "01", "response": "json"})
    result = json.loads(download("https://www.twse.com.tw/rwd/en/afterTrading/FMTQIK?" + query))
    if result.get("stat") != "OK" or result.get("date", "")[:6] != month:
        return {}
    fields = result["fields"]
    day_column, index_column = fields.index("Date"), fields.index("TAIEX")
    return {row[day_column].replace("/", "-"): value for row in result["data"]
            if (value := number(row[index_column])) is not None and value > 0}
