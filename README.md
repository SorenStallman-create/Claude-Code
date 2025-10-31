# 3D Galaxy Simulator

An interactive 3D galaxy simulator built with React and Three.js featuring beautiful visualizations, realistic physics, and interactive celestial objects.

![Galaxy Simulator](https://img.shields.io/badge/Three.js-000000?style=for-the-badge&logo=three.js&logoColor=white)
![React](https://img.shields.io/badge/React-20232A?style=for-the-badge&logo=react&logoColor=61DAFB)

## Features

### Core Features
- **Beautiful Spiral Galaxy**: 20,000+ colorful star particles arranged in a stunning spiral pattern
- **Interactive Camera Controls**: Click and drag to rotate, scroll to zoom in/out
- **Planet Placement**: Click anywhere in 3D space to add orbiting planets
- **Black Holes**: Add black holes that create gravitational effects on nearby objects
- **Realistic Physics**: Orbital mechanics and gravitational interactions

### Visual Effects
- Gradient colored stars (blues, purples, pinks, whites) in spiral distribution
- Atmospheric glow effects around planets
- Particle trails showing planet orbits
- Pulsing animation on black holes
- Accretion disk effects with light bending
- Dark space background with nebula effects
- Smooth 60fps animations

### UI Controls
- **Add Planet** - Click to enter placement mode, then click in 3D space
- **Add Black Hole** - Click to enter placement mode, then click in 3D space
- **Clear All** - Reset the entire scene
- **Toggle Orbits** - Show/hide orbital trails
- **Speed Slider** - Control simulation speed (0.1x - 3x)
- **Info Panel** - Real-time statistics (planets, black holes, stars)

### Physics Simulation
- Planets orbit the galaxy center at speeds based on distance
- Black holes pull nearby particles toward them
- Collision detection: planets are absorbed by black holes with visual effects
- Visually interesting physics (not scientifically accurate)

### Style
- Vibrant cosmic colors
- Modern glassmorphism UI design
- Semi-transparent control panel
- Responsive design

## Installation

```bash
# Install dependencies
npm install

# Start development server
npm run dev

# Build for production
npm run build

# Preview production build
npm run preview
```

## Usage

1. **Explore the Galaxy**: Drag to rotate the camera, scroll to zoom
2. **Add Planets**: Click "Add Planet" button, then click anywhere in the galaxy
3. **Add Black Holes**: Click "Add Black Hole" button, then click to place
4. **Watch the Physics**: Planets orbit the center, black holes pull nearby objects
5. **Adjust Speed**: Use the slider to speed up or slow down the simulation
6. **Toggle Orbits**: Show or hide the orbital trails for cleaner visuals
7. **Clear Scene**: Remove all added objects with the "Clear All" button

## Technologies

- **React 18** - UI framework
- **Three.js** - 3D graphics library
- **React Three Fiber** - React renderer for Three.js
- **React Three Drei** - Useful helpers for R3F
- **Vite** - Fast build tool and dev server

## Project Structure

```
├── src/
│   ├── components/
│   │   ├── Galaxy.jsx           # Spiral galaxy particle system
│   │   ├── Planet.jsx           # Planet with glow effects and trails
│   │   ├── BlackHole.jsx        # Black hole with accretion disk
│   │   ├── GalaxySimulator.jsx  # Main 3D scene and physics
│   │   ├── ControlPanel.jsx     # UI controls
│   │   └── ControlPanel.css     # Glassmorphism UI styles
│   ├── App.jsx                  # Main app component
│   ├── App.css                  # App styles
│   └── main.jsx                 # Entry point
├── index.html                   # HTML template
├── vite.config.js              # Vite configuration
└── package.json                # Dependencies
```

## Physics Details

### Orbital Mechanics
- Planets orbit using circular motion around the galaxy center
- Orbital speed decreases with distance: `speed = 0.3 / sqrt(distance)`
- Each planet maintains its orbital trail (last 50 positions)

### Black Hole Gravity
- Gravitational pull within 30 units: `force = 50 / distance²`
- Objects within 2× black hole radius are absorbed
- Spiral motion effect as objects approach the event horizon

### Collision Detection
- Simple radius-based collision detection
- Absorbed planets are removed with a smooth animation
- Real-time statistics update

## Performance

- Optimized particle system with 20,000 stars
- Efficient orbit calculations using polar coordinates
- WebGL rendering at 60fps
- Responsive design for various screen sizes

## Future Enhancements

- Sound effects and background music
- Different galaxy types (elliptical, irregular)
- Supernovae effects
- Time-lapse mode
- Save/load galaxy configurations
- Multiplayer mode for collaborative galaxy creation

## License

MIT License - feel free to use this project for learning or inspiration!

## Credits

Created with Three.js and React Three Fiber
