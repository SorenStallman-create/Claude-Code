import { forwardRef, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'

/**
 * The marker that follows the cursor across the galactic plane while a
 * placement tool is armed. The vertical stem is what sells the position as
 * being in 3D rather than painted on the screen.
 */
const PlacementGhost = forwardRef(function PlacementGhost({ mode }, ref) {
  const ring = useRef()
  const inner = useRef()

  const active = mode !== 'view'
  const color = mode === 'blackhole' ? '#ff7a2a' : '#7fe7ff'
  const size = mode === 'blackhole' ? 3.4 : 2.0

  useFrame((state) => {
    const t = state.clock.elapsedTime
    if (ring.current) {
      ring.current.rotation.z = t * (mode === 'blackhole' ? -0.9 : 0.6)
      ring.current.scale.setScalar(1 + 0.08 * Math.sin(t * 3.4))
    }
    if (inner.current) {
      inner.current.material.opacity = 0.35 + 0.25 * Math.sin(t * 3.4)
    }
  })

  return (
    <group ref={ref} visible={false}>
      {active && (
        <>
          <mesh ref={ring} rotation={[-Math.PI / 2, 0, 0]}>
            <ringGeometry args={[size, size * 1.18, 48, 1, 0, Math.PI * 1.6]} />
            <meshBasicMaterial
              color={color}
              transparent
              opacity={0.9}
              side={THREE.DoubleSide}
              depthWrite={false}
              blending={THREE.AdditiveBlending}
            />
          </mesh>

          <mesh ref={inner} rotation={[-Math.PI / 2, 0, 0]}>
            <circleGeometry args={[size * 0.88, 40]} />
            <meshBasicMaterial
              color={color}
              transparent
              opacity={0.4}
              side={THREE.DoubleSide}
              depthWrite={false}
              blending={THREE.AdditiveBlending}
            />
          </mesh>

          {/* Stem rising out of the plane, so depth is unambiguous. */}
          <mesh position={[0, 3, 0]}>
            <cylinderGeometry args={[0.06, 0.06, 6, 6]} />
            <meshBasicMaterial
              color={color}
              transparent
              opacity={0.45}
              depthWrite={false}
              blending={THREE.AdditiveBlending}
            />
          </mesh>
        </>
      )}
    </group>
  )
})

export default PlacementGhost
