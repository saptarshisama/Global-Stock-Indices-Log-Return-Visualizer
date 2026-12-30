"""Official release archives and published calendars for gaps in the live feeds."""
from datetime import date
import json
import re

from macro_calendars import scheduled
from macro_sources import download, number, release
from macro_world import normalized_period, series_from_calendar


NBS_CAL = "https://www.stats.gov.cn/english/PressRelease/ReleaseCalendar/202612/t20261229_1966201.html"
INEGI_GDP = "https://www.inegi.org.mx/programas/pib/2018/"
INEGI_JOBS = "https://www.inegi.org.mx/programas/enoe/15ymas/"
VIETNAM_CAL = "https://www.nso.gov.vn/wp-content/uploads/2026/12/QD-802_Ban-hanh-Lich-PBTTTK-2027-CTK.pdf"
VIETNAM_Q3 = ("https://www.nso.gov.vn/bai-top/2026/10/"
              "bao-cao-tinh-hinh-kinh-te-xa-hoi-quy-iii-va-9-thang-nam-2026/")
VIETNAM_RATE = "https://asemconnectvietnam.gov.vn/law.aspx?ID1=2&MaVB_id=3003&ZID1=10"
BCRA_FRAMEWORK = "https://www.bcra.gob.ar/en/publicaciones/annual-report-to-congress-2025/"
CHILE_GDP = ("https://www.bcentral.cl/web/banco-central/contenido/-/detalle/publicaciones/estadistica/"
             "cuentas-nacionales-de-chile-evolucion-de-la-actividad-economica-tercer-trimestre-2026")
CHILE_RATE = "https://www.bcentral.cl/en/web/banco-central/news-and-publications/press/monetary-and-financial-policy-calendar"
SECO_GDP_CAL = "https://www.seco.admin.ch/en/gdp-flash"
BOK_CAL = "https://www.bok.or.kr/eng/stats/statsPublictSchdul/listCldr.do?menuNo=400359&year=2027"
IBGE_BULLETINS = "https://www.ibge.gov.br/en/calendario-de-divulgacoes-novoportal-2.html"
MAS_CAL = "https://www.mas.gov.sg/monetary-policy/advance-release-calendar"
INDEC_CAL = "https://www.indec.gob.ar/ftp/cuadros/publicaciones/calendario_1sem2027_ingles.pdf"
THAI_RATE = "https://www.bot.or.th/en/our-roles/monetary-policy/mpc-meeting.html"

# Calendar snapshots preserve published dates when the underlying PDF or site is unavailable.
POLICY_DATES = {
    "MEX": (
        "https://www.banxico.org.mx/monetary-policy/d/%7B0C35369C-BF8F-E5A8-7710-FD5A6716474F%7D.pdf",
        "13:00", "America/Mexico_City",
        "2026-12-17 2027-02-11 2027-03-18 2027-05-06 2027-06-24 2027-08-12 2027-09-23 2027-11-04 2027-12-16",
    ),
    "TUR": (
        "https://www.tcmb.gov.tr/wps/wcm/connect/EN/TCMB%2BEN/Main%2BMenu/Announcements/Calendar",
        "14:00", "Europe/Istanbul",
        "2027-01-21 2027-03-18 2027-04-22 2027-06-10 2027-07-22 2027-09-16 2027-10-21 2027-12-16",
    ),
    "ISR": (
        "https://www.boi.org.il/en/bank-of-israel/interest-rate-announcement-dates-2027-2028/",
        "16:00", "Asia/Jerusalem",
        "2026-11-23 2027-01-04 2027-02-22 2027-04-05 2027-05-24 2027-07-05 2027-08-18 2027-09-27 2027-11-22",
    ),
    "NOR": ("https://www.norges-bank.no/en/topics/monetary-policy/policy-rate/", None, None, "2027-01-21"),
    "IDN": ("https://www.bi.go.id/id/publikasi/ruang-media/Default.aspx", None, None,
            "2027-01-20 2027-02-17 2027-03-24 2027-04-21 2027-05-26"),
    "MYS": ("https://www.bnm.gov.my/bm/berita/pernyataan-dasar-monetari-140/", None, None,
            "2027-01-21 2027-03-04 2027-05-06 2027-07-08 2027-09-09 2027-11-04"),
    "THA": (THAI_RATE, None, None, "2026-12-23 2027-03-03 2027-04-28 2027-06-23 2027-08-25 2027-10-27 2027-12-22"),
    "CHL": (CHILE_RATE, None, None,
            "2026-12-15 2027-01-26 2027-03-30 2027-04-27 2027-06-15 2027-07-27 2027-08-31 2027-10-26 2027-12-14"),
    "COL": ("https://www.banrep.gov.co/es/noticias/calendario-actividades-junta-directiva/reunion-enero-2027",
            None, None, "2026-12-18 2027-01-29"),
}

ECONOMIC_DATES = {
    ("CHE", "gdp"): (SECO_GDP_CAL, "09:00", "Europe/Zurich", "2027-02-16"),
    ("KOR", "gdp"): (BOK_CAL, "08:00", "Asia/Seoul", "2027-01-21"),
    ("ARG", "inflation"): (INDEC_CAL, None, None, "2027-01-14"),
    ("CHN", "gdp"): (NBS_CAL, "10:00", "Asia/Shanghai", "2027-01-18 2027-04-16 2027-07-15 2027-10-20"),
    ("CHN", "jobs"): (NBS_CAL, "10:00", "Asia/Shanghai",
                      "2027-01-18 2027-03-16 2027-04-16 2027-05-18 2027-06-15 2027-07-15 2027-08-16 "
                      "2027-09-16 2027-10-20 2027-11-15 2027-12-15"),
    ("CHN", "inflation"): (NBS_CAL, "09:30", "Asia/Shanghai",
                           "2027-01-09 2027-02-16 2027-03-10 2027-04-09 2027-05-12 2027-06-09 2027-07-09 "
                           "2027-08-09 2027-09-09 2027-10-14 2027-11-10 2027-12-09"),
    ("MEX", "gdp"): (INEGI_GDP, None, None, "2027-02-24"),
    ("MEX", "jobs"): (INEGI_JOBS, None, None, "2027-01-21"),
    ("VNM", "gdp"): (VIETNAM_CAL, None, None, "2027-01-03 2027-04-03 2027-07-03 2027-10-03"),
    ("VNM", "jobs"): (VIETNAM_CAL, None, None, "2027-01-03 2027-04-03 2027-07-03 2027-10-03"),
    ("CHL", "jobs"): ("https://www.ine.gob.cl/inicio/agendaestadistica", "09:00", "America/Santiago",
                      "2027-01-29 2027-02-26"),
    ("VNM", "inflation"): (VIETNAM_CAL, None, None, "2027-01-03"),
}

POLICY_FRAMEWORKS = {
    "ARG": (
        "Monetary aggregate framework", "Banco Central de la República Argentina", "%",
        "The central bank uses a monetary aggregate framework and does not publish a fixed policy rate.",
        BCRA_FRAMEWORK,
    ),
}

GDP_QOQ = "Real GDP · quarter over quarter"
GDP_YOY = "Real GDP · year over year"
CPI_YOY = "Headline CPI · year over year"
NATIONAL_JOBS = "Unemployment rate · national survey"
SEASONAL_JOBS = "Unemployment rate · seasonally adjusted"

# Values and days come from the linked publication. Retain its actual headline measure.
ARCHIVE = {
    ("NOR", "gdp"): ("2026-Q3", "2026-11-26", -0.3, GDP_QOQ, "Statistics Norway",
                     "https://www.ssb.no/en/nasjonalregnskap-og-konjunkturer/nasjonalregnskap/statistikk/nasjonalregnskap"),
    ("SAU", "gdp"): ("2026-Q3", "2026-12-08", 2.3, GDP_QOQ, "GASTAT via Saudi Press Agency",
                     "https://www.spa.gov.sa/en/N2746141"),
    ("TUR", "gdp"): ("2026-Q3", "2026-12-01", 3.0, GDP_YOY, "Turkish Statistical Institute",
                     "https://veriportali.tuik.gov.tr/tr/press/58214", "10:00", "Europe/Istanbul"),
    ("TUR", "jobs"): ("2026-10", "2026-11-30", 8.3, SEASONAL_JOBS, "Turkish Statistical Institute",
                      "https://veriportali.tuik.gov.tr/tr/press/57989", "10:00", "Europe/Istanbul"),
    ("BRA", "jobs"): ("2026-11", "2026-12-29", 5.0, NATIONAL_JOBS + ", three-month average", "IBGE", IBGE_BULLETINS),
    ("ISR", "gdp"): ("2026-Q3", "2026-11-16", 1.9, GDP_QOQ, "Israel Central Bureau of Statistics",
                     "https://www.cbs.gov.il/he/mediarelease/DocLib/2026/363/08_26_363b.pdf"),
    ("MYS", "gdp"): ("2026-Q3", "2026-11-18", 1.5, GDP_QOQ, "Department of Statistics Malaysia",
                     "https://www.dosm.gov.my/portal-main/release-content/gross-domestic-product-q32026",
                     "12:00", "Asia/Kuala_Lumpur"),
    ("PHL", "gdp"): ("2026-Q3", "2026-11-09", 0.1, GDP_QOQ, "Philippine Statistics Authority",
                     "https://psa.gov.ph/statistics/sana"),
    ("PHL", "jobs"): ("2026-10", "2026-12-09", 5.7, NATIONAL_JOBS, "Philippine Statistics Authority",
                      "https://psa.gov.ph/content/number-employed-persons-rose-5016-million-labor-force-participation-increased-october-2026"),
    ("THA", "gdp"): ("2026-Q3", "2026-11-16", 0.3, GDP_QOQ, "NESDC",
                     "https://www.nesdc.go.th/wp-content/uploads/2026/11/03-PRESS-EN-Q3-2026.pdf"),
    ("SGP", "gdp"): ("2026-Q3", "2026-11-24", 1.5, GDP_QOQ, "Singapore Ministry of Energy, Trade and Industry",
                     "https://isomer-user-content.by.gov.sg/1004/e37dff42-ee1b-4f51-884e-746da0a0ab2e/PR_3Q26.pdf"),
    ("VNM", "gdp"): ("2026-Q3", "2026-10-03", 9.95, GDP_YOY, "Vietnam National Statistics Office", VIETNAM_Q3),
    ("VNM", "jobs"): ("2026-Q3", "2026-10-03", 2.22, "Unemployment rate · working-age population",
                      "Vietnam National Statistics Office", VIETNAM_Q3),
    ("VNM", "inflation"): ("2026-11", "2026-12-03", 3.14, CPI_YOY, "Vietnam National Statistics Office",
                           "https://www.nso.gov.vn/en/data-and-statistics/2026/12/consumer-price-index-cpi-gold-price-index-and-us-dollar-price-index-in-november-and-in-eleven-months-of-2026/"),
    ("DNK", "rates"): ("2026-12-17", "2026-12-17", 2.35, "Certificates of deposit rate", "Danmarks Nationalbank",
                       "https://www.nationalbanken.dk/en/news-and-knowledge/press/archive/2026/interest-rate-increase-17-12-2026"),
    ("HKG", "rates"): ("2026-12-10", "2026-12-10", 4.5, "HKMA Base Rate", "Hong Kong Monetary Authority",
                       "https://www.hkma.gov.hk/eng/news-and-media/press-releases/2026/12/20261210-3/"),
    ("ARG", "gdp"): ("2026-Q3", "2026-12-16", -1.6, GDP_QOQ, "INDEC",
                     "https://www.indec.gob.ar/Nivel4/Tema/3/9/47", "16:00", "America/Argentina/Buenos_Aires"),
    ("ARG", "inflation"): ("2026-11", "2026-12-15", 31.9, CPI_YOY, "INDEC",
                           "https://www.indec.gob.ar/uploads/informesdeprensa/ipc_12_26B18011914A.pdf",
                           "16:00", "America/Argentina/Buenos_Aires"),
    ("ARG", "jobs"): ("2026-Q3", "2026-12-18", 8.3, "Unemployment rate · 31 urban areas", "INDEC",
                      "https://www.indec.gob.ar/Nivel4/Tema/4/31/58", "16:00", "America/Argentina/Buenos_Aires"),
    ("HKG", "gdp"): ("2026-Q3", "2026-11-13", 1.9, GDP_QOQ, "Census and Statistics Department",
                     "https://www.info.gov.hk/gia/general/202611/13/P2026111300306p.htm", "16:30", "Asia/Hong_Kong"),
    ("SGP", "inflation"): ("2026-11", "2026-12-23", 2.3, CPI_YOY, "Singapore Department of Statistics",
                           "https://www.singstat.gov.sg/files/a9f97e8d-97f7-4097-bbb9-64bfb5d03972.pdf"),
    ("SGP", "jobs"): ("2026-09", "2026-12-21", 2.0, SEASONAL_JOBS, "Singapore Ministry of Manpower",
                      "https://www.mom.gov.sg/newsroom/press-releases/2026/1221-labour-market-report-3q-2026"),
    ("BRA", "gdp"): ("2026-Q3", "2026-12-02", -0.4, GDP_QOQ, "IBGE",
                     "https://ftp.ibge.gov.br/Contas_Nacionais/Contas_Nacionais_Trimestrais/Fasciculo_Indicadores_IBGE/pib-vol-val_202603caderno.pdf"),
    ("COL", "gdp"): ("2026-Q3", "2026-11-17", -0.8, GDP_QOQ, "DANE",
                     "https://www.dane.gov.co/files/operaciones/PIB/bol-PIB-IIItrim2026.pdf"),
    ("MEX", "gdp"): ("2026-Q3", "2026-11-23", 0.9, GDP_QOQ, "INEGI",
                     "https://www.inegi.org.mx/contenidos/saladeprensa/boletines/2026/pibt/pib_Pconst2026_11.pdf"),
    ("MEX", "jobs"): ("2026-11", "2026-12-24", 2.8, "Unemployment rate · not seasonally adjusted", "INEGI",
                      "https://www.inegi.org.mx/contenidos/saladeprensa/boletines/2026/iooe/IOE2026_12.pdf"),
    ("CHE", "gdp"): ("2026-Q3", "2026-11-30", 0.2, GDP_QOQ + ", sports-event adjusted", "SECO",
                     "https://www.seco.admin.ch/dam/en/sd-web/kEixZkNF5sGe/2026-3-GDP-Switzerland-SECO.pdf"),
    ("KOR", "gdp"): ("2026-Q3", "2026-12-09", 1.1, GDP_QOQ, "Bank of Korea",
                     "https://www.bok.or.kr/eng/bbs/E0000634/view.do?menuNo=400423&nttId=11067595",
                     "08:00", "Asia/Seoul"),
    ("HKG", "inflation"): ("2026-11", "2026-12-21", 2.2, CPI_YOY, "Census and Statistics Department",
                           "https://www.info.gov.hk/gia/general/202612/21/P2026122100337p.htm", "16:30", "Asia/Hong_Kong"),
    ("HKG", "jobs"): ("2026-11", "2026-12-17", 3.8, SEASONAL_JOBS + ", three-month average",
                      "Census and Statistics Department", "https://www.info.gov.hk/gia/general/202612/17/P2026121700395.htm",
                      "16:30", "Asia/Hong_Kong"),
    ("ZAF", "gdp"): ("2026-Q3", "2026-12-01", 0.4, GDP_QOQ, "Statistics South Africa",
                     "https://www.statssa.gov.za/publications/P0441/Press%20statement%20-%20Q3%202026.pdf",
                     "11:00", "Africa/Johannesburg"),
    ("ZAF", "jobs"): ("2026-Q3", "2026-11-10", 33.7, NATIONAL_JOBS, "Statistics South Africa",
                      "https://www.statssa.gov.za/publications/P0211/Media%20Release%20QLFS%20Q3%202026.pdf",
                      "11:00", "Africa/Johannesburg"),
    ("CHL", "gdp"): ("2026-Q3", "2026-11-18", -1.1, GDP_YOY, "Central Bank of Chile", CHILE_GDP),
    ("CHL", "jobs"): ("2026-11", "2026-12-30", 9.8, SEASONAL_JOBS + ", three-month average", "INE Chile",
                      "https://www.ine.gob.cl/docs/default-source/ocupacion-y-desocupacion/boletines/2026/nacional/ene-nacional-338.pdf", "09:00", "America/Santiago"),
    ("IDN", "jobs"): ("2026-05", "2026-08-05", 4.65, NATIONAL_JOBS, "BPS – Statistics Indonesia",
                      "https://www.bps.go.id/id/pressrelease/2026/08/05/2606"),
    ("SAU", "rates"): ("2026-12-09", "2026-12-09", 4.75, "Repo rate", "Saudi Central Bank",
                       "https://www.sama.gov.sa/en-us/mediacenter/news/pages/news-1180.aspx", "22:15", "Asia/Riyadh"),
    ("THA", "rates"): ("2026-12-23", "2026-12-23", 1.0, "Policy rate", "Bank of Thailand",
                       "https://www.bot.or.th/en/news-and-media/news/mpc/news-20261223-cFdhSu6i.html"),
    ("VNM", "rates"): ("2023-06-16", "2023-06-16", 4.5, "Refinancing rate · archived decision", "State Bank of Vietnam",
                       VIETNAM_RATE),
    ("ESP", "gdp"): ("2026-Q3", "2026-12-23", 0.7, GDP_QOQ, "INE Spain",
                     "https://www.ine.es/dyngs/Prensa/CNTR3T26.htm"),
}


POLICY_MOVES = {"THA": 0, "DNK": 25, "HKG": 25, "SAU": 25}

UNDATED = {
    ("ARE", "jobs"): {"period": "2024", "value": 1.9, "basis": "Unemployment rate · annual",
                      "publisher": "Federal Competitiveness and Statistics Centre",
                      "url": "https://fcsc.gov.ae/wp-content/uploads/2025/12/UAE-Unified-Numbers-En.pdf#page=23"},
}


def calendar_snapshot(code, kind):
    return POLICY_DATES.get(code) if kind == "rates" else ECONOMIC_DATES.get((code, kind))


def source_calendar(code, kind):
    if kind == "rates" and code in POLICY_FRAMEWORKS:
        return POLICY_FRAMEWORKS[code][-1]
    if code == "SGP" and kind == "rates":
        return MAS_CAL
    snapshot = calendar_snapshot(code, kind)
    return snapshot[0] if snapshot else None


def official_schedule(code, kind):
    if code == "SGP" and kind == "rates":
        return [{**scheduled("2027-01-29", MAS_CAL, saved=True), "date_basis": "deadline"}]
    snapshot = calendar_snapshot(code, kind)
    if not snapshot:
        return []
    url, clock, zone, days = snapshot
    events = [scheduled(day, url, clock, zone, saved=True) for day in days.split()]
    if code == "CHN":
        for event in events:
            event["schedule_label"] = "Preliminary agency calendar"
    return events


def archived_release(code, kind):
    item = ARCHIVE.get((code, kind))
    if not item:
        return None
    period, day, value, basis, publisher, url, *clock = item
    period = normalized_period(period)
    if day > date.today().isoformat():
        return None
    instant = scheduled(day, url, *clock)["scheduled_at"]
    stage = "Archived official decision" if code == "VNM" and kind == "rates" else "Saved official release"
    event = release(period, value, stage, url, day, instant)
    event.update(basis=basis, publisher=publisher)
    if kind == "rates" and code in POLICY_MOVES:
        event["announced_move_bp"] = POLICY_MOVES[code]
    return event


def with_archive(code, kind, data):
    """Backfill a dated release without suppressing subsequent live observations."""
    archive = archived_release(code, kind)
    readings, upcoming, latest = data
    if not archive:
        return readings, upcoming, latest or UNDATED.get((code, kind))
    def is_newer(item):
        if item["date"] <= archive["date"] or normalized_period(item["period"]) <= archive["period"]:
            return False
        return not (kind == "rates" and item.get("window_basis") == "effective"
                    and item["value"] == archive["value"])

    if any(is_newer(item) for item in readings):
        return data
    archive_latest = {key: archive[key] for key in ("period", "value", "basis", "publisher", "url")}
    # A rate that moved after the written decision should stay visible even if its decision is undated.
    # For statistics, keep the later live series as an independently labelled observation.
    if latest and not (code == "VNM" and kind == "rates"):
        live_period = normalized_period(latest["period"])
        if live_period > archive["period"]:
            archive_latest = latest
    same_basis = [item for item in readings if item.get("basis") == archive["basis"] and item["date"] < archive["date"]]
    return [archive, *same_basis[:2]], upcoming, archive_latest


SIDRA = "https://apisidra.ibge.gov.br/values/"
SIDRA_SERIES = {
    "gdp": ("t/5932/n1/all/v/6564/p/last%204/c11255/90707", GDP_QOQ),
    "jobs": ("t/6381/n1/all/v/4099/p/last%204", NATIONAL_JOBS + ", three-month average"),
}


def brazil_releases(kind, schedule):
    query, basis = SIDRA_SERIES[kind]
    url = SIDRA + query
    rows = json.loads(download(url))
    points = {}
    for row in rows[1:]:
        code, value = row["D3C"], number(row["V"])
        pattern = r"20\d{2}0[1-4]" if kind == "gdp" else r"20\d{2}(?:0[1-9]|1[0-2])"
        if re.fullmatch(pattern, code) and value is not None:
            period = f"{code[:4]} Q{code[-1]}" if kind == "gdp" else f"{code[:4]}-{code[-2:]}"
            points[period] = value
    history, upcoming, latest = series_from_calendar(points, schedule, url, "IBGE")
    for item in history:
        item["basis"] = basis
    if latest:
        latest.update(basis=basis, publisher="IBGE")
    return history, upcoming, latest
