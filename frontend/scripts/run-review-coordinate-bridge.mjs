import { chromium, expect } from '@playwright/test'
import { mkdirSync, writeFileSync, readFileSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

if (process.argv.slice(2).join(' ') !== 'EV11') throw new Error('Choose exact scenario ID: EV11')
const root = fileURLToPath(new URL('../../', import.meta.url))
const directory = path.join(root, 'artifacts/P2-05/coordinate-bridge', String(Date.now()))
mkdirSync(directory, { recursive: true })
const browser = await chromium.launch({
  executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: true,
})
let result = { id: 'EV11', status: 'running' }
try {
  const context = await browser.newContext({
    viewport: { width: 2000, height: 1500 },
    deviceScaleFactor: 2,
  })
  await context.route('**/*', (route) =>
    new URL(route.request().url()).origin === 'http://127.0.0.1:7860'
      ? route.continue()
      : route.abort(),
  )
  const page = await context.newPage(),
    errors = []
  page.on('pageerror', (error) => errors.push(String(error)))
  await page.goto('http://127.0.0.1:7860/review')
  await page.getByRole('button', { name: '打开合成画布原型', exact: true }).click()
  const panel = page.getByRole('region', { name: '合成复核画布原型' })
  const canvas = panel.getByLabel('复核画布', { exact: true })
  await expect(canvas.locator('canvas')).toHaveCount(1)
  const state = async () => JSON.parse(await panel.getByLabel('原型规范坐标').textContent())
  const original = await state()
  await panel.getByRole('button', { name: '1倍', exact: true }).click()
  await panel.getByRole('button', { name: '定位此框', exact: true }).click()
  async function point(x, y) {
    await canvas.scrollIntoViewIfNeeded()
    const bounds = await canvas.boundingBox()
    if (!bounds) throw new Error('Missing Canvas bounds')
    return {
      x: Math.round(bounds.x + Number(await canvas.getAttribute('data-offset-x')) + x),
      y: Math.round(bounds.y + Number(await canvas.getAttribute('data-offset-y')) + y),
    }
  }
  async function drag(from, to) {
    await page.mouse.move(from.x, from.y)
    await page.mouse.down()
    await page.mouse.move(to.x, to.y, { steps: 4 })
    await page.mouse.up()
  }
  await drag(await point(70, 60), await point(90, 72))
  await expect.poll(async () => (await state()).history.undo).toBe(1)
  await panel.getByLabel('原型工具模式').selectOption('draw')
  await drag(await point(200, 160), await point(260, 210))
  await expect.poll(async () => (await state()).boxes.length).toBe(5)
  await panel.getByLabel('当前框', { exact: true }).selectOption('bottom-right')
  await panel.getByRole('button', { name: '排除此框', exact: true }).click()
  const edited = await state()
  const manual = edited.boxes.find((box) => box.source === 'manual')
  expect(manual.confidence).toBeNull()
  expect(edited.rawUnchanged).toBe(true)
  await panel.getByLabel('当前框', { exact: true }).selectOption(manual.box_id)
  await panel.getByRole('button', { name: '定位此框', exact: true }).click()
  // Read-only detaches the Transformer so its handles cannot obscure sampled edges.
  await panel.getByLabel('允许编辑').uncheck()
  await canvas.scrollIntoViewIfNeeded()
  await page.evaluate(
    () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
  )
  const layout = await canvas.evaluate((element) => {
    const raster = element.querySelector('canvas')
    if (!raster) throw new Error('Canvas missing')
    return {
      scale: Number(element.dataset.scale),
      offsetX: Number(element.dataset.offsetX),
      offsetY: Number(element.dataset.offsetY),
      ratio: raster.width / raster.getBoundingClientRect().width,
      accent: getComputedStyle(element).getPropertyValue('--accent').trim(),
      png: raster.toDataURL('image/png'),
    }
  })
  writeFileSync(
    path.join(directory, 'frontend-canvas.png'),
    Buffer.from(layout.png.split(',')[1], 'base64'),
  )
  delete layout.png
  writeFileSync(
    path.join(directory, 'frontend-state.json'),
    JSON.stringify(
      {
        original,
        edited,
        layout,
        sampleBoxIds: ['top-left', manual.box_id],
        size: { width: 1600, height: 800 },
      },
      null,
      2,
    ),
  )
  expect(errors).toEqual([])
  await panel.screenshot({ path: path.join(directory, 'frontend.png') })
  execFileSync(
    'D:/studysorft/MiniForge3/envs/yolo/python.exe',
    [
      path.join(root, 'scripts/check_p2_coordinate_bridge.py'),
      path.join(directory, 'frontend-state.json'),
    ],
    { cwd: root, stdio: 'pipe', windowsHide: true },
  )
  const backend = JSON.parse(
    readFileSync(path.join(directory, 'backend-verification.json'), 'utf8'),
  )
  expect(backend.passed).toBe(true)
  result = { id: 'EV11', status: 'passed', backend }
} catch (error) {
  result = {
    id: 'EV11',
    status: 'failed',
    error: String(error),
    stdout: error.stdout?.toString(),
    stderr: error.stderr?.toString(),
  }
  throw error
} finally {
  await browser.close()
  writeFileSync(path.join(directory, 'result.json'), JSON.stringify(result, null, 2))
  console.log(JSON.stringify({ directory, id: result.id, status: result.status }))
}
