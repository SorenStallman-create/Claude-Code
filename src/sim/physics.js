import {
  GALAXY_MU,
  SOFTENING,
  BH_MU_PER_RADIUS,
  BH_REACH,
  MAX_STEP,
  MAX_SUBSTEPS,
} from './constants'

export const bhMu = (radius) => radius * BH_MU_PER_RADIUS

/**
 * Circular orbit speed around the galactic core at distance r. Used to launch
 * new planets on a stable orbit so they don't immediately fall in.
 */
export const circularSpeed = (r) => Math.sqrt(GALAXY_MU / Math.max(r, 1))

/**
 * Accelerate `body` toward the core and every black hole. Writes into
 * `body.vel`; positions are integrated by the caller.
 */
function applyGravity(body, blackHoles, dt) {
  const { pos, vel } = body

  // Galactic core, softened so the centre isn't a singularity.
  const r2 = pos.x * pos.x + pos.y * pos.y + pos.z * pos.z + SOFTENING * SOFTENING
  const invR3 = 1 / (r2 * Math.sqrt(r2))
  let ax = -GALAXY_MU * pos.x * invR3
  let ay = -GALAXY_MU * pos.y * invR3
  let az = -GALAXY_MU * pos.z * invR3

  for (let i = 0; i < blackHoles.length; i++) {
    const bh = blackHoles[i]
    const dx = bh.pos.x - pos.x
    const dy = bh.pos.y - pos.y
    const dz = bh.pos.z - pos.z
    const d2 = dx * dx + dy * dy + dz * dz
    if (d2 > BH_REACH * BH_REACH) continue

    const soft = d2 + SOFTENING * SOFTENING
    const f = bhMu(bh.radius) / (soft * Math.sqrt(soft))
    ax += dx * f
    ay += dy * f
    az += dz * f
  }

  vel.x += ax * dt
  vel.y += ay * dt
  vel.z += az * dt
}

/**
 * Advance one planet by `dt` seconds using semi-implicit Euler. Stable enough
 * for our purposes and cheap, provided dt stays small — see stepSimulation.
 */
function integrate(body, blackHoles, dt) {
  applyGravity(body, blackHoles, dt)
  body.pos.x += body.vel.x * dt
  body.pos.y += body.vel.y * dt
  body.pos.z += body.vel.z * dt

  // Gentle damping pulls bodies back toward the disc so the scene stays readable.
  body.vel.y -= body.pos.y * 0.6 * dt
}

/**
 * Returns the black hole currently swallowing `body`, or null. A planet is
 * considered captured once it crosses 1.35x the horizon radius.
 */
export function findCaptor(body, blackHoles) {
  for (let i = 0; i < blackHoles.length; i++) {
    const bh = blackHoles[i]
    const dx = bh.pos.x - body.pos.x
    const dy = bh.pos.y - body.pos.y
    const dz = bh.pos.z - body.pos.z
    const capture = bh.radius * 1.35
    if (dx * dx + dy * dy + dz * dz < capture * capture) return bh
  }
  return null
}

/**
 * Split `dt` into fixed substeps so high simulation speeds don't blow up the
 * integrator, then advance every planet.
 */
export function stepSimulation(planets, blackHoles, dt) {
  if (dt <= 0) return
  const steps = Math.min(MAX_SUBSTEPS, Math.max(1, Math.ceil(dt / MAX_STEP)))
  const h = dt / steps

  for (let s = 0; s < steps; s++) {
    for (let i = 0; i < planets.length; i++) {
      const p = planets[i]
      if (p.absorbing) continue
      integrate(p, blackHoles, h)
    }
  }
}
