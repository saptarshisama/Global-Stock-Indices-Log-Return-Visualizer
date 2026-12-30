"""Read dated country figures from Eurostat's published comparison tables."""
from datetime import date, datetime
import re
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

from macro_calendars import MONTHS, EURO_CAL, scheduled
from macro_sources import ATOM, EURO_ATOM, download, number, official_link, release, plain_text
from macro_world import SOURCE_ERRORS, normalized_period


COMPARISON_COUNTRIES = frozenset("AUT BEL DEU ESP FIN FRA GRC ITA NLD PRT DNK POL SWE NOR CHE".split())
TABLES = {
    "gdp": ("growth rates of gdp in volume", "compared with the previous quarter"),
    "inflation": ("inflation rates (%) measured by the hicp", "annual rate"),
    "jobs": ("seasonally adjusted unemployment, totals", "rates (%)"),
}
JOBS_ARCHIVE_URL = "https://ec.europa.eu/eurostat/en/web/products-euro-indicators/w/3-02122026-ap"
JOBS_ARCHIVE = {
    "Eurozone": 6.6, "Austria": 6.6, "Belgium": 6.6, "Denmark": 6.6, "Finland": 10.5,
    "France": 8.3, "Germany": 4.1, "Greece": 7.7, "Italy": 6.5, "Netherlands": 4.0,
    "Norway": 4.7, "Poland": 3.6, "Portugal": 5.7, "Spain": 10.3, "Sweden": 8.6,
}
HEADLINES = {
    "gdp": r"^GDP (?:up|down|stable|unchanged)",
    "inflation": r"^Annual inflation\b",
    "jobs": r"^Euro area unemployment\b",
}


def table_period(text):
    clean = " ".join(text.replace("-", " ").split())
    if re.fullmatch(r"20\d{2}Q[1-4]", clean):
        return normalized_period(clean)
    match = re.fullmatch(r"([a-z]+)\.?\s+(?:20)?(\d\d)", clean, re.I)
    if match:
        month_name = match[1].lower()
        month = MONTHS.get("sep" if month_name == "sept" else month_name)
        if month:
            return f"20{match[2]}-{month:02d}"
    return None


def cell_number(text):
    value = re.fullmatch(r"([-−+]?\d+(?:\.\d+)?)\s*(?:[ep])?", text)
    return number(value[1]) if value else None


def comparison_table(page, kind, expected_period):
    """Use the final column of the correct measure, never an adjacent year-over-year or headcount column."""
    caption, measure = TABLES[kind]
    for table in page.select("table"):
        rows = [row.find_all(["td", "th"], recursive=False) for row in table.select("tr")]
        if len(rows) < 4 or not rows[0] or caption not in rows[0][0].get_text(" ", strip=True).lower():
            continue
        column = 0
        for group in rows[1]:
            width = int(group.get("colspan", 1))
            if measure in group.get_text(" ", strip=True).lower():
                column += width - 1
                break
            column += width
        else:
            continue
        headers = rows[2]
        # The leading label is absent when its header spans two rows.
        label_in_header = bool(headers and table_period(headers[0].get_text(" ", strip=True)) is None)
        period_column = column if label_in_header else column - 1
        if not 0 <= period_column < len(headers):
            continue
        period = table_period(headers[period_column].get_text(" ", strip=True))
        if not period or (expected_period and expected_period != period):
            continue
        values = {}
        for row in rows[3:]:
            if len(row) <= column:
                continue
            country = re.sub(r"\s*\*+$", "", row[0].get_text(" ", strip=True))
            value = cell_number(row[column].get_text(" ", strip=True))
            if value is not None:
                previous = cell_number(row[column - 1].get_text(" ", strip=True)) if column > 1 else None
                values[country] = (value, previous)
        if values:
            return period, values
    return None, {}


def reference_period(summary, kind):
    if kind == "gdp":
        match = re.search(r"\b(first|second|third|fourth) quarter of (20\d{2})\b", summary, re.I)
        if match:
            return f"{match[2]} Q{('first', 'second', 'third', 'fourth').index(match[1].lower()) + 1}"
    else:
        match = re.search(r"\b([A-Z][a-z]+) (20\d{2})\b", summary)
        if match and (month := MONTHS.get(match[1].lower())):
            return f"{match[2]}-{month:02d}"
    return None


def feed_entries():
    feed = ET.fromstring(download(EURO_ATOM))
    return [entry for entry in feed.findall(ATOM + "entry")]


def comparison_releases(kind, entries):
    editions = []
    for entry in entries:
        title = entry.findtext(ATOM + "title", "")
        if not re.search(HEADLINES[kind], title, re.I):
            continue
        try:
            url = official_link(EURO_ATOM, entry.find(ATOM + "link").attrib["href"])
            stamp = datetime.fromisoformat(entry.findtext(ATOM + "published").replace("Z", "+00:00"))
            page = BeautifulSoup(download(url), "html.parser")
            period, countries = comparison_table(page, kind, reference_period(
                plain_text(entry.findtext(ATOM + "summary", "")), kind))
            next_label = next((line for line in page.stripped_strings if line.startswith("Next release:")), "")
            match = re.search(r"(\d{1,2}) ([A-Z][a-z]+) (20\d{2})", next_label)
            next_event = None
            if match and (month := MONTHS.get(match[2].lower())):
                day = date(int(match[3]), month, int(match[1])).isoformat()
                next_event = {**scheduled(day, EURO_CAL), "schedule_label": "Eurostat comparison"}
        except SOURCE_ERRORS + (AttributeError,):
            continue
        if period and countries:
            editions.append((period, stamp, url, countries, next_event))
        if len(editions) == 2:
            break
    return editions


def records_for_country(kind, country, editions):
    results, next_event = [], None
    for period, stamp, url, countries, upcoming in editions:
        if country not in countries:
            continue
        value, previous = countries[country]
        item = release(period, value, "Eurostat country comparison", url, stamp.date().isoformat(),
                       stamp.isoformat(), previous)
        item.update(publisher="Eurostat", basis={
            "gdp": "Real GDP · quarter over quarter",
            "inflation": "Headline HICP · year over year",
            "jobs": "Unemployment rate · Eurostat harmonized series",
        }[kind])
        results.append(item)
        if not next_event and upcoming:
            next_event = upcoming
    return results, next_event


def saved_jobs_comparison(country):
    """Preserve the dated October figure if Eurostat throttles its live feed."""
    if country not in JOBS_ARCHIVE or date.today().isoformat() < "2026-12-02":
        return [], None
    event = release("2026-10", JOBS_ARCHIVE[country], "Saved Eurostat country comparison",
                    JOBS_ARCHIVE_URL, "2026-12-02")
    event.update(publisher="Eurostat", basis="Unemployment rate · Eurostat harmonized series")
    next_event = {**scheduled("2027-01-07", EURO_CAL, saved=True), "schedule_label": "Eurostat comparison"}
    return [event], next_event
