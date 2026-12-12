# Vendored design skills (2026-12-06)

From the reel Soren shared. Only the instruction files (.md) and licenses were copied; every script, binary launcher,
example site and asset was left out on purpose (not vetted). Commands in these skills that call `scripts/...` will not run:
use the matching reference .md by hand instead.

| Folder | Source | License |
|---|---|---|
| impeccable | github.com/pbakaus/impeccable (.claude/skills/impeccable) | Apache-2.0 |
| taste-skill | github.com/Leonxlnx/taste-skill | MIT |
| emil-animate, emil-emil-design-eng, emil-improve-animations, emil-break-ui | github.com/emilkowalski/skills | MIT |
| oil-ui | github.com/oil-oil/oil-ui | MIT |
| brand-identity | github.com/fatihaydost/brand-identity-skill | MIT |
| dimensional-drawing | github.com/enesozturk/dimensional-drawing | MIT |
| frontend-design | github.com/anthropics/skills (skills/frontend-design) | Apache-2.0 (LICENSE.txt) |

Skipped: Stageshow (landing-page demos, not this app), Awwwards MCP (runs third-party code; references only, optional).
Mosaic app work: read impeccable + taste-skill before UI changes, emil-* before motion.

2026-12-12: added frontend-design (read in full, guidance only, no scripts). Vetted and NOT vendored: bilalgursen/liquid-glass (MIT) is a React 19 + Tailwind v4 + WebGL component-kit installer, not general design guidance; Mosaic is vanilla JS, so the glass look is built as the `liquid` theme in themes.css instead.
