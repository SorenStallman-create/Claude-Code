import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import * as THREE from 'three'
import Galaxy from './Galaxy'
import Nebula from './Nebula'
import Planet from './Planet'
import BlackHole from './BlackHole'
import PlacementGhost from './PlacementGhost'
import { stepSimulation, findCaptor, circularSpeed } from '../sim/physics'
import { GALAXY_RADIUS, PLANET_PALETTE, MAX_BLACK_HOLES, STAR_COUNT } from '../sim/constants'

const ABSORB_TIME = 0.9
const DRAG_SLOP = 6 // px of pointer movement that still counts as a click
const UP = new THREE.Vector3(0, 1, 0)

let nextId = 1

function makePlanet(point) {
  let r = Math.hypot(point.x, point.z)
  if (r < 6) {
    // Nudge clicks near the core outward so the planet has somewhere to orbit.
    const a = Math.random() * Math.PI * 2
    point.set(Math.cos(a) * 8, point.y, Math.sin(a) * 8)
    r = 8
  }

  // Launch on a near-circular orbit in the same direction the galaxy spins.
  const speed = circularSpeed(r) * (0.92 + Math.random() * 0.16)
  const vel = new THREE.Vector3((-point.z / r) * speed, 0, (point.x / r) * speed)

  return {
    kind: 'planet',
    id: nextId++,
    pos: point.clone(),
    vel,
    radius: 0.9 + Math.random() * 1.6,
    color: PLANET_PALETTE[Math.floor(Math.random() * PLANET_PALETTE.length)],
    spin: 0.3 + Math.random() * 0.9,
    axialTilt: (Math.random() - 0.5) * 0.8,
    hasRing: Math.random() < 0.3,
    absorbing: false,
    absorbProgress: 0,
    captor: null,
    absorbFrom: new THREE.Vector3(),
  }
}

function makeBlackHole(point) {
  return {
    kind: 'blackhole',
    id: nextId++,
    pos: point.clone(),
    radius: 2.6 + Math.random() * 2.2,
    tilt: (Math.random() - 0.5) * 1.1,
    roll: Math.random() * Math.PI,
    spin: 0.7 + Math.random() * 0.8,
    phase: Math.random() * Math.PI * 2,
  }
}

export default function Scene({ mode, modeRef, setMode, showTrails, speed, paused, statsRef, apiRef }) {
  const [planets, setPlanets] = useState([])
  const [blackHoles, setBlackHoles] = useState([])

  const planetsRef = useRef(planets)
  const blackHolesRef = useRef(blackHoles)
  const speedRef = useRef(speed)
  const ghostRef = useRef()
  const controlsRef = useRef()

  planetsRef.current = planets
  blackHolesRef.current = blackHoles
  speedRef.current = paused ? 0 : speed

  const { camera, gl } = useThree()

  const plane = useMemo(() => new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), [])
  const raycaster = useMemo(() => new THREE.Raycaster(), [])
  const pointer = useMemo(() => new THREE.Vector2(), [])
  const hit = useMemo(() => new THREE.Vector3(), [])
  const tmp = useMemo(() => new THREE.Vector3(), [])

  /** Raycast the pointer onto the galactic plane. Returns null if it misses. */
  const projectToPlane = useCallback(
    (event, out) => {
      const rect = gl.domElement.getBoundingClientRect()
      pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1
      pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1
      raycaster.setFromCamera(pointer, camera)
      // intersectPlane returns null when the ray is parallel to or facing away
      // from the plane -- the original code ignored this and placed at (0,0,0).
      return raycaster.ray.intersectPlane(plane, out)
    },
    [camera, gl, plane, pointer, raycaster]
  )

  // ------------------------------------------------------------ placement
  // Attached once. The armed tool is read from modeRef at event time rather
  // than captured in the closure, so the listeners never need re-binding.
  useEffect(() => {
    const canvas = gl.domElement
    const down = { x: 0, y: 0, valid: false }

    const onPointerDown = (e) => {
      down.x = e.clientX
      down.y = e.clientY
      down.valid = e.button === 0
    }

    const onPointerMove = (e) => {
      const ghost = ghostRef.current
      if (!ghost) return
      if (modeRef.current === 'view') {
        ghost.visible = false
        return
      }
      const point = projectToPlane(e, hit)
      ghost.visible = !!point
      if (point) ghost.position.copy(point)
    }

    const onPointerUp = (e) => {
      const armed = modeRef.current
      if (!down.valid || armed === 'view') return
      down.valid = false
      // Ignore the pointer-up that ends a camera drag.
      if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > DRAG_SLOP) return

      // Misses the galactic plane entirely (ray parallel to it, or aimed at
      // empty sky) -- leave the tool armed rather than placing at the origin.
      const point = projectToPlane(e, hit)
      if (!point) return

      if (armed === 'planet') {
        setPlanets((list) => [...list, makePlanet(point)])
      } else if (armed === 'blackhole') {
        if (blackHolesRef.current.length >= MAX_BLACK_HOLES) return
        setBlackHoles((list) => [...list, makeBlackHole(point)])
      }

      // Shift keeps the tool armed so you can drop several in a row.
      if (!e.shiftKey) setMode('view')
    }

    canvas.addEventListener('pointerdown', onPointerDown)
    canvas.addEventListener('pointermove', onPointerMove)
    canvas.addEventListener('pointerup', onPointerUp)
    return () => {
      canvas.removeEventListener('pointerdown', onPointerDown)
      canvas.removeEventListener('pointermove', onPointerMove)
      canvas.removeEventListener('pointerup', onPointerUp)
    }
  }, [gl, modeRef, setMode, projectToPlane, hit])

  // ------------------------------------------------------------ public API
  useEffect(() => {
    apiRef.current = {
      clear: () => {
        setPlanets([])
        setBlackHoles([])
      },
      seed: () => {
        const list = []
        for (let i = 0; i < 6; i++) {
          const r = 12 + i * 7 + Math.random() * 4
          const a = Math.random() * Math.PI * 2
          list.push(makePlanet(new THREE.Vector3(Math.cos(a) * r, 0, Math.sin(a) * r)))
        }
        setPlanets((prev) => [...prev, ...list])
      },
    }
  }, [apiRef])

  // ------------------------------------------------------------ camera intro
  // OrbitControls writes the camera transform every frame, so it has to stay
  // disabled until the fly-in finishes or the two fight each other.
  const intro = useRef({ t: 0, done: false })
  useEffect(() => {
    camera.position.set(0, 190, 250)
    if (controlsRef.current) controlsRef.current.enabled = false
  }, [camera])

  // ------------------------------------------------------------ frame loop
  const fps = useRef({ frames: 0, elapsed: 0 })

  useFrame((state, rawDelta) => {
    const delta = Math.min(rawDelta, 0.05)

    // Fly the camera in from a distance on first load.
    if (!intro.current.done) {
      intro.current.t += delta
      const k = Math.min(intro.current.t / 3.2, 1)
      const e = 1 - Math.pow(1 - k, 4) // ease-out quart
      camera.position.set(
        THREE.MathUtils.lerp(0, 34, e),
        THREE.MathUtils.lerp(190, 52, e),
        THREE.MathUtils.lerp(250, 92, e)
      )
      camera.lookAt(0, 0, 0)
      if (k >= 1) {
        intro.current.done = true
        // Handing back to OrbitControls: it derives its spherical state from
        // wherever the camera currently sits, so no extra sync is needed.
        if (controlsRef.current) controlsRef.current.enabled = true
      }
    }

    const dt = delta * speedRef.current
    const list = planetsRef.current
    const holes = blackHolesRef.current

    stepSimulation(list, holes, dt)

    let died = false
    for (let i = 0; i < list.length; i++) {
      const p = list[i]

      if (!p.absorbing) {
        const captor = findCaptor(p, holes)
        if (captor) {
          p.absorbing = true
          p.captor = captor
          p.absorbProgress = 0
          p.absorbFrom.subVectors(p.pos, captor.pos)
        }
        // Anything flung clear out of the galaxy is gone for good.
        if (p.pos.lengthSq() > (GALAXY_RADIUS * 6) ** 2) {
          p.absorbing = true
          p.absorbProgress = 1
          died = true
        }
        continue
      }

      p.absorbProgress += delta / ABSORB_TIME
      if (p.captor) {
        // Spiral inward: shrink the offset while rotating it about the hole.
        const k = THREE.MathUtils.clamp(p.absorbProgress, 0, 1)
        tmp.copy(p.absorbFrom)
        tmp.applyAxisAngle(UP, k * 7)
        tmp.multiplyScalar(Math.pow(1 - k, 1.6))
        p.pos.copy(p.captor.pos).add(tmp)
      }
      if (p.absorbProgress >= 1) died = true
    }

    if (died) setPlanets((prev) => prev.filter((p) => p.absorbProgress < 1))

    // ---- stats, sampled rather than pushed through React every frame ----
    const f = fps.current
    f.frames++
    f.elapsed += rawDelta
    if (f.elapsed >= 0.25) {
      statsRef.current.fps = Math.round(f.frames / f.elapsed)
      f.frames = 0
      f.elapsed = 0
    }
    statsRef.current.planets = list.length
    statsRef.current.blackHoles = holes.length
    statsRef.current.stars = STAR_COUNT
  })

  return (
    <>
      <color attach="background" args={['#03020a']} />
      <fog attach="fog" args={['#05030f', 180, 460]} />

      <ambientLight intensity={0.22} />
      <pointLight position={[0, 0, 0]} intensity={900} distance={220} decay={2} color="#ffe9c4" />

      <OrbitControls
        ref={controlsRef}
        enableDamping
        dampingFactor={0.06}
        rotateSpeed={0.55}
        zoomSpeed={0.9}
        panSpeed={0.6}
        minDistance={6}
        maxDistance={320}
        maxPolarAngle={Math.PI * 0.92}
        minPolarAngle={Math.PI * 0.04}
        makeDefault
      />

      <Nebula />
      <Galaxy blackHolesRef={blackHolesRef} speedRef={speedRef} />

      {planets.map((p) => (
        <Planet key={p.id} planet={p} showTrails={showTrails} />
      ))}

      {blackHoles.map((b) => (
        <BlackHole key={b.id} hole={b} />
      ))}

      <PlacementGhost ref={ghostRef} mode={mode} />
    </>
  )
}
