"""On-demand sector estimates from dated benchmark allocations and local returns."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from math import isfinite
from threading import Lock
from time import monotonic

from flask import Blueprint, jsonify, request

from apac_sectors import NEW_ZEALAND, TAIWAN, new_zealand_report, taiwan_report
from index_comparison import _close_series

sectors_bp = Blueprint("sectors", __name__)
WEIGHT_DATE = date(2025, 12, 31)
# Weights in percentage points, as published to one decimal place.
BENCHMARKS = {
    "S&P 500 (USA)": (
        "^GSPC", "USD", "S&P Dow Jones Indices factsheet, p. 5",
        "https://topforeignstocks.com/wp-content/uploads/2026/01/SP-500-Factsheet-Dec-31-2025.pdf#page=5",
        [
            ("Information technology", 34.4, "XLK"), ("Financials", 13.4, "XLF"),
            ("Communication services", 10.6, "XLC"), ("Consumer discretionary", 10.4, "XLY"),
            ("Health care", 9.6, "XLV"), ("Industrials", 8.2, "XLI"),
            ("Consumer staples", 4.7, "XLP"), ("Energy", 2.8, "XLE"),
            ("Utilities", 2.3, "XLU"), ("Materials", 1.8, "XLB"), ("Real estate", 1.8, "XLRE"),
        ],
    ),
    "TSX Composite (Canada)": (
        "^GSPTSE", "CAD", "Finiki, archived S&P/TSX sector weights",
        "https://www.finiki.org/w/index.php?title=Template:Table_of_equity_weights_by_sector&oldid=26982",
        [
            ("Financials", 33.1, "^SPTTFS"), ("Materials", 18.1, "XMA.TO"),
            ("Energy", 14.8, "^SPTTEN"), ("Industrials", 10.5, "^GSPTTIN"),
            ("Information technology", 9.7, "XIT.TO"), ("Utilities", 3.4, "XUT.TO"),
            ("Consumer discretionary", 3.3, "^GSPTTCD"), ("Consumer staples", 3.3, "XST.TO"),
            ("Communication services", 2.0, "^GSPTTTS"), ("Real estate", 1.5, "XRE.TO"),
            ("Health care", 0.3, "^GSPTTHC"),
        ],
    ),
    "ASX 200 (Australia)": (
        "^AXJO", "AUD", "GO Markets, S&P/ASX 200 sector weights",
        "https://www.gomarkets.com/en-au/articles/what-is-the-asx-your-complete-guide-to-australias-2-trillion-stock-market",
        [
            ("Financials", 33.4, "^AXFJ"), ("Materials", 23.2, "^AXMJ"),
            ("Consumer discretionary", 7.4, "^AXDJ"), ("Industrials", 7.4, "^AXNJ"),
            ("Health care", 7.1, "^AXHJ"), ("Real estate", 6.7, "^AXPJ"),
            ("Communication services", 3.7, "^AXTJ"), ("Energy", 3.6, "^AXEJ"),
            ("Consumer staples", 3.4, "^AXSJ"), ("Information technology", 2.5, "^AXIJ"),
            ("Utilities", 1.4, "^AXUJ"),
        ],
    ),
}

# Keep historical reference compositions so early windows do not use future information.
EARLIER_WEIGHTS = {
    "S&P 500 (USA)": (
        date(2024, 12, 31), "Clearwater investment report, Q4 2024, p. 24",
        "https://edocuments.myclearwater.com/WebLink/edoc/807817/04142025.pdf?dbid=0&repo=Clearwater#page=24",
        {"Information technology": 32.5, "Financials": 13.6, "Consumer discretionary": 11.3,
         "Health care": 10.1, "Communication services": 9.4, "Industrials": 8.2,
         "Consumer staples": 5.5, "Energy": 3.2, "Utilities": 2.3, "Real estate": 2.1, "Materials": 1.9},
    ),
    "TSX Composite (Canada)": (
        date(2024, 12, 31), "Toronto Stock Exchange, Daily Trading Report",
        "https://www.tsx.com/files/trading/daily-trading-report/Daily_Trading_Report_2024-12-31.pdf",
        {"Energy": 17.14, "Materials": 11.43, "Industrials": 12.61, "Financials": 33.03,
         "Communication services": 2.36, "Consumer discretionary": 3.29, "Consumer staples": 3.95,
         "Real estate": 1.95, "Health care": .30, "Utilities": 3.81, "Information technology": 10.13},
    ),
    "ASX 200 (Australia)": (
        date(2024, 12, 31), "Yarra Australian Equities Fund, benchmark allocations, p. 3",
        "https://www.yarracm.com/wp-content/uploads/2025/01/Yarra-Australian-Equities-Fund-Dec-2024.pdf#page=3",
        {"Communication services": 3.70, "Consumer discretionary": 7.73, "Consumer staples": 3.76,
         "Energy": 3.98, "Financials": 33.71, "Health care": 9.76, "Industrials": 7.20,
         "Information technology": 3.24, "Materials": 18.72, "Real estate": 6.76, "Utilities": 1.43},
    ),
}

LATER_WEIGHTS = {
    "S&P 500 (USA)": (
        date(2026, 8, 31), "S&P Dow Jones Indices, U.S. Sector Dashboard, p. 3",
        "https://www.spglobal.com/spdji/en/documents/performance-reports/dashboard-us-sector-2026-08.pdf#page=3",
        {"Consumer discretionary": 9.2, "Consumer staples": 4.6, "Energy": 3.5, "Financials": 12.5,
         "Health care": 9.5, "Industrials": 8.5, "Materials": 1.8, "Real estate": 1.8,
         "Information technology": 36.8, "Communication services": 9.7, "Utilities": 2.0},
    ),
    "TSX Composite (Canada)": (
        date(2026, 11, 30), "Toronto Stock Exchange, Daily Trading Report",
        "https://www.tsx.com/files/trading/daily-trading-report/Daily_Trading_Report_2026-11-30.pdf",
        {"Energy": 16.33, "Financials": 34.59, "Utilities": 3.91, "Industrials": 10.89,
         "Consumer discretionary": 3.29, "Health care": 0.34, "Real estate": 1.29,
         "Communication services": 1.66, "Consumer staples": 3.30, "Information technology": 8.01,
         "Materials": 16.39},
    ),
    "ASX 200 (Australia)": (
        date(2026, 10, 12), "VanEck, FactSet and S&P, benchmark sector comparison",
        "https://www.vaneck.com.au/blog/australian-equity/mvw-party-mix/",
        {"Financials": 32.76, "Materials": 26.51, "Industrials": 6.76, "Real estate": 5.35,
         "Health care": 6.97, "Information technology": 2.11, "Consumer discretionary": 6.53,
         "Energy": 4.66, "Communication services": 3.14, "Consumer staples": 3.73, "Utilities": 1.47},
    ),
}

OFFICIAL_REPORTS = {TAIWAN: taiwan_report, NEW_ZEALAND: new_zealand_report}
SECTOR_COVERAGE = {
    **dict.fromkeys(BENCHMARKS, "Sector drivers"),
    TAIWAN: "Sector drivers",
    NEW_ZEALAND: "Sector returns",
}

_cache = OrderedDict()
_cache_lock = Lock()
_pool = ThreadPoolExecutor(max_workers=6)


def _move(symbol, start, end):
    close, _ = _close_series(symbol, start.isoformat(), (end + timedelta(days=1)).isoformat())
    if close is None or close.index[0].date() != start or close.index[-1].date() != end:
        return None
    first, last = float(close.iloc[0]), float(close.iloc[-1])
    if min(first, last) <= 0 or not all(map(isfinite, (first, last))):
        return None
    return (last / first - 1) * 100


def _sector_data(name, start, end):
    symbol, currency, source, url, sectors = BENCHMARKS[name]
    weight_date = WEIGHT_DATE
    if start < WEIGHT_DATE or start >= LATER_WEIGHTS[name][0]:
        weight_date, source, url, weights = (EARLIER_WEIGHTS[name] if start < WEIGHT_DATE
                                             else LATER_WEIGHTS[name])
        sectors = [(sector, weights[sector], proxy) for sector, _, proxy in sectors]
    symbols = [symbol] + [proxy for _, _, proxy in sectors if proxy]
    moves = dict(zip(symbols, _pool.map(lambda ticker: _move(ticker, start, end), symbols)))
    # Use only a previously known, reasonably recent reference composition.
    weighted = 0 <= (start - weight_date).days <= 365
    rows, covered, modeled = [], 0.0, 0.0
    for sector, weight, proxy in sectors:
        change = moves.get(proxy)
        impact = weight * change / 100 if weighted and change is not None else None
        if impact is not None:
            modeled += impact
        if change is not None:
            covered += weight
        rows.append(dict(sector=sector, weight=weight, proxy=proxy, change=change, impact=impact))
    local = moves[symbol]
    has_model = weighted and any(row["impact"] is not None for row in rows)
    # Published weights are rounded and may sum to 99.8 or 100.1. Coverage is
    # the fraction of that published basket for which we could price a return.
    total_weight = sum(weight for _, weight, _ in sectors)
    return dict(name=name, currency=currency, source=source, source_url=url, symbol=symbol,
                start=start.isoformat(), end=end.isoformat(), weight_date=weight_date.isoformat(),
                weighted=weighted, local=local, coverage=100 * covered / total_weight if weighted else None,
                modeled=modeled if has_model else None,
                residual=local - modeled if has_model and local is not None else None,
                rows=rows)


@sectors_bp.get("/api/sectors")
def sector_drivers():
    name = request.args.get("market", "")
    if name not in SECTOR_COVERAGE:
        return jsonify(error="Sector coverage is unavailable for this benchmark."), 404
    try:
        start = date.fromisoformat(request.args["start"])
        end = date.fromisoformat(request.args["end"])
        if not date(1900, 1, 1) <= start < end <= date.today():
            raise ValueError
    except (ValueError, KeyError):
        return jsonify(error="Select two different historical trading dates."), 400
    key = (name, start, end)
    with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > monotonic():
            _cache.move_to_end(key)
            return jsonify(cached[1])
    official = OFFICIAL_REPORTS.get(name)
    result = official(start, end) if official else _sector_data(name, start, end)
    priced = [row["change"] is not None for row in result["rows"] if official or row["proxy"]]
    complete = result["local"] is not None and all(
        priced)
    with _cache_lock:
        _cache[key] = (monotonic() + (900 if complete or (name == NEW_ZEALAND and any(priced)) else 60),
                       result)
        _cache.move_to_end(key)
        if len(_cache) > 64:
            _cache.popitem(last=False)
    return jsonify(result)
