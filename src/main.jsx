import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
)

// Star buffers and shader compilation happen on the first frame; give them two
// frames before dismissing the boot screen so it never flashes empty.
requestAnimationFrame(() =>
  requestAnimationFrame(() => {
    setTimeout(() => document.getElementById('boot')?.classList.add('done'), 350)
  })
)
