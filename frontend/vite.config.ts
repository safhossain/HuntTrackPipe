import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'

// Node's env, declared here because @types/node is not installed.
declare const process: { env: Record<string, string | undefined> }

// Ports differ from Resumate (8000 / 5173) so both apps can run side by side.
// The HTP_* overrides let `npm run sandbox` run beside `npm run dev`.
export default defineConfig({
  cacheDir: process.env.HTP_VITE_CACHE || 'node_modules/.vite',
  plugins: [tailwindcss(), vue()],
  server: {
    port: Number(process.env.HTP_UI_PORT || 5180),
    strictPort: true,
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${process.env.HTP_API_PORT || 8010}`,
        changeOrigin: true,
      },
    },
  },
})
