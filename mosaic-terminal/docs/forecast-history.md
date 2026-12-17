# Forecast price history

`mt forecast QQQ --json` reports provider, basis, first/last settled dates, bar count,
original request-start time (UTC), and stale state. `mt forecast log QQQ` also
requires the latest scheduled US close, acquired before the following session opens.
A historical replay is not a new forward forecast. This change does not send orders
or estimate returns attributable to switching feeds.

| Feed | Forecast inputs | Acceptance |
| --- | --- | --- |
| Yahoo | Close plus Yahoo adjusted close; mapped price indices use index levels | Explicit daily, matching symbol, equal arrays, positive prices. Today's US bar needs confirmed regular close, a quote timestamp at/after close, and request start at least 10 min after close. |
| Equibles | Close (split-adjusted) for price level; reported adjustedClose for return history. Never rawClose. | Keyed, exact US USD listing; validate every page, result count, dates and recorded split restatements. Wait at least four hours after the US close for a same-day bar. Fund distribution history can be incomplete. |
| Stooq | Exact mapped US price-index levels only | Daily CSV lacks distinct nominal and dividend-adjusted closes. Stocks/ETFs remain usable as clearly unverified single-close research data via `mt.forecast_feeds.stooq_price_history`, never as ETF forecast inputs. Same-day Stooq rows are not eligible. |

Yahoo normally precedes Equibles, then Stooq. `MT_PRICE_SOURCE=equibles` prioritizes
Equibles; `EQUIBLES_API_KEY` or the local config supplies the key. The forecast path
uses no shared HTTP page cache and stores no key/headers. It requests the full
available daily history since 1980, not `range=max` (which can downsample Yahoo).
A provider with a shorter listing can change the sample; no rows from other feeds
are spliced into it. Corporate-action adjustments are the provider's current vintage,
not proof of what a researcher could have known on a historical date.

Only validated settled rows enter the forecast-specific cache. Legacy blobs/mtime
are not a clock. An outage replays the newest verified original close as **stale**;
without a valid snapshot the command fails. Forecast-origin and scoring checks use
Mosaic's US holiday/early-close calendar; unexpected closures can conservatively
leave a record pending. Non-US calendars are not verified for forward logging.

Legacy ledger rows are preserved but excluded from verified scoring. New rows must
match the original provider and basis, logging interval, and complete session horizon.
Old forecast results in app or browser caches cannot silently masquerade as current.

**References:** [Yahoo adjustment definition](https://help.yahoo.com/kb/SLN28256.html);
[Equibles prices and splits](https://equibles.com/docs/api/endpoints/prices);
[Equibles adjustment methodology](https://equibles.com/docs/methodology#split-adjustment).
