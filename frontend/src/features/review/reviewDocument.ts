import { decodeSchema } from '@/shared/api/decodeSchema'
import { validRectangle } from './geometry'
import {
  ReviewEditError,
  type RawResult,
  type Immutable,
  type FrozenBox,
  type ReviewBox,
  type ReviewDocument,
  type ReviewSeed,
  type Rectangle,
} from './types'

export type Original = Immutable<RawResult>
export function sameRectangle(a: Readonly<Rectangle>, b: Readonly<Rectangle>): boolean {
  return a.x1 === b.x1 && a.y1 === b.y1 && a.x2 === b.x2 && a.y2 === b.y2
}
export function freezeBox(value: ReviewBox | FrozenBox): FrozenBox {
  const box = value.source === 'manual' ? { ...value, confidence: null } : { ...value }
  return Object.freeze({ ...box, rectangle: Object.freeze({ ...box.rectangle }) })
}
export function sealDocument(
  rawVersion: string,
  boxes: readonly FrozenBox[],
  allConfirmed: boolean,
): ReviewDocument {
  const ordered = [...boxes].sort((a, b) =>
    a.box_id < b.box_id ? -1 : a.box_id > b.box_id ? 1 : 0,
  )
  return Object.freeze({
    raw_version: rawVersion,
    boxes: Object.freeze(ordered),
    all_confirmed: allConfirmed,
  })
}
export function prepareOriginal(value: RawResult): Original {
  const raw = decodeSchema('RawResult', value)
  const identities = new Set<string>()
  for (const prediction of raw.predictions) {
    validRectangle(prediction, raw)
    if (identities.has(prediction.raw_box_id)) throw new ReviewEditError('invalid_document')
    identities.add(prediction.raw_box_id)
  }
  return Object.freeze({
    ...raw,
    predictions: Object.freeze(
      raw.predictions.map((prediction) => Object.freeze({ ...prediction })),
    ),
  })
}
export function originalDocument(raw: Original): ReviewDocument {
  return sealDocument(
    raw.raw_version,
    raw.predictions.map((prediction) =>
      freezeBox({
        source: 'model',
        box_id: prediction.raw_box_id,
        raw_box_id: prediction.raw_box_id,
        category: prediction.category,
        rectangle: { x1: prediction.x1, y1: prediction.y1, x2: prediction.x2, y2: prediction.y2 },
        included: true,
        confirmed: false,
      }),
    ),
    false,
  )
}
export function validateDocument(raw: Original, document: ReviewDocument): void {
  if (document.raw_version !== raw.raw_version) throw new ReviewEditError('wrong_result_context')
  if (typeof document.all_confirmed !== 'boolean' || !Array.isArray(document.boxes))
    throw new ReviewEditError('invalid_document')
  const originals = new Map(raw.predictions.map((box) => [box.raw_box_id, box]))
  const seen = new Set<string>(),
    references = new Set<string>()
  for (const box of document.boxes) {
    if (seen.has(box.box_id)) throw new ReviewEditError('invalid_document')
    seen.add(box.box_id)
    if (box.source === 'model') {
      decodeSchema('ModelBox', box)
      const original = originals.get(box.raw_box_id)
      if (!original || box.box_id !== box.raw_box_id || references.has(box.raw_box_id))
        throw new ReviewEditError('invalid_document')
      validRectangle(box.rectangle, raw, sameRectangle(box.rectangle, original) ? 0 : 2)
      references.add(box.raw_box_id)
    } else {
      decodeSchema('ManualBox', box)
      if (!/^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/i.test(box.box_id))
        throw new ReviewEditError('invalid_document')
      validRectangle(box.rectangle, raw, 2)
    }
  }
  if (
    references.size !== originals.size ||
    (document.all_confirmed && !document.boxes.every((box) => box.confirmed))
  )
    throw new ReviewEditError('invalid_document')
}
export function documentFromSeed(raw: Original, seed?: ReviewSeed): ReviewDocument {
  if (!seed) return originalDocument(raw)
  const checked =
    'revision' in seed ? decodeSchema('FormalResult', seed) : decodeSchema('DraftState', seed)
  const version = 'revision' in checked ? checked.revision.raw_version : checked.raw_version
  const allConfirmed =
    'revision' in checked ? checked.revision.all_confirmed : checked.all_confirmed
  const result = sealDocument(version, checked.boxes.map(freezeBox), allConfirmed ?? false)
  validateDocument(raw, result)
  return result
}
export function contentKey(document: ReviewDocument): string {
  return JSON.stringify([
    document.raw_version,
    document.all_confirmed,
    [...document.boxes]
      .sort((a, b) => (a.box_id < b.box_id ? -1 : a.box_id > b.box_id ? 1 : 0))
      .map((box) => [
        box.box_id,
        box.source,
        box.source === 'model' ? box.raw_box_id : null,
        box.category,
        box.rectangle.x1,
        box.rectangle.y1,
        box.rectangle.x2,
        box.rectangle.y2,
        box.included,
        box.confirmed,
      ]),
  ])
}
