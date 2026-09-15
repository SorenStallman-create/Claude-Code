import { useCallback, useEffect, useRef, useState } from 'react'
import { Canvas } from '@react-three/fiber'
import Scene from './scene/Scene'
import ControlPanel from './ui/ControlPanel'
import { STAR_COUNT } from './sim/constants'
import './App.css'

const SPEEDS = [0.25, 0.5, 1, 2, 4]

export default function App() {
  const [mode, setModeState] = useState('view')
  const [showTrails, setShowTrails] = useState(true)
  const [speed, setSpeed] = useState(1)
  const [paused, setPaused] = useState(false)
  const [showIntro, setShowIntro] = useState(true)

  // Mutable so the render loop can update it without re-rendering the scene.
  const statsRef = useRef({ planets: 0, blackHoles: 0, stars: STAR_COUNT, fps: 0 })
  const apiRef = useRef({ clear: () => {}, seed: () => {} })

  // The canvas pointer handlers read the armed tool from this ref. Updating it
  // synchronously means a click that lands in the same tick as the keypress
  // that armed the tool is still honoured -- waiting for a React commit would
  // silently drop it.
  const modeRef = useRef('view')
  const setMode = useCallback((next) => {
    const value = typeof next === 'function' ? next(modeRef.current) : next
    modeRef.current = value
    setModeState(value)
  }, [])

  const clear = useCallback(() => {
    apiRef.current.clear()
    setMode('view')
  }, [setMode])

  const seed = useCallback(() => apiRef.current.seed(), [])

  useEffect(() => {
    const timer = setTimeout(() => setShowIntro(false), 7000)
    return () => clearTimeout(timer)
  }, [])

  useEffect(() => {
    const onKey = (e) => {
      if (e.target.tagName === 'INPUT') return
      const k = e.key.toLowerCase()

      if (k === 'p') setMode((m) => (m === 'planet' ? 'view' : 'planet'))
      else if (k === 'b') setMode((m) => (m === 'blackhole' ? 'view' : 'blackhole'))
      else if (k === 'o') setShowTrails((v) => !v)
      else if (k === 'c') clear()
      else if (k === 'escape') setMode('view')
      else if (e.code === 'Space') {
        e.preventDefault()
        setPaused((v) => !v)
      } else if (k >= '1' && k <= '5') {
        setSpeed(SPEEDS[Number(k) - 1])
      } else return

      setShowIntro(false)
    }

    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [clear, setMode])

  return (
    <div className={`app app--${mode}`}>
      <Canvas
        flat
        dpr={[1, 2]}
        camera={{ fov: 55, near: 0.1, far: 2000, position: [0, 190, 250] }}
        gl={{ antialias: true, powerPreference: 'high-performance' }}
      >
        <Scene
          mode={mode}
          modeRef={modeRef}
          setMode={setMode}
          showTrails={showTrails}
          speed={speed}
          paused={paused}
          statsRef={statsRef}
          apiRef={apiRef}
        />
      </Canvas>

      <ControlPanel
        mode={mode}
        setMode={setMode}
        showTrails={showTrails}
        setShowTrails={setShowTrails}
        speed={speed}
        setSpeed={setSpeed}
        paused={paused}
        setPaused={setPaused}
        statsRef={statsRef}
        onClear={clear}
        onSeed={seed}
      />

      <div className={`intro ${showIntro ? '' : 'intro--gone'}`}>
        <strong>Drag</strong> to orbit · <strong>Scroll</strong> to zoom ·
        Press <kbd>P</kbd> then click the disc to drop a planet · <kbd>B</kbd> for a black hole
      </div>
    </div>
  )
}
