import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', 'RUNA_')
  const webPort = Number(env.RUNA_WEB_PORT) || 15173
  const apiTarget = env.RUNA_API_ORIGIN || 'http://127.0.0.1:8000'
  const wsTarget = apiTarget.replace(/^http/, 'ws')

  return {
    plugins: [react()],
    server: {
      host: '0.0.0.0',
      port: webPort,
      strictPort: false,
      proxy: {
        '/api': {
          target: apiTarget,
          changeOrigin: true,
        },
        '/ws': {
          target: wsTarget,
          ws: true,
        },
      },
    },
  }
})
