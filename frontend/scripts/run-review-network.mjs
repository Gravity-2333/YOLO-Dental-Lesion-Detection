import { createServer } from 'vite'
import { readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

if (process.argv[2] !== 'BI87' || process.argv.length !== 5)
  throw new Error('BI87 requires exactly one clone.json')
const root = fileURLToPath(new URL('../../', import.meta.url))
const manifestPath = path.resolve(process.argv[3])
if (
  path.basename(manifestPath) !== 'clone.json' ||
  path.dirname(path.dirname(manifestPath)) !== path.join(root, 'artifacts/P2-05/review-network')
)
  throw new Error('Only named BI87 clone evidence accepted')
const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'))
const buildDirectory = path.resolve(process.argv[4])
if (!buildDirectory.startsWith(path.join(root, 'artifacts/P2-04') + path.sep))
  throw new Error('Fixture build required')
const build = JSON.parse(readFileSync(path.join(buildDirectory, 'build-meta.json'), 'utf8'))
const server = await createServer({
  server: { middlewareMode: true, hmr: false, watch: { ignored: ['**/*'] } },
  appType: 'custom',
})
try {
  const module = await server.ssrLoadModule('/verification/reviewNetworkHarness.ts')
  const result = await module.run({
    buildId: build.build_id,
    schemaSha256: build.api_schema_sha256,
  })
  writeFileSync(path.join(manifest.output, 'result.json'), JSON.stringify(result, null, 2), {
    flag: 'wx',
  })
  console.log(JSON.stringify({ scenario: 'BI87', passed: result.passed, output: manifest.output }))
} catch (error) {
  writeFileSync(
    path.join(manifest.output, `failure-${Date.now()}.json`),
    JSON.stringify({ scenario: 'BI87', error: String(error) }, null, 2),
    { flag: 'wx' },
  )
  throw error
} finally {
  await server.close()
}
