import { useMemo, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'
import { TRAIL_LENGTH } from '../sim/constants'

// ------------------------------------------------------------------ atmosphere

const atmoVertex = /* glsl */ `
  varying vec3 vNormalV;
  varying vec3 vViewDir;
  void main() {
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    vNormalV = normalize(normalMatrix * normal);
    vViewDir = normalize(-mv.xyz);
    gl_Position = projectionMatrix * mv;
  }
`

const atmoFragment = /* glsl */ `
  uniform vec3  uColor;
  uniform float uIntensity;
  varying vec3 vNormalV;
  varying vec3 vViewDir;
  void main() {
    // Fresnel rim: brightest where the surface turns away from the camera.
    float f = pow(1.0 - max(dot(vNormalV, vViewDir), 0.0), 2.6);
    gl_FragColor = vec4(uColor * f * uIntensity * 2.2, f * uIntensity);
  }
`

// ------------------------------------------------------------------ soft glow

const glowVertex = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`

const glowFragment = /* glsl */ `
  uniform vec3  uColor;
  uniform float uIntensity;
  varying vec2 vUv;
  void main() {
    float d = length(vUv - 0.5) * 2.0;
    float a = pow(clamp(1.0 - d, 0.0, 1.0), 3.0);
    gl_FragColor = vec4(uColor * a * uIntensity, a * uIntensity);
  }
`

const flashFragment = /* glsl */ `
  uniform vec3  uColor;
  uniform float uProgress;
  varying vec2 vUv;
  void main() {
    float d = length(vUv - 0.5) * 2.0;
    // An expanding shell that thins and fades as it goes.
    float radius = 0.15 + uProgress * 0.8;
    float ring = exp(-pow((d - radius) / (0.05 + uProgress * 0.12), 2.0));
    float fade = 1.0 - uProgress;
    gl_FragColor = vec4(uColor * ring * 3.0 * fade, ring * fade);
  }
`

export default function Planet({ planet, showTrails }) {
  const group = useRef()
  const core = useRef()
  const flash = useRef()
  const glowRef = useRef()

  const color = useMemo(() => new THREE.Color(planet.color), [planet.color])

  const atmoUniforms = useMemo(
    () => ({ uColor: { value: color }, uIntensity: { value: 1 } }),
    [color]
  )
  const glowUniforms = useMemo(
    () => ({ uColor: { value: color }, uIntensity: { value: 0.85 } }),
    [color]
  )
  const flashUniforms = useMemo(
    () => ({ uColor: { value: color }, uProgress: { value: 0 } }),
    [color]
  )

  // Trail geometry: a chronological ring buffer we shift with copyWithin, so
  // there is never a stray segment joining the newest point to the oldest.
  const trail = useMemo(() => {
    const positions = new Float32Array(TRAIL_LENGTH * 3)
    const colors = new Float32Array(TRAIL_LENGTH * 3)
    const geometry = new THREE.BufferGeometry()
    const posAttr = new THREE.BufferAttribute(positions, 3)
    const colAttr = new THREE.BufferAttribute(colors, 3)
    posAttr.setUsage(THREE.DynamicDrawUsage)
    colAttr.setUsage(THREE.DynamicDrawUsage)
    geometry.setAttribute('position', posAttr)
    geometry.setAttribute('color', colAttr)
    geometry.setDrawRange(0, 0)
    geometry.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 1e4)

    const material = new THREE.LineBasicMaterial({
      vertexColors: true,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    })

    return { line: new THREE.Line(geometry, material), positions, colors, count: 0 }
  }, [])

  const tmp = useMemo(() => new THREE.Vector3(), [])

  useFrame((state, delta) => {
    const g = group.current
    if (!g) return

    g.position.copy(planet.pos)
    const dying = planet.absorbing

    // ---- trail ---------------------------------------------------------
    if (!dying) {
      const { positions, colors } = trail
      if (trail.count < TRAIL_LENGTH) {
        trail.count++
      } else {
        positions.copyWithin(0, 3)
      }
      const head = (trail.count - 1) * 3
      positions[head] = planet.pos.x
      positions[head + 1] = planet.pos.y
      positions[head + 2] = planet.pos.z

      // Recolour only while the buffer is still filling; once it is full the
      // gradient is stable because index maps directly to age.
      if (trail.count <= TRAIL_LENGTH) {
        for (let i = 0; i < trail.count; i++) {
          const age = (trail.count - 1 - i) / Math.max(TRAIL_LENGTH - 1, 1)
          const b = Math.pow(1 - age, 2.2)
          colors[i * 3] = color.r * b
          colors[i * 3 + 1] = color.g * b
          colors[i * 3 + 2] = color.b * b
        }
        trail.line.geometry.attributes.color.needsUpdate = true
      }

      trail.line.geometry.setDrawRange(0, trail.count)
      trail.line.geometry.attributes.position.needsUpdate = true
    }
    trail.line.visible = showTrails && !dying

    // ---- spin ----------------------------------------------------------
    if (core.current) {
      core.current.rotation.y += delta * planet.spin
      core.current.rotation.x = planet.axialTilt
    }

    // ---- billboards ----------------------------------------------------
    if (glowRef.current) glowRef.current.quaternion.copy(state.camera.quaternion)
    if (flash.current) flash.current.quaternion.copy(state.camera.quaternion)

    // ---- death throes --------------------------------------------------
    if (dying) {
      const p = THREE.MathUtils.clamp(planet.absorbProgress, 0, 1)

      // Point +Z at the black hole, then stretch along it: spaghettification.
      if (planet.captor) {
        tmp.copy(planet.captor.pos)
        g.lookAt(tmp)
      }
      const squash = 1 - p * 0.85
      g.scale.set(squash, squash, 1 + p * p * 6)

      atmoUniforms.uIntensity.value = 1 - p
      glowUniforms.uIntensity.value = 0.85 * (1 - p) + p * 1.6
      flashUniforms.uProgress.value = p
      if (flash.current) flash.current.visible = true
      if (core.current) core.current.material.opacity = 1 - p
    }
  })

  return (
    <>
      <group ref={group}>
        <mesh ref={core}>
          <sphereGeometry args={[planet.radius, 32, 24]} />
          <meshStandardMaterial
            color={color}
            emissive={color}
            emissiveIntensity={0.85}
            roughness={0.42}
            metalness={0.25}
            transparent
          />
        </mesh>

        {/* Atmospheric rim light. */}
        <mesh scale={1.22}>
          <sphereGeometry args={[planet.radius, 32, 24]} />
          <shaderMaterial
            uniforms={atmoUniforms}
            vertexShader={atmoVertex}
            fragmentShader={atmoFragment}
            transparent
            side={THREE.BackSide}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>

        {/* Wide soft halo, billboarded toward the camera. */}
        <mesh ref={glowRef}>
          <planeGeometry args={[planet.radius * 9, planet.radius * 9]} />
          <shaderMaterial
            uniforms={glowUniforms}
            vertexShader={glowVertex}
            fragmentShader={glowFragment}
            transparent
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>

        {planet.hasRing && (
          <mesh rotation={[Math.PI / 2 + planet.axialTilt, 0, 0]}>
            <ringGeometry args={[planet.radius * 1.5, planet.radius * 2.3, 64]} />
            <meshBasicMaterial
              color={color}
              transparent
              opacity={0.35}
              side={THREE.DoubleSide}
              depthWrite={false}
              blending={THREE.AdditiveBlending}
            />
          </mesh>
        )}

        {/* Shockwave released as the planet is torn apart. */}
        <mesh ref={flash} visible={false}>
          <planeGeometry args={[planet.radius * 26, planet.radius * 26]} />
          <shaderMaterial
            uniforms={flashUniforms}
            vertexShader={glowVertex}
            fragmentShader={flashFragment}
            transparent
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      </group>

      {/* Kept outside the moving group so the points stay in world space. */}
      <primitive object={trail.line} />
    </>
  )
}
