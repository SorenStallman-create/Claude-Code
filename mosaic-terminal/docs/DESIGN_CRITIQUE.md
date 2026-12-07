# Mosaic app: design critique (v2 "editorial brutalist" -> v3)

Method: impeccable critique + critique-rubric (Nielsen 0-4, cognitive load checklist, personas Alex and Sam), craft-floor "Refuse" list, taste-skill anti-slop list (dials: density high, variance low-medium, motion restrained). Surface mode: Operate (a dense working tool), so scanability and consistency outrank expression. Screens reviewed by eye at 1440x900 @2x with `?mock=1`: Overview, Lab (S1 run + robustness), Chart, Forecast, Risk, palette. Scripts were not available; every step was done by hand.

Soren's feedback: it "looks a bit vibecoded", titles are too big, purple should be there.

## Before: scores (v2)

| # | Heuristic | Score | Key issue |
|---|---|---|---|
| 1 | Visibility of system status | 3 | Status bar good; loading is a bare word |
| 2 | Match with real world | 3 | Caps-mono jargon (SRC, DD, WT) |
| 3 | User control | 3 | Esc/palette fine |
| 4 | Consistency | 2 | Caps mono for labels, buttons, tags, notes, status: one voice for everything; 2px rules and 1px rules mixed with no logic |
| 5 | Error prevention | 3 | Robustness is on demand, good |
| 6 | Recognition | 3 | Nav is rotated text only |
| 7 | Flexibility | 3 | Shortcuts and palette |
| 8 | Aesthetic and minimalist | 1 | Everything competes: 200px numerals, 6 badges on one row, source line under every panel |
| 9 | Error recovery | 3 | Inline retry |
| 10 | Help | 2 | Help text is buried in grey caps |
| | **Total** | **26/40** | Cognitive load checklist: 4 failures (single focus, chunking, visual hierarchy, noise floor) = high |

Taste anti-slop check: hero-metric template (big number + small label + 4 stats) fails on every view; monospace as a costume (all UI text, not only data) fails; uniform equal-weight section rules fail; no brand colour beyond orange fails the "design is specific" test.

## Top 10 issues, ranked

1. Focal numerals are 100-170px (Overview +10.6%, Forecast 56.7%, Risk 30.0%, Lab +3.80). They eat a third of the viewport, shout equally on every view and push the data below the fold (Risk and Forecast tested-record are cut off).
2. View titles and panel headings are shouting caps; titles read as posters, not navigation. User explicitly asked for smaller.
3. Source line under every panel (about 12 per view). Same grey caps strip repeated, truncated with ellipses, zero decision value. Biggest "template" tell.
4. All-caps tracked mono for every label, th, button, badge, status item, note. No contrast between "name of a thing" and "data". Hierarchy has one voice.
5. Badge and pill overload: Overview S1 row has stamp + Provisional + Data OK + caption (4 chips in a line); Risk table repeats NO-EDGE six times; Lab list and robustness add more outlined boxes.
6. Heavy cream fills: month-end bars, S1 ruler fill and the verdict slab compete with the holdings slab. Cream should be one surface, not three.
7. Uniform 2px cream rule above every panel. Primary and tertiary sections look identical; the rules become wallpaper.
8. Purple is gone, so "our model" (S1, Lab strategy, forecast fan) has no identity; strategy and benchmark lines are both off-white.
9. Uneven spacing: 20px gaps, label then sub-label then numeral with 6/14/18px steps; panels with ph + src consume padding that has no rhythm.
10. Dense prose in caps mono (the Risk warnings, Tested record, Lab "eng" line) is hard to read; sentences should be sentence case in the UI face.

## What makes it read as vibecoded (summary)

Giant numeral, many badges, all-caps mono everywhere, a source line on every panel, heavy cream bar fills and identical section rules: each is a safe "terminal brutalism" move applied everywhere at the same volume. The cure is hierarchy by contrast: one focal number per view, small, everything else quiet, one colour per meaning.

## Plan

Distill (source lines to status bar and hover, fewer chips, one NO-EDGE note), retype (Archivo only for view titles and numerals, Geist for labels and sentences, Geist Mono for numbers), quiet the rules, violet for "our model" only.

## After: scores (v3), same rubric

| # | Heuristic | Before | After | Why |
|---|---|---|---|---|
| 1 | Status | 3 | 3 | Source of the primary panel now lives in the status bar (full text on hover) |
| 2 | Real-world match | 3 | 4 | Sentence-case labels ("chance of finishing up in 21 days"), no SRC/DD abbreviations in headings |
| 3 | Control | 3 | 3 | unchanged |
| 4 | Consistency | 2 | 3 | Three type roles (Archivo titles/numerals, Geist text, Geist Mono numbers); one rule weight for panels |
| 5 | Error prevention | 3 | 3 | unchanged |
| 6 | Recognition | 3 | 3 | Nav now sentence case |
| 7 | Flexibility | 3 | 3 | Shortcuts untouched |
| 8 | Aesthetic and minimalist | 1 | 3 | Numerals 72-80px (was 100-170), about 12 source lines removed per view, one NO-EDGE note instead of six tags, quiet badges |
| 9 | Error recovery | 3 | 3 | unchanged |
| 10 | Help | 2 | 3 | Prose is readable sentence case; hover shows the source |
| | **Total** | **26/40** | **32/40** | Cognitive load failures 4 -> 1 |

Remaining: nav is still rotated text (readable but not scannable), Chart view has the least identity, Risk is still prose-heavy (content, not styling).

## What changed

- Distill: source lines hidden per panel, shown on header hover and (primary panel) in the status bar; "Confirmed" and "Data OK" chips removed (data check shown only when not OK); Risk tag columns collapse into one sentence when all tags agree; cream month-end bars and S1 ruler fill muted to 30% cream.
- Type: view titles 13px Archivo 800 caps; focal numerals clamp(48px, 5vw, 72px) (S1 80px); holdings total 44px; panel labels Geist 600 sentence case; buttons, badges, tables heads, status bar, nav in Geist; numbers stay Geist Mono tabular.
- Rules: 2px only on the header and rail; panels use a 1px rule; table head rules 1px; spacing normalised to 24px between panels.
- Purple (violet #A78BFA, #5B3FD1 on cream): means "our model" only. S1 chip (filled IN, outlined OUT), Lab strategy and after-tax lines and exposure fill, model number marker in the Lab list, forecast median and fan bands. Never a gradient or glow. Orange stays brand, focus and primary action; gain/loss/warn unchanged. Roles documented at the top of app.css.
- Polish pass: checked 1440x900, 1180x760 and 1100x700 for fit; no console errors; focus ring and states unchanged; glass blur on dialogs replaced by solid surface.
