# Motion audit and plan (v7)

Method: emil-improve-animations AUDIT.md (purpose/frequency, easing, duration, properties, interruptibility, reduced motion), impeccable animate/delight/polish, taste-skill motion dial = purposeful, not decorative. Soren's rules win over the skills: never animate a number's value; colour never carries meaning alone (arrow + sign + word); tile pastels stay clean.

## Audit of the v6 UI (before)

| Finding | Where | Fix |
|---|---|---|
| Weak easing `cubic-bezier(.2,.8,.2,1)` everywhere | `--ease` | `--ease-out` (.23,1,.32,1), `--ease-in-out` (.77,0,.175,1), `--ease-drawer` (.32,.72,0,1); `--ease` now aliases ease-out |
| Layout property animated | `.mrow` transition on `padding` | name shifts with `transform` |
| No press state on seg/chip/kbtn | controls | `scale(.97)` on `:active`, 100 ms |
| "Loading" text, hard swap to content | every panel | skeleton sweep (no gradient), 180 ms fade-in |
| Palette and sheets: scale .97 only, no exit | layers | see table below |
| Constant marquee | ticker tape | kept: linear, pauses on hover, static under reduced motion |
| Indeterminate bar used `--ease` | `.rail-load` | linear |
| Nothing marks a changed value | refresh | 600 ms background flash |

## Tokens

Durations: press 100, hover/colour 120, popover/card 180-200, view in 200 / out 120, sheet 260 (documented exception), toast 240 in / 180 out, chart draw-in 520, zoom 220, histogram bar 380 (+12 ms stagger).

## What animates and why

| Element | Motion | Why |
|---|---|---|
| View change | `#view` slides 16 px + fades (200 in / 120 out), direction follows nav order; View Transitions API, CSS fade fallback. Keyboard-initiated (1-8, G x) fades only, 100 ms | spatial consistency; Emil: repeated keyboard actions stay fast |
| Rail tab, segmented controls | sliding indicator (transform, 220 ms ease-in-out) | shows where the selection moved |
| Chart first render | stroke reveal by clip, 520 ms ease-out, once per dataset key (symbol+range) | first-time delight; refreshes, SMA toggles and resizes never replay |
| Range / symbol change | old frame crossfades out (240 ms opacity) | continuity |
| Crosshair + readout | snaps to bars; readout (date, price, % from start, vs benchmark) sits opposite the crosshair; arrows/Shift/Home/End move it, Esc clears. Values change instantly | precision, keyboard access |
| Zoom | drag brush, ctrl/pinch wheel, double-click / Esc / button resets; 220 ms domain tween, interruptible (restarts from the current domain); Lab charts zoom together | exploration |
| Tessera tile | hover: copy lifted (scale 1.025, shadow, ink border) via `<use>` so DOM order and focus never move; siblings desaturate (not darkened: keeps pastels clean); click/Enter opens mini card (sparkline stroke draw, 52w range, held weight, Open chart); Esc closes; card survives the 60 s redraw | detail without leaving the view |
| Command palette | scale-in from .96 with spring (200 ms), first six rows stagger 28 ms, fuzzy match marked with bold + underline, highlight bar slides 120 ms. No exit animation | Soren asked for it; Emil says palettes should not animate at all, so it is the shortest, has no exit, and only staggers on open, not per keystroke |
| Sheets | slide up 24 px + fade, scrim fades; exit 120 ms | occasional, standard |
| Toasts | rise 12 px, 3.2 s, glyph + words (check / !) | confirm model added, journal saved, code copied |
| Skeletons | one hard-edged sweep, 1.3 s linear | replaces "Loading" text |
| Changed values | background flash 600 ms on refresh only | notices change without counting |
| Run test | button busy bar (linear), indeterminate rail, verdict stamp lands from scale 1.18 (300 ms spring), robustness bars grow in (scaleY, 12 ms stagger) | state + emphasis on rare events |

## Never animates

Number values (no counting tickers), keyboard-triggered view switches beyond a 100 ms fade, palette close, per-keystroke palette results, crosshair movement (it snaps), table row hover layout, anything on data refresh except the 600 ms flash, colour as the only signal.

## Performance and accessibility

transform/opacity only (plus the flash background, a stroke-dash draw, a `filter` on tessera siblings). Canvas work redraws per frame only during draw-in and zoom. `prefers-reduced-motion`: CSS durations 1 ms, view transitions skipped, tweens jump to the end, skeletons and busy bars static. Measured (headless, software render, 2x, view switch + chart draw-in): p50 16.7 ms, p95 33 ms.
