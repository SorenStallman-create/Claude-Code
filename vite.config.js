import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { viteSingleFile } from 'vite-plugin-singlefile'

// `npm run build` inlines every asset into a single dist/index.html, so the
// simulator can be opened straight from the filesystem with no dev server.
export default defineConfig({
  plugins: [react(), viteSingleFile()],
  server: { port: 3000, host: true },
  build: {
    target: 'es2020',
    cssCodeSplit: false,
    assetsInlineLimit: 100_000_000,
    chunkSizeWarningLimit: 8000,
    rollupOptions: { output: { inlineDynamicImports: true } },
  },
})
