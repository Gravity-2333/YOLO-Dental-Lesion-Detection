import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { fileURLToPath, URL } from 'node:url'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

const schema = readFileSync(new URL('../docs/api/openapi.json', import.meta.url))
const apiSchemaSha256 = createHash('sha256').update(schema).digest('hex')
const buildStamp = new Date().toISOString().replace(/[^0-9]/g, '')

export default defineConfig(({ mode }) => {
  const appMode = mode === 'application' ? 'application' : 'layout-preview'
  const buildId = `${appMode}-${buildStamp}`
  return {
    plugins: [
      vue(),
      {
        name: 'dental-build-metadata',
        generateBundle() {
          this.emitFile({
            type: 'asset',
            fileName: 'build-meta.json',
            source: JSON.stringify(
              { build_id: buildId, api_schema_sha256: apiSchemaSha256, mode: appMode },
              null,
              2,
            ),
          })
        },
      },
    ],
    define: {
      __BUILD_ID__: JSON.stringify(buildId),
      __API_SCHEMA_SHA256__: JSON.stringify(apiSchemaSha256),
      __APP_MODE__: JSON.stringify(appMode),
    },
    resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
    server: {
      host: '127.0.0.1',
      port: 7860,
      strictPort: true,
      allowedHosts: ['127.0.0.1', 'localhost'],
    },
    preview: { host: '127.0.0.1', port: 7860, strictPort: true },
    build: { manifest: true, target: 'es2022', sourcemap: false },
  }
})
