import { h, ref } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, expect, test, vi } from 'vitest'
import ReviewWorkspace from './ReviewWorkspace.vue'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import type { RawResult } from './types'
import type { DraftState, SyncRequest } from './reviewApi'
import type { FormalResult } from './reviewCommitChecks'
const cleanups: (() => void)[] = []
afterEach(() => {
  cleanups.splice(0).forEach((f) => f())
  vi.unstubAllGlobals()
})
async function setup(writable = true, savedCase?: string) {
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
  let formal: FormalResult = {
    revision: {
      revision_id: 'base',
      parent_revision_id: null,
      raw_version: 'raw',
      review_status: 'unreviewed',
      all_confirmed: false,
      created_at: '2026-10-18T08:00:00Z',
    },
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
  let draft: DraftState = {
    raw_version: 'raw',
    draft_revision: 1,
    base_revision_id: 'base',
    all_confirmed: false,
    updated_at: '2026-10-18T08:00:00Z',
    boxes: structuredClone(formal.boxes),
  }
  const calls: string[] = []
  let failDraftReply = false
  let failRecoveryRead = false
  let caseState: 'active' | 'trashed' | 'unavailable' = 'active'
  let recoveryWait: Promise<void> | null = null
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      const method = options.method ?? 'GET'
      calls.push(method + ' ' + path)
      if (method === 'GET' && path.endsWith('/draft/recovery-source')) {
        const wait = recoveryWait
        recoveryWait = null
        if (wait) await wait
        if (failRecoveryRead) {
          failRecoveryRead = false
          throw new ApiFailure('http', 'internal_error', 502)
        }
      }
      let value: unknown
      if (method === 'PUT') {
        const body = options.body as SyncRequest
        expect(body.expected_draft_revision).toBe(draft.draft_revision)
        draft = {
          ...draft,
          draft_revision: draft.draft_revision + 1,
          boxes: structuredClone([...body.boxes]),
          all_confirmed: body.all_confirmed,
        }
        if (failDraftReply) {
          failDraftReply = false
          throw new ApiFailure('http', 'http_error', 502)
        }
        value = draft
      } else if (method === 'POST' && path.endsWith('/commit')) {
        formal = {
          revision: { ...formal.revision, revision_id: 'revision-new', parent_revision_id: 'base' },
          boxes: structuredClone(draft.boxes),
        }
        draft = { ...draft, base_revision_id: 'revision-new' }
        value = formal
      } else if (path.startsWith('/tasks/'))
        value = {
          task_id: 'task',
          patient_id: 'patient',
          status: 'succeeded',
          cancel_requested: false,
          created_at: '2026-10-18T08:00:00Z',
          model_ids: savedCase ? [] : ['model'],
          items: savedCase
            ? []
            : [
                {
                  ordinal: 0,
                  upload_id: 'upload',
                  image_id: 'image',
                  status: 'succeeded',
                  persistence_status: 'saved',
                  error_code: '',
                  result_refs: {
                    case_id: 'task-case',
                    models: [{ model_id: 'model', raw_version: 'raw', revision_id: 'base' }],
                  },
                },
              ],
        }
      else if (path === '/cases/early-case/lifecycle' || path === '/cases/task-case/lifecycle') {
        if (caseState === 'unavailable') throw new ApiFailure('http', 'internal_error', 502)
        value = { case_id: path.split('/')[2], state: caseState, revision: 1, updated_at: null }
      } else if (path === '/cases/early-case' || path === '/cases/other-case')
        value = {
          case_id: path.split('/').pop(),
          patient_id: path === '/cases/early-case' ? 'patient' : 'other-patient',
          task_id: 'task',
          title: '已保存的完整病例',
          note: '',
          created_at: '2026-10-18T08:00:00Z',
          capability: 'snapshot',
          image_id: 'image',
          original_asset_id: 'image',
          models: [
            { model_id: 'model', display_name: '模型', raw_version: 'raw', revision_id: 'base' },
          ],
        }
      else if (path.startsWith('/assets/'))
        return options.decode(new Blob(['image'], { type: 'image/png' }))
      else if (path.endsWith('/raw')) value = raw
      else if (path.endsWith('/draft')) value = draft
      else if (path.endsWith('/formal')) value = formal
      else throw new ApiFailure('http', 'resource_not_found', 404)
      return options.decode(structuredClone(value))
    },
  }
  const NativeURL = URL
  vi.stubGlobal(
    'URL',
    class extends NativeURL {
      static createObjectURL = () => 'blob:test'
      static revokeObjectURL = vi.fn()
    },
  )
  vi.stubGlobal(
    'Image',
    class {
      src = ''
      decoding = ''
      naturalWidth = 64
      naturalHeight = 64
      async decode() {}
    },
  )
  const access = ref({ generation: 1, epoch: writable ? 7 : null, canWrite: writable })
  const component = { setup: () => () => h(ReviewWorkspace, { client, access: access.value }) }
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/review', component }],
  })
  await router.push({
    path: '/review',
    query: {
      patient: 'patient',
      task: 'task',
      image: 'image',
      model: 'model',
      raw: 'raw',
      case: savedCase,
    },
  })
  const wrapper = mount(RouterView, {
    global: { plugins: [router], stubs: { ReviewCanvas: true } },
  })
  cleanups.push(() => wrapper.unmount())
  await flushPromises()
  function publishRemoteChange() {
    formal = {
      revision: {
        ...formal.revision,
        parent_revision_id: formal.revision.revision_id,
        revision_id: 'remote-version',
        review_status: 'modified',
      },
      boxes: formal.boxes.map((box) => ({ ...box, category: 'Impacted' })),
    }
    draft = {
      ...draft,
      draft_revision: draft.draft_revision + 1,
      base_revision_id: 'remote-version',
      boxes: structuredClone(formal.boxes),
    }
  }
  return {
    wrapper,
    router,
    access,
    calls,
    raw,
    formal: () => formal,
    publishRemoteChange,
    setCaseState: (next: typeof caseState) => {
      caseState = next
    },
    failNextRecoveryRead: () => {
      failRecoveryRead = true
    },
    pauseNextRecoveryRead: () => {
      let resume = () => {}
      recoveryWait = new Promise<void>((resolve) => {
        resume = resolve
      })
      return () => resume()
    },
    loseNextDraftReply: () => {
      failDraftReply = true
    },
  }
}
function button(wrapper: VueWrapper, label: string) {
  const found = wrapper.findAll('button').find((item) => item.text() === label)
  if (!found) throw new Error('Missing button: ' + label + ' in ' + wrapper.text())
  return found
}
test('CI27 review workspace submits a single confirmation without changing raw predictions', async () => {
  const f = await setup(true, 'other-case'),
    before = JSON.stringify(f.raw)
  expect(f.wrapper.find('[role="alert"]').exists()).toBe(true)
  expect(f.calls.some((call) => call.endsWith('/raw'))).toBe(false)
  await f.router.replace({
    path: '/review',
    query: { ...f.router.currentRoute.value.query, case: 'early-case' },
  })
  await flushPromises()
  expect(f.calls).toContain('GET /cases/early-case')
  expect(f.calls).toContain('GET /cases/early-case/lifecycle')
  f.loseNextDraftReply()
  await button(f.wrapper, '确认此框').trigger('click')
  const status = f.wrapper.get('[aria-label="复核保存状态"]')
  await vi.waitFor(() => expect(status.text()).toContain('草稿同步结果待核对'), { timeout: 3000 })
  expect(button(f.wrapper, '重新核对已保存内容').element.matches(':disabled')).toBe(true)
  expect(button(f.wrapper, '放弃本模型草稿').element.matches(':disabled')).toBe(true)
  expect(f.wrapper.get('.model-picker select').element.matches(':disabled')).toBe(true)
  expect(button(f.wrapper, '确认此框').element.matches(':disabled')).toBe(false)
  await button(f.wrapper, '撤销').trigger('click')
  expect(status.text()).not.toContain('草稿已同步')
  const beforeRetry = f.calls.length
  await button(f.wrapper, '核对并重试草稿同步').trigger('click')
  await flushPromises()
  expect(f.calls.slice(beforeRetry)).toEqual([
    'GET /reviews/task/image/model/draft',
    'PUT /reviews/task/image/model/draft',
  ])
  expect(status.text()).toContain('草稿已同步')
  expect(f.formal().revision.revision_id).toBe('base')
  await button(f.wrapper, '重做').trigger('click')
  f.loseNextDraftReply()
  await button(f.wrapper, '提交复核').trigger('click')
  await flushPromises()
  expect(status.text()).toContain('核对并重试草稿同步')
  expect(status.text()).not.toContain('核对并重试提交')
  expect(f.calls.some((call) => call.startsWith('POST'))).toBe(false)
  const beforeRecovery = f.calls.length
  await button(f.wrapper, '核对并重试草稿同步').trigger('click')
  await flushPromises()
  expect(f.calls.slice(beforeRecovery)).toEqual(['GET /reviews/task/image/model/draft'])
  expect(status.text()).toContain('草稿已同步')
  expect(status.text()).not.toContain('核对并重试提交')
  expect(button(f.wrapper, '重新核对已保存内容').element.matches(':disabled')).toBe(false)
  expect(f.wrapper.get('.model-picker select').element.matches(':disabled')).toBe(false)
  expect(button(f.wrapper, '放弃本模型草稿').element.matches(':disabled')).toBe(false)
  expect(f.formal().revision.revision_id).toBe('base')
  await button(f.wrapper, '提交复核').trigger('click')
  await flushPromises()
  expect(f.formal().boxes[0]?.confirmed).toBe(true)
  expect(f.formal().revision.all_confirmed).toBe(false)
  expect(f.wrapper.text()).toContain('正式版本 revision')
  expect(f.calls.filter((c) => c.startsWith('POST'))).toHaveLength(1)
  expect(JSON.stringify(f.raw)).toBe(before)
})
test('CI28 review workspace retains local edits across authority changes and refuses conflicting reload', async () => {
  const f = await setup(false)
  expect(f.wrapper.text()).toContain('正式版本 base')
  expect(button(f.wrapper, '确认此框').attributes('disabled')).toBeDefined()
  f.publishRemoteChange()
  f.access.value = { generation: 2, epoch: 8, canWrite: true }
  await flushPromises()
  expect(button(f.wrapper, '确认此框').attributes('disabled')).toBeDefined()
  expect(button(f.wrapper, '重新核对已保存内容').element.closest('details')).toBeNull()
  const resume = f.pauseNextRecoveryRead()
  await button(f.wrapper, '重新核对已保存内容').trigger('click')
  await flushPromises()
  f.access.value = { generation: 3, epoch: 9, canWrite: true }
  await flushPromises()
  resume()
  await flushPromises()
  expect(button(f.wrapper, '确认此框').attributes('disabled')).toBeDefined()
  await button(f.wrapper, '重新核对已保存内容').trigger('click')
  await flushPromises()
  expect(button(f.wrapper, '确认此框').attributes('disabled')).toBeUndefined()
  expect(f.wrapper.text()).toContain('病灶 1 · Impacted')
  expect(f.wrapper.text()).toContain('正式版本 remote-v')
  expect(f.calls).toContain('GET /cases/task-case/lifecycle')
  f.setCaseState('trashed')
  await button(f.wrapper, '重新核对已保存内容').trigger('click')
  await flushPromises()
  expect(f.wrapper.text()).toContain('病例已在回收站')
  expect(button(f.wrapper, '确认此框').element.matches(':disabled')).toBe(true)
  expect(f.wrapper.findAll('button').some((node) => node.text() === '提交复核')).toBe(false)
  f.setCaseState('unavailable')
  await button(f.wrapper, '重新核对病例状态').trigger('click')
  await flushPromises()
  expect(f.wrapper.text()).toContain('暂时无法确认病例是否在档')
  expect(button(f.wrapper, '确认此框').element.matches(':disabled')).toBe(true)
  f.setCaseState('active')
  await button(f.wrapper, '重新核对病例状态').trigger('click')
  await flushPromises()
  expect(button(f.wrapper, '确认此框').element.matches(':disabled')).toBe(false)
  const inspector = f.wrapper.get('[aria-label="复核明细"]').element
  f.failNextRecoveryRead()
  await button(f.wrapper, '重新核对已保存内容').trigger('click')
  await flushPromises()
  expect(f.wrapper.text()).toContain('正式版本 remote-v')
  expect(f.wrapper.text()).toContain('当前仍显示上次打开的画面')
  expect(button(f.wrapper, '确认此框').attributes('disabled')).toBeDefined()
  const beforeRetry = f.calls.length
  await button(f.wrapper, '重试核对').trigger('click')
  await flushPromises()
  expect(f.calls.slice(beforeRetry).filter((call) => call.endsWith('/draft'))).toHaveLength(1)
  expect(f.calls.filter((call) => call.startsWith('GET /assets/'))).toHaveLength(1)
  expect(f.wrapper.get('[aria-label="复核明细"]').element).toBe(inspector)
  expect(button(f.wrapper, '确认此框').attributes('disabled')).toBeUndefined()
  await button(f.wrapper, '确认此框').trigger('click')
  f.access.value = { generation: 4, epoch: null, canWrite: false }
  await flushPromises()
  f.access.value = { generation: 5, epoch: 10, canWrite: true }
  await flushPromises()
  await button(f.wrapper, '重新核对已保存内容').trigger('click')
  await flushPromises()
  expect(f.wrapper.text()).toContain('已确认 · 保留')
  expect(f.wrapper.findAll('[role="alert"]').length).toBeGreaterThan(0)
  expect(button(f.wrapper, '确认此框').attributes('disabled')).toBeDefined()
  expect(f.calls.every((c) => c.startsWith('GET'))).toBe(true)
})

test('CI29 a superseded model confirmation settles the old navigation without writing', async () => {
  const f = await setup()
  await button(f.wrapper, '确认此框').trigger('click')
  const first = f.router.push('/review?patient=patient&task=task&image=image&model=other&raw=other')
  await flushPromises()
  const second = f.router.push(
    '/review?patient=patient&task=task&image=image&model=third&raw=third',
  )
  await flushPromises()
  const decision = f.wrapper.findComponent({ name: 'ReviewDecisionDialog' })
  expect(decision.exists()).toBe(true)
  expect(decision.props()).toMatchObject({ currentModel: 'model', nextModel: 'third' })
  decision.vm.$emit('choose', 'cancel')
  await Promise.all([first, second])
  expect(f.router.currentRoute.value.query.model).toBe('model')
  expect(f.calls.every((call) => call.startsWith('GET'))).toBe(true)
  const canvas = f.wrapper.getComponent({ name: 'ReviewCanvas' })
  canvas.vm.$emit('add', { x1: 25, y1: 25, x2: 40, y2: 48 })
  await flushPromises()
  expect(f.wrapper.get('.box-list .selected').text()).toContain('人工新增')
  await button(f.wrapper, '移除人工框').trigger('click')
  expect(f.wrapper.get('.box-list .selected').text()).toContain('原模型分数')
  await button(f.wrapper, '撤销').trigger('click')
  expect(f.wrapper.get('.box-list .selected').text()).toContain('人工新增')
  await button(f.wrapper, '重做').trigger('click')
  expect(f.wrapper.get('.box-list .selected').text()).toContain('原模型分数')
  await button(f.wrapper, '撤销').trigger('click')
  await f.wrapper.get('.box-list .selected select').setValue('Impacted')
  expect(f.wrapper.get('.box-list .selected').text()).toContain('Impacted')
  expect(f.wrapper.get('.box-list li:not(.selected)').text()).toContain('Caries')
  await f.wrapper.get('button[aria-label="下一病灶"]').trigger('click')
  expect(f.wrapper.get('.box-list .selected').text()).toContain('原模型分数')
  await button(f.wrapper, '撤销').trigger('click')
  expect(f.wrapper.get('.box-list .selected').text()).toContain('人工新增')
  await f.wrapper.get('button[aria-label="下一病灶"]').trigger('click')
  await button(f.wrapper, '下一待确认（1）').trigger('click')
  expect(f.wrapper.get('.box-list .selected').text()).toContain('人工新增')
  await button(f.wrapper, '确认此框').trigger('click')
  expect(button(f.wrapper, '待确认 0 个').attributes('disabled')).toBeDefined()
  expect(f.wrapper.text()).toContain('未全部确认')
  canvas.vm.$emit('select', null)
  await flushPromises()
  await f.wrapper.get('button[aria-label="上一病灶"]').trigger('click')
  expect(f.wrapper.get('.box-list li:last-child').classes()).toContain('selected')
})
