# Design skills used in the Mosaic redesign

Skills live in `.claude/skills/` (see `VENDORED.md`; scripts were not vendored, so none were run). This table lists only what was
applied or checked for the `liquid` theme and the Watchlist row sheet. Other redesign work is not covered here.

| Skill | Read how far | What it guided | Not done / caveat |
|---|---|---|---|
| frontend-design | in full | Avoid the generic dark+accent or cream+terracotta defaults: `liquid` is a bright pastel glass world, distinct from the dark `aurora` and `ocean`. Plan, build, screenshot, cut. | No written token plan beyond the CSS block. |
| impeccable | SKILL.md only (reference/*.md not read, launcher not run) | "Operate" mode: precision over expression, so panels stay dense and legible under glass. Checked at the shipped size (1440x900). | No `critique` / `audit` command run. |
| emil-emil-design-eng | SKILL.md, easing and component sections | Press scale .95-.97 on `:active`, strong ease-out for the panel rise, spring curve only on hover/press/pill pop, UI motion kept under about 300 ms (entrance 520 ms), `prefers-reduced-motion` fallbacks. | Row flash and panel reveal in other themes were not touched or re-checked here. |
| oil-ui | SKILL.md, scope and routing tables | Screenshot critique loop on Overview, Chart, Globe and the picker. Fixes it produced: rail buttons clipped, hard-edged orbs, square segmented indicator, loss colour under 4.5:1. | Its comparison-page and screenshot scripts were not run; I used my own Playwright script. |
| taste-skill | house rules and section list | Hover micro-animation and one staggered entrance moment; theme should embody a style, not recolour one. | It targets landing pages; its checker and finish gate were not run. |
| brand-identity | not used | Nothing applied. Contrast and colour-blind checks were my own WCAG script: text >= 4.5:1 on the darkest plain panel pixel (measured about 4.9 to 12), gain/loss luminance ratio about 1.5, plus arrows and signs. | Wordmark and palette sets were not generated with the skill. |

`bilalgursen/liquid-glass` was vetted and not vendored (React/Tailwind/WebGL kit, see `VENDORED.md`); the glass look is plain CSS in `themes.css`.
