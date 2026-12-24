# Country explorer usability audit

The review followed two tasks across narrow and wide screens: find Vietnam from the world view, and compare APAC economies by exports.

| Observed problem | Change |
| --- | --- |
| A failed price request prevented the page from displaying a successful economy response. Slow monthly returns also delayed annual figures. | Charts, annual indicators and monthly returns load independently. A region switch clears the previous region and ignores responses that arrive late. |
| A failed World Bank batch could leave several countries blank, and a partial response could be cached for a day. | Each indicator refreshes independently. A dated World Bank snapshot supplies missing observations, and the country profile identifies saved data. |
| Users had to pass every regional chart and both monthly leaderboards to reach a country. | A link beside the main controls jumps directly to Country economy & trade. A URL with `?region=apac#countryExplorer` opens the APAC view. |
| A page of expanded country cards put navigation below the fold. On mobile, comparing two economies required scrolling past several cards. | A horizontally scrollable ranking shows the selected measure and observation year. Selecting an economy updates one detail panel. Previous and next buttons sit above the strip. |
| Small labels, missing values and overlapping country and chart coverage made it hard to tell what was available. | Each profile names its currency and benchmark, labels unavailable observations, and distinguishes saved economic figures from daily index coverage. |
| Filters could make a country appear to disappear without explaining how much of the list remained. | The result count follows the filters. Search covers country, code, currency and benchmark. A dedicated empty state appears for zero matches. |

## Browser checks

An independent reviewer exercised the interface in Chrome at viewport widths of 320 and 1280 pixels. With a simulated price-service failure, world coverage still showed 43 economies and APAC showed 14. Vietnam search, empty results, previous/next, and the Home and End keys worked. At 320 pixels, the country strip scrolled within its container without widening the page.

The running Flask app returned GDP, exports and imports for 13 of the 14 APAC economies. The World Bank feed had no observations for Taiwan. A separate outage check cleared the cache and forced all upstream indicator requests to fail. The saved observations still supplied those 13 economies, with their reporting years.
