import type { components } from '@/shared/api/generated/schema'

export type RawResult = components['schemas']['RawResult']
export type ReviewBox = components['schemas']['ModelBox'] | components['schemas']['ManualBox']
export type ReviewSeed = components['schemas']['DraftState'] | components['schemas']['FormalResult']
export type Rectangle = components['schemas']['OriginalRectangle']
export type Category = ReviewBox['category']
export type ReviewStatus = components['schemas']['ReviewRevision']['review_status']
export type Immutable<T> = T extends readonly (infer Item)[]
  ? readonly Immutable<Item>[]
  : T extends object
    ? { readonly [K in keyof T]: Immutable<T[K]> }
    : T
export type FrozenBox = Immutable<ReviewBox>
export type ReviewDocument = Immutable<{
  raw_version: string
  boxes: ReviewBox[]
  all_confirmed: boolean
}>
export type ImageSize = Readonly<{ width: number; height: number }>

export class ReviewEditError extends Error {
  constructor(
    readonly code:
      | 'invalid_geometry'
      | 'invalid_document'
      | 'wrong_result_context'
      | 'box_not_found'
      | 'restore_confirmation_required',
  ) {
    super(code)
    this.name = 'ReviewEditError'
  }
}
