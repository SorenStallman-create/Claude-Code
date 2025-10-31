import React, { useState, useRef } from 'react'
import { Canvas } from '@react-three/fiber'
import GalaxySimulator from './components/GalaxySimulator'
import ControlPanel from './components/ControlPanel'
import './App.css'

function App() {
  const [mode, setMode] = useState('view') // 'view', 'addPlanet', 'addBlackHole'
  const [showOrbits, setShowOrbits] = useState(true)
  const [simulationSpeed, setSimulationSpeed] = useState(1)
  const [stats, setStats] = useState({ planets: 0, blackHoles: 0, stars: 20000 })
  const simulatorRef = useRef()

  const handleAddPlanet = () => {
    setMode(mode === 'addPlanet' ? 'view' : 'addPlanet')
  }

  const handleAddBlackHole = () => {
    setMode(mode === 'addBlackHole' ? 'view' : 'addBlackHole')
  }

  const handleClearAll = () => {
    if (simulatorRef.current) {
      simulatorRef.current.clearAll()
    }
    setMode('view')
  }

  const handleToggleOrbits = () => {
    setShowOrbits(!showOrbits)
  }

  const handleSpeedChange = (speed) => {
    setSimulationSpeed(speed)
  }

  return (
    <div className="app">
      <Canvas
        camera={{ position: [0, 50, 100], fov: 60 }}
        gl={{ antialias: true, alpha: false }}
      >
        <GalaxySimulator
          ref={simulatorRef}
          mode={mode}
          showOrbits={showOrbits}
          simulationSpeed={simulationSpeed}
          onModeChange={setMode}
          onStatsChange={setStats}
        />
      </Canvas>

      <ControlPanel
        mode={mode}
        showOrbits={showOrbits}
        simulationSpeed={simulationSpeed}
        stats={stats}
        onAddPlanet={handleAddPlanet}
        onAddBlackHole={handleAddBlackHole}
        onClearAll={handleClearAll}
        onToggleOrbits={handleToggleOrbits}
        onSpeedChange={handleSpeedChange}
      />
    </div>
  )
}

export default App
