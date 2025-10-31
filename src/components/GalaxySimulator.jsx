import React, { useRef, useMemo, useEffect, forwardRef, useImperativeHandle, useState } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import * as THREE from 'three'
import Galaxy from './Galaxy'
import Planet from './Planet'
import BlackHole from './BlackHole'

const GalaxySimulator = forwardRef(({ mode, showOrbits, simulationSpeed, onModeChange, onStatsChange }, ref) => {
  const [planets, setPlanets] = useState([])
  const [blackHoles, setBlackHoles] = useState([])
  const galaxyRef = useRef()
  const raycaster = useRef(new THREE.Raycaster())
  const mouse = useRef(new THREE.Vector2())
  const { camera, gl } = useThree()

  // Generate unique IDs
  const generateId = () => `${Date.now()}-${Math.random()}`

  // Handle click to add planets or black holes
  const handleClick = (event) => {
    if (mode === 'view') return

    // Calculate mouse position in normalized device coordinates
    const rect = gl.domElement.getBoundingClientRect()
    mouse.current.x = ((event.clientX - rect.left) / rect.width) * 2 - 1
    mouse.current.y = -((event.clientY - rect.top) / rect.height) * 2 + 1

    raycaster.current.setFromCamera(mouse.current, camera)

    // Create an invisible plane to raycast against
    const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0)
    const intersectPoint = new THREE.Vector3()
    raycaster.current.ray.intersectPlane(plane, intersectPoint)

    if (intersectPoint) {
      if (mode === 'addPlanet') {
        const newPlanet = {
          id: generateId(),
          position: intersectPoint.clone(),
          velocity: new THREE.Vector3(),
          size: Math.random() * 2 + 1,
          color: new THREE.Color().setHSL(Math.random(), 0.8, 0.6),
          trail: [],
          angle: Math.atan2(intersectPoint.z, intersectPoint.x),
          distance: Math.sqrt(intersectPoint.x ** 2 + intersectPoint.z ** 2),
        }
        setPlanets(prev => [...prev, newPlanet])
      } else if (mode === 'addBlackHole') {
        const newBlackHole = {
          id: generateId(),
          position: intersectPoint.clone(),
          size: Math.random() * 3 + 4,
          pulsePhase: Math.random() * Math.PI * 2,
        }
        setBlackHoles(prev => [...prev, newBlackHole])
      }

      onModeChange('view')
    }
  }

  useEffect(() => {
    const canvas = gl.domElement
    canvas.addEventListener('click', handleClick)
    return () => canvas.removeEventListener('click', handleClick)
  }, [mode, gl, camera])

  // Update stats
  useEffect(() => {
    onStatsChange({
      planets: planets.length,
      blackHoles: blackHoles.length,
      stars: 20000
    })
  }, [planets.length, blackHoles.length])

  // Physics and animation loop
  useFrame((state, delta) => {
    const adjustedDelta = delta * simulationSpeed

    setPlanets(prevPlanets => {
      return prevPlanets.map(planet => {
        const newPlanet = { ...planet }

        // Orbital motion around galaxy center
        const distance = newPlanet.distance || 1
        const orbitSpeed = (0.3 / Math.sqrt(distance)) * adjustedDelta
        newPlanet.angle = (newPlanet.angle || 0) + orbitSpeed

        // Update position
        const x = Math.cos(newPlanet.angle) * distance
        const z = Math.sin(newPlanet.angle) * distance
        newPlanet.position = new THREE.Vector3(x, newPlanet.position.y, z)

        // Black hole gravity effects
        blackHoles.forEach(blackHole => {
          const toBlackHole = new THREE.Vector3().subVectors(blackHole.position, newPlanet.position)
          const distanceToBlackHole = toBlackHole.length()

          if (distanceToBlackHole < blackHole.size * 2) {
            // Mark for removal (absorbed by black hole)
            newPlanet.absorbed = true
          } else if (distanceToBlackHole < 30) {
            // Apply gravitational pull
            const gravityStrength = 50 / (distanceToBlackHole ** 2)
            toBlackHole.normalize().multiplyScalar(gravityStrength * adjustedDelta)
            newPlanet.position.add(toBlackHole)
          }
        })

        // Update trail
        newPlanet.trail = [...(newPlanet.trail || []), newPlanet.position.clone()]
        if (newPlanet.trail.length > 50) {
          newPlanet.trail.shift()
        }

        return newPlanet
      }).filter(p => !p.absorbed)
    })

    // Update galaxy rotation
    if (galaxyRef.current) {
      galaxyRef.current.rotation.y += 0.0001 * simulationSpeed
    }
  })

  // Expose methods via ref
  useImperativeHandle(ref, () => ({
    clearAll: () => {
      setPlanets([])
      setBlackHoles([])
    }
  }))

  return (
    <>
      <color attach="background" args={['#000510']} />

      {/* Lighting */}
      <ambientLight intensity={0.3} />
      <pointLight position={[0, 0, 0]} intensity={2} color="#ffffff" />

      {/* Camera controls */}
      <OrbitControls
        enablePan={true}
        enableZoom={true}
        enableRotate={true}
        minDistance={10}
        maxDistance={200}
        enabled={mode === 'view'}
      />

      {/* Galaxy */}
      <Galaxy ref={galaxyRef} />

      {/* Planets */}
      {planets.map(planet => (
        <Planet
          key={planet.id}
          planet={planet}
          showOrbit={showOrbits}
        />
      ))}

      {/* Black Holes */}
      {blackHoles.map(blackHole => (
        <BlackHole
          key={blackHole.id}
          blackHole={blackHole}
        />
      ))}

      {/* Nebula effect background */}
      <mesh position={[0, 0, -100]}>
        <planeGeometry args={[500, 500]} />
        <meshBasicMaterial
          color="#1a0f2e"
          transparent
          opacity={0.3}
        />
      </mesh>
    </>
  )
})

export default GalaxySimulator
