import { useEffect, useState } from 'react'
import './ControlPanel.css'

const SPEEDS = [0.25, 0.5, 1, 2, 4]

function Stat({ label, value, accent }) {
  return (
    <div className="stat">
      <span className="stat-value" style={{ color: accent }}>
        {value}
      </span>
      <span className="stat-label">{label}</span>
    </div>
  )
}

export default function ControlPanel({
  mode,
  setMode,
  showTrails,
  setShowTrails,
  speed,
  setSpeed,
  paused,
  setPaused,
  statsRef,
  onClear,
  onSeed,
}) {
  const [stats, setStats] = useState({ planets: 0, blackHoles: 0, stars: 0, fps: 0 })
  const [open, setOpen] = useState(true)

  // Poll the mutable stats object instead of pushing updates through React on
  // every frame -- this keeps the 3D scene from re-rendering four times a second.
  useEffect(() => {
    const id = setInterval(() => setStats({ ...statsRef.current }), 250)
    return () => clearInterval(id)
  }, [statsRef])

  const toggle = (next) => setMode(mode === next ? 'view' : next)

  return (
    <>
      <div className={`panel ${open ? '' : 'panel--closed'}`}>
        <header className="panel-head">
          <div>
            <h1>Galaxy</h1>
            <p>interactive stellar sandbox</p>
          </div>
          <button className="icon-btn" onClick={() => setOpen(false)} title="Hide panel">
            ✕
          </button>
        </header>

        <section>
          <h2>Create</h2>
          <div className="row">
            <button
              className={`btn btn--planet ${mode === 'planet' ? 'is-active' : ''}`}
              onClick={() => toggle('planet')}
            >
              <span className="dot dot--planet" />
              Planet
              <kbd>P</kbd>
            </button>
            <button
              className={`btn btn--hole ${mode === 'blackhole' ? 'is-active' : ''}`}
              onClick={() => toggle('blackhole')}
            >
              <span className="dot dot--hole" />
              Black Hole
              <kbd>B</kbd>
            </button>
          </div>
          <p className={`hint ${mode !== 'view' ? 'hint--on' : ''}`}>
            {mode === 'view'
              ? 'Drag to orbit · scroll to zoom'
              : 'Click the galactic plane to place · hold Shift for many'}
          </p>
        </section>

        <section>
          <h2>Simulation</h2>
          <div className="row">
            <button className={`btn ${paused ? 'is-active' : ''}`} onClick={() => setPaused(!paused)}>
              {paused ? '▶ Resume' : '❚❚ Pause'}
              <kbd>space</kbd>
            </button>
            <button
              className={`btn ${showTrails ? 'is-active' : ''}`}
              onClick={() => setShowTrails(!showTrails)}
            >
              Orbits
              <kbd>O</kbd>
            </button>
          </div>

          <div className="speed">
            <div className="speed-head">
              <span>Speed</span>
              <span className="speed-value">{speed}×</span>
            </div>
            <input
              type="range"
              min={0}
              max={SPEEDS.length - 1}
              step={1}
              value={SPEEDS.indexOf(speed) === -1 ? 2 : SPEEDS.indexOf(speed)}
              onChange={(e) => setSpeed(SPEEDS[Number(e.target.value)])}
            />
            <div className="speed-ticks">
              {SPEEDS.map((s) => (
                <span key={s} className={s === speed ? 'on' : ''}>
                  {s}×
                </span>
              ))}
            </div>
          </div>
        </section>

        <section>
          <h2>Scene</h2>
          <div className="stats">
            <Stat label="stars" value={stats.stars.toLocaleString()} accent="#9fd8ff" />
            <Stat label="planets" value={stats.planets} accent="#ff6b9d" />
            <Stat label="black holes" value={stats.blackHoles} accent="#ff9a4a" />
            <Stat
              label="fps"
              value={stats.fps}
              accent={stats.fps >= 50 ? '#6ee7a8' : stats.fps >= 30 ? '#ffd54f' : '#ff6b6b'}
            />
          </div>
          <div className="row">
            <button className="btn" onClick={onSeed}>
              Seed system
            </button>
            <button className="btn btn--danger" onClick={onClear}>
              Clear all
              <kbd>C</kbd>
            </button>
          </div>
        </section>
      </div>

      {!open && (
        <button className="reopen" onClick={() => setOpen(true)}>
          ☰ Controls
        </button>
      )}
    </>
  )
}
