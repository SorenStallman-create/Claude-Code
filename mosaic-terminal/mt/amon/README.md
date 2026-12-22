# Amon Sûl

A watchtower for what you own. It reads filings, prices and calendars, and lights a beacon only when something needs a look.

    mt amon            Windows, macOS, Linux (opens an app window; needs Python and this package)
    Amon Sûl.app       macOS, built by packaging/macos/build.sh

The SEC asks every program for a contact email. The app asks once and sends it only to sec.gov.

| Place | The question it answers | Where the answer comes from |
| --- | --- | --- |
| Watch | What changed in what I own since I last looked? | Daily closes, SEC 8-K / 10-Q / NT / 13D filings, Form 4, Fed and BLS calendars |
| Holdings | What do I really own once funds are opened up? What does selling early cost in tax? | SEC N-PORT filings, your own purchase dates and rates |
| Supply | Which supplier sits behind most of my money? | Sentences in the companies' own 10-Ks |
| Storms | What would a past crash do to today's holdings? | Daily closes with dividends since 2000 |
| Company | What did they change in the fine print? | Item 1A of the last two 10-Ks, sentence by sentence |

## Rules it keeps

- Read-only toward the world. The only writes are your holdings file and your SEC contact, on this computer.
- Every ranking has a fixed rule, shown under "Why it's here". Nothing is generated.
- Same-day filings and moves are shown side by side. The app never says one caused the other.
- A company that wasn't trading during a storm gets a stand-in, drawn hatched and labelled.
- Blue is up, orange is down, always beside a sign or arrow. Yellow is only a beacon.
- STIX italic is only ever words copied from a filing.

## Limits

- Prices come from Yahoo's unofficial API: fine for personal use, not licensed for a product you sell.
- Fund holdings lag by up to two months. Supplier and leadership sentences are found by word match.
- Results dates are estimated from past ones. Tax figures are US rules and simple arithmetic, not advice.

Tests: `python -m pytest tests/test_amon.py` (offline). Preview file: `python tools/amon_preview.py OUT.html`.
