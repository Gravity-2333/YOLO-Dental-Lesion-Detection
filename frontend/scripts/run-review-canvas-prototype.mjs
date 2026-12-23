import { chromium, expect } from '@playwright/test'
import { mkdirSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

// Explicit expanded scenarios. No discovery and no clinical application/data.
const scenarios = new Map([
  ['EV06', { scale: 1, dpr: 1, repetitions: 100 }],
  ['EV07', { scale: 0.25, dpr: 2, repetitions: 1 }],
  ['EV08', { scale: 4, dpr: 3, repetitions: 1 }],
])
const ids = process.argv.slice(2)
if (!ids.length || new Set(ids).size !== ids.length || ids.some((id) => !scenarios.has(id)))
  throw new Error('Choose exact scenario IDs: EV06 EV07 EV08')
const root = fileURLToPath(new URL('../../', import.meta.url))
const directory = path.join(root, 'artifacts/P2-05/canvas-runtime', String(Date.now()))
mkdirSync(directory, { recursive: true })
const browser = await chromium.launch({
  executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: true,
  args: ['--disable-background-networking', '--disable-component-update'],
})
const results = []
try {
  for (const id of ids) {
    const config = scenarios.get(id)
    const context = await browser.newContext({
      viewport: { width: 1440, height: 1100 },
      deviceScaleFactor: config.dpr,
    })
    await context.route('**/*', (route) => {
      const url = new URL(route.request().url())
      return url.origin === 'http://127.0.0.1:7860' || url.protocol === 'data:'
        ? route.continue()
        : route.abort()
    })
    const page = await context.newPage()
    const errors = []
    page.on('pageerror', (error) => errors.push(String(error)))
    try {
      await page.goto('http://127.0.0.1:7860/review')
      await page.getByRole('button', { name: '打开合成画布原型', exact: true }).click()
      const panel = page.getByRole('region', { name: '合成复核画布原型' })
      const canvas = page.getByLabel('复核画布', { exact: true }).last()
      await expect(canvas.locator('canvas')).toHaveCount(1)
      await panel.getByRole('button', { name: `${config.scale}倍`, exact: true }).click()
      await expect(canvas).toHaveAttribute('data-scale', String(config.scale))
      async function state() {
        return JSON.parse(await page.getByLabel('原型规范坐标').textContent())
      }
      async function point(x, y) {
        await canvas.scrollIntoViewIfNeeded()
        const bounds = await canvas.boundingBox()
        if (!bounds) throw new Error('Canvas bounds missing')
        return {
          x: bounds.x + Number(await canvas.getAttribute('data-offset-x')) + x * config.scale,
          y: bounds.y + Number(await canvas.getAttribute('data-offset-y')) + y * config.scale,
        }
      }
      async function drag(from, to) {
        await page.mouse.move(from.x, from.y)
        await page.mouse.down()
        await page.mouse.move(to.x, to.y, { steps: 4 })
        await page.mouse.up()
      }
      for (const [index, boxId] of [
        'top-left',
        'top-right',
        'bottom-left',
        'bottom-right',
      ].entries()) {
        await panel.getByLabel('当前框', { exact: true }).selectOption(boxId)
        await panel.getByRole('button', { name: '定位此框', exact: true }).click()
        const before = (await state()).boxes.find((box) => box.box_id === boxId).rectangle
        const dx = index % 2 ? -20 : 20,
          dy = index > 1 ? -12 : 12
        const cx = (before.x1 + before.x2) / 2,
          cy = (before.y1 + before.y2) / 2
        await drag(await point(cx, cy), await point(cx + dx, cy + dy))
        await expect
          .poll(async () => (await state()).boxes.find((box) => box.box_id === boxId).rectangle.x1)
          .toBeCloseTo(before.x1 + dx, 5)
        const after = (await state()).boxes.find((box) => box.box_id === boxId).rectangle
        expect(after.y1).toBeCloseTo(before.y1 + dy, 5)
        expect(after.x2 - after.x1).toBeCloseTo(before.x2 - before.x1, 5)
      }
      await panel.getByLabel('当前框', { exact: true }).selectOption('top-left')
      await panel.getByRole('button', { name: '定位此框', exact: true }).click()
      const baseline = (await state()).boxes.find((box) => box.box_id === 'top-left').rectangle
      // Continuous forward/back chain. At .25 scale the movement still exceeds 4 CSS pixels.
      for (let i = 0; i < config.repetitions; i++) {
        const before = (await state()).boxes.find((box) => box.box_id === 'top-left').rectangle
        const dx = i % 2 ? -20 : 20,
          dy = i % 2 ? -12 : 12
        const cx = (before.x1 + before.x2) / 2,
          cy = (before.y1 + before.y2) / 2
        await drag(await point(cx, cy), await point(cx + dx, cy + dy))
        await expect
          .poll(
            async () => (await state()).boxes.find((box) => box.box_id === 'top-left').rectangle.x1,
          )
          .toBeCloseTo(before.x1 + dx, 5)
      }
      const beforeResize = (await state()).boxes.find((box) => box.box_id === 'top-left').rectangle
      if (config.repetitions === 100) expect(beforeResize).toEqual(baseline)
      await drag(
        await point(beforeResize.x2, beforeResize.y2),
        await point(beforeResize.x2 + 24, beforeResize.y2 + 16),
      )
      await expect
        .poll(
          async () => (await state()).boxes.find((box) => box.box_id === 'top-left').rectangle.x2,
        )
        .toBeCloseTo(beforeResize.x2 + 24, 5)
      const afterResize = (await state()).boxes.find((box) => box.box_id === 'top-left').rectangle
      expect(afterResize.y2).toBeCloseTo(beforeResize.y2 + 16, 5)
      await page.setViewportSize({ width: 1300, height: 950 })
      await expect(canvas).toHaveAttribute('data-scale', String(config.scale))
      expect((await state()).boxes.find((box) => box.box_id === 'top-left').rectangle).toEqual(
        afterResize,
      )
      await panel.getByRole('button', { name: '撤销', exact: true }).click()
      expect((await state()).boxes.find((box) => box.box_id === 'top-left').rectangle).toEqual(
        beforeResize,
      )
      await panel.getByRole('button', { name: '重做', exact: true }).click()
      expect((await state()).boxes.find((box) => box.box_id === 'top-left').rectangle).toEqual(
        afterResize,
      )
      const buffer = await canvas.locator('canvas').evaluate((element) => ({
        width: element.width,
        css: element.getBoundingClientRect().width,
      }))
      expect(buffer.width / buffer.css).toBeCloseTo(config.dpr, 2)
      expect((await state()).rawUnchanged).toBe(true)
      expect((await state()).history.undo).toBeLessThanOrEqual(100)
      expect(errors).toEqual([])
      await canvas.screenshot({ path: path.join(directory, `${id}.png`) })
      results.push({ id, ...config, status: 'passed', state: await state(), buffer })
    } catch (error) {
      results.push({ id, ...config, status: 'failed', error: String(error), pageErrors: errors })
      await page
        .screenshot({ path: path.join(directory, `${id}-failure.png`), fullPage: true })
        .catch(() => {})
      throw error
    } finally {
      await context.close()
    }
  }
} finally {
  await browser.close()
  writeFileSync(
    path.join(directory, 'results.json'),
    JSON.stringify({ scenarios: results.length, results }, null, 2),
  )
  console.log(
    JSON.stringify({ directory, results: results.map(({ id, status }) => ({ id, status })) }),
  )
}
