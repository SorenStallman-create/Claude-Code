import { useMemo, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'

const vertexShader = /* glsl */ `
  varying vec3 vDir;
  void main() {
    vDir = normalize(position);
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`

const fragmentShader = /* glsl */ `
  uniform float uTime;
  varying vec3 vDir;

  float hash(vec3 p) {
    return fract(sin(dot(p, vec3(127.1, 311.7, 74.7))) * 43758.5453);
  }

  float noise(vec3 p) {
    vec3 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(
      mix(mix(hash(i + vec3(0,0,0)), hash(i + vec3(1,0,0)), f.x),
          mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
      mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x),
          mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y),
      f.z);
  }

  float fbm(vec3 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 5; i++) { v += a * noise(p); p *= 2.03; a *= 0.5; }
    return v;
  }

  void main() {
    vec3 d = normalize(vDir);

    // Two noise fields drifting at different rates keeps the clouds churning.
    float n1 = fbm(d * 2.4 + vec3(uTime * 0.012, 0.0, 0.0));
    float n2 = fbm(d * 5.1 - vec3(0.0, uTime * 0.008, uTime * 0.005));
    float clouds = pow(clamp(n1 * 1.25 + n2 * 0.45 - 0.35, 0.0, 1.0), 2.0);

    vec3 deep    = vec3(0.016, 0.010, 0.048);
    vec3 violet  = vec3(0.24, 0.07, 0.42);
    vec3 magenta = vec3(0.52, 0.10, 0.40);
    vec3 teal    = vec3(0.04, 0.22, 0.38);

    vec3 col = deep;
    col = mix(col, violet, clouds);
    col = mix(col, magenta, clouds * smoothstep(0.35, 0.95, n2) * 0.75);
    col = mix(col, teal, clouds * smoothstep(0.55, 1.0, n1) * 0.45);

    // Sparse far-field stars: a very high power on white noise leaves only
    // the brightest cells, which land as pinpoints.
    float cell = hash(floor(d * 900.0));
    float star = pow(cell, 320.0) * 3.0;
    star *= 0.6 + 0.4 * sin(uTime * 1.6 + cell * 90.0);
    col += vec3(star) * vec3(0.85, 0.9, 1.0);

    gl_FragColor = vec4(col, 1.0);
  }
`

export default function Nebula() {
  const matRef = useRef()
  const uniforms = useMemo(() => ({ uTime: { value: 0 } }), [])

  useFrame((state) => {
    uniforms.uTime.value = state.clock.elapsedTime
  })

  return (
    // Drawn first with depth testing off so it always sits behind the scene.
    <mesh renderOrder={-1} frustumCulled={false}>
      <sphereGeometry args={[600, 48, 32]} />
      <shaderMaterial
        ref={matRef}
        uniforms={uniforms}
        vertexShader={vertexShader}
        fragmentShader={fragmentShader}
        side={THREE.BackSide}
        depthWrite={false}
        depthTest={false}
      />
    </mesh>
  )
}
