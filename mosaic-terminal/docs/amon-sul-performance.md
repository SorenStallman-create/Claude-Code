# Amon Sûl and Mosaic performance

Measured against `09b8343` on Linux, Python 3.12.14, headless Chromium 156.0.8078.79 and Playwright WebKit 26.5 at 1440 × 940. Timings below use the same offline harness on both trees. Amon Sûl uses the read-only host at `/vnext/`. The web route uses the full server at `/vnext/`. Classic uses its own mock Overview.

## Browser results

Each cell shows median milliseconds before → after. Parentheses show the ratio of the two medians. These timings include the frame callbacks described below.

| Action | Chromium, 12 runs per tree | WebKit, 10 runs per tree |
| --- | ---: | ---: |
| Amon Sûl, cold Home with four peers | 261.6 → 162.4 (1.61×) | 2449 → 1570 (1.56×) |
| Amon Sûl, warm Home | 87.9 → 78.1 | 127.5 → 115 |
| Web, cold Home with four peers | 282.4 → 165.6 (1.71×) | 2594.5 → 1673 (1.55×) |
| Web, warm Home | 93.0 → 74.4 | 138 → 115.5 |
| First price when one peer takes an extra second | 1255.9 → 181.4 (6.93×) | 3185 → 1601 (1.99×) |
| Complete Home with that same slow peer | 1256.0 → 1136.2 | 3185 → 1830 |
| First trip to Chart | 98.7 → 54.2 | 545 → 186.5 |
| Chart to supply web | 154.6 → 82.4 | 918 → 640.5 |
| Supply web to Home | 24.6 → 17.7 | 20 → 19.5 |
| Return to Chart | 13.9 → 12.3 | 165.5 → 233 |
| First local search result, NVIDIA | 176.3 → 31.9 | 353 → 343 |
| Next local search result, Microsoft | 169.7 → 38.0 | 195 → 92 |
| Classic cold Overview | 420.9 → 271.1 | 2731.5 → 2825 |
| Classic warm Overview | 177.9 → 159.0 | 299 → 319.5 |
| Classic first search result | 245.5 → 42.3 | 608 → 427 |

The nearest-rank p90 for cold Amon Sûl Home fell from 317 to 177 ms in Chromium and 2591 to 1879 ms in WebKit. WebKit also showed regressions on returning to Chart, Classic Overview, and the long tail of warm Amon Sûl reloads (p90 151 → 256 ms). The small samples and software rendering make these diagnostic numbers. Check a physical Mac before extrapolating them to WKWebView.

## Local host and data

These are separate operations, measured in the Chromium batches. Do not add these timings to browser results or attribute a single resource's speedup to the page.

| Operation | Before, median ms | After, median ms | Change |
| --- | ---: | ---: | ---: |
| Fresh subprocess through bound listener | 188.43 | 56.94 | 3.31× |
| Fresh subprocess through first bars response | 197.18 | 115.42 | 1.71× |
| Repeated gzip delivery of unchanged disclosure data | 58.613 | 0.257 | 228× |
| Conditional request for that version, HTTP 304 | 12.245 | 0.223 | 55× |

The first bars timing includes deferred imports, local I/O and an HTTP round trip, with only the upstream market call stubbed. The disclosure benchmark uses a persistent loopback connection, discards the first fill and alternates 36 requests of each kind per tree across the two batches. It checks status, encoding, body presence and ETag. Changes in file identity, size or modification time invalidate cached representations. First-time compression still costs time.

## Reproduce

Install the project's test dependencies, Python Playwright and its Chromium and WebKit engines. Run from the changed `mosaic-terminal` checkout. Set `MT_CHROME` to a compatible Chromium executable if needed.

```sh
python -m pytest -q -m 'not live'
python tools/smoke_amon.py --browser chromium
python tools/smoke_amon.py --browser webkit
python tools/bench_amon.py --root /path/to/base/mosaic-terminal --browser chromium --runs 6 --json base-1.json
python tools/bench_amon.py --root . --browser chromium --runs 6 --json new-1.json
```

Repeat the two benchmark commands in reverse order, with fresh JSON paths. Do the same for WebKit with five iterations per batch, starting on the changed checkout. Pool the raw samples within each tree and engine before taking medians. Leave the one-second peer delay at its default. Use `--server-only` to skip browsers.

Each cold sample uses a new browser context. The process and server are already up. Warm samples reload in that context. Home checks for the price and the settled last peer separately. Search checks the matching symbol. The harness waits two animation callbacks from the DOM update, a proxy for the next painted frame. Navigation waits for the destination element and another frame. These tests exclude real quote-provider latency, packaged app startup, code signing and network conditions on a phone.

## Correctness checks

Home can show the primary price while a comparison is pending. Ranking waits for the peers and compares compatible dates and provenance. If the initial request is slow, a validated local copy can appear with an explicit stale label. It expires after 24 hours and never starts provider work. Replay stays separate. Search checks the bundled directory before the debounced provider reply and ignores late responses. The browser smoke checks cover delayed and failed prices, 390 px and desktop layouts, navigation, replay, local search and provider fallback.

