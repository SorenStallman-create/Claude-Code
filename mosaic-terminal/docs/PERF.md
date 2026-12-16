# App load performance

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
