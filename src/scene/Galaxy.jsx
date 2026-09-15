import { useMemo, useRef } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import * as THREE from 'three'
import { GALAXY_RADIUS, DISC_THICKNESS, STAR_COUNT, MAX_BLACK_HOLES } from '../sim/constants'

const ARMS = 4
const SPIN = 2.6

// Gaussian-ish scatter: cubing a uniform random keeps most stars tight to the
// arm while letting a few stray far, which is what makes the arms look soft.
const scatter = (spread) => Math.pow(Math.random(), 3) * spread * (Math.random() < 0.5 ? 1 : -1)

const COLOR_CORE = new THREE.Color('#fff3d0')
const COLOR_INNER = new THREE.Color('#9fd8ff')
const COLOR_MID = new THREE.Color('#7c6cff')
const COLOR_OUTER = new THREE.Color('#ff5ec4')
const COLOR_RIM = new THREE.Color('#b06bff')
const WHITE = new THREE.Color('#ffffff')

function buildStars() {
  const positions = new Float32Array(STAR_COUNT * 3)
  const colors = new Float32Array(STAR_COUNT * 3)
  const sizes = new Float32Array(STAR_COUNT)
  const seeds = new Float32Array(STAR_COUNT)

  const c = new THREE.Color()

  for (let i = 0; i < STAR_COUNT; i++) {
    const i3 = i * 3

    // A sixth of the stars form a spherical bulge, the rest ride the arms.
    const isBulge = Math.random() < 0.16
    let x, y, z, r

    if (isBulge) {
      r = Math.pow(Math.random(), 1.7) * GALAXY_RADIUS * 0.4
      const theta = Math.random() * Math.PI * 2
      const phi = Math.acos(2 * Math.random() - 1)
      x = r * Math.sin(phi) * Math.cos(theta)
      y = r * Math.cos(phi) * 0.62
      z = r * Math.sin(phi) * Math.sin(theta)
    } else {
      r = Math.pow(Math.random(), 0.72) * GALAXY_RADIUS
      const branch = ((i % ARMS) / ARMS) * Math.PI * 2
      const angle = branch + (r / GALAXY_RADIUS) * SPIN

      // Scatter grows with radius so the arms fan out toward the rim instead
      // of staying pencil-thin all the way round.
      const spread = 1.6 + (r / GALAXY_RADIUS) * 7.5
      x = Math.cos(angle) * r + scatter(spread)
      z = Math.sin(angle) * r + scatter(spread)
      y = scatter(DISC_THICKNESS) * (1 - (r / GALAXY_RADIUS) * 0.45)
    }

    positions[i3] = x
    positions[i3 + 1] = y
    positions[i3 + 2] = z

    // Colour ramps outward: warm core, blue-white inner disc, violet mid, pink rim.
    const t = Math.min(1, r / GALAXY_RADIUS)
    if (t < 0.18) c.copy(COLOR_CORE).lerp(COLOR_INNER, t / 0.18)
    else if (t < 0.45) c.copy(COLOR_INNER).lerp(COLOR_MID, (t - 0.18) / 0.27)
    else if (t < 0.78) c.copy(COLOR_MID).lerp(COLOR_OUTER, (t - 0.45) / 0.33)
    else c.copy(COLOR_OUTER).lerp(COLOR_RIM, (t - 0.78) / 0.22)

    // A sprinkle of hot young stars picks out the arms.
    if (!isBulge && Math.random() < 0.04) c.lerp(WHITE, 0.85)

    // Additive blending means the crowded core would clip to a white blob, so
    // stars are dimmed the closer to the centre they sit.
    const crowding = 0.28 + 0.72 * Math.min(1, t / 0.32)
    const dim = (0.5 + Math.random() * 0.5) * crowding
    colors[i3] = c.r * dim
    colors[i3 + 1] = c.g * dim
    colors[i3 + 2] = c.b * dim

    sizes[i] = isBulge ? 0.8 + Math.random() * 0.6 : 0.7 + Math.random() * 2.0
    seeds[i] = Math.random()
  }

  return { positions, colors, sizes, seeds }
}

const vertexShader = /* glsl */ `
  uniform float uTime;
  uniform float uAngle;
  uniform float uScale;
  uniform int   uBhCount;
  uniform vec3  uBhPos[${MAX_BLACK_HOLES}];
  uniform float uBhRadius[${MAX_BLACK_HOLES}];

  attribute vec3  aColor;
  attribute float aSize;
  attribute float aSeed;

  varying vec3  vColor;
  varying float vAlpha;

  void main() {
    vec3 p = position;
    float r = length(p.xz);

    // Differential rotation: the core sweeps around slightly faster than the rim.
    float rot = uAngle * (1.0 + 0.22 * (1.0 - clamp(r / ${GALAXY_RADIUS.toFixed(1)}, 0.0, 1.0)));
    float s = sin(rot), co = cos(rot);
    p.xz = vec2(p.x * co - p.z * s, p.x * s + p.z * co);

    // Slow vertical breathing so the disc never looks frozen.
    p.y += sin(uTime * 0.35 + aSeed * 12.0 + r * 0.06) * 0.35;

    float warp = 0.0;
    float swallowed = 0.0;

    for (int i = 0; i < ${MAX_BLACK_HOLES}; i++) {
      if (i >= uBhCount) break;

      vec3 d = uBhPos[i] - p;
      float dist = length(d);
      float reach = uBhRadius[i] * 7.5;
      float t = 1.0 - clamp(dist / reach, 0.0, 1.0);
      float pull = t * t;
      if (pull <= 0.0) continue;

      vec3 dir = d / max(dist, 0.001);

      // Drag the star inward, and swirl it around the hole so infalling
      // material traces a spiral instead of a straight line.
      p += dir * pull * dist * 0.55;
      vec3 tang = normalize(vec3(-d.z, d.y * 0.15, d.x) + 1e-5);
      p += tang * pull * pull * uBhRadius[i] * 3.0;

      warp = max(warp, pull);
      swallowed = max(swallowed, step(dist, uBhRadius[i] * 1.15));
    }

    vec4 mv = modelViewMatrix * vec4(p, 1.0);
    gl_Position = projectionMatrix * mv;

    float twinkle = 0.75 + 0.25 * sin(uTime * 2.2 + aSeed * 40.0);
    gl_PointSize = aSize * twinkle * uScale * (1.0 + warp * 2.5) / max(-mv.z, 0.1);
    gl_PointSize *= (1.0 - swallowed);

    // Infalling stars heat up and redshift toward the accretion glow.
    vColor = mix(aColor, vec3(1.0, 0.52, 0.16), smoothstep(0.3, 1.0, warp));
    vColor += vec3(0.7, 0.28, 0.05) * pow(warp, 3.0);
    vAlpha = 1.0 - swallowed;
  }
`

const fragmentShader = /* glsl */ `
  varying vec3  vColor;
  varying float vAlpha;

  void main() {
    // Soft circular sprite. The steep falloff gives a tight core with a wide
    // halo, which reads as bloom once these are blended additively.
    float d = length(gl_PointCoord - 0.5);
    if (d > 0.5) discard;
    float a = pow(smoothstep(0.5, 0.0, d), 2.2);
    gl_FragColor = vec4(vColor * a * 1.25, a * vAlpha);
  }
`

export default function Galaxy({ blackHolesRef, speedRef }) {
  const matRef = useRef()
  const angle = useRef(0)
  const { size, viewport } = useThree()

  const geometry = useMemo(() => {
    const { positions, colors, sizes, seeds } = buildStars()
    const g = new THREE.BufferGeometry()
    g.setAttribute('position', new THREE.BufferAttribute(positions, 3))
    g.setAttribute('aColor', new THREE.BufferAttribute(colors, 3))
    g.setAttribute('aSize', new THREE.BufferAttribute(sizes, 1))
    g.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 1))
    g.boundingSphere = new THREE.Sphere(new THREE.Vector3(), GALAXY_RADIUS * 2.5)
    return g
  }, [])

  const uniforms = useMemo(
    () => ({
      uTime: { value: 0 },
      uAngle: { value: 0 },
      uScale: { value: 420 },
      uBhCount: { value: 0 },
      uBhPos: { value: Array.from({ length: MAX_BLACK_HOLES }, () => new THREE.Vector3()) },
      uBhRadius: { value: new Array(MAX_BLACK_HOLES).fill(1) },
    }),
    []
  )

  useFrame((state, delta) => {
    const u = uniforms
    const dt = Math.min(delta, 0.1)
    u.uTime.value = state.clock.elapsedTime
    angle.current += dt * 0.055 * speedRef.current
    u.uAngle.value = angle.current
    u.uScale.value = size.height * viewport.dpr * 0.42

    const holes = blackHolesRef.current
    const n = Math.min(holes.length, MAX_BLACK_HOLES)
    u.uBhCount.value = n
    for (let i = 0; i < n; i++) {
      u.uBhPos.value[i].copy(holes[i].pos)
      u.uBhRadius.value[i] = holes[i].radius
    }
  })

  return (
    <points geometry={geometry} frustumCulled={false}>
      <shaderMaterial
        ref={matRef}
        uniforms={uniforms}
        vertexShader={vertexShader}
        fragmentShader={fragmentShader}
        transparent
        depthWrite={false}
        blending={THREE.AdditiveBlending}
      />
    </points>
  )
}
