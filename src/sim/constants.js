// Tuning constants for the simulation. These are chosen to look good, not to be
// physically accurate — orbital periods land in the 3-20 second range so the
// galaxy feels alive without anyone having to wait around.

export const GALAXY_RADIUS = 60
export const DISC_THICKNESS = 2.2

// Standard gravitational parameter (G*M) of the galactic core. Circular orbit
// speed is sqrt(GALAXY_MU / r), so r=40 gives a ~16s period.
export const GALAXY_MU = 10000

// Softening length keeps accelerations finite when something falls in close.
export const SOFTENING = 3.5

// Black hole pull strength per unit of radius, and how far its influence reaches.
export const BH_MU_PER_RADIUS = 900
export const BH_REACH = 46

export const MAX_BLACK_HOLES = 8
export const STAR_COUNT = 60000
export const TRAIL_LENGTH = 160

// Physics substep size. The frame loop splits delta into steps no larger than
// this so fast simulation speeds stay stable.
export const MAX_STEP = 1 / 240
export const MAX_SUBSTEPS = 12

export const PLANET_PALETTE = [
  '#ff6b9d', '#4fc3f7', '#b388ff', '#ffd54f', '#4dd0e1',
  '#ff8a65', '#81c784', '#f06292', '#9575cd', '#64b5f6',
]
