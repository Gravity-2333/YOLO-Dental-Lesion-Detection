import { fileURLToPath, URL } from 'node:url'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  define: {
    __BUILD_ID__: JSON.stringify('component-fixture-build'),
    __API_SCHEMA_SHA256__: JSON.stringify('b'.repeat(64)),
    __APP_MODE__: JSON.stringify('application'),
  },
  plugins: [vue()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  test: { environment: 'jsdom', include: ['src/**/*.test.ts'], maxWorkers: 1, restoreMocks: true },
})
