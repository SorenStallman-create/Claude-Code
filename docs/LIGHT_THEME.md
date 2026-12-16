# Light theme: Linen (id `daylight`)

Soft light theme replacing the pure-white light modes. Ground `#EFE9DD`, panels `#F5F0E6`, raised surfaces (inputs, tooltips, toasts) `#F8F4EB`, ink `#2B2823`. No `#fff` is used as a surface, text or ink colour in this theme (button label colour is `#F6F1E6` via `--on-accent`).

Picker: Linen (daylight), Paper (editorial serif), Liquid Glass and Neo-Brutal remain. `swiss` and `monolight` were removed; saved settings with those ids are aliased to `daylight` (`ALIAS` in `theme.js`).

Colour blind rules: gain `#14498A` (deep blue, relative luminance 0.067), loss `#A94A0A` (orange, 0.134); they differ in lightness as well as hue, and every gain/loss still carries an arrow and sign. Heatmap tiles: up `#CFDDE8 -> #6C97C4`, down `#EBD3B8 -> #E8A468` (loss tiles also hatched).

Contrast ratios (WCAG, foreground on background). Text needs >= 4.5, graphics >= 3.
```
text      bg      12.14
text      panel   12.92
text      raised  13.37
muted     bg       6.28
muted     panel    6.69
muted     raised   6.92
dim       bg       4.91
dim       panel    5.23
dim       raised   5.41
accent    bg       7.17
accent    panel    7.63
accent    raised   7.90
gain      bg       7.39
gain      panel    7.87
gain      raised   8.14
loss      bg       4.73
loss      panel    5.04
loss      raised   5.21
warn      bg       5.17
warn      panel    5.51
warn      raised   5.70
sma50     bg       4.96
sma50     panel    5.28
sma50     raised   5.46
sma200    bg       4.86
sma200    panel    5.18
sma200    raised   5.36
slabink   slab    12.14
slabmuted slab     8.66
slabdim   slab     6.30
slabgain  slab     7.40
slabloss  slab     7.09
slabwarn  slab     8.74
slabmodel slab     7.05
onacc     accent   7.69
tileink   upHi     4.80
tileink   dnHi     6.95
tileink   upLo    10.60
tileink   dnLo    10.17
tileink   none    10.06
bord      panel    1.91
gain      dnHi     4.23
upHi      panel    2.69
dnHi      panel    1.86
gain      loss     1.56
L gain 0.06748787673452468 L loss 0.13354489560710553 tile 0.29306884810198386 0.4470620016609374
```

Notes
- `--strong` (control borders) is ink at 60% over the panel, about 3.4:1; hairlines (`--hair`, 16%) are decorative only.
- Hard-coded whites fixed: `.btn.primary`, `.stag`, `.btn.busy` bar (now `var(--on-accent, #fff)`), picker preview panel, daylight panel background, tile drop shadow. Charts, globe and web read theme variables only; no literals found.
- Not touched (out of scope): Liquid Glass and Neo-Brutal still use white panels.
