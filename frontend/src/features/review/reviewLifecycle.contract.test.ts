import { expect, test } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import { createReviewLifecycleApi, type RecoverySource } from './reviewLifecycleApi'
import type { DraftState } from './reviewApi'
import type { RawResult } from './types'

const raw: RawResult = {
  task_id: 'task',
  image_id: 'image',
  model_id: 'model',
  raw_version: 'raw',
  width: 64,
  height: 64,
  predictions: [
    { raw_box_id: 'box', category: 'Caries', confidence: 0.9, x1: 1, y1: 2, x2: 20, y2: 30 },
  ],
}
const baseline: DraftState = {
  raw_version: 'raw',
  base_revision_id: 'current-formal',
  draft_revision: 3,
  all_confirmed: false,
  updated_at: '2026-10-18T07:00:00Z',
  boxes: [
    {
      box_id: 'box',
      raw_box_id: 'box',
      source: 'model',
      category: 'Caries',
      rectangle: { x1: 1, y1: 2, x2: 20, y2: 30 },
      included: true,
      confirmed: false,
    },
  ],
}
const source: RecoverySource = {
  raw_version: 'raw',
  snapshot_id: 'snapshot',
  source_draft_revision: 2,
  source_base_revision_id: null,
  restored_at: '2026-10-18T07:00:01Z',
  from_older_version: true,
}

test('AC31 lifecycle adapter preserves lease CAS and old content provenance', async () => {
  const calls: { path: string; method: string; body: unknown; signal?: AbortSignal }[] = []
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      calls.push({
        path,
        method: options.method ?? 'GET',
        body: options.body,
        signal: options.signal,
      })
      let value: unknown
      if (path.endsWith('/discard')) {
        expect(options.protection).toBe('lease')
        expect(options.body).toEqual({ epoch: 4, expected_draft_revision: 2 })
        value = baseline
      } else if (path.endsWith('/discarded')) {
        value = {
          snapshot_id: 'snapshot',
          draft: { ...baseline, draft_revision: 2, base_revision_id: null },
        }
      } else if (path.endsWith('/restore')) {
        expect(options.protection).toBe('lease')
        expect(options.body).toEqual({
          epoch: 4,
          expected_draft_revision: 3,
          snapshot_id: 'snapshot',
        })
        value = { draft: { ...baseline, draft_revision: 4 }, source }
      } else value = source
      return options.decode(structuredClone(value))
    },
  }
  const api = createReviewLifecycleApi(client, raw)
  const controller = new AbortController()
  const reset = await api.discard({ epoch: 4, expected_draft_revision: 2 }, controller.signal)
  const trash = await api.discarded(controller.signal)
  const restored = await api.restore(
    { epoch: 4, expected_draft_revision: reset.draft_revision, snapshot_id: trash.snapshot_id },
    controller.signal,
  )
  expect(restored.source.from_older_version).toBe(true)
  expect(restored.draft.base_revision_id).toBe('current-formal')
  expect(await api.recoverySource(controller.signal)).toEqual(source)
  expect(calls.map((c) => c.method)).toEqual(['POST', 'GET', 'POST', 'GET'])
  expect(
    calls.every(
      (c) =>
        c.path.startsWith('/reviews/task/image/model/draft/') && c.signal === controller.signal,
    ),
  ).toBe(true)
  expect(raw.predictions[0]?.category).toBe('Caries')
})

test('AC32 lifecycle restore rejects provenance from another raw result', async () => {
  let writes = 0
  const api = createReviewLifecycleApi(
    {
      async request<T>(_path: string, options: RequestOptions<T>) {
        writes++
        return options.decode({
          draft: { ...baseline, draft_revision: 4 },
          source: { ...source, raw_version: 'other-raw' },
        })
      },
    },
    raw,
  )
  await expect(
    api.restore({ epoch: 4, expected_draft_revision: 3, snapshot_id: 'snapshot' }),
  ).rejects.toMatchObject({
    kind: 'protocol',
    code: 'invalid_response',
  } satisfies Partial<ApiFailure>)
  expect(writes).toBe(1)
})
