import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  base: '/svlink/',
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/svlink/api': {
        target: 'http://localhost:8080',
        changeOrigin: true,
      }
    }
  }
})
