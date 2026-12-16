# Themes audit: dark directions (amber-dense, matrix-cyan, paper-tape, hud-node)

Generated from `themes.css` by an ad-hoc script using the WCAG 2.x relative-luminance formula and the Machado 2009 deuteranopia/protanopia matrices from `mosaic-terminal/tools/cvd_check.py`. Pass thresholds: text 4.5:1; borders, focus ring, chart lines and fills 3:1. Translucent surfaces (matrix-cyan glass) are composited over the brightest point of the page gradient, the worst case. Heatmap tile labels are drawn in `--tile-ink` on these four themes, so tiles are scored against it.

Gain is blue and loss is orange everywhere, and the two differ in lightness as well as hue (see the gain/loss rows). Every gain/loss in the markup also carries an arrow and a sign.


## amber-dense

| Surface | Pair | fg | bg | Ratio | Need | Pass |
|---|---|---|---|---|---|---|
| bg (tape/rail/status/vhead) | text | #FFB84D | #000000 | 12.22 | 4.5 | yes |
| bg (tape/rail/status/vhead) | muted | #E8A43E | #000000 | 9.81 | 4.5 | yes |
| bg (tape/rail/status/vhead) | dim | #C28A38 | #000000 | 6.99 | 4.5 | yes |
| bg (tape/rail/status/vhead) | accent | #FFB000 | #000000 | 11.46 | 4.5 | yes |
| bg (tape/rail/status/vhead) | model | #FFB000 | #000000 | 11.46 | 4.5 | yes |
| bg (tape/rail/status/vhead) | gain | #6DBBFF | #000000 | 10.20 | 4.5 | yes |
| bg (tape/rail/status/vhead) | loss | #FF5F1F | #000000 | 6.91 | 4.5 | yes |
| bg (tape/rail/status/vhead) | warn | #FFEA70 | #000000 | 17.26 | 4.5 | yes |
| panel | text | #FFB84D | #070500 | 11.85 | 4.5 | yes |
| panel | muted | #E8A43E | #070500 | 9.52 | 4.5 | yes |
| panel | dim | #C28A38 | #070500 | 6.78 | 4.5 | yes |
| panel | accent | #FFB000 | #070500 | 11.12 | 4.5 | yes |
| panel | model | #FFB000 | #070500 | 11.12 | 4.5 | yes |
| panel | gain | #6DBBFF | #070500 | 9.90 | 4.5 | yes |
| panel | loss | #FF5F1F | #070500 | 6.70 | 4.5 | yes |
| panel | warn | #FFEA70 | #070500 | 16.74 | 4.5 | yes |
| slab | slab-ink | #FFF1D6 | #3A2600 | 12.91 | 4.5 | yes |
| slab | slab-muted | #E9CB92 | #3A2600 | 9.21 | 4.5 | yes |
| slab | slab-dim | #DDBE80 | #3A2600 | 8.06 | 4.5 | yes |
| slab | slab-gain | #86CCFF | #3A2600 | 8.30 | 4.5 | yes |
| slab | slab-loss | #FF8A3D | #3A2600 | 6.15 | 4.5 | yes |
| slab | slab-warn | #FFEA70 | #3A2600 | 11.84 | 4.5 | yes |
| slab | slab-model | #FFC46B | #3A2600 | 9.17 | 4.5 | yes |
| button | primary on-accent/accent | #000000 | #FFB000 | 11.46 | 4.5 | yes |
| button | text on ground | #FFB84D | #000000 | 12.22 | 4.5 | yes |
| button | ghost muted | #E8A43E | #000000 | 9.81 | 4.5 | yes |
| input/button border | strong vs ground | #8C6612 | #000000 | 4.02 | 3 | yes |
| input/button border | strong vs panel | #8C6612 | #070500 | 3.90 | 3 | yes |
| panel border | pn-bd vs ground | #7F5C10 | #000000 | 3.44 | 3 | yes |
| panel border | pn-bd vs panel | #7F5C10 | #070500 | 3.34 | 3 | yes |
| input | text on ground | #FFB84D | #000000 | 12.22 | 4.5 | yes |
| focus | focus vs ground | #FFFFFF | #000000 | 21.00 | 3 | yes |
| focus | focus vs panel | #FFFFFF | #070500 | 20.37 | 3 | yes |
| focus | focus on slab | #FFFFFF | #3A2600 | 14.41 | 3 | yes |
| tooltip | text | #FFB84D | #16110A | 10.92 | 4.5 | yes |
| tooltip | muted | #E8A43E | #16110A | 8.77 | 4.5 | yes |
| tooltip | dim | #C28A38 | #16110A | 6.25 | 4.5 | yes |
| tooltip | gain | #6DBBFF | #16110A | 9.12 | 4.5 | yes |
| tooltip | loss | #FF5F1F | #16110A | 6.18 | 4.5 | yes |
| tooltip | warn | #FFEA70 | #16110A | 15.42 | 4.5 | yes |
| tooltip | border strong vs tip | #8C6612 | #16110A | 3.60 | 3 | yes |
| chart line (on panel) | gain | #6DBBFF | #070500 | 9.90 | 3 | yes |
| chart line (on panel) | loss | #FF5F1F | #070500 | 6.70 | 3 | yes |
| chart line (on panel) | model | #FFB000 | #070500 | 11.12 | 3 | yes |
| chart line (on panel) | bench | #FFE2A8 | #070500 | 16.20 | 3 | yes |
| chart line (on panel) | sma50 | #4DD6B8 | #070500 | 11.28 | 3 | yes |
| chart line (on panel) | sma200 | #D0D0D0 | #070500 | 13.21 | 3 | yes |
| chart line (on panel) | cross | #FFFFFF | #070500 | 20.37 | 3 | yes |
| chart line (on panel) | tick | #FFB84D | #070500 | 11.85 | 3 | yes |
| chart line (on panel) | accent | #FFB000 | #070500 | 11.12 | 3 | yes |
| heatmap tile | tile-up-lo vs tile-ink | #000000 | #A9D6FF | 13.75 | 4.5 | yes |
| heatmap tile | tile-up-hi vs tile-ink | #000000 | #2F7AD6 | 4.88 | 4.5 | yes |
| heatmap tile | tile-dn-lo vs tile-ink | #000000 | #FFBC82 | 12.77 | 4.5 | yes |
| heatmap tile | tile-dn-hi vs tile-ink | #000000 | #FF8A3A | 8.95 | 4.5 | yes |
| heatmap tile | tile-none vs tile-ink | #000000 | #A08E66 | 6.56 | 4.5 | yes |
| globe (on bg) | model | #FFB000 | #000000 | 11.46 | 4.5 | yes |
| globe (on bg) | fill | #FFB000 | #000000 | 11.46 | 3 | yes |
| globe (on bg) | text | #FFB84D | #000000 | 12.22 | 4.5 | yes |
| globe (on bg) | dim | #C28A38 | #000000 | 6.99 | 4.5 | yes |
| gain/loss | lum ratio gain vs loss |  |  | 1.48 | 1.3 | yes |
| gain/loss | lum ratio slab |  |  | 1.35 | 1.3 | yes |
| gain/loss | lum ratio tile hi |  |  | 1.84 | 1.3 | yes |
| gain/loss | lum ratio tile lo |  |  | 1.08 | 1 | yes |

Colour-blind separation (CIE76 deltaE after simulation; larger is better, >25 is clearly separable):

| Sim | Pair | deltaE |
|---|---|---|
| deut | gain vs loss | 111 |
| deut | accent vs loss | 19 |
| deut | accent vs gain | 123 |
| deut | model vs loss | 19 |
| deut | model vs gain | 123 |
| deut | text vs loss | 16 |
| deut | tile-up-hi vs tile-dn-hi | 122 |
| deut | sma50 vs gain | 45 |
| deut | sma50 vs loss | 67 |
| prot | gain vs loss | 94 |
| prot | accent vs loss | 29 |
| prot | accent vs gain | 112 |
| prot | model vs loss | 29 |
| prot | model vs gain | 112 |
| prot | text vs loss | 25 |
| prot | tile-up-hi vs tile-dn-hi | 107 |
| prot | sma50 vs gain | 47 |
| prot | sma50 vs loss | 53 |


## matrix-cyan

| Surface | Pair | fg | bg | Ratio | Need | Pass |
|---|---|---|---|---|---|---|
| bg (tape/rail/status/vhead) | text | #DDF8FF | #02060A | 18.34 | 4.5 | yes |
| bg (tape/rail/status/vhead) | muted | #B0E6F4 | #02060A | 14.98 | 4.5 | yes |
| bg (tape/rail/status/vhead) | dim | #88C9DC | #02060A | 11.07 | 4.5 | yes |
| bg (tape/rail/status/vhead) | accent | #2EE6D6 | #02060A | 12.98 | 4.5 | yes |
| bg (tape/rail/status/vhead) | model | #4DEBDD | #02060A | 13.79 | 4.5 | yes |
| bg (tape/rail/status/vhead) | gain | #A4C0FF | #02060A | 11.19 | 4.5 | yes |
| bg (tape/rail/status/vhead) | loss | #FF7A00 | #02060A | 7.78 | 4.5 | yes |
| bg (tape/rail/status/vhead) | warn | #FFE14D | #02060A | 15.61 | 4.5 | yes |
| bg (page glow) (tape/rail/status/vhead) | text | #DDF8FF | #062231 | 14.73 | 4.5 | yes |
| bg (page glow) (tape/rail/status/vhead) | muted | #B0E6F4 | #062231 | 12.03 | 4.5 | yes |
| bg (page glow) (tape/rail/status/vhead) | dim | #88C9DC | #062231 | 8.89 | 4.5 | yes |
| bg (page glow) (tape/rail/status/vhead) | accent | #2EE6D6 | #062231 | 10.42 | 4.5 | yes |
| bg (page glow) (tape/rail/status/vhead) | model | #4DEBDD | #062231 | 11.07 | 4.5 | yes |
| bg (page glow) (tape/rail/status/vhead) | gain | #A4C0FF | #062231 | 8.99 | 4.5 | yes |
| bg (page glow) (tape/rail/status/vhead) | loss | #FF7A00 | #062231 | 6.25 | 4.5 | yes |
| bg (page glow) (tape/rail/status/vhead) | warn | #FFE14D | #062231 | 12.54 | 4.5 | yes |
| panel | text | #DDF8FF | #081E2B | 15.32 | 4.5 | yes |
| panel | muted | #B0E6F4 | #081E2B | 12.51 | 4.5 | yes |
| panel | dim | #88C9DC | #081E2B | 9.24 | 4.5 | yes |
| panel | accent | #2EE6D6 | #081E2B | 10.84 | 4.5 | yes |
| panel | model | #4DEBDD | #081E2B | 11.51 | 4.5 | yes |
| panel | gain | #A4C0FF | #081E2B | 9.35 | 4.5 | yes |
| panel | loss | #FF7A00 | #081E2B | 6.50 | 4.5 | yes |
| panel | warn | #FFE14D | #081E2B | 13.04 | 4.5 | yes |
| slab | slab-ink | #E8FBFF | #0A3450 | 12.14 | 4.5 | yes |
| slab | slab-muted | #B0DEEE | #0A3450 | 8.97 | 4.5 | yes |
| slab | slab-dim | #94CBE0 | #0A3450 | 7.33 | 4.5 | yes |
| slab | slab-gain | #B4CCFF | #0A3450 | 8.04 | 4.5 | yes |
| slab | slab-loss | #FF8A2B | #0A3450 | 5.51 | 4.5 | yes |
| slab | slab-warn | #FFE14D | #0A3450 | 9.96 | 4.5 | yes |
| slab | slab-model | #7FF2E6 | #0A3450 | 9.72 | 4.5 | yes |
| button | primary on-accent/accent | #00161A | #2EE6D6 | 11.87 | 4.5 | yes |
| button | text on ground | #DDF8FF | #062231 | 14.73 | 4.5 | yes |
| button | ghost muted | #B0E6F4 | #062231 | 12.03 | 4.5 | yes |
| input/button border | strong vs ground | #3F7E96 | #062231 | 3.60 | 3 | yes |
| input/button border | strong vs panel | #3F7E96 | #081E2B | 3.75 | 3 | yes |
| panel border | pn-bd vs ground | #407D95 | #062231 | 3.58 | 3 | yes |
| panel border | pn-bd vs panel | #407D95 | #081E2B | 3.72 | 3 | yes |
| input | text on ground | #DDF8FF | #062231 | 14.73 | 4.5 | yes |
| focus | focus vs ground | #FFFFFF | #062231 | 16.32 | 3 | yes |
| focus | focus vs panel | #FFFFFF | #081E2B | 16.98 | 3 | yes |
| focus | focus on slab | #FFFFFF | #0A3450 | 12.96 | 3 | yes |
| tooltip | text | #DDF8FF | #0D2231 | 14.68 | 4.5 | yes |
| tooltip | muted | #B0E6F4 | #0D2231 | 11.99 | 4.5 | yes |
| tooltip | dim | #88C9DC | #0D2231 | 8.86 | 4.5 | yes |
| tooltip | gain | #A4C0FF | #0D2231 | 8.96 | 4.5 | yes |
| tooltip | loss | #FF7A00 | #0D2231 | 6.23 | 4.5 | yes |
| tooltip | warn | #FFE14D | #0D2231 | 12.50 | 4.5 | yes |
| tooltip | border strong vs tip | #3F7E96 | #0D2231 | 3.59 | 3 | yes |
| chart line (on panel) | gain | #A4C0FF | #081E2B | 9.35 | 3 | yes |
| chart line (on panel) | loss | #FF7A00 | #081E2B | 6.50 | 3 | yes |
| chart line (on panel) | model | #4DEBDD | #081E2B | 11.51 | 3 | yes |
| chart line (on panel) | bench | #DDF8FF | #081E2B | 15.32 | 3 | yes |
| chart line (on panel) | sma50 | #E8D8A0 | #081E2B | 11.93 | 3 | yes |
| chart line (on panel) | sma200 | #9DB4C2 | #081E2B | 7.88 | 3 | yes |
| chart line (on panel) | cross | #FFFFFF | #081E2B | 16.98 | 3 | yes |
| chart line (on panel) | tick | #7DF3E8 | #081E2B | 12.82 | 3 | yes |
| chart line (on panel) | accent | #2EE6D6 | #081E2B | 10.84 | 3 | yes |
| heatmap tile | tile-up-lo vs tile-ink | #02060A | #B9CEFF | 12.91 | 4.5 | yes |
| heatmap tile | tile-up-hi vs tile-ink | #02060A | #4A80F0 | 5.46 | 4.5 | yes |
| heatmap tile | tile-dn-lo vs tile-ink | #02060A | #FFBE80 | 12.52 | 4.5 | yes |
| heatmap tile | tile-dn-hi vs tile-ink | #02060A | #FF7A00 | 7.78 | 4.5 | yes |
| heatmap tile | tile-none vs tile-ink | #02060A | #7E9DB0 | 7.10 | 4.5 | yes |
| globe (on bg) | model | #4DEBDD | #02060A | 13.79 | 4.5 | yes |
| globe (on bg) | fill | #1BC8BC | #02060A | 9.71 | 3 | yes |
| globe (on bg) | text | #DDF8FF | #02060A | 18.34 | 4.5 | yes |
| globe (on bg) | dim | #88C9DC | #02060A | 11.07 | 4.5 | yes |
| gain/loss | lum ratio gain vs loss |  |  | 1.44 | 1.3 | yes |
| gain/loss | lum ratio slab |  |  | 1.46 | 1.3 | yes |
| gain/loss | lum ratio tile hi |  |  | 1.43 | 1.3 | yes |
| gain/loss | lum ratio tile lo |  |  | 1.03 | 1 | yes |

Colour-blind separation (CIE76 deltaE after simulation; larger is better, >25 is clearly separable):

| Sim | Pair | deltaE |
|---|---|---|
| deut | gain vs loss | 108 |
| deut | accent vs loss | 82 |
| deut | accent vs gain | 27 |
| deut | model vs loss | 83 |
| deut | model vs gain | 27 |
| deut | text vs loss | 84 |
| deut | tile-up-hi vs tile-dn-hi | 139 |
| deut | sma50 vs gain | 66 |
| deut | sma50 vs loss | 46 |
| prot | gain vs loss | 97 |
| prot | accent vs loss | 68 |
| prot | accent vs gain | 34 |
| prot | model vs loss | 69 |
| prot | model vs gain | 34 |
| prot | text vs loss | 78 |
| prot | tile-up-hi vs tile-dn-hi | 123 |
| prot | sma50 vs gain | 62 |
| prot | sma50 vs loss | 42 |


## paper-tape

| Surface | Pair | fg | bg | Ratio | Need | Pass |
|---|---|---|---|---|---|---|
| bg (tape/rail/status/vhead) | text | #F7F3E8 | #2B2B2B | 12.77 | 4.5 | yes |
| bg (tape/rail/status/vhead) | muted | #E0DBCB | #2B2B2B | 10.22 | 4.5 | yes |
| bg (tape/rail/status/vhead) | dim | #BEB8A7 | #2B2B2B | 7.15 | 4.5 | yes |
| bg (tape/rail/status/vhead) | accent | #FFD23F | #2B2B2B | 9.81 | 4.5 | yes |
| bg (tape/rail/status/vhead) | model | #FFD23F | #2B2B2B | 9.81 | 4.5 | yes |
| bg (tape/rail/status/vhead) | gain | #A8D2FF | #2B2B2B | 8.99 | 4.5 | yes |
| bg (tape/rail/status/vhead) | loss | #FF8426 | #2B2B2B | 5.79 | 4.5 | yes |
| bg (tape/rail/status/vhead) | warn | #FFD23F | #2B2B2B | 9.81 | 4.5 | yes |
| panel | text | #F7F3E8 | #323230 | 11.59 | 4.5 | yes |
| panel | muted | #E0DBCB | #323230 | 9.28 | 4.5 | yes |
| panel | dim | #BEB8A7 | #323230 | 6.49 | 4.5 | yes |
| panel | accent | #FFD23F | #323230 | 8.90 | 4.5 | yes |
| panel | model | #FFD23F | #323230 | 8.90 | 4.5 | yes |
| panel | gain | #A8D2FF | #323230 | 8.15 | 4.5 | yes |
| panel | loss | #FF8426 | #323230 | 5.25 | 4.5 | yes |
| panel | warn | #FFD23F | #323230 | 8.90 | 4.5 | yes |
| slab | slab-ink | #1A1A1A | #F5F1E6 | 15.42 | 4.5 | yes |
| slab | slab-muted | #3A3A3A | #F5F1E6 | 10.08 | 4.5 | yes |
| slab | slab-dim | #4A4A46 | #F5F1E6 | 7.89 | 4.5 | yes |
| slab | slab-gain | #0A3A8A | #F5F1E6 | 9.37 | 4.5 | yes |
| slab | slab-loss | #B04A00 | #F5F1E6 | 4.86 | 4.5 | yes |
| slab | slab-warn | #6B4F00 | #F5F1E6 | 6.78 | 4.5 | yes |
| slab | slab-model | #6B4800 | #F5F1E6 | 7.29 | 4.5 | yes |
| button | primary on-accent/accent | #1A1A1A | #FFD23F | 12.05 | 4.5 | yes |
| button | text on ground | #F7F3E8 | #2B2B2B | 12.77 | 4.5 | yes |
| button | ghost muted | #E0DBCB | #2B2B2B | 10.22 | 4.5 | yes |
| input/button border | strong vs ground | #8E897B | #2B2B2B | 4.06 | 3 | yes |
| input/button border | strong vs panel | #8E897B | #323230 | 3.68 | 3 | yes |
| panel border | pn-bd vs ground | #8A8678 | #2B2B2B | 3.88 | 3 | yes |
| panel border | pn-bd vs panel | #8A8678 | #323230 | 3.53 | 3 | yes |
| input | text on ground | #F7F3E8 | #2B2B2B | 12.77 | 4.5 | yes |
| focus | focus vs ground | #FFD23F | #2B2B2B | 9.81 | 3 | yes |
| focus | focus vs panel | #FFD23F | #323230 | 8.90 | 3 | yes |
| focus | focus on slab | #1A1A1A | #F5F1E6 | 15.42 | 3 | yes |
| tooltip | text | #F7F3E8 | #3A3A38 | 10.28 | 4.5 | yes |
| tooltip | muted | #E0DBCB | #3A3A38 | 8.23 | 4.5 | yes |
| tooltip | dim | #BEB8A7 | #3A3A38 | 5.76 | 4.5 | yes |
| tooltip | gain | #A8D2FF | #3A3A38 | 7.23 | 4.5 | yes |
| tooltip | loss | #FF8426 | #3A3A38 | 4.66 | 4.5 | yes |
| tooltip | warn | #FFD23F | #3A3A38 | 7.89 | 4.5 | yes |
| tooltip | border strong vs tip | #8E897B | #3A3A38 | 3.26 | 3 | yes |
| chart line (on panel) | gain | #A8D2FF | #323230 | 8.15 | 3 | yes |
| chart line (on panel) | loss | #FF8426 | #323230 | 5.25 | 3 | yes |
| chart line (on panel) | model | #FFD23F | #323230 | 8.90 | 3 | yes |
| chart line (on panel) | bench | #F7F3E8 | #323230 | 11.59 | 3 | yes |
| chart line (on panel) | sma50 | #8EE3CC | #323230 | 8.57 | 3 | yes |
| chart line (on panel) | sma200 | #CFCABB | #323230 | 7.84 | 3 | yes |
| chart line (on panel) | cross | #FFFFFF | #323230 | 12.85 | 3 | yes |
| chart line (on panel) | tick | #F7F3E8 | #323230 | 11.59 | 3 | yes |
| chart line (on panel) | accent | #FFD23F | #323230 | 8.90 | 3 | yes |
| heatmap tile | tile-up-lo vs tile-ink | #101010 | #B4D8FF | 12.87 | 4.5 | yes |
| heatmap tile | tile-up-hi vs tile-ink | #101010 | #3A86E0 | 5.13 | 4.5 | yes |
| heatmap tile | tile-dn-lo vs tile-ink | #101010 | #FFC48A | 12.25 | 4.5 | yes |
| heatmap tile | tile-dn-hi vs tile-ink | #101010 | #FFA04A | 9.40 | 4.5 | yes |
| heatmap tile | tile-none vs tile-ink | #101010 | #CFCBC0 | 11.74 | 4.5 | yes |
| globe (on bg) | model | #FFD23F | #2B2B2B | 9.81 | 4.5 | yes |
| globe (on bg) | fill | #FFD23F | #2B2B2B | 9.81 | 3 | yes |
| globe (on bg) | text | #F7F3E8 | #2B2B2B | 12.77 | 4.5 | yes |
| globe (on bg) | dim | #BEB8A7 | #2B2B2B | 7.15 | 4.5 | yes |
| gain/loss | lum ratio gain vs loss |  |  | 1.55 | 1.3 | yes |
| gain/loss | lum ratio slab |  |  | 1.93 | 1.3 | yes |
| gain/loss | lum ratio tile hi |  |  | 1.83 | 1.3 | yes |
| gain/loss | lum ratio tile lo |  |  | 1.05 | 1 | yes |

Colour-blind separation (CIE76 deltaE after simulation; larger is better, >25 is clearly separable):

| Sim | Pair | deltaE |
|---|---|---|
| deut | gain vs loss | 97 |
| deut | accent vs loss | 16 |
| deut | accent vs gain | 101 |
| deut | model vs loss | 16 |
| deut | model vs gain | 101 |
| deut | text vs loss | 67 |
| deut | tile-up-hi vs tile-dn-hi | 118 |
| deut | sma50 vs gain | 29 |
| deut | sma50 vs loss | 69 |
| prot | gain vs loss | 90 |
| prot | accent vs loss | 27 |
| prot | accent vs gain | 103 |
| prot | model vs loss | 27 |
| prot | model vs gain | 103 |
| prot | text vs loss | 67 |
| prot | tile-up-hi vs tile-dn-hi | 105 |
| prot | sma50 vs gain | 31 |
| prot | sma50 vs loss | 61 |


## hud-node

| Surface | Pair | fg | bg | Ratio | Need | Pass |
|---|---|---|---|---|---|---|
| bg (tape/rail/status/vhead) | text | #E9F1EC | #000000 | 18.26 | 4.5 | yes |
| bg (tape/rail/status/vhead) | muted | #C4D0C9 | #000000 | 13.21 | 4.5 | yes |
| bg (tape/rail/status/vhead) | dim | #9AA9A1 | #000000 | 8.56 | 4.5 | yes |
| bg (tape/rail/status/vhead) | accent | #4FE3A3 | #000000 | 12.85 | 4.5 | yes |
| bg (tape/rail/status/vhead) | model | #4FE3A3 | #000000 | 12.85 | 4.5 | yes |
| bg (tape/rail/status/vhead) | gain | #8CC8FF | #000000 | 11.82 | 4.5 | yes |
| bg (tape/rail/status/vhead) | loss | #FF7A1F | #000000 | 8.06 | 4.5 | yes |
| bg (tape/rail/status/vhead) | warn | #FFE14D | #000000 | 16.13 | 4.5 | yes |
| panel | text | #E9F1EC | #050806 | 17.49 | 4.5 | yes |
| panel | muted | #C4D0C9 | #050806 | 12.66 | 4.5 | yes |
| panel | dim | #9AA9A1 | #050806 | 8.20 | 4.5 | yes |
| panel | accent | #4FE3A3 | #050806 | 12.31 | 4.5 | yes |
| panel | model | #4FE3A3 | #050806 | 12.31 | 4.5 | yes |
| panel | gain | #8CC8FF | #050806 | 11.32 | 4.5 | yes |
| panel | loss | #FF7A1F | #050806 | 7.72 | 4.5 | yes |
| panel | warn | #FFE14D | #050806 | 15.45 | 4.5 | yes |
| slab | slab-ink | #0A0F0C | #F2F5F3 | 17.61 | 4.5 | yes |
| slab | slab-muted | #2E3A33 | #F2F5F3 | 10.81 | 4.5 | yes |
| slab | slab-dim | #3C4A42 | #F2F5F3 | 8.50 | 4.5 | yes |
| slab | slab-gain | #0A3A8A | #F2F5F3 | 9.64 | 4.5 | yes |
| slab | slab-loss | #B04A00 | #F2F5F3 | 5.00 | 4.5 | yes |
| slab | slab-warn | #4D3A00 | #F2F5F3 | 9.96 | 4.5 | yes |
| slab | slab-model | #0B6B36 | #F2F5F3 | 6.03 | 4.5 | yes |
| button | primary on-accent/accent | #00140A | #4FE3A3 | 11.63 | 4.5 | yes |
| button | text on ground | #E9F1EC | #000000 | 18.26 | 4.5 | yes |
| button | ghost muted | #C4D0C9 | #000000 | 13.21 | 4.5 | yes |
| input/button border | strong vs ground | #6B7872 | #000000 | 4.55 | 3 | yes |
| input/button border | strong vs panel | #6B7872 | #050806 | 4.36 | 3 | yes |
| panel border | pn-bd vs ground | #5F6B65 | #000000 | 3.78 | 3 | yes |
| panel border | pn-bd vs panel | #5F6B65 | #050806 | 3.62 | 3 | yes |
| input | text on ground | #E9F1EC | #000000 | 18.26 | 4.5 | yes |
| focus | focus vs ground | #FFFFFF | #000000 | 21.00 | 3 | yes |
| focus | focus vs panel | #FFFFFF | #050806 | 20.12 | 3 | yes |
| focus | focus on slab | #0A0F0C | #F2F5F3 | 17.61 | 3 | yes |
| tooltip | text | #E9F1EC | #101613 | 15.93 | 4.5 | yes |
| tooltip | muted | #C4D0C9 | #101613 | 11.53 | 4.5 | yes |
| tooltip | dim | #9AA9A1 | #101613 | 7.47 | 4.5 | yes |
| tooltip | gain | #8CC8FF | #101613 | 10.31 | 4.5 | yes |
| tooltip | loss | #FF7A1F | #101613 | 7.03 | 4.5 | yes |
| tooltip | warn | #FFE14D | #101613 | 14.07 | 4.5 | yes |
| tooltip | border strong vs tip | #6B7872 | #101613 | 3.97 | 3 | yes |
| chart line (on panel) | gain | #8CC8FF | #050806 | 11.32 | 3 | yes |
| chart line (on panel) | loss | #FF7A1F | #050806 | 7.72 | 3 | yes |
| chart line (on panel) | model | #4FE3A3 | #050806 | 12.31 | 3 | yes |
| chart line (on panel) | bench | #E9F1EC | #050806 | 17.49 | 3 | yes |
| chart line (on panel) | sma50 | #4FE3A3 | #050806 | 12.31 | 3 | yes |
| chart line (on panel) | sma200 | #B8C4BD | #050806 | 11.18 | 3 | yes |
| chart line (on panel) | cross | #FFFFFF | #050806 | 20.12 | 3 | yes |
| chart line (on panel) | tick | #E9F1EC | #050806 | 17.49 | 3 | yes |
| chart line (on panel) | accent | #4FE3A3 | #050806 | 12.31 | 3 | yes |
| heatmap tile | tile-up-lo vs tile-ink | #000000 | #A9D4FF | 13.55 | 4.5 | yes |
| heatmap tile | tile-up-hi vs tile-ink | #000000 | #2F7AD6 | 4.88 | 4.5 | yes |
| heatmap tile | tile-dn-lo vs tile-ink | #000000 | #FFC48A | 13.51 | 4.5 | yes |
| heatmap tile | tile-dn-hi vs tile-ink | #000000 | #FF8A2E | 8.93 | 4.5 | yes |
| heatmap tile | tile-none vs tile-ink | #000000 | #8E9A92 | 7.19 | 4.5 | yes |
| globe (on bg) | model | #4FE3A3 | #000000 | 12.85 | 4.5 | yes |
| globe (on bg) | fill | #4FE3A3 | #000000 | 12.85 | 3 | yes |
| globe (on bg) | text | #E9F1EC | #000000 | 18.26 | 4.5 | yes |
| globe (on bg) | dim | #9AA9A1 | #000000 | 8.56 | 4.5 | yes |
| gain/loss | lum ratio gain vs loss |  |  | 1.47 | 1.3 | yes |
| gain/loss | lum ratio slab |  |  | 1.93 | 1.3 | yes |
| gain/loss | lum ratio tile hi |  |  | 1.83 | 1.3 | yes |
| gain/loss | lum ratio tile lo |  |  | 1.00 | 1 | yes |

Colour-blind separation (CIE76 deltaE after simulation; larger is better, >25 is clearly separable):

| Sim | Pair | deltaE |
|---|---|---|
| deut | gain vs loss | 105 |
| deut | accent vs loss | 54 |
| deut | accent vs gain | 51 |
| deut | model vs loss | 54 |
| deut | model vs gain | 51 |
| deut | text vs loss | 72 |
| deut | tile-up-hi vs tile-dn-hi | 126 |
| deut | sma50 vs gain | 51 |
| deut | sma50 vs loss | 54 |
| prot | gain vs loss | 95 |
| prot | accent vs loss | 44 |
| prot | accent vs gain | 57 |
| prot | model vs loss | 44 |
| prot | model vs gain | 57 |
| prot | text vs loss | 70 |
| prot | tile-up-hi vs tile-dn-hi | 113 |
| prot | sma50 vs gain | 57 |
| prot | sma50 vs loss | 44 |


## Notes and known weak points

- amber-dense: amber text vs loss orange has a low deltaE under deuteranopia (about 15). Mitigations: loss is the redder, darker orange `#FF5F1F` (lum ratio to text about 1.4), loss always has the down arrow and a minus sign, and gain is blue.
- paper-tape: accent yellow vs loss orange is close under deuteranopia (about 16); the same arrow/sign pairing applies, and accent is never used for loss/gain meaning.
- hud-node: the signal accent is mint (`#4FE3A3`), not pure green, so it separates from loss orange under deuteranopia and protanopia; it never encodes gain or loss.
- matrix-cyan: accent is aqua, gain is periwinkle (`#A4C0FF`); no green or red is used.
- Focus: amber white block (2px, 0 offset), matrix white + aqua halo, paper-tape yellow (ink-black on the cream slab), hud white square (ink-black on the slab).
- Pre-existing, out of scope: the Picks table `vs QQQ` column clips its trailing arrow at 1440 px in every theme.
