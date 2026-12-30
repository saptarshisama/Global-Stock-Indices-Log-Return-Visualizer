"""Shared official datasets and market benchmarks for the expanded release watch."""
import csv
from datetime import date, time, timedelta
from functools import lru_cache
from http.client import HTTPException
from io import BytesIO, StringIO, TextIOWrapper
from threading import Lock
from time import monotonic
from urllib.parse import urlencode
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile
import json
import re

from index_comparison import INDICES
from market_countries import COUNTRY_BENCHMARKS
from macro_sources import download, number, release

SOURCE_ERRORS = (OSError, HTTPException, ValueError, KeyError, TypeError, BadZipFile)
GROUPS = {"namer": "North America", "latam": "Latin America", "emea": "EMEA", "apac": "Asia Pacific"}
EURO_CODES = dict(zip("AUT BEL DEU ESP FIN FRA GRC ITA NLD PRT".split(),
                      "AT BE DE ES FI FR EL IT NL PT".split()))
EURO_MEMBERS = frozenset(EURO_CODES)
EURO_CODES.update({"CHE": "CH", "DNK": "DK", "NOR": "NO", "POL": "PL", "SWE": "SE"})
# Local time of the regular cash equity close. Fund proxies use their actual US listing hours.
CLOCKS = {
    "CAN": ("America/Toronto", 16, 0), "BRA": ("America/Sao_Paulo", 17, 0),
    "MEX": ("America/Mexico_City", 15, 0), "DEU": ("Europe/Berlin", 17, 30),
    "GBR": ("Europe/London", 16, 30), "FRA": ("Europe/Paris", 17, 30),
    "CHE": ("Europe/Zurich", 17, 30), "ESP": ("Europe/Madrid", 17, 30),
    "ITA": ("Europe/Rome", 17, 30), "NLD": ("Europe/Amsterdam", 17, 30),
    "BEL": ("Europe/Brussels", 17, 30), "SWE": ("Europe/Stockholm", 17, 30),
    "DNK": ("Europe/Copenhagen", 17, 0), "FIN": ("Europe/Helsinki", 18, 30),
    "AUT": ("Europe/Vienna", 17, 30), "PRT": ("Europe/Lisbon", 16, 30),
    "GRC": ("Europe/Athens", 17, 20), "TUR": ("Europe/Istanbul", 18, 10),
    "ISR": ("Asia/Jerusalem", 17, 25), "ZAF": ("Africa/Johannesburg", 17, 0),
    "NOR": ("Europe/Oslo", 16, 25), "POL": ("Europe/Warsaw", 17, 0),
    "SAU": ("Asia/Riyadh", 15, 0), "ARE": ("Asia/Dubai", 15, 0),
    "JPN": ("Asia/Tokyo", 15, 30), "CHN": ("Asia/Shanghai", 15, 0),
    "HKG": ("Asia/Hong_Kong", 16, 10), "IND": ("Asia/Kolkata", 15, 30),
    "KOR": ("Asia/Seoul", 15, 30), "SGP": ("Asia/Singapore", 17, 0),
    "IDN": ("Asia/Jakarta", 16, 0), "MYS": ("Asia/Kuala_Lumpur", 17, 0),
    "AUS": ("Australia/Sydney", 16, 10), "NZL": ("Pacific/Auckland", 16, 45),
    "THA": ("Asia/Bangkok", 16, 40), "PHL": ("Asia/Manila", 15, 0),
    "VNM": ("Asia/Ho_Chi_Minh", 14, 45), "CHL": ("America/Santiago", 16, 0),
    "COL": ("America/Bogota", 15, 0), "PER": ("America/Lima", 15, 0),
    "ARG": ("America/Argentina/Buenos_Aires", 17, 0),
}
PROXIES = {
    "POL": ("EPOL", "iShares MSCI Poland ETF"), "SAU": ("KSA", "iShares MSCI Saudi Arabia ETF"),
    "ARE": ("UAE", "iShares MSCI UAE ETF"), "THA": ("THD", "iShares MSCI Thailand ETF"),
    "PHL": ("EPHE", "iShares MSCI Philippines ETF"), "VNM": ("VNM", "VanEck Vietnam ETF"),
    "CHL": ("ECH", "iShares MSCI Chile ETF"), "PER": ("EPU", "iShares MSCI Peru ETF"),
    "ARG": ("ARGT", "Global X MSCI Argentina ETF"),
}
FX_CODES = dict(zip(
    "CAN BRA MEX GBR CHE SWE DNK TUR ISR ZAF NOR POL SAU ARE JPN CHN HKG IND KOR SGP IDN MYS AUS NZL THA PHL VNM CHL COL PER ARG".split(),
    "CAD BRL MXN GBP CHF SEK DKK TRY ILS ZAR NOK PLN SAR AED JPY CNY HKD INR KRW SGD IDR MYR AUD NZD THB PHP VND CLP COP PEN ARS".split(),
))


def regional_markets():
    markets = {}
    for code, name, group, benchmark in COUNTRY_BENCHMARKS:
        if code not in CLOCKS:
            continue
        zone, hour, minute = CLOCKS[code]
        ticker, _, currency, _ = INDICES.get(benchmark, (None, "", "", 0))
        config = {"name": name, "group": GROUPS[group], "code": code,
                  "market": benchmark.split(" (")[0], "ticker": ticker, "currency": currency,
                  "zone": zone, "close": time(hour, minute), "fx": FX_CODES.get(code, "EUR")}
        if code in PROXIES:
            proxy, label = PROXIES[code]
            config.update(ticker=proxy, market=label + " (proxy)", currency="USD",
                          market_zone="America/New_York", close=time(16))
        markets[code.lower()] = config
    return markets


OECD_API = "https://sdmx.oecd.org/public/rest/data/"
OECD_DOC = "https://data-explorer.oecd.org/"
EURO_API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
BIS_PORTAL = "https://data.bis.org/topics/CBPOL"
BIS_ZIP = "https://data.bis.org/static/bulk/WS_CBPOL_csv_col.zip"
BIS_CPI = "https://data.bis.org/static/bulk/WS_LONG_CPI_csv_flat.zip"
WORLD_BANK_GEM = "https://datacatalog.worldbank.org/search/dataset/0037798/global-economic-monitor"
ILO = "https://rplumber.ilo.org/data/indicator/"
POLICY_LOCK = Lock()
# BIS uses two-letter codes and provides a daily rate only when the policy framework has one.
BIS_CODES = dict(zip(
    "CAN BRA MEX GBR CHE SWE DNK TUR ISR ZAF NOR POL SAU ARE JPN CHN HKG IND KOR SGP IDN MYS AUS NZL THA PHL VNM CHL COL PER ARG".split(),
    "CA BR MX GB CH SE DK TR IL ZA NO PL SA AE JP CN HK IN KR SG ID MY AU NZ TH PH VN CL CO PE AR".split(),
))


def normalized_period(period):
    return re.sub(r"^(\d{4})-?([MQ])", lambda match: match[1] + (
        " Q" if match[2] == "Q" else "-"), period)


def series_from_calendar(points, entries, url, publisher):
    """Only attach a market window when the publisher ties a date to the same observation."""
    if not points:
        return [], None, None
    ordered = sorted(points.items(), reverse=True)
    records = []
    for (period, value), older in zip(ordered, [*ordered[1:], (None, None)]):
        matching = [e for e in entries if e.get("period") == period and not e.get("date_basis") and e["date"] <= date.today().isoformat()]
        if not matching:
            continue
        event = max(matching, key=lambda e: e["date"])
        rec = release(period, value, "Latest official series", url, event["date"], event["scheduled_at"], older[1])
        rec.update(publisher=publisher, time_basis="scheduled", series_current=True)
        records.append(rec)
    period, value = ordered[0]
    return records[:3], None, {"period": period, "value": value, "url": url}


@lru_cache(maxsize=12)
def oecd_rows(kind, window):
    codes = "+".join(code for code in CLOCKS if code not in EURO_MEMBERS)
    if kind == "gdp":
        flow = "OECD.SDD.NAD,DSD_NAMAIN1@DF_QNA_EXPENDITURE_GROWTH_G20,"
        key = f"Q..{codes}.S1.S1.B1GQ._Z._Z._Z.PC.L.G1.T0102"
    elif kind == "inflation":
        flow = "OECD.SDD.TPS,DSD_G20_PRICES@DF_G20_PRICES,"
        key = f"{codes}.M.N.CPI.PA._T.N.GY"
    else:
        flow = "OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M,"
        key = f"{codes}.UNE_LF_M.PT_LF_SUB._Z.Y._T.Y_GE15._Z.M"
    csv_url = OECD_API + flow + "/" + key + "?lastNObservations=5&format=csvfilewithlabels"
    try:
        data = download(csv_url, headers={"Accept": "text/csv"})
    except SOURCE_ERRORS:
        # One cache window for the shared endpoint, including quota or network failures.
        return {}
    output = {}
    for row in csv.DictReader(StringIO(data)):
        period, value, code = row.get("TIME_PERIOD"), number(row.get("OBS_VALUE")), row.get("REF_AREA")
        if code and period and value is not None:
            output.setdefault(code, {})[normalized_period(period)] = round(value, 2)
    return output


def oecd_series(code, kind):
    return oecd_rows(kind, int(monotonic() // 900)).get(code, {})


def euro_country_series(code, kind):
    dataset, filters = {
        "gdp": ("namq_10_gdp", {"na_item": "B1GQ", "unit": "CLV_PCH_PRE", "s_adj": "SCA"}),
        "inflation": ("prc_hicp_minr", {"coicop18": "TOTAL", "unit": "RCH_A"}),
        "jobs": ("une_rt_m", {"sex": "T", "age": "TOTAL", "s_adj": "SA", "unit": "PC_ACT"}),
    }[kind]
    query = urlencode({"geo": EURO_CODES[code],
                       "lastTimePeriod": 5, **filters})
    content = json.loads(download(EURO_API + dataset + "?" + query))
    index = content["dimension"]["time"]["category"]["index"]
    return {normalized_period(period): value for period, i in index.items()
            if (value := number(content.get("value", {}).get(str(i)))) is not None}, dataset


def archive_bytes(url):
    with urlopen(url, timeout=12) as response:
        content = response.read(12_000_001)
    if len(content) > 12_000_000:
        raise ValueError("BIS archive exceeded the download limit")
    return content


@lru_cache(maxsize=2)
def bis_rates(cache_window):
    cutoff = (date.today() - timedelta(days=730)).isoformat()
    names = set(BIS_CODES.values())
    collected = {}
    with ZipFile(BytesIO(archive_bytes(BIS_ZIP))) as zipped:
        member = zipped.getinfo("WS_CBPOL_csv_col.csv")
        if member.file_size > 20_000_000:
            raise ValueError("BIS policy archive exceeded the extracted size limit")
        with TextIOWrapper(zipped.open(member), encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream):
                code = row["REF_AREA"]
                if row["FREQ"] != "D" or code not in names:
                    continue
                points = {day: value for day, item in row.items() if day and len(day) == 10 and day >= cutoff
                          and (value := number(item)) is not None}
                if points:
                    collected[code] = {"points": points, "publisher": row["SOURCE_REF"]}
    return collected


@lru_cache(maxsize=2)
def bis_cpi(cache_window):
    cutoff = (date.today() - timedelta(days=650)).strftime("%Y-%m")
    collected = {}
    with ZipFile(BytesIO(archive_bytes(BIS_CPI))) as zipped:
        member = zipped.getinfo("WS_LONG_CPI_csv_flat.csv")
        if member.file_size > 70_000_000:
            raise ValueError("BIS CPI archive exceeded the extracted size limit")
        with TextIOWrapper(zipped.open(member), encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream):
                day, unit = row["TIME_PERIOD:Time period or range"], row["UNIT_MEASURE:Unit of measure"]
                if not (day >= cutoff and row["FREQ:Frequency"].startswith("M:") and "Index" in unit):
                    continue
                code = row["REF_AREA:Reference area"].split(":", 1)[0]
                value = number(row["OBS_VALUE:Observation Value"])
                if value is not None:
                    collected.setdefault(code, {}).setdefault(unit, {})[day] = value
    return collected


def prices_bis(code):
    from macro_calendars import shift_month

    series = bis_cpi(int(monotonic() // 3600)).get(BIS_CODES.get(code), {})
    prices = max(series.values(), key=lambda p: (max(p, default=""), len(p)), default={})
    return {period: round((value / prior - 1) * 100, 2) for period, value in prices.items()
            if (prior := prices.get(shift_month(period, -12))) and prior > 0}


def gem_series(code, kind):
    indicator, frequency = {"gdp": ("NYGDPMKTPSAKN", "Q"), "inflation": ("CPTOTNSXN", "M"),
                            "jobs": ("UNEMPSA_", "M")}[kind]
    year = date.today().year
    suffix = "1" if frequency == "Q" else "01"
    query = urlencode({"source": 15, "format": "json", "per_page": 60,
                       "date": f"{year - 2}{frequency}{suffix}:{year}{frequency}{'4' if frequency == 'Q' else '12'}"})
    endpoint = f"https://api.worldbank.org/v2/country/{code}/indicator/{indicator}?{query}"
    data = json.loads(download(endpoint))
    if len(data) < 2 or not data[1]:
        return {}
    points = {normalized_period(row["date"]): value for row in data[1]
              if (value := number(row["value"])) is not None}
    if kind == "jobs":
        return points
    if kind == "inflation":
        from macro_calendars import shift_month

        return {period: round((value / prior - 1) * 100, 2) for period, value in points.items()
                if (prior := points.get(shift_month(period, -12))) and prior > 0}
    results = {}
    for period, value in points.items():
        previous = (str(int(period[:4]) - 1) + " Q4") if period[-1] == "1" else period[:-1] + str(int(period[-1]) - 1)
        if (baseline := points.get(previous)) and baseline > 0:
            results[period] = round((value / baseline - 1) * 100, 2)
    return results


@lru_cache(maxsize=4)
def ilo_reports(frequency, cache_window):
    # Nationally reported actual survey observations. Do not use ILO modelled estimates.
    query = urlencode({"id": "UNE_DEAP_SEX_AGE_RT_" + frequency, "timefrom": date.today().year - 1,
                       "sex": "SEX_T", "classif1": "AGE_YTHADULT_YGE15", "type": "code"})
    groups = {}
    for row in csv.DictReader(StringIO(download(ILO + "?" + query))):
        value = number(row.get("obs_value"))
        if value is None or not row.get("ref_area") or row.get("obs_status") == "M":
            continue
        freq = groups.setdefault(row["ref_area"], {})
        freq.setdefault(row["source"], {})[normalized_period(row["time"])] = value
    return groups


def labour_ilo(code, entries):
    recent = int(monotonic() // 3600)
    choices = []
    for frequency in ("M", "Q"):
        try:
            groups = ilo_reports(frequency, recent).get(code, {})
        except SOURCE_ERRORS:
            continue
        for series in groups.values():
            if series:
                matches = len(set(series).intersection(e.get("period") for e in entries))
                choices.append((matches, frequency == "M", max(series), len(series), series))
    return max(choices, key=lambda choice: choice[:-1])[-1] if choices else {}


def bis_policy(code, entries):
    country = BIS_CODES.get(code)
    with POLICY_LOCK:
        data = bis_rates(int(monotonic() // 3600)).get(country)
    if not data:
        return [], None, None
    points = data["points"]
    rates = sorted(points.items())
    stage = "Policy rate changed"
    records = []
    for (day, previous), (effective, value) in zip(rates, rates[1:]):
        if previous == value:
            continue
        # A BIS effective date is not necessarily the announcement date. Use an official meeting
        # date if it directly precedes the adjustment, otherwise display the effective date.
        matching = [e for e in entries if 0 <= (date.fromisoformat(effective) -
                    date.fromisoformat(e["date"])).days <= 3]
        event = max(matching, key=lambda e: e["date"], default=None)
        published = event["date"] if event else effective
        rec = release(published, value, "Policy decision" if event else stage, BIS_PORTAL,
                      published, event["scheduled_at"] if event else None)
        rec.update(publisher=data["publisher"] + " via BIS", announced_move_bp=round((value - previous) * 100, 2),
                   window_basis=None if event else "effective", time_basis="scheduled")
        records.append(rec)
    last, value = rates[-1]
    # The official meeting calendar also makes unchanged rates observable. A post-meeting
    # reading is required so a scheduled future meeting never appears as a decision.
    recorded_days = {entry["date"] for entry in records}
    for event in entries:
        day = event["date"]
        following = (date.fromisoformat(day) + timedelta(days=3)).isoformat()
        if day in recorded_days or day >= last:
            continue
        before = [level for stamp, level in rates if stamp < day]
        after = [level for stamp, level in rates if day < stamp <= following]
        if not before or not after or before[-1] != after[0]:
            continue
        rec = release(day, after[0], "Scheduled meeting · policy rate held", event["calendar"],
                      day, event["scheduled_at"])
        rec.update(publisher=data["publisher"] + " via BIS", announced_move_bp=0, time_basis="scheduled")
        records.append(rec)
    latest = {"period": last, "value": value, "url": BIS_PORTAL}
    return sorted(records, key=lambda entry: entry["date"], reverse=True)[:3], None, latest
