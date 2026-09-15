# Galaxy — Interactive Stellar Sandbox

A 60,000-star spiral galaxy you can drop planets and black holes into, built with
React, Three.js, and hand-written GLSL. Planets orbit under real gravity, black
holes warp the starfield around them and tear planets apart.

---

## Just want to see it? (no install, no server)

Download **[`galaxy.html`](./galaxy.html)** and double-click it.

That one file contains everything — React, Three.js, the shaders, the CSS. It
opens straight from your filesystem in any modern browser. Nothing to install,
no terminal, no `localhost` to reach.

> On GitHub: click `galaxy.html` → the **Download raw file** button → open the
> downloaded file.

## Running the dev server instead

Only needed if you want to change the code.

```bash
npm install
npm run dev      # http://localhost:3000
```

```bash
npm run build    # rebuilds dist/ and refreshes galaxy.html
```

---

## Controls

| Action | How |
| --- | --- |
| Orbit the camera | Drag |
| Zoom | Scroll |
| Add a planet | <kbd>P</kbd> (or the button), then click the galactic plane |
| Add a black hole | <kbd>B</kbd>, then click |
| Place several in a row | Hold <kbd>Shift</kbd> while clicking |
| Cancel the armed tool | <kbd>Esc</kbd> |
| Show/hide orbit trails | <kbd>O</kbd> |
| Pause / resume | <kbd>Space</kbd> |
| Speed 0.25× … 4× | <kbd>1</kbd>–<kbd>5</kbd> |
| Clear everything | <kbd>C</kbd> |

Dragging the camera never places anything — a click only counts if the pointer
moved less than a few pixels.

---

## What's actually happening

**The galaxy** is a single draw call: 60,000 points with a custom vertex shader.
Four spiral arms plus a spherical bulge, coloured on a radial ramp from warm
white through blue and violet to a magenta rim. Stars twinkle, drift vertically,
and the disc rotates differentially — the core sweeps round faster than the rim.

**Black holes deform the starfield on the GPU.** Their positions and radii are
uploaded as uniforms, and the vertex shader drags every nearby star inward,
swirls it tangentially, heats its colour toward the accretion glow, and culls it
entirely once it crosses the horizon. That is what sells the light-bending: the
sky genuinely bends around them, at zero CPU cost.

**The accretion disk** is a shader on a tilted annulus: layered value noise
sheared by differential rotation into filaments, white-hot at the inner edge
cooling to ember red, with relativistic beaming that brightens whichever limb is
rotating toward your camera. A billboarded photon ring keeps it reading
correctly from every angle.

**Planets** integrate real gravity — a softened central mass plus every black
hole within range — using semi-implicit Euler with substeps, so cranking the
speed slider to 4× doesn't blow the integrator up. New planets launch on a
near-circular orbit, then get genuinely perturbed by anything you add nearby.

**Getting eaten** stretches the planet along the axis pointing at the hole while
it spirals in, fading out behind an expanding shockwave — spaghettification, on
a 0.9 second timeline.

**The backdrop** is an inverted sphere running 5-octave fbm noise for the nebula,
with sparse pinpoint stars punched out of high-power white noise.

---

## Performance notes

A few decisions that keep it at 60fps:

- **Nothing that moves lives in React state.** Positions and velocities are
  mutated in place on plain objects; React only re-renders when something is
  added or removed. The naive version of this calls `setState` every frame and
  re-renders the entire scene 60 times a second.
- **No per-object lights.** Planets and black holes are emissive with additive
  glow sprites. Giving each one a real `pointLight` would mean ~30 dynamic
  lights in a forward renderer.
- **Trails are preallocated ring buffers** updated with `copyWithin` and a draw
  range, not arrays rebuilt each frame.
- **The stats panel polls a mutable ref** on a timer rather than receiving
  props, so the counters never re-render the canvas.
- **Bloom is faked with additive sprites** instead of a post-processing pass —
  same look, no extra render targets, no extra dependency.

---

## Layout

```
src/
  sim/
    constants.js     tuning values (masses, star count, trail length)
    physics.js       gravity, integration, capture tests
  scene/
    Scene.jsx        orchestration, placement raycasting, the frame loop
    Galaxy.jsx       60k-star shader field
    Nebula.jsx       fbm backdrop
    Planet.jsx       body, atmosphere, glow, trail, death animation
    BlackHole.jsx    horizon, accretion disk, photon ring
    PlacementGhost.jsx
  ui/
    ControlPanel.jsx glassmorphism panel
scripts/
  bundle.mjs         copies the inlined build to galaxy.html
```

Built with React 18, Three.js 0.160, @react-three/fiber, and Vite.
