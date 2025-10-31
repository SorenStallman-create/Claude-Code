import React, { useRef, useMemo, forwardRef } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'

const Galaxy = forwardRef((props, ref) => {
  const particlesRef = useRef()

  // Generate spiral galaxy particles
  const { positions, colors, sizes } = useMemo(() => {
    const count = 20000
    const positions = new Float32Array(count * 3)
    const colors = new Float32Array(count * 3)
    const sizes = new Float32Array(count)

    const colorPalette = [
      new THREE.Color('#4A90E2'), // Blue
      new THREE.Color('#9B59B6'), // Purple
      new THREE.Color('#E91E63'), // Pink
      new THREE.Color('#FFFFFF'), // White
      new THREE.Color('#00BCD4'), // Cyan
      new THREE.Color('#FF6B9D'), // Light pink
    ]

    for (let i = 0; i < count; i++) {
      const i3 = i * 3

      // Spiral galaxy parameters
      const radius = Math.random() * 50
      const spinAngle = radius * 0.3
      const branchAngle = ((i % 3) / 3) * Math.PI * 2

      // Position with spiral arms
      const angle = branchAngle + spinAngle
      const randomX = Math.pow(Math.random(), 3) * (Math.random() < 0.5 ? 1 : -1) * 2
      const randomY = Math.pow(Math.random(), 3) * (Math.random() < 0.5 ? 1 : -1) * 2
      const randomZ = Math.pow(Math.random(), 3) * (Math.random() < 0.5 ? 1 : -1) * 2

      positions[i3] = Math.cos(angle) * radius + randomX
      positions[i3 + 1] = randomY * 0.3 // Flatten the galaxy
      positions[i3 + 2] = Math.sin(angle) * radius + randomZ

      // Color gradient based on distance from center
      const distanceRatio = radius / 50
      let color

      if (distanceRatio < 0.3) {
        // Center: bright white/cyan
        color = colorPalette[Math.random() < 0.7 ? 3 : 4]
      } else if (distanceRatio < 0.6) {
        // Middle: blues and purples
        color = colorPalette[Math.floor(Math.random() * 2)]
      } else {
        // Outer: pinks and purples
        color = colorPalette[Math.floor(Math.random() * 3) + 1]
      }

      colors[i3] = color.r
      colors[i3 + 1] = color.g
      colors[i3 + 2] = color.b

      // Size variation
      sizes[i] = Math.random() * 2 + 0.5
    }

    return { positions, colors, sizes }
  }, [])

  // Animate particles with gentle floating motion
  useFrame((state) => {
    if (particlesRef.current) {
      const time = state.clock.getElapsedTime()
      particlesRef.current.rotation.y = time * 0.02
    }
  })

  return (
    <group ref={ref}>
      <points ref={particlesRef}>
        <bufferGeometry>
          <bufferAttribute
            attach="attributes-position"
            count={positions.length / 3}
            array={positions}
            itemSize={3}
          />
          <bufferAttribute
            attach="attributes-color"
            count={colors.length / 3}
            array={colors}
            itemSize={3}
          />
          <bufferAttribute
            attach="attributes-size"
            count={sizes.length}
            array={sizes}
            itemSize={1}
          />
        </bufferGeometry>
        <pointsMaterial
          size={0.8}
          vertexColors
          transparent
          opacity={0.8}
          sizeAttenuation
          depthWrite={false}
          blending={THREE.AdditiveBlending}
        />
      </points>
    </group>
  )
})

export default Galaxy
