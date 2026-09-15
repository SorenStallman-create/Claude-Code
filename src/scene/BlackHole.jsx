import { useMemo, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'

const NOISE_GLSL = /* glsl */ `
  float hash2(vec2 p) {
    return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
  }
  float noise2(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash2(i), hash2(i + vec2(1,0)), f.x),
               mix(hash2(i + vec2(0,1)), hash2(i + vec2(1,1)), f.x), f.y);
  }
  float fbm2(vec2 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 4; i++) { v += a * noise2(p); p *= 2.07; a *= 0.5; }
    return v;
  }
`

// ---------------------------------------------------------------- accretion disk

const diskVertex = /* glsl */ `
  varying vec3 vLocal;
  void main() {
    vLocal = position;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`

const diskFragment = /* glsl */ `
  uniform float uTime;
  uniform float uInner;
  uniform float uOuter;
  uniform vec2  uCamDir;   // camera direction projected into the disk plane
  uniform float uPulse;
  varying vec3 vLocal;

  ${NOISE_GLSL}

  void main() {
    float r = length(vLocal.xy);
    float t = clamp((r - uInner) / (uOuter - uInner), 0.0, 1.0);
    float ang = atan(vLocal.y, vLocal.x);

    // Differential rotation - inner material laps the outer edge. Keep the
    // shear gentle, or neighbouring radii wind into hard concentric bands.
    float orbit = uTime * (1.5 / (0.55 + t * 0.9));

    // High angular frequency is what turns the noise into stretched filaments
    // instead of a stack of rings.
    vec2 q = vec2(ang * 5.5 + orbit, r * 1.5);
    float density = fbm2(q) * 0.62 + fbm2(q * 2.3 + 11.0) * 0.38;

    // Stretch the noise into filaments rather than blobs, but keep a solid
    // floor so the disk always reads as a disk and not scattered wisps.
    density = 0.42 + 0.58 * pow(clamp(density * 1.7 - 0.28, 0.0, 1.0), 1.2);

    // Relativistic beaming: the limb rotating toward the camera is brighter.
    vec2 tangent = vec2(-sin(ang), cos(ang));
    float doppler = 1.0 + 1.15 * dot(tangent, uCamDir);
    doppler = clamp(doppler, 0.18, 2.3);

    // Inner edge is white hot, the rim cools to deep ember red.
    vec3 hot   = vec3(1.0, 0.96, 0.86);
    vec3 mid   = vec3(1.0, 0.58, 0.16);
    vec3 cool  = vec3(0.72, 0.13, 0.05);
    vec3 col = mix(hot, mid, smoothstep(0.0, 0.35, t));
    col = mix(col, cool, smoothstep(0.35, 1.0, t));

    float heat = mix(3.6, 0.7, t) * uPulse;
    float edge = smoothstep(0.0, 0.05, t) * (1.0 - smoothstep(0.62, 1.0, t));
    float a = density * edge;

    gl_FragColor = vec4(col * heat * doppler * a, a);
  }
`

// ------------------------------------------------------------ photon ring / halo

const haloVertex = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`

const haloFragment = /* glsl */ `
  uniform float uTime;
  uniform float uPulse;
  varying vec2 vUv;

  void main() {
    // Distance across the quad, 0 at centre and 1 at the edge.
    float d = length(vUv - 0.5) * 2.0;

    // Thin photon ring sitting just outside the horizon, plus a soft halo.
    float ring = exp(-pow((d - 0.42) / 0.028, 2.0));
    float halo = exp(-pow((d - 0.44) / 0.20, 2.0)) * 0.30;

    // Slight shimmer so the ring reads as bent light rather than a decal.
    float shimmer = 0.88 + 0.12 * sin(uTime * 3.0 + atan(vUv.y - 0.5, vUv.x - 0.5) * 5.0);

    vec3 ringCol = vec3(1.0, 0.82, 0.52);
    vec3 haloCol = vec3(0.62, 0.36, 1.0);

    vec3 col = ringCol * ring * shimmer * 2.4 + haloCol * halo;
    float a = clamp(ring * shimmer + halo, 0.0, 1.0);
    gl_FragColor = vec4(col * uPulse, a * uPulse);
  }
`

export default function BlackHole({ hole }) {
  const group = useRef()
  const horizon = useRef()
  const diskRef = useRef()
  const haloRef = useRef()

  const R = hole.radius

  const diskUniforms = useMemo(
    () => ({
      uTime: { value: 0 },
      uInner: { value: R * 1.6 },
      uOuter: { value: R * 6.0 },
      uCamDir: { value: new THREE.Vector2(1, 0) },
      uPulse: { value: 1 },
    }),
    [R]
  )

  const haloUniforms = useMemo(() => ({ uTime: { value: 0 }, uPulse: { value: 1 } }), [])

  const tmp = useMemo(() => new THREE.Vector3(), [])

  useFrame((state, delta) => {
    const g = group.current
    if (!g) return
    g.position.copy(hole.pos)

    const time = state.clock.elapsedTime
    const pulse = 1 + 0.12 * Math.sin(time * 2.1 + hole.phase)

    diskUniforms.uTime.value += delta * hole.spin
    diskUniforms.uPulse.value = pulse
    haloUniforms.uTime.value = time
    haloUniforms.uPulse.value = pulse

    // Horizon breathes very slightly; the halo pulses with it.
    if (horizon.current) horizon.current.scale.setScalar(1 + 0.03 * Math.sin(time * 2.1 + hole.phase))

    // Project the camera onto the disk plane so the shader knows which limb is
    // rotating toward the viewer.
    if (diskRef.current) {
      tmp.copy(state.camera.position)
      diskRef.current.worldToLocal(tmp)
      const len = Math.hypot(tmp.x, tmp.y)
      if (len > 1e-4) diskUniforms.uCamDir.value.set(tmp.x / len, tmp.y / len)
    }

    // Keep the photon ring facing the camera so it looks the same from any angle.
    if (haloRef.current) haloRef.current.quaternion.copy(state.camera.quaternion)
  })

  return (
    <group ref={group}>
      {/* Event horizon: genuinely black, with a faint violet rim. */}
      <mesh ref={horizon}>
        <sphereGeometry args={[R, 48, 32]} />
        <meshBasicMaterial color="#000000" />
      </mesh>
      <mesh scale={1.04}>
        <sphereGeometry args={[R, 48, 32]} />
        <meshBasicMaterial
          color="#2a0d4a"
          transparent
          opacity={0.55}
          side={THREE.BackSide}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </mesh>

      {/* Accretion disk, tilted off-axis so it catches the eye. */}
      <mesh ref={diskRef} rotation={[-Math.PI / 2 + hole.tilt, 0, hole.roll]}>
        <ringGeometry args={[R * 1.55, R * 6.1, 180, 14]} />
        <shaderMaterial
          uniforms={diskUniforms}
          vertexShader={diskVertex}
          fragmentShader={diskFragment}
          transparent
          side={THREE.DoubleSide}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
        />
      </mesh>

      {/* Billboarded photon ring + halo. */}
      <mesh ref={haloRef}>
        <planeGeometry args={[R * 6.4, R * 6.4]} />
        <shaderMaterial
          uniforms={haloUniforms}
          vertexShader={haloVertex}
          fragmentShader={haloFragment}
          transparent
          depthWrite={false}
          blending={THREE.AdditiveBlending}
        />
      </mesh>
    </group>
  )
}
