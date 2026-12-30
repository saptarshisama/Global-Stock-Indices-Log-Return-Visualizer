# Release & Reaction coverage audit

Checked December 30–31, 2026 across 43 economies and four release types per economy. The eurozone aggregate was tested separately. This is a snapshot of what the API returned with live upstream sources during the audit.

| Missing field | Before | After |
|---|---:|---:|
| Reading | 12 | 1 |
| Publication date | 85 | 20 |
| Upcoming date or window | 43 | 23 |
| Market reaction | 69 | 14 |

The audit counts the latest dated release selected by the panel, or the latest official series reading if the panel has no dated release. An effective date from the BIS can support an effective-date market window and still counts as a missing publication date. An upcoming date, range or deadline from an official calendar counts as coverage. A usual fixing day marked provisional does not count. A reaction requires two usable observations around the event for an equity benchmark, an FX pair or a yield. The moves describe the window and can reflect other news.

## Remaining gaps by economy

Cells list the missing fields. **Effective only** means the app has the effective date. **Archive only** means Vietnam’s refinancing rate comes from its dated 2023 decision. **Annual only** means the UAE’s unemployment figure is from its 2024 report. Where the app already returned a date-only or annual publication without a dated market window, the table identifies the specific missing fields.

| Economy | GDP | Inflation | Jobs | Monetary policy |
|---|---|---|---|---|
| Argentina | — | — | — | No fixed rate or decision calendar |
| Australia | — | — | — | — |
| Austria | — | — | — | — |
| Belgium | — | — | — | — |
| Brazil | — | — | — | — |
| Canada | — | — | — | — |
| Chile | — | — | Market reaction | — |
| China | — | — | — | Upcoming date or window |
| Colombia | — | — | Publication date, Market reaction | — |
| Denmark | — | — | — | Upcoming date or window |
| Finland | — | — | — | — |
| France | — | — | — | — |
| Germany | — | — | — | — |
| Greece | — | — | — | — |
| Hong Kong | — | — | — | Upcoming date or window |
| India | — | — | — | — |
| Indonesia | Publication date, Market reaction | — | — | Effective only |
| Israel | — | Publication date, Market reaction | Publication date, Market reaction | — |
| Italy | — | — | — | — |
| Japan | — | — | — | — |
| Malaysia | — | — | — | Effective only |
| Mexico | — | — | — | — |
| Netherlands | — | — | — | — |
| New Zealand | — | — | — | — |
| Norway | Upcoming date or window | — | — | Effective only |
| Peru | Publication date, Upcoming date or window, Market reaction | Upcoming date or window | Publication date, Upcoming date or window, Market reaction | Effective only, Upcoming date or window |
| Philippines | — | — | — | Effective only, Upcoming date or window |
| Poland | — | Upcoming date or window | — | Effective only, Upcoming date or window |
| Portugal | — | — | — | — |
| Saudi Arabia | Upcoming date or window | Upcoming date or window | Publication date, Market reaction | Upcoming date or window |
| Singapore | — | — | — | — |
| South Africa | — | — | — | — |
| South Korea | — | — | Upcoming date or window | — |
| Spain | — | — | — | — |
| Sweden | — | — | — | — |
| Switzerland | — | — | Publication date, Market reaction | — |
| Taiwan | — | — | — | — |
| Thailand | — | — | Publication date, Market reaction | — |
| Türkiye | Upcoming date or window | Upcoming date or window | — | Effective only |
| United Arab Emirates | Publication date, Upcoming date or window, Market reaction | Publication date, Upcoming date or window, Market reaction | Annual only, Publication date, Upcoming date or window, Market reaction | Upcoming date or window |
| United Kingdom | — | — | — | — |
| United States | — | — | — | — |
| Vietnam | — | — | — | Archive only, Upcoming date or window |
| Eurozone | — | — | — | — |

Colombia’s reaction coverage uses the peso because the app has no confirmed historical equity feed for the local benchmark. Data for recent releases can appear after the first usable post-release session.

## Source changes

- Dated European GDP, HICP and unemployment figures use the country rows of the official publication. [Eurostat release calendar and bulletins](https://ec.europa.eu/eurostat/news/euro-indicators/release-calendar)
- Brazil’s quarterly GDP and unemployment series use the IBGE API. The December jobs release uses the unemployment rate for the three months ending in November. [IBGE quarterly accounts](https://www.ibge.gov.br/en/statistics/economic/national-accounts/17262-quarterly-national-accounts.html) and [IBGE dissemination calendar](https://www.ibge.gov.br/en/calendario-de-divulgacoes-novoportal-2.html)
- China’s statistical releases and Vietnam’s regular economic releases use newly published 2027 calendars. [China NBS](https://www.stats.gov.cn/english/PressRelease/ReleaseCalendar/202612/t20261229_1966201.html) and [Vietnam NSO](https://www.nso.gov.vn/en/release-calendar-3/)
- Archived national releases retain the publisher’s published measure and date, and stay labelled as saved releases. [Official sources in code](../macro_gap_sources.py)
- Argentina uses monetary aggregates and has no fixed policy rate. [BCRA report to Congress](https://www.bcra.gob.ar/en/publicaciones/annual-report-to-congress-2025/)
