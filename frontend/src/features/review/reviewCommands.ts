import { resourceId } from '../../shared/resourceId'
import { clipRectangle, validRectangle } from './geometry'
import {
  contentKey,
  documentFromSeed,
  freezeBox,
  originalDocument,
  prepareOriginal,
  sameRectangle,
  sealDocument,
  validateDocument,
} from './reviewDocument'
import {
  ReviewEditError,
  type Category,
  type FrozenBox,
  type RawResult,
  type Rectangle,
  type ReviewDocument,
  type ReviewSeed,
  type ReviewStatus,
} from './types'

type Command = Readonly<{ before: ReviewDocument; after: ReviewDocument }>

export function createReviewEditor(original: RawResult, seed?: ReviewSeed) {
  const raw = prepareOriginal(original)
  const unreviewed = originalDocument(raw)
  const originals = new Map(raw.predictions.map((box) => [box.raw_box_id, box]))
  let current = documentFromSeed(raw, seed)
  let savedKey = contentKey(current)
  const undo: Command[] = [],
    redo: Command[] = []
  function apply(boxes: readonly FrozenBox[], allConfirmed: boolean): boolean {
    const next = sealDocument(raw.raw_version, boxes, allConfirmed)
    validateDocument(raw, next)
    if (contentKey(next) === contentKey(current)) return false
    undo.push(Object.freeze({ before: current, after: next }))
    if (undo.length > 100) undo.shift()
    redo.length = 0
    current = next
    return true
  }
  function selected(id: string): FrozenBox {
    const box = current.boxes.find((value) => value.box_id === id)
    if (!box) throw new ReviewEditError('box_not_found')
    return box
  }
  function replace(id: string, box: FrozenBox, allConfirmed: boolean): boolean {
    return apply(
      current.boxes.map((value) => (value.box_id === id ? box : value)),
      allConfirmed,
    )
  }
  function modify(id: string, update: (box: FrozenBox) => FrozenBox): boolean {
    const before = selected(id)
    const after = update(before)
    if (after === before) return false
    return replace(id, freezeBox({ ...after, confirmed: false }), false)
  }
  return Object.freeze({
    snapshot: (): ReviewDocument => current,
    history: () => Object.freeze({ undo: undo.length, redo: redo.length }),
    dirty: () => contentKey(current) !== savedKey,
    status(): ReviewStatus {
      const changed = current.boxes.some((box) => {
        if (box.source === 'manual') return true
        const prediction = originals.get(box.raw_box_id)
        return (
          !prediction ||
          !box.included ||
          box.category !== prediction.category ||
          !sameRectangle(box.rectangle, prediction)
        )
      })
      return changed ? 'modified' : current.all_confirmed ? 'confirmed' : 'unreviewed'
    },
    setCategory(id: string, category: Category): boolean {
      return modify(id, (box) =>
        box.category === category ? box : freezeBox({ ...box, category }),
      )
    },
    setRectangle(id: string, rectangle: Readonly<Rectangle>): boolean {
      return modify(id, (box) => {
        if (sameRectangle(box.rectangle, rectangle)) return box
        const clipped = clipRectangle(rectangle, raw, 0)
        if (sameRectangle(box.rectangle, clipped)) return box
        validRectangle(clipped, raw, 2)
        return freezeBox({ ...box, rectangle: clipped })
      })
    },
    setIncluded(id: string, included: boolean): boolean {
      return modify(id, (box) =>
        box.included === included ? box : freezeBox({ ...box, included }),
      )
    },
    confirmBox(id: string, confirmed = true): boolean {
      const box = selected(id)
      if (box.confirmed === confirmed) return false
      // Confirming the last box is still not the explicit confirm-all action.
      return replace(
        id,
        freezeBox({ ...box, confirmed }),
        confirmed ? current.all_confirmed : false,
      )
    },
    confirmAll(): boolean {
      return apply(
        current.boxes.map((box) => (box.confirmed ? box : freezeBox({ ...box, confirmed: true }))),
        true,
      )
    },
    addManual(category: Category, rectangle: Readonly<Rectangle>, boxId = resourceId()): boolean {
      if (current.boxes.some((box) => box.box_id === boxId))
        throw new ReviewEditError('invalid_document')
      const box = freezeBox({
        box_id: boxId,
        source: 'manual',
        category,
        rectangle: clipRectangle(rectangle, raw),
        included: true,
        confirmed: false,
        confidence: null,
      })
      return apply([...current.boxes, box], false)
    },
    restoreBox(id: string): boolean {
      const box = selected(id)
      if (box.source === 'manual')
        return apply(
          current.boxes.filter((value) => value.box_id !== id),
          false,
        )
      const restored = unreviewed.boxes.find((value) => value.box_id === id)
      if (!restored) throw new ReviewEditError('invalid_document')
      return replace(id, restored, false)
    },
    restoreAll(confirmed: true): boolean {
      if (confirmed !== true) throw new ReviewEditError('restore_confirmation_required')
      return apply(unreviewed.boxes, false)
    },
    undo(): boolean {
      const command = undo.pop()
      if (!command) return false
      current = command.before
      redo.push(command)
      return true
    },
    redo(): boolean {
      const command = redo.pop()
      if (!command) return false
      current = command.after
      undo.push(command)
      return true
    },
    acknowledge(snapshot: ReviewDocument): void {
      // Called only after the adapter verifies the server ACK for this exact sent snapshot.
      validateDocument(raw, snapshot)
      savedKey = contentKey(snapshot)
    },
  })
}

export type ReviewEditor = ReturnType<typeof createReviewEditor>
