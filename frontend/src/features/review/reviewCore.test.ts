import { expect, test } from 'vitest'
import { createReviewEditor } from './reviewCommands'
import {
  fitViewport,
  localPoint,
  moveRectangle,
  panViewport,
  rectangleFromPoints,
  toDisplay,
  toImage,
  transformedRectangle,
  zoomAt,
} from './geometry'
import { ReviewEditError, type RawResult, type ReviewDocument } from './types'

function raw(): RawResult {
  return {
    task_id: 'task-review',
    image_id: 'image-review',
    model_id: 'model-review',
    raw_version: 'raw-review',
    width: 1000,
    height: 500,
    predictions: [
      {
        raw_box_id: 'model-a',
        category: 'Caries',
        confidence: 0.9,
        x1: 10,
        y1: 20,
        x2: 30,
        y2: 40,
      },
      {
        raw_box_id: 'model-tiny',
        category: 'Impacted',
        confidence: 0.6,
        x1: 100,
        y1: 100,
        x2: 100.5,
        y2: 100.75,
      },
    ],
  }
}
function box(document: ReviewDocument, id = 'model-a') {
  const found = document.boxes.find((value) => value.box_id === id)
  if (!found) throw new Error('Expected review box')
  return found
}

test('UL28 review viewport keeps pointer anchor and gesture coordinates in image space', () => {
  const image = { width: 1000, height: 500 }
  const fitted = fitViewport(image, { width: 800, height: 600 })
  expect(fitted).toEqual({ scale: 0.8, offsetX: 0, offsetY: 100 })
  const panned = panViewport(fitted, { x: 50, y: -20 })
  const anchor = localPoint({ x: 500, y: 350 }, { left: 100, top: 50 })
  const pinned = toImage(anchor, panned)
  const zoomed = zoomAt(panned, 4, anchor)
  expect(toDisplay(pinned, zoomed)).toEqual(anchor)
  const screenStart = toDisplay({ x: 450, y: 300 }, zoomed)
  const screenEnd = toDisplay({ x: 400, y: 250 }, zoomed)
  const rectangle = rectangleFromPoints(
    toImage(screenStart, zoomed),
    toImage(screenEnd, zoomed),
    image,
  )
  expect(rectangle).toEqual({ x1: 400, y1: 250, x2: 450, y2: 300 })
  const afterDrag = toImage({ x: screenEnd.x + 40, y: screenEnd.y + 20 }, zoomed)
  const beforeDrag = toImage(screenEnd, zoomed)
  const moved = moveRectangle(
    rectangle,
    { x: afterDrag.x - beforeDrag.x, y: afterDrag.y - beforeDrag.y },
    image,
  )
  expect(moved).toEqual({ x1: 410, y1: 255, x2: 460, y2: 305 })
  expect(
    transformedRectangle(
      { x: moved.x1, y: moved.y1, width: 50, height: 50, scaleX: 1.2, scaleY: 0.8, rotation: 0 },
      image,
    ),
  ).toEqual({ x1: 410, y1: 255, x2: 470, y2: 295 })
  expect(rectangle).toEqual({ x1: 400, y1: 250, x2: 450, y2: 300 })
})

test('UL29 review edit restore undo chain keeps original predictions and explicit confirmation', () => {
  const original = raw()
  const before = JSON.stringify(original)
  const editor = createReviewEditor(original)
  expect(editor.confirmBox('model-a')).toBe(true)
  expect(editor.snapshot().all_confirmed).toBe(false)
  expect(editor.setCategory('model-a', 'Impacted')).toBe(true)
  expect(box(editor.snapshot()).confirmed).toBe(false)
  editor.confirmAll()
  expect(editor.snapshot().all_confirmed).toBe(true)
  editor.setRectangle('model-a', { x1: 11, y1: 21, x2: 31, y2: 41 })
  expect(box(editor.snapshot()).confirmed).toBe(false)
  expect(editor.snapshot().all_confirmed).toBe(false)
  const tinySnapshot = editor.snapshot()
  expect(() =>
    editor.setRectangle('model-tiny', { x1: 101, y1: 100, x2: 101.5, y2: 100.75 }),
  ).toThrow(ReviewEditError)
  expect(editor.snapshot()).toBe(tinySnapshot)
  const manualId = '00000000-0000-4000-8000-000000000001'
  editor.addManual('Caries', { x1: 50, y1: 50, x2: 60, y2: 60 }, manualId)
  const manual = box(editor.snapshot(), manualId)
  expect(manual.source).toBe('manual')
  if (manual.source !== 'manual') throw new Error('Expected manual source')
  expect(manual.confidence).toBeNull()
  editor.setIncluded('model-a', false)
  expect(editor.snapshot().boxes).toHaveLength(3)
  editor.restoreBox('model-a')
  expect(box(editor.snapshot())).toMatchObject({
    category: 'Caries',
    included: true,
    confirmed: false,
    raw_box_id: 'model-a',
    rectangle: { x1: 10, y1: 20, x2: 30, y2: 40 },
  })
  editor.undo()
  expect(box(editor.snapshot()).included).toBe(false)
  editor.redo()
  editor.restoreBox(manualId)
  expect(editor.snapshot().boxes).toHaveLength(2)
  const beforeRestore = editor.snapshot()
  editor.restoreAll(true)
  expect(editor.status()).toBe('unreviewed')
  expect(editor.snapshot().boxes.every((value) => !value.confirmed)).toBe(true)
  editor.undo()
  expect(editor.snapshot()).toBe(beforeRestore)
  expect(editor.setCategory('model-a', 'Caries')).toBe(false)
  expect(editor.history().redo).toBe(1)
  editor.redo()
  expect(editor.dirty()).toBe(false)
  expect(Object.isFrozen(editor.snapshot())).toBe(true)
  expect(Object.isFrozen(box(editor.snapshot()).rectangle)).toBe(true)
  expect(JSON.stringify(original)).toBe(before)
})

test('UL30 late draft acknowledgement keeps newer edits and bounded undo baseline', () => {
  const editor = createReviewEditor(raw())
  editor.setRectangle('model-a', { x1: 1, y1: 5, x2: 11, y2: 15 })
  const sent = editor.snapshot()
  // One continuing edit session while its first snapshot is in flight.
  for (let gesture = 2; gesture <= 105; gesture++)
    editor.setRectangle('model-a', { x1: gesture, y1: 5, x2: gesture + 10, y2: 15 })
  const newer = editor.snapshot()
  expect(editor.history()).toEqual({ undo: 100, redo: 0 })
  editor.acknowledge(sent)
  expect(editor.snapshot()).toBe(newer)
  expect(editor.dirty()).toBe(true)
  for (let gesture = 0; gesture < 100; gesture++) expect(editor.undo()).toBe(true)
  expect(editor.undo()).toBe(false)
  expect(box(editor.snapshot()).rectangle.x1).toBe(5)
  expect(editor.dirty()).toBe(true)
  editor.redo()
  expect(box(editor.snapshot()).rectangle.x1).toBe(6)
  editor.setRectangle('model-a', box(sent).rectangle)
  expect(editor.history()).toEqual({ undo: 2, redo: 0 })
  expect(editor.dirty()).toBe(false)
})
