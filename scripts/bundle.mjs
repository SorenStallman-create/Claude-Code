// Copies the inlined build to galaxy.html at the repo root, so the simulator
// can be downloaded as one file and opened by double-clicking it -- no server,
// no install, no network.
import { copyFileSync, statSync } from 'node:fs'

const SRC = 'dist/index.html'
const OUT = 'galaxy.html'

copyFileSync(SRC, OUT)
const kb = (statSync(OUT).size / 1024).toFixed(0)
console.log(`\n  ${OUT} written (${kb} kB) - open it directly in any browser.\n`)
