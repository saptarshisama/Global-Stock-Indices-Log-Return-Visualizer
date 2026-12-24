"""Official sector histories from TWSE and NZX's public index pages."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from functools import lru_cache
from http.client import HTTPException
import json
from math import isfinite
import re
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen


TAIWAN = "TAIEX (Taiwan)"
NEW_ZEALAND = "NZX 50 (New Zealand)"
TWSE_SERIES = "https://www.twse.com.tw/en/indices/indices/series.html"
TWSE_WEIGHT_SOURCE = "https://www.twse.com.tw/downloads/zh/about/company/factbook/2026/1.03.html"
TWSE_WEIGHT_DATE = date(2025, 12, 31)
NZX_INDEXES = "https://www.nzx.com/markets/indices?isin=NZ50"
NZX_ATTRIBUTION = "https://www.spglobal.com/spdji/en/documents/performance-reports/dashboard-australia-new-zealand.pdf"

# Market-cap shares of TWSE-listed stocks, not official constituent weights.
# Use individual industries to avoid double-counting aggregate sub-indices.
TWSE_INDUSTRIES = (
    ("Semiconductors", "半導體類指數", 52.22),
    ("Finance and insurance", "金融保險類指數", 9.68),
    ("Electronic parts and components", "電子零組件類指數", 7.60),
    ("Computers and peripherals", "電腦及週邊設備類指數", 5.90),
    ("Other electronics", "其他電子類指數", 5.23),
    ("Communications and internet", "通信網路類指數", 3.05),
    ("Shipping and transportation", "航運類指數", 1.81),
    ("Electric machinery", "電機機械類指數", 1.46),
    ("Optoelectronics", "光電類指數", 1.33),
    ("Plastics", "塑膠類指數", 1.12),
    ("Biotechnology and health care", "生技醫療類指數", 1.03),
    ("Building materials and construction", "建材營造類指數", 0.98),
    ("Food", "食品類指數", 0.86),
    ("Other industries", "其他類指數", 0.86),
    ("Automobiles", "汽車類指數", 0.84),
    ("Iron and steel", "鋼鐵類指數", 0.79),
    ("Electronics distribution", "電子通路類指數", 0.66),
    ("Sports and leisure", "運動休閒類指數", 0.58),
    ("Oil, gas and electricity", "油電燃氣類指數", 0.57),
    ("Textiles", "紡織纖維類指數", 0.56),
    ("Chemicals", "化學類指數", 0.45),
    ("Trading and consumer goods", "貿易百貨類指數", 0.41),
    ("Cement", "水泥類指數", 0.39),
    ("Electrical and cable", "電器電纜類指數", 0.29),
    ("Green energy and environmental services", "綠能環保類指數", 0.29),
    ("Rubber", "橡膠類指數", 0.22),
    ("Household products", "居家生活類指數", 0.17),
    ("Tourism and hospitality", "觀光餐旅類指數", 0.15),
    ("Digital and cloud services", "數位雲端類指數", 0.14),
    ("Glass and ceramics", "玻璃陶瓷類指數", 0.12),
    ("Information services", "資訊服務類指數", 0.12),
    ("Paper and pulp", "造紙類指數", 0.12),
)

NZX_SECTORS = {
    "G10": "Energy", "G15": "Materials", "G20": "Industrials",
    "G25": "Consumer discretionary", "G30": "Consumer staples", "G35": "Health care",
    "G40": "Financials", "G45": "Information technology", "G50": "Communication services",
    "G55": "Utilities", "G60": "Real estate",
}

_pool = ThreadPoolExecutor(max_workers=4)


def _download(url):
    req = Request(url, headers={"User-Agent": "MarketReturnsDashboard/1.0"})
    with urlopen(req, timeout=8) as response:
        return response.read(2_000_001).decode("utf-8")


def _level(value):
    try:
        number = float(str(value).replace(",", ""))
        return number if isfinite(number) and number > 0 else None
    except (ValueError, TypeError):
        return None


def _return(first, last):
    return (last / first - 1) * 100 if first and last else None


def _parse_twse(payload):
    for table in payload.get("tables", []):
        if "價格指數(臺灣證券交易所)" in table.get("title", ""):
            return {row[0]: _level(row[1]) for row in table.get("data", []) if len(row) >= 2}
    return {}


def _twse_day(day):
    session = day.strftime("%Y%m%d")
    query = urlencode({"date": session, "type": "IND", "response": "json"})
    try:
        payload = json.loads(_download("https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?" + query))
        return _parse_twse(payload) if payload.get("date") == session else {}
    except (OSError, HTTPException, ValueError):
        return {}


def taiwan_report(start, end):
    first, last = _pool.map(_twse_day, (start, end))
    weighted = 0 <= (start - TWSE_WEIGHT_DATE).days <= 365
    rows = []
    for name, identifier, weight in TWSE_INDUSTRIES:
        change = _return(first.get(identifier), last.get(identifier))
        impact = weight * change / 100 if weighted and change is not None else None
        rows.append(dict(sector=name, proxy=None, weight=weight, change=change, impact=impact))
    total_weight = sum(weight for _, _, weight in TWSE_INDUSTRIES)
    priced_weight = sum(row["weight"] for row in rows if row["impact"] is not None)
    modeled = sum(row["impact"] for row in rows if row["impact"] is not None) if priced_weight else None
    index = "發行量加權股價指數"
    local = _return(first.get(index), last.get(index))
    return dict(
        name=TAIWAN, currency="TWD", start=start.isoformat(), end=end.isoformat(),
        source="Taiwan Stock Exchange price indices", source_url=TWSE_SERIES,
        weight_date=TWSE_WEIGHT_DATE.isoformat(), weighted=weighted, weight_basis="TWSE market cap",
        reference={"name": "TWSE year-end industry market capitalization", "url": TWSE_WEIGHT_SOURCE},
        variation="Price return", local=local, modeled=modeled, rows=rows,
        coverage=100 * priced_weight / total_weight if weighted else None,
        residual=local - modeled if local is not None and modeled is not None else None,
        methodology="TWSE publishes local price returns for individual industries. Estimated impacts "
        "use dated shares of all TWSE-listed stock market capitalization as proxy weights. The residual "
        "captures gaps and differences between the exchange weights and actual TAIEX weights.",
    )


def _parse_nzx(page):
    # The exchange embeds the same history displayed in its public index charts.
    script = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.DOTALL)
    if script:
        props = json.loads(script[1]).get("props", {}).get("pageProps", {})
        if "indicesHistoricalData" in props:
            return props["indicesHistoricalData"]
    marker = '"indicesHistoricalData":'
    decoder = json.JSONDecoder()
    for match in re.finditer(r"self\.__next_f\.push\((\[.*?\])\)</script>", page, re.DOTALL):
        if "indicesHistoricalData" not in match[1]:
            continue
        chunk = json.loads(match[1])
        if len(chunk) != 2 or not isinstance(chunk[1], str):
            continue
        content = chunk[1]
        position = content.find(marker)
        if position >= 0:
            history, _ = decoder.raw_decode(content[position + len(marker):].lstrip())
            return history
    raise ValueError("NZX historical index data is unavailable")


@lru_cache(maxsize=2)
def _nzx_history(cache_window):
    return _parse_nzx(_download(NZX_INDEXES))


def new_zealand_report(start, end):
    try:
        history = _nzx_history(int(monotonic() // 600))
    except (OSError, HTTPException, ValueError):
        history = {}

    def move(identifier):
        points = {datetime.fromtimestamp(row["time"], timezone.utc).date(): _level(row["value"])
                  for row in history.get(identifier, []) if row.get("id") == identifier}
        return _return(points.get(start), points.get(end))

    return dict(
        name=NEW_ZEALAND, currency="NZD", start=start.isoformat(), end=end.isoformat(),
        source="New Zealand Exchange index histories", source_url=NZX_INDEXES,
        reference={"name": "S&P DJI monthly NZX 50 sector attribution", "url": NZX_ATTRIBUTION},
        variation="Gross total return", local=move("NZ50"), weighted=False, weight_date=None,
        coverage=None, modeled=None, residual=None,
        rows=[dict(sector=name, proxy=None, weight=None, impact=None, change=move(identifier))
              for identifier, name in NZX_SECTORS.items()],
        methodology="The exchange publishes gross total returns for S&P/NZX All sector indices. "
        "These sectors include companies outside the NZX 50. The table compares their performance, "
        "and the index provider’s monthly report publishes separate NZX 50 attribution.",
    )
