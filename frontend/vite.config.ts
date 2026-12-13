import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  base: '/svevi/',
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/svevi/api': {
        target: 'http://localhost:8080',
        changeOrigin: true,
      }
    }
  }
})
