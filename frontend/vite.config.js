import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  esbuild: { jsx: 'automatic' },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.js'],
  },
  server: {
    proxy: {
      '/api':      'http://localhost:8002',
      '/auth':     'http://localhost:8002',
      '/webhook':  'http://localhost:8002',
      '/health':   'http://localhost:8002',
    }
  }
})
