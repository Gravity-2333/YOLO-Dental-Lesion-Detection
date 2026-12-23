import { chromium, expect } from '@playwright/test'
import { mkdirSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const cases = new Map([
  ['EV09', { viewport: { width: 1440, height: 1100 }, deviceScaleFactor: 1 }],
  [
    'EV10',
    { viewport: { width: 430, height: 932 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true },
  ],
])
const ids = process.argv.slice(2)
if (!ids.length || new Set(ids).size !== ids.length || ids.some((id) => !cases.has(id)))
  throw new Error('Choose exact scenario IDs: EV09 EV10')
const directory = path.join(
  fileURLToPath(new URL('../../', import.meta.url)),
  'artifacts/P2-05/canvas-input',
  String(Date.now()),
)
mkdirSync(directory, { recursive: true })
const browser = await chromium.launch({
  executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: true,
})
const results = []
try {
  for (const id of ids) {
    const context = await browser.newContext(cases.get(id))
    await context.route('**/*', (route) =>
      new URL(route.request().url()).origin === 'http://127.0.0.1:7860'
        ? route.continue()
        : route.abort(),
    )
    const page = await context.newPage(),
      errors = []
    page.on('pageerror', (error) => errors.push(String(error)))
    try {
      await page.goto('http://127.0.0.1:7860/review')
      await page.getByRole('button', { name: '打开合成画布原型', exact: true }).click()
      const panel = page.getByRole('region', { name: '合成复核画布原型' })
      const canvas = panel.getByLabel('复核画布', { exact: true })
      await expect(canvas.locator('canvas')).toHaveCount(1)
      const state = async () => JSON.parse(await panel.getByLabel('原型规范坐标').textContent())
      await panel.getByRole('button', { name: '1倍', exact: true }).click()
      await panel.getByRole('button', { name: '定位此框', exact: true }).click()
      async function point(x, y) {
        await canvas.scrollIntoViewIfNeeded()
        const bounds = await canvas.boundingBox()
        if (!bounds) throw new Error('Canvas bounds missing')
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
      if (id === 'EV09') {
        await panel.getByLabel('原型工具模式').selectOption('draw')
        const start = await point(200, 160),
          end = await point(260, 210)
        const bounds = await canvas.boundingBox()
        if (!bounds) throw new Error('Canvas bounds missing')
        const origin = {
          x: bounds.x + Number(await canvas.getAttribute('data-offset-x')),
          y: bounds.y + Number(await canvas.getAttribute('data-offset-y')),
        }
        await drag(start, end)
        await expect.poll(async () => (await state()).boxes.length).toBe(5)
        const manual = (await state()).boxes.find((box) => box.source === 'manual')
        // Chrome mouse events use integral client pixels. Compare the inverse of
        // the actual dispatched pixels, including the fractional layout origin.
        expect(manual.rectangle).toEqual({
          x1: start.x - origin.x,
          y1: start.y - origin.y,
          x2: end.x - origin.x,
          y2: end.y - origin.y,
        })
        expect(manual.confidence).toBeNull()
        await panel.getByLabel('当前框', { exact: true }).selectOption(manual.box_id)
        await panel.getByRole('button', { name: '排除此框', exact: true }).click()
        expect((await state()).boxes.find((box) => box.box_id === manual.box_id).included).toBe(
          false,
        )
        await panel.getByRole('button', { name: '恢复此框原始', exact: true }).click()
        expect((await state()).boxes).toHaveLength(4)
        await panel.getByRole('button', { name: '撤销', exact: true }).click()
        expect((await state()).boxes).toHaveLength(5)
        await panel.getByLabel('允许编辑').uncheck()
        const before = await state()
        await drag(await point(200, 160), await point(260, 210))
        expect(await state()).toEqual(before)
        await panel.getByLabel('原型工具模式').selectOption('select')
        await drag(await point(70, 60), await point(90, 72))
        expect(await state()).toEqual(before)
        await page.getByRole('button', { name: '关闭合成画布原型', exact: true }).click()
        await expect(panel).toHaveCount(0)
        await page.getByRole('button', { name: '打开合成画布原型', exact: true }).click()
        await expect(panel.locator('canvas')).toHaveCount(1)
        expect((await state()).history).toEqual({ undo: 0, redo: 0 })
        expect((await state()).boxes).toHaveLength(4)
      } else {
        await expect(panel.getByLabel('原型工具模式').locator('option[value="draw"]')).toHaveCount(
          0,
        )
        const before = await state()
        const from = await point(70, 60),
          to = { x: from.x + 30, y: from.y + 20 }
        const session = await context.newCDPSession(page)
        await session.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [from] })
        await session.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [to] })
        await session.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
        await session.detach()
        expect(await state()).toEqual(before)
        await panel.getByRole('button', { name: '确认此框', exact: true }).tap()
        expect((await state()).boxes.find((box) => box.box_id === 'top-left').confirmed).toBe(true)
      }
      expect((await state()).rawUnchanged).toBe(true)
      expect(errors).toEqual([])
      await panel.screenshot({ path: path.join(directory, `${id}.png`) })
      results.push({ id, status: 'passed', state: await state() })
    } catch (error) {
      results.push({ id, status: 'failed', error: String(error), pageErrors: errors })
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
