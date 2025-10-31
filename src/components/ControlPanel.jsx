import React from 'react'
import './ControlPanel.css'

function ControlPanel({
  mode,
  showOrbits,
  simulationSpeed,
  stats,
  onAddPlanet,
  onAddBlackHole,
  onClearAll,
  onToggleOrbits,
  onSpeedChange
}) {
  return (
    <div className="control-panel">
      <div className="panel-header">
        <h1>Galaxy Simulator</h1>
        <p className="subtitle">Interactive 3D Space Explorer</p>
      </div>

      <div className="panel-section">
        <h3>Add Objects</h3>
        <div className="button-group">
          <button
            className={`control-button ${mode === 'addPlanet' ? 'active' : ''}`}
            onClick={onAddPlanet}
          >
            <span className="button-icon">🪐</span>
            <span className="button-text">Add Planet</span>
          </button>
          <button
            className={`control-button ${mode === 'addBlackHole' ? 'active' : ''}`}
            onClick={onAddBlackHole}
          >
            <span className="button-icon">⚫</span>
            <span className="button-text">Add Black Hole</span>
          </button>
        </div>
        {mode !== 'view' && (
          <p className="instruction">Click anywhere in 3D space to place</p>
        )}
      </div>

      <div className="panel-section">
        <h3>View Controls</h3>
        <button
          className={`control-button ${showOrbits ? 'active' : ''}`}
          onClick={onToggleOrbits}
        >
          <span className="button-icon">🌀</span>
          <span className="button-text">
            {showOrbits ? 'Hide Orbits' : 'Show Orbits'}
          </span>
        </button>
      </div>

      <div className="panel-section">
        <h3>Simulation Speed</h3>
        <div className="slider-container">
          <input
            type="range"
            min="0.1"
            max="3"
            step="0.1"
            value={simulationSpeed}
            onChange={(e) => onSpeedChange(parseFloat(e.target.value))}
            className="speed-slider"
          />
          <div className="slider-labels">
            <span>Slow</span>
            <span className="speed-value">{simulationSpeed.toFixed(1)}x</span>
            <span>Fast</span>
          </div>
        </div>
      </div>

      <div className="panel-section">
        <h3>Statistics</h3>
        <div className="stats-grid">
          <div className="stat-item">
            <span className="stat-icon">⭐</span>
            <div className="stat-info">
              <span className="stat-value">{stats.stars.toLocaleString()}</span>
              <span className="stat-label">Stars</span>
            </div>
          </div>
          <div className="stat-item">
            <span className="stat-icon">🪐</span>
            <div className="stat-info">
              <span className="stat-value">{stats.planets}</span>
              <span className="stat-label">Planets</span>
            </div>
          </div>
          <div className="stat-item">
            <span className="stat-icon">⚫</span>
            <div className="stat-info">
              <span className="stat-value">{stats.blackHoles}</span>
              <span className="stat-label">Black Holes</span>
            </div>
          </div>
        </div>
      </div>

      <div className="panel-section">
        <button
          className="control-button danger"
          onClick={onClearAll}
        >
          <span className="button-icon">🗑️</span>
          <span className="button-text">Clear All</span>
        </button>
      </div>

      <div className="panel-footer">
        <p className="controls-help">
          <strong>Controls:</strong> Drag to rotate • Scroll to zoom • Click to interact
        </p>
      </div>
    </div>
  )
}

export default ControlPanel
