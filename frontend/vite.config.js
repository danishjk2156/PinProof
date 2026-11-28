import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/events': 'http://localhost:8000',
      '/audit': 'http://localhost:8000',
      '/safety': 'http://localhost:8000',
      '/demo': 'http://localhost:8000',
      '/runs': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
    },
  },
})
