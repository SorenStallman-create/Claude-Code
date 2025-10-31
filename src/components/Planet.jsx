import React, { useRef, useMemo } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'

function Planet({ planet, showOrbit }) {
  const meshRef = useRef()
  const glowRef = useRef()

  // Create trail geometry
  const trailPoints = useMemo(() => {
    if (!planet.trail || planet.trail.length < 2) return null

    const points = planet.trail.map(p => new THREE.Vector3(p.x, p.y, p.z))
    return new THREE.BufferGeometry().setFromPoints(points)
  }, [planet.trail])

  // Animate planet rotation and glow
  useFrame((state) => {
    if (meshRef.current) {
      meshRef.current.rotation.y += 0.01
      meshRef.current.rotation.x += 0.005
    }

    if (glowRef.current) {
      const pulse = Math.sin(state.clock.getElapsedTime() * 2) * 0.1 + 0.9
      glowRef.current.scale.setScalar(pulse)
    }
  })

  return (
    <group position={planet.position}>
      {/* Main planet sphere */}
      <mesh ref={meshRef}>
        <sphereGeometry args={[planet.size, 32, 32]} />
        <meshStandardMaterial
          color={planet.color}
          emissive={planet.color}
          emissiveIntensity={0.5}
          roughness={0.3}
          metalness={0.7}
        />
      </mesh>

      {/* Atmospheric glow */}
      <mesh ref={glowRef}>
        <sphereGeometry args={[planet.size * 1.3, 32, 32]} />
        <meshBasicMaterial
          color={planet.color}
          transparent
          opacity={0.3}
          blending={THREE.AdditiveBlending}
          side={THREE.BackSide}
        />
      </mesh>

      {/* Point light for planet glow */}
      <pointLight
        position={[0, 0, 0]}
        color={planet.color}
        intensity={planet.size * 2}
        distance={planet.size * 5}
      />

      {/* Orbit trail */}
      {showOrbit && trailPoints && planet.trail.length > 1 && (
        <line geometry={trailPoints}>
          <lineBasicMaterial
            color={planet.color}
            transparent
            opacity={0.4}
            linewidth={2}
            blending={THREE.AdditiveBlending}
          />
        </line>
      )}
    </group>
  )
}

export default Planet
