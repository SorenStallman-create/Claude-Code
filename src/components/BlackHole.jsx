import React, { useRef, useMemo } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'

function BlackHole({ blackHole }) {
  const meshRef = useRef()
  const accretionDiskRef = useRef()
  const eventHorizonRef = useRef()

  // Create accretion disk particles
  const diskParticles = useMemo(() => {
    const count = 500
    const positions = new Float32Array(count * 3)
    const colors = new Float32Array(count * 3)
    const sizes = new Float32Array(count)

    for (let i = 0; i < count; i++) {
      const i3 = i * 3
      const radius = Math.random() * blackHole.size * 2 + blackHole.size * 1.5
      const angle = Math.random() * Math.PI * 2

      positions[i3] = Math.cos(angle) * radius
      positions[i3 + 1] = (Math.random() - 0.5) * 0.5
      positions[i3 + 2] = Math.sin(angle) * radius

      // Orange to yellow gradient for accretion disk
      const colorRatio = radius / (blackHole.size * 3.5)
      const color = new THREE.Color()
      color.setHSL(0.1 - colorRatio * 0.05, 1, 0.5 + colorRatio * 0.3)

      colors[i3] = color.r
      colors[i3 + 1] = color.g
      colors[i3 + 2] = color.b

      sizes[i] = Math.random() * 2 + 0.5
    }

    return { positions, colors, sizes, count }
  }, [blackHole.size])

  // Animate black hole and accretion disk
  useFrame((state) => {
    const time = state.clock.getElapsedTime()

    // Rotate accretion disk
    if (accretionDiskRef.current) {
      accretionDiskRef.current.rotation.y = time * 0.5
    }

    // Pulsing event horizon
    if (eventHorizonRef.current) {
      const pulse = Math.sin(time * 2 + blackHole.pulsePhase) * 0.1 + 1
      eventHorizonRef.current.scale.setScalar(pulse)
    }

    // Rotate main black hole sphere slowly
    if (meshRef.current) {
      meshRef.current.rotation.y = time * 0.1
    }
  })

  return (
    <group position={blackHole.position}>
      {/* Event horizon - dark sphere */}
      <mesh ref={meshRef}>
        <sphereGeometry args={[blackHole.size, 32, 32]} />
        <meshBasicMaterial
          color="#000000"
          transparent
          opacity={0.95}
        />
      </mesh>

      {/* Pulsing edge effect */}
      <mesh ref={eventHorizonRef}>
        <sphereGeometry args={[blackHole.size * 1.1, 32, 32]} />
        <meshBasicMaterial
          color="#4A0E4E"
          transparent
          opacity={0.6}
          blending={THREE.AdditiveBlending}
          side={THREE.BackSide}
        />
      </mesh>

      {/* Gravitational lensing ring */}
      <mesh rotation={[Math.PI / 2, 0, 0]}>
        <ringGeometry args={[blackHole.size * 1.2, blackHole.size * 1.4, 64]} />
        <meshBasicMaterial
          color="#8B4FFF"
          transparent
          opacity={0.5}
          blending={THREE.AdditiveBlending}
          side={THREE.DoubleSide}
        />
      </mesh>

      {/* Accretion disk - rotating particles */}
      <points ref={accretionDiskRef} rotation={[Math.PI / 2, 0, 0]}>
        <bufferGeometry>
          <bufferAttribute
            attach="attributes-position"
            count={diskParticles.count}
            array={diskParticles.positions}
            itemSize={3}
          />
          <bufferAttribute
            attach="attributes-color"
            count={diskParticles.count}
            array={diskParticles.colors}
            itemSize={3}
          />
          <bufferAttribute
            attach="attributes-size"
            count={diskParticles.count}
            array={diskParticles.sizes}
            itemSize={1}
          />
        </bufferGeometry>
        <pointsMaterial
          size={1}
          vertexColors
          transparent
          opacity={0.8}
          blending={THREE.AdditiveBlending}
          sizeAttenuation
          depthWrite={false}
        />
      </points>

      {/* Central glow */}
      <pointLight
        position={[0, 0, 0]}
        color="#FF6B00"
        intensity={blackHole.size * 3}
        distance={blackHole.size * 8}
      />
    </group>
  )
}

export default BlackHole
