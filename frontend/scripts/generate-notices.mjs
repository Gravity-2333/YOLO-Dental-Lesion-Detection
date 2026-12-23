import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const lock = JSON.parse(readFileSync(path.join(root, 'package-lock.json'), 'utf8'))
const notices = [
  'Third-party runtime dependency notices',
  'Generated from package-lock.json; do not edit by hand.',
  '',
]
let count = 0
for (const [directory, metadata] of Object.entries(lock.packages)) {
  if (!directory || metadata.dev || !directory.startsWith('node_modules/')) continue
  const full = path.join(root, directory)
  if (!existsSync(full)) continue
  const info = JSON.parse(readFileSync(path.join(full, 'package.json'), 'utf8'))
  notices.push(
    `\n=== ${info.name}@${info.version} (${metadata.license ?? info.license ?? 'SEE PACKAGE'}) ===`,
  )
  const licenseFiles = readdirSync(full, { withFileTypes: true }).filter(
    (entry) => entry.isFile() && /^(licen[sc]e|copying|notice)(\.|$)/i.test(entry.name),
  )
  if (!licenseFiles.length) {
    const fallback =
      info.name === '@vue/devtools-api' && info.version === '6.6.4'
        ? path.join(root, 'licenses/vue-devtools-api-6.6.4-LICENSE')
        : null
    if (!fallback || !existsSync(fallback))
      throw new Error(`Missing runtime licence text: ${directory}`)
    notices.push(readFileSync(fallback, 'utf8'))
  }
  for (const file of licenseFiles)
    notices.push(`${file.name}\n${readFileSync(path.join(full, file.name), 'utf8')}`)
  count++
}
mkdirSync(path.join(root, 'public'), { recursive: true })
writeFileSync(path.join(root, 'public/third-party-notices.txt'), `${notices.join('\n')}\n`)
console.log(`Preserved licence/notice text for ${count} installed runtime packages`)
