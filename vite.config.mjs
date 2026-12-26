import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  root: 'ui',
  base: './',
  plugins: [react()],
  build: { outDir: '../out/ui', emptyOutDir: true, sourcemap: false }
})
