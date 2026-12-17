# App load performance

## Pass 2: `tools/bench_ui.py` (static path, lazy modules, gzip/ETag)

Benchmark: `python tools/bench_ui.py --runs 3 [--views a,b] [--json out.json]` (Python Playwright + the preinstalled Chromium; needs `pip install playwright`). It starts the real app server (prewarm off) and loads `/index.html?mock=1#VIEW`, so API data is mock (no Yahoo/SEC latency) but every static file goes through `server.py`. Per view, cold (empty profile) and warm (same profile, reload), median of 3: time to first content, time to fresh (no skeleton/in flight), DOM nodes, JS heap after forced GC, long tasks (>50 ms), API calls, static requests, bytes over the wire. Machine: sandbox container, headless Chromium, 1440x900, loopback network, so byte savings do not show as time on cold loads here.

Before = commit before this pass (pass 1 caching already in). After = this pass. Cells read "before → after".

| view | cold first ms | cold fresh ms | warm first ms | warm fresh ms | warm KB over wire | cold KB over wire | nodes | heap KB (warm) | long-task ms (warm) |
|---|---|---|---|---|---|---|---|---|---|
| overview | 278 → 286 | 526 → 482 | 264 → 100 | 387 → 179 | 811 → 9 | 933 → 396 | 1682 | 3798 → 4067 | 95 → 0 |
| chart | 198 → 181 | 245 → 192 | 206 → 52 | 275 → 53 | 792 → 13 | 928 → 366 | 293 | 2351 → 2322 | 0 → 0 |
| forecast | 314 → 250 | 459 → 371 | 206 → 61 | 261 → 98 | 795 → 11 | 979 → 379 | 615 | 2516 → 2528 | 51 → 0 |
| scout | 274 → 291 | 275 → 294 | 202 → 76 | 234 → 93 | 658 → 11 | 799 → 337 | 358 | 1781 → 1782 | 0 → 0 |
| globe | 206 → 180 | 239 → 215 | 190 → 55 | 251 → 116 | 660 → 13 | 795 → 335 | 481 | 3046 → 3275 | 0 → 0 |
| picks | 248 → 222 | 268 → 232 | 205 → 62 | 244 → 76 | 656 → 12 | 807 → 337 | 346 | 1785 → 1783 | 0 → 0 |
| scorecard | 261 → 282 | 261 → 282 | 197 → 54 | 250 → 112 | 659 → 11 | 802 → 338 | 309 | 1767 → 1781 | 0 → 0 |
| check | 196 → 177 | 221 → 178 | 187 → 51 | 211 → 51 | 654 → 12 | 793 → 334 | 294 | 1691 → 1691 | 0 → 0 |
| about | 238 → 217 | 240 → 217 | 219 → 94 | 221 → 96 | 659 → 12 | 795 → 336 | 1234 | 1731 → 1723 | 0 → 0 |
| sees | 214 → 206 | 214 → 210 | 218 → 82 | 223 → 91 | 653 → 13 | 795 → 335 | 278 | 1698 → 1739 | 0 → 0 |
| flow | 348 → 333 | 352 → 334 | 351 → 121 | 352 → 122 | 836 → 11 | 976 → 377 | 375 | 2227 → 1903 | 0 → 0 |
| web | 449 → 415 | 456 → 415 | 436 → 195 | 436 → 195 | 798 → 11 | 938 → 371 | 546 | 2589 → 2803 | 51 → 0 |
| graphs | 214 → 231 | 233 → 232 | 205 → 55 | 244 → 58 | 794 → 12 | 928 → 369 | 469 | 2335 → 2313 | 0 → 0 |

Median speedup over the 13 views: warm first content **3.3x**, warm fresh **2.5x**; cold first content **1.08x** (within noise, loopback has no bandwidth cost); bytes over the wire warm **59x less** (811 KB → 9-13 KB, all 304s), cold **2.4x less** (930 → 370 KB gzip). Not 100x, and cold start is essentially unchanged on loopback. DOM nodes unchanged (no view was virtualized in this pass; the watchlist already was). Heap differences are within run noise (a few hundred KB). API call counts unchanged (~8-14 per view; dedupe and prefetch were already in pass 1; count includes idle prefetch within 0.7 s of settling).

Changes:
* `server.py`: static files read and gzip-compressed once (kept in memory by mtime), `ETag` + `Cache-Control: no-cache` (304 with no body on reload), `Vary: Accept-Encoding`; JSON/text responses over 1 KB are gzipped when the client accepts it; index.html stays `no-store`, fonts `max-age=86400`. Test: `test_static_gzip_etag_304`.
* `app.js` (tiny edits, 5 lines): `ops.js` (63 KB, Overview only) and `viz.js` (47 KB, charts embedded in Forecast/Scout/Picks and Graphs) are no longer static imports; they load by dynamic `import()` through `lazy()` in `cache.js` (`SRC` gained `ops`, `viz`; `viz` is also idle-preloaded). Edited spots: the two `import` lines (`opsBoard`, `graphsView/renderViz`), `embed()`, `overview()`, and the `graphs` entry of `VIEW_FN`.
* `charts.js`: resize bursts from ResizeObserver coalesce to one redraw per frame.
* `motion.js` + `ops.css`: `html.bg-tab` while the tab is hidden pauses all CSS animations (tape marquee, shimmer); `#view .panel` gets `content-visibility: auto` with `contain-intrinsic-size: auto 280px`.
* Already present from pass 1 and verified, not redone: stale-while-revalidate cache, request de-dup, hidden-tab pause for polling timers, debounced chart resize in `ops.js`, virtualized watchlist, API ETag/304.

What did not move: cold first content on loopback (module graph still ~27 requests; a bundler or `modulepreload` hints in index.html would be the next step, index.html belongs to another worker), long tasks (already 0-100 ms), heap.

---

## Pass 1: `tools/perf_app.mjs` (cache.js, prefetch)

Measured with `node tools/perf_app.mjs --runs 3 --delay N` (Playwright, headless Chromium, `?mock=1`, static files from `python -m http.server`).
Medians of 3 runs, milliseconds. Mock mode only: the numbers show the client (render, cache, prefetch, module loading), not Yahoo or SEC latency.
`--delay N` adds N ms to every mock API call (`?mock=1&delay=N`) to stand in for a slow backend; 0 is the fastest case, 150 is typical for a warm local server.
`--real` also starts the real Python server and times a few endpoints (needs network for live data; in the build sandbox it served saved data).

* **first**: time until the view shows data (a data panel, canvas or chart price).
* **fresh**: time until no skeleton, no request in flight and no "updating" note remain.
* **cold**: first ever load, empty storage. **warm**: reload with the previous session's localStorage. **nav**: clicking the rail from Overview inside a running session, 1.5 s after first paint (idle prefetch has run) with a 60 ms hover before the click.
* Cells read "before → after". Scorecard has no mock data, so its panels end in an error state in mock mode. Flow, web and sees are not in the rail (palette only) and are not prefetched.

## Mock delay 150 ms

| view | cold first | cold fresh | warm first (before → after) | warm fresh (before → after) | nav first (before → after) | nav fresh (before → after) |
|---|---|---|---|---|---|---|
| overview | 106 → 116 | 651 → 626 | 82 → 125 | 592 → 351 | - → - | - → - |
| chart | 66 → 73 | 72 → 73 | 40 → 51 | 40 → 51 | 88 → 109 | 91 → 109 |
| forecast | 283 → 289 | 509 → 512 | 258 → 71 | 472 → 75 | 287 → 108 | 502 → 116 |
| scout | 275 → 291 | 275 → 293 | 262 → 60 | 262 → 61 | 332 → 103 | 332 → 104 |
| globe | 94 → 65 | 94 → 75 | 75 → 48 | 78 → 57 | 100 → 114 | 111 → 114 |
| picks | 267 → 271 | 271 → 278 | 246 → 57 | 252 → 58 | 266 → 89 | 270 → 89 |
| scorecard | 286 → 302 | 291 → 310 | 264 → 63 | 268 → 271 | 298 → 100 | 298 → 308 |
| check | 74 → 68 | 75 → 72 | 50 → 50 | 51 → 50 | 102 → 102 | 105 → 102 |
| about | 277 → 289 | 277 → 290 | 250 → 267 | 251 → 271 | 57 → 68 | 57 → 76 |
| sees | 256 → 251 | 257 → 269 | 232 → 231 | 233 → 234 | 232 → 225 | 233 → 226 |
| flow | 299 → 303 | 299 → 308 | 267 → 277 | 270 → 278 | 321 → 354 | 325 → 354 |
| web | 550 → 553 | 551 → 553 | 519 → 517 | 520 → 517 | 540 → 357 | 540 → 357 |

## Mock delay 0 ms

| view | cold first | cold fresh | warm first (before → after) | warm fresh (before → after) | nav first (before → after) | nav fresh (before → after) |
|---|---|---|---|---|---|---|
| overview | 101 → 109 | 312 → 315 | 79 → 109 | 300 → 197 | - → - | - → - |
| chart | 67 → 68 | 72 → 72 | 47 → 46 | 49 → 52 | 94 → 103 | 95 → 120 |
| forecast | 133 → 133 | 199 → 211 | 117 → 66 | 190 → 84 | 149 → 114 | 207 → 119 |
| scout | 136 → 156 | 136 → 157 | 100 → 68 | 109 → 72 | 166 → 104 | 167 → 104 |
| globe | 91 → 97 | 139 → 114 | 70 → 59 | 114 → 71 | 111 → 106 | 112 → 114 |
| picks | 123 → 134 | 142 → 145 | 93 → 76 | 100 → 103 | 130 → 100 | 135 → 104 |
| scorecard | 156 → 167 | 156 → 171 | 133 → 78 | 133 → 133 | 179 → 95 | 185 → 156 |
| check | 73 → 89 | 75 → 96 | 49 → 64 | 50 → 69 | 114 → 107 | 116 → 107 |
| about | 135 → 135 | 136 → 136 | 105 → 126 | 108 → 130 | 67 → 58 | 75 → 59 |
| sees | 99 → 99 | 114 → 112 | 79 → 91 | 79 → 91 | 65 → 68 | 67 → 68 |
| flow | 147 → 165 | 152 → 170 | 138 → 125 | 139 → 130 | 176 → 163 | 182 → 170 |
| web | 228 → 230 | 230 → 233 | 198 → 208 | 198 → 208 | 234 → 247 | 240 → 247 |

## What changed

* `static/cache.js` (new): memory + localStorage copy of every GET by path (with fetch time), request de-dup (`once`), idle prefetch queue (2 at a time), lazy `import()` of globe.js, tessera.js and web.js preloaded on idle, and a 120 ms cap on view transitions.
* `api.js`: a copy younger than 10 s is served without a network call; older copies paint instantly (panel shows `cached 42s ago · updating`, then the fresh data replaces it in place, and the marker disappears when it matches). Works in mock mode too (separate key prefix). Writes (POST) mark every copy as not fresh. Health, trade check, update and search are never cached.
* `app.js`: prefetch of the other views' data after first paint and on nav hover/focus; heavy modules load on demand; view functions can be async (a route guard drops a view that finished loading after the user moved on).
* `server.py`: ETag + `Cache-Control: private, no-cache` on API GETs (304 with no body when unchanged), single-flight in `cached()` (concurrent identical requests compute once), and a background prewarm of the slow endpoints (6 threads) at start.

Real server, measured with `--real` (ms; sandbox, prewarm running): `/api/s1` 4234 cold (before prewarm finished) then 13 warm and 7 for a 304 revalidate; `/api/scout` 10932 cold, 3 warm, 2 revalidate.

## Reading the numbers

* Warm reload and in-session navigation are where the cache shows: at 150 ms backend latency Scout, Picks and Forecast go from about 260 to about 60 ms warm, and in-session navigation from 260 to about 100 ms (that remainder is the view transition and the click, now capped at 120 ms).
* Cold first loads are unchanged by design (nothing is cached yet); the server prewarm is what helps there.
* Overview warm "first" is later than before because it now paints every cached panel at once instead of the first lightweight one; time to fresh drops from about 590 to about 350 ms.
