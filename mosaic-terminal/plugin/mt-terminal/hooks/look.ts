import type { ThemeSetArgs } from 'claude-code'

import { makeColors } from './make-colors.js'
import { C } from './format.js'

// Blackish dark gray with purple accents. One mode (dark): the terminal draws its own
// colors from the band, status line and pane, and the apps draw this theme.
const { theme, problems } = makeColors({
  label: 'MT Terminal',
  id: 'mt-terminal',
  only: 'dark',
  roles: {
    accent: C.accent,
    danger: C.down,
    success: C.up,
    warning: C.warn,
    pro: C.bright,
  },
  dark: {
    gray: {
      anchors: {
        'surface-0': C.bg,
        'surface-1': C.surface,
        'surface-2': C.raised,
        'surface-3': '#2b2b38',
        'text-primary': C.text,
        'text-secondary': '#c3c3d3',
        'text-muted': C.muted,
      },
    },
    git: { added: C.up, removed: C.down, modified: C.warn, merged: C.accent, draft: C.muted },
  },
})

export const LOOK: ThemeSetArgs = { colors: theme }

/** The line that would stop Desktop painting the theme, if any. */
export const unpainted: string | undefined = problems.find(line => line.startsWith("Desktop won't paint"))
export const themeProblems: string[] = problems
