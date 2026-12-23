import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createRouter, createMemoryHistory, RouterView } from 'vue-router'
import { expect, test, vi } from 'vitest'
import DetectionWorkspace from './DetectionWorkspace.vue'
import { createDetectionApi, DetectionSourceError } from './detectionApi'
import { createApiClient } from '@/shared/api/client'
import { objectValue } from '@/shared/api/validation'
import { ApiFailure } from '@/shared/api/errors'
import { readWorkbenchPosition } from '@/shared/workbenchPosition'
import type { components } from '@/shared/api/generated/schema'

const stamp = '2026-10-18T00:00:00Z'
const patient = {
  patient_id: 'patient-one',
  display_name: 'Synthetic patient',
  external_reference: '',
  notes: '',
  archived: false,
  created_at: stamp,
  updated_at: stamp,
}
const prediction = {
  raw_box_id: 'box-one',
  category: 'Caries' as const,
  confidence: 0.9,
  x1: 1,
  y1: 2,
  x2: 20,
  y2: 30,
}
const raw = {
  task_id: 'task-one',
  image_id: 'asset-original',
  model_id: 'model-main',
  raw_version: 'raw-one',
  width: 100,
  height: 80,
  predictions: [prediction],
}
const model = {
  model_id: 'model-main',
  raw_version: 'raw-one',
  model_input_asset_id: 'asset-input',
  annotated_asset_id: 'asset-annotated',
}
function backend(
  draft = false,
  acceptance = Promise.resolve(),
  waitForDetail = () => Promise.resolve(),
) {
  let exists = draft
  let created = draft
  let saved = false
  let lost = false
  let uploaded = 0
  let fixtureUpload = 'upload-one'
  const calls: { method: string; path: string; body: string; key: string | null }[] = []
  const summary = () => ({
    case_id: 'case-one',
    patient_id: patient.patient_id,
    task_id: raw.task_id,
    title: '',
    note: '',
    created_at: stamp,
    capability: 'snapshot',
    time_basis: 'saved',
    legacy_case_number: null,
    legacy_saved_at: null,
  })
  const task = () => ({
    task_id: raw.task_id,
    patient_id: patient.patient_id,
    status: 'succeeded',
    cancel_requested: false,
    created_at: stamp,
    started_at: stamp,
    completed_at: stamp,
    model_ids: [model.model_id],
    resolved_device: 'cpu',
    device_notice: null,
    parameters: {
      conf: 0.31,
      iou: 0.62,
      device: 'cpu',
      use_clahe: true,
      auto_save: false,
      models: [{ model_id: 'model-main', input_size: 1280, class_map: { '0': 'Caries' } }],
      cuda_available: false,
    },
    items: [
      {
        ordinal: 0,
        upload_id: fixtureUpload,
        image_id: raw.image_id,
        status: 'succeeded',
        persistence_status: saved ? 'saved' : 'not_requested',
        error_code: '',
        result_refs: {
          case_id: saved ? 'case-one' : null,
          models: [{ ...model, revision_id: saved ? 'revision-one' : null }],
        },
      },
    ],
  })
  const error = (code: string, status: number) =>
    Response.json(
      { code, message: 'unused remote text', request_id: 'workbench-fixture' },
      { status },
    )
  const send: typeof fetch = async (input, init = {}) => {
    const url = new URL(String(input), 'http://127.0.0.1')
    const path = url.pathname
    const method = init.method ?? 'GET'
    const headers = new Headers(init.headers)
    calls.push({
      method,
      path,
      body: typeof init.body === 'string' ? init.body : '',
      key: headers.get('Idempotency-Key'),
    })
    if (method !== 'GET') {
      expect(headers.get('X-Lease-Epoch')).toBe('1')
      expect(headers.get('X-CSRF-Token')).toBe('fixture-csrf')
    }
    if (path === '/api/v1/models')
      return Response.json({
        default_model_id: model.model_id,
        device_options: ['cpu'],
        items: [
          {
            model_id: model.model_id,
            display_name: 'Synthetic model',
            architecture: 'fixture',
            role: 'main',
            weights_sha256: 'c'.repeat(64),
            class_map: { '0': 'Caries', '1': 'Periapical_Lesion', '2': 'Impacted' },
            input_size: 1280,
            available: true,
            unavailable_code: null,
          },
        ],
      })
    if (path === '/api/v1/patients') {
      if (method === 'POST') {
        expect(objectValue(JSON.parse(String(init.body))).display_name).toBe(patient.display_name)
        created = true
        return Response.json(patient, { status: 201 })
      }
      const others = Array.from({ length: 50 }, (_, i) => ({
        ...patient,
        patient_id: `other-${i}`,
        display_name: `样例 ${i}`,
        external_reference: `REF-${i}`,
      }))
      const keyword = url.searchParams.get('keyword') ?? ''
      const list = (created ? [patient, ...others] : others).filter((item) =>
        [item.patient_id, item.display_name, item.external_reference].some((field) =>
          field.includes(keyword),
        ),
      )
      const page = Number(url.searchParams.get('page') ?? 1)
      return Response.json({
        items: list.slice((page - 1) * 50, page * 50),
        page,
        page_size: 50,
        total: list.length,
      })
    }
    if (path === `/api/v1/patients/${patient.patient_id}`) return Response.json(patient)
    if (path === '/api/v1/uploads') {
      expect(init.body).toBeInstanceOf(FormData)
      return Response.json({
        items: (init.body as FormData).getAll('files').map((file, index) => {
          const name = (file as File).name
          if (name === 'invalid.png') return { index, upload: null, error_code: 'validation_error' }
          uploaded++
          const uploadId = uploaded === 1 ? 'upload-one' : `upload-${uploaded}`
          if (name === 'fixture.png') fixtureUpload = uploadId
          return {
            index,
            upload: {
              upload_id: uploadId,
              original_name: name,
              width: 100,
              height: 80,
              upload_width: 100,
              upload_height: 80,
              oriented_width: 100,
              oriented_height: 80,
              sha256: 'a'.repeat(64),
            },
            error_code: null,
          }
        }),
      })
    }
    if (path === '/api/v1/tasks' && method === 'POST') {
      await acceptance
      const body = objectValue(JSON.parse(String(init.body)))
      expect(body.patient_id).toBe(patient.patient_id)
      expect(body.upload_ids).toEqual([fixtureUpload])
      expect(body.auto_save).toBe(false)
      expect(headers.get('Idempotency-Key')).toBeTruthy()
      exists = true
      return Response.json({ task_id: raw.task_id, status: 'queued' }, { status: 202 })
    }
    if (path === '/api/v1/tasks')
      return Response.json({
        items: exists ? [task()] : [],
        page: 1,
        page_size: 20,
        total: exists ? 1 : 0,
      })
    if (path === '/api/v1/tasks/task-one') {
      await waitForDetail()
      return Response.json(task())
    }
    if (path.endsWith('/raw')) return Response.json(raw)
    if (path.endsWith('/formal'))
      return saved
        ? Response.json({
            revision: {
              revision_id: 'revision-one',
              parent_revision_id: null,
              raw_version: 'raw-one',
              review_status: 'unreviewed',
              all_confirmed: false,
              created_at: stamp,
            },
            boxes: [
              {
                source: 'model',
                box_id: prediction.raw_box_id,
                raw_box_id: prediction.raw_box_id,
                category: prediction.category,
                included: true,
                confirmed: false,
                rectangle: { x1: 1, y1: 2, x2: 20, y2: 30 },
              },
            ],
          })
        : error('resource_not_found', 404)
    if (path.startsWith('/api/v1/assets/'))
      return new Response(new Uint8Array([137, 80, 78, 71]), {
        headers: { 'Content-Type': 'image/png' },
      })
    if (path === '/api/v1/cases' && method === 'POST') {
      const body = objectValue(JSON.parse(String(init.body)))
      if (draft && body.preserve_draft !== true) return error('draft_pending', 409)
      saved = true
      if (draft && !lost) {
        lost = true
        throw new TypeError('synthetic lost response after commit')
      }
      return Response.json(summary())
    }
    if (path === '/api/v1/cases/case-one/lifecycle')
      return Response.json({ case_id: 'case-one', state: 'active', revision: 0, updated_at: null })
    if (path === '/api/v1/cases/case-one')
      return Response.json({
        ...summary(),
        image_id: raw.image_id,
        original_asset_id: raw.image_id,
        model_input_asset_id: 'asset-input',
        models: [{ ...model, display_name: 'Synthetic model', revision_id: 'revision-one' }],
        legacy_sources: [],
      })
    return error('resource_not_found', 404)
  }
  const api = createDetectionApi(
    createApiClient({
      fetch: send,
      access: () => ({
        generation: 0,
        csrfToken: 'fixture-csrf',
        leaseEpoch: 1,
        tabId: 'fixture-tab',
      }),
    }),
  )
  return { api, calls }
}
function button(wrapper: VueWrapper, label: string) {
  const match = wrapper.findAll('button').find((value) => value.text() === label)
  if (!match) throw new Error(`Missing button: ${label}`)
  return match
}
async function dialogButton(label: string) {
  const element = Array.from(document.querySelectorAll('[role="dialog"] button')).find(
    (value) => value.textContent?.trim() === label,
  )
  if (!(element instanceof HTMLButtonElement)) throw new Error(`Missing dialog button: ${label}`)
  element.click()
  await flushPromises()
}
async function screen(
  api: ReturnType<typeof backend>['api'],
  loadPreferences?: () => Promise<components['schemas']['SettingsDetail']>,
) {
  const container = document.createElement('div')
  document.body.append(container)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: DetectionWorkspace, props: { api, writable: true, loadPreferences } },
      { path: '/:pathMatch(.*)*', component: { render: () => null } },
    ],
  })
  await router.push('/')
  const wrapper = mount(RouterView, {
    attachTo: container,
    global: { plugins: [router] },
  })
  return {
    wrapper,
    router,
    cleanup() {
      wrapper.unmount()
      container.remove()
    },
  }
}
function images() {
  const NativeURL = URL
  const revoke = vi.fn()
  vi.stubGlobal(
    'URL',
    class extends NativeURL {
      static createObjectURL = vi.fn(() => 'blob:fixture-image')
      static revokeObjectURL = revoke
    },
  )
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  return revoke
}

test('CI03 workbench create upload detect save and reopen uses business client', async () => {
  const revoke = images()
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  let releaseAcceptance = () => {}
  const acceptance = new Promise<void>((resolve) => {
    releaseAcceptance = resolve
  })
  let detailWait = Promise.resolve()
  const fixture = backend(false, acceptance, () => detailWait)
  const submits = vi
    .spyOn(fixture.api, 'submit')
    .mockRejectedValueOnce(new ApiFailure('http', 'resource_not_found', 404))
    .mockRejectedValueOnce(
      new DetectionSourceError(new ApiFailure('http', 'capability_unavailable', 503), [1]),
    )
    .mockRejectedValueOnce(new ApiFailure('http', 'model_unavailable', 503))
    .mockRejectedValueOnce(new ApiFailure('http', 'capability_unavailable', 503))
    .mockRejectedValueOnce(new ApiFailure('http', 'lease_conflict', 409))
  const taskReads = vi
    .spyOn(fixture.api, 'tasks')
    .mockRejectedValueOnce(new ApiFailure('network', 'network_error'))
  const current = await screen(fixture.api, async () => ({
    revision: 1,
    updated_at: stamp,
    detection: {
      model_ids: [model.model_id],
      device: 'cpu',
      conf: 0.31,
      iou: 0.62,
      use_clahe: true,
      auto_save: false,
    },
    viewing: { enable_compare: false, magnifier_enabled: false, show_summary: true },
    advice: { advice_style: '简洁版', custom_prompt: '' },
    chat: {
      title_generation_mode: '本地规则',
      title_generation_prompt: 'title {{MESSAGES}}',
      followup_generation_enabled: true,
      followup_generation_prompt: 'followup {{prompt}}',
      followup_click_action: '填入输入框',
      task_temperature: 0.2,
      task_max_tokens: 180,
    },
  }))
  try {
    await flushPromises()
    expect(taskReads).toHaveBeenCalledTimes(1)
    expect(current.wrapper.text()).not.toContain('暂无检测任务')
    await button(current.wrapper, '重试第 1 页').trigger('click')
    await flushPromises()
    expect(taskReads).toHaveBeenCalledTimes(2)
    expect(current.wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(current.wrapper.text()).toContain('对比模式已关闭')
    const form = current.wrapper.get('.patient-form')
    await form.findAll('input')[0]?.setValue(patient.display_name)
    await form.trigger('submit')
    await flushPromises()
    const upload = current.wrapper.get<HTMLInputElement>('input[type="file"]')
    async function pick(...files: (string | File)[]) {
      Object.defineProperty(upload.element, 'files', {
        configurable: true,
        value: files.map((file) =>
          typeof file === 'string' ? new File(['fixture'], file, { type: 'image/png' }) : file,
        ),
      })
      await upload.trigger('change')
      await flushPromises()
    }
    const uploadFiles = fixture.api.upload
    const sendUploads = vi.spyOn(fixture.api, 'upload')
    const oversized = new File(['fixture'], 'large.png')
    Object.defineProperty(oversized, 'size', { value: 20 * 1024 * 1024 + 1 })
    await pick('fixture.png', oversized, new File([], 'empty.png'), 'invalid.png')
    expect(sendUploads.mock.calls[0]?.[0].map((file) => file.name)).toEqual([
      'fixture.png',
      'invalid.png',
    ])
    const firstNotice = current.wrapper.get('.upload-notice').text()
    expect(firstNotice).toContain('本次添加 1 张')
    expect(firstNotice).toContain('第 2 个文件 · large.png')
    expect(firstNotice).toContain('第 3 个文件 · empty.png')
    expect(firstNotice).toContain('第 4 个文件 · invalid.png')
    const selectedPatient = current.wrapper.get<HTMLSelectElement>('.patient-picker select')
    await selectedPatient.setValue('other-0')
    expect(selectedPatient.element.value).toBe(patient.patient_id)
    await current.router.push('/cases')
    expect(current.router.currentRoute.value.path).toBe('/')
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(false)
    await button(current.wrapper, '添加影像').trigger('click')
    sendUploads.mockRejectedValueOnce(new ApiFailure('timeout', 'response_timeout'))
    await pick(new File([], 'empty.png'), 'extra.png')
    expect(current.wrapper.get('[aria-label="待检测影像列表"]').findAll('li')).toHaveLength(1)
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeDefined()
    await pick('unrelated.png')
    expect(sendUploads).toHaveBeenCalledTimes(2)
    sendUploads.mockRejectedValueOnce(new ApiFailure('cancelled', 'context_changed'))
    current.wrapper.get<HTMLButtonElement>('.retry-files + .button-row button').element.focus()
    await button(current.wrapper, '重试本次上传').trigger('click')
    await flushPromises()
    expect(current.wrapper.get('.retry-files').text()).toContain('第 2 个文件 · extra.png')
    expect(document.activeElement).toBe(button(current.wrapper, '重试本次上传').element)
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeDefined()
    await button(current.wrapper, '重试本次上传').trigger('click')
    await flushPromises()
    expect(sendUploads.mock.calls[1]?.[0]).toEqual(sendUploads.mock.calls[3]?.[0])
    const queue = current.wrapper.get('[aria-label="待检测影像列表"]')
    expect(queue.findAll('li')).toHaveLength(2)
    await pick(...Array.from({ length: 49 }, (_, i) => `extra-${i}.png`))
    expect(current.wrapper.get('.upload-notice').text()).toContain('超过每批 50 张上限')
    const largeFiles = Array.from({ length: 13 }, (_, i) => {
      const file = new File(['fixture'], `scan-${i}.png`)
      Object.defineProperty(file, 'size', { value: 20 * 1024 * 1024 })
      return file
    })
    await pick(...largeFiles)
    expect(current.wrapper.get('.upload-notice').text()).toContain('超过每批 250 MiB 上限')
    expect(sendUploads).toHaveBeenCalledTimes(4)
    expect(queue.findAll('li')).toHaveLength(2)
    await button(current.wrapper, '替换整批').trigger('click')
    await pick('replacement.png', 'invalid.png')
    const notice = current.wrapper.get('.configuration [role="alert"]')
    expect(notice.get('p').text()).toContain('已保留原来的 2 张')
    expect(notice.text()).toContain('invalid.png')
    expect(
      Boolean(
        notice.element.compareDocumentPosition(queue.element) & Node.DOCUMENT_POSITION_FOLLOWING,
      ),
    ).toBe(true)
    expect(queue.text()).not.toContain('replacement.png')
    expect(queue.get<HTMLButtonElement>('.remove-upload').element.disabled).toBe(true)
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeDefined()
    await button(current.wrapper, '沿用当前 2 张影像').trigger('click')
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeUndefined()
    expect(document.activeElement).toBe(button(current.wrapper, '开始检测').element)
    await button(current.wrapper, '替换整批').trigger('click')
    sendUploads.mockRejectedValueOnce(new ApiFailure('http', 'internal_error', 503))
    await pick('different.png')
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeDefined()
    expect(button(current.wrapper, '替换整批').attributes('disabled')).toBeDefined()
    await button(current.wrapper, '放弃本次重试').trigger('click')
    expect(submits).not.toHaveBeenCalled()
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeUndefined()
    await queue.get('[aria-label="移除第 2 张 extra.png"]').trigger('click')
    expect(queue.findAll('li')).toHaveLength(1)
    expect(document.activeElement).toBe(queue.get('.remove-upload').element)
    const uploadsBeforeUndo = sendUploads.mock.calls.length
    await button(current.wrapper, '撤销移除').trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(queue.get('[aria-label="预览第 2 张 extra.png"]').element)
    await queue.get('[aria-label="移除第 1 张 fixture.png"]').trigger('click')
    expect(queue.find('[aria-label="预览第 1 张 extra.png"]').exists()).toBe(true)
    await button(current.wrapper, '撤销移除').trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(queue.get('[aria-label="预览第 1 张 fixture.png"]').element)
    expect(sendUploads).toHaveBeenCalledTimes(uploadsBeforeUndo)
    button(current.wrapper, '开始检测').element.focus()
    await button(current.wrapper, '开始检测').trigger('click')
    await flushPromises()
    expect(submits.mock.calls[0]?.[0].upload_ids).toEqual(['upload-one', 'upload-2'])
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeDefined()
    expect(button(current.wrapper, '添加影像').attributes('disabled')).toBeDefined()
    expect(current.wrapper.get('.upload-toolbar').text()).toContain('待重传 2 张')
    expect(document.activeElement).toBe(button(current.wrapper, '重新上传当前选片').element)
    sendUploads.mockImplementationOnce(async (...args) => {
      const batch = await uploadFiles(...args)
      const changed = batch.items[1]?.upload
      if (!changed) throw new Error('Missing second upload')
      changed.sha256 = 'b'.repeat(64)
      return batch
    })
    await button(current.wrapper, '重新上传当前选片').trigger('click')
    await flushPromises()
    expect(current.wrapper.get('.upload-notice').text()).toContain('影像内容与原选片不一致')
    expect(queue.findAll('li')).toHaveLength(2)
    await button(current.wrapper, '返回选片').trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(button(current.wrapper, '重新上传当前选片').element)
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeDefined()
    await button(current.wrapper, '重新上传当前选片').trigger('click')
    await flushPromises()
    expect(sendUploads.mock.calls.at(-1)?.[0][0]).toBe(sendUploads.mock.calls[0]?.[0][0])
    expect(sendUploads.mock.calls.at(-1)?.[0][1]).toBe(sendUploads.mock.calls[3]?.[0][0])
    expect(submits).toHaveBeenCalledTimes(1)
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeUndefined()
    await button(current.wrapper, '开始检测').trigger('click')
    await flushPromises()
    expect(queue.findAll('li')[1]?.text()).toContain('待重传')
    expect(queue.findAll('li')[0]?.text()).not.toContain('待重传')
    expect(current.wrapper.get('.upload-toolbar').text()).toContain('已就绪 1 张 · 待重传 1 张')
    await queue.get('[aria-label="移除第 1 张 fixture.png"]').trigger('click')
    expect(queue.findAll('li')[0]?.text()).toContain('待重传')
    await button(current.wrapper, '撤销移除').trigger('click')
    await flushPromises()
    await queue.get('[aria-label="移除第 2 张 extra.png"]').trigger('click')
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeUndefined()
    await button(current.wrapper, '撤销移除').trigger('click')
    await flushPromises()
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeDefined()
    await button(current.wrapper, '重传第 2 张影像').trigger('click')
    await flushPromises()
    expect(sendUploads.mock.calls.at(-1)?.[0]).toHaveLength(1)
    expect(sendUploads.mock.calls.at(-1)?.[0][0]).toBe(sendUploads.mock.calls[3]?.[0][0])
    expect(queue.text()).not.toContain('待重传')
    expect(submits).toHaveBeenCalledTimes(2)
    await queue.get('[aria-label="移除第 2 张 extra.png"]').trigger('click')
    const readPatients = fixture.api.patients
    const patientReads = vi.spyOn(fixture.api, 'patients')
    patientReads.mockRejectedValueOnce(new ApiFailure('http', 'internal_error', 503))
    await button(current.wrapper, '下一页').trigger('click')
    await flushPromises()
    await button(current.wrapper, '重试第 2 页患者').trigger('click')
    await flushPromises()
    expect(patientReads.mock.calls.slice(-2).map(([page]) => page)).toEqual([2, 2])
    expect(current.wrapper.get<HTMLSelectElement>('.patient-picker select').element.value).toBe(
      patient.patient_id,
    )
    expect(queue.text()).toContain('fixture.png')
    const search = current.wrapper.get('.patient-picker form[role="search"]')
    await search.get('input').setValue(' other-19 ')
    await search.trigger('submit')
    await flushPromises()
    expect(selectedPatient.element.value).toBe(patient.patient_id)
    expect(Array.from(selectedPatient.element.options, (option) => option.value)).toEqual([
      '',
      patient.patient_id,
      'other-19',
    ])
    const readsBeforeEdit = patientReads.mock.calls.length
    await search.get('input').setValue('other-20')
    expect(current.wrapper.find('button.single-patient').exists()).toBe(false)
    expect(selectedPatient.element.disabled).toBe(true)
    expect(selectedPatient.find('option[value="other-19"]').exists()).toBe(false)
    expect(current.wrapper.get('.patient-identity').text()).toContain(patient.patient_id)
    expect(selectedPatient.element.value).toBe(patient.patient_id)
    await search.get('input').setValue('other-19')
    expect(patientReads).toHaveBeenCalledTimes(readsBeforeEdit)
    expect(current.wrapper.get('button.single-patient').text()).toContain('REF-19')
    await current.wrapper.get('button.single-patient').trigger('click')
    expect(confirm).toHaveBeenLastCalledWith(expect.stringContaining('other-19'))
    expect(confirm).toHaveBeenLastCalledWith(expect.stringContaining('REF-19'))
    expect(selectedPatient.element.value).toBe(patient.patient_id)
    expect(queue.text()).toContain('fixture.png')
    await search.get('input').setValue('')
    await flushPromises()
    expect(patientReads).toHaveBeenCalledTimes(readsBeforeEdit + 1)
    expect(patientReads.mock.calls.at(-1)?.[2]).toBe('')
    expect(current.wrapper.find('button.single-patient').exists()).toBe(false)
    expect(selectedPatient.element.disabled).toBe(false)
    await search.get('input').setValue('没有匹配')
    await search.trigger('submit')
    await flushPromises()
    expect(current.wrapper.get('.patient-picker').text()).toContain('没有找到符合条件的患者')
    expect(queue.text()).toContain('fixture.png')
    const readsBeforeClear = patientReads.mock.calls.length
    await button(current.wrapper, '清除查找').trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(search.get('input').element)
    expect(patientReads).toHaveBeenCalledTimes(readsBeforeClear + 1)
    expect(patientReads.mock.calls.at(-1)?.[2]).toBe('')
    let finishPatients = () => {}
    const patientWait = new Promise<void>((resolve) => {
      finishPatients = resolve
    })
    patientReads.mockImplementationOnce(async (...args) => {
      await patientWait
      return readPatients(...args)
    })
    await button(current.wrapper, '刷新患者').trigger('click')
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeDefined()
    expect(upload.element.closest('fieldset')?.disabled).toBe(true)
    finishPatients()
    await flushPromises()
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeUndefined()
    await button(current.wrapper, '开始检测').trigger('click')
    await flushPromises()
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeDefined()
    expect(queue.text()).toContain('fixture.png')
    await button(current.wrapper, '刷新模型').trigger('click')
    await flushPromises()
    await button(current.wrapper, '开始检测').trigger('click')
    await flushPromises()
    expect(button(current.wrapper, '刷新任务列表').attributes('disabled')).toBeUndefined()
    const seenTask = await fixture.api.task('task-one')
    taskReads.mockResolvedValueOnce({ page: 1, page_size: 20, total: 1, items: [seenTask] })
    await button(current.wrapper, '刷新任务列表').trigger('click')
    await flushPromises()
    expect(current.wrapper.get('.task-button').attributes('disabled')).toBeDefined()
    expect(current.wrapper.find('.task-identity').exists()).toBe(false)
    await button(current.wrapper, '重试原检测请求').trigger('click')
    await flushPromises()
    expect(submits.mock.calls[1]?.[0].upload_ids).not.toContain('upload-one')
    expect(submits.mock.calls[2]?.[0].upload_ids).toEqual(
      submits.mock.calls[1]?.[0].upload_ids.slice(0, 1),
    )
    expect(submits.mock.calls[3]?.[1]).not.toBe(submits.mock.calls[2]?.[1])
    expect(submits.mock.calls[4]).toEqual(submits.mock.calls[3])
    expect(current.wrapper.get('.upload-toolbar').text()).toContain('待确认 1 张')
    expect(button(current.wrapper, '开始检测').attributes('disabled')).toBeDefined()
    await button(current.wrapper, '重试原检测请求').trigger('click')
    await flushPromises()
    expect(submits.mock.calls[5]).toEqual(submits.mock.calls[3])
    expect(button(current.wrapper, '刷新任务列表').attributes('disabled')).toBeDefined()
    await current.router.push('/cases')
    expect(current.router.currentRoute.value.path).toBe('/')
    releaseAcceptance()
    await flushPromises()
    expect(button(current.wrapper, '刷新任务列表').attributes('disabled')).toBeUndefined()
    let finishDetail = () => {}
    detailWait = new Promise<void>((resolve) => {
      finishDetail = resolve
    })
    const refreshTask = button(current.wrapper, '查询最新状态')
    await refreshTask.trigger('click')
    expect(refreshTask.attributes('disabled')).toBeDefined()
    expect(current.wrapper.text()).toContain('正在查询任务状态…')
    finishDetail()
    await flushPromises()
    expect(refreshTask.attributes('disabled')).toBeUndefined()
    expect(current.wrapper.text()).not.toContain('正在查询任务状态…')
    const refreshedTasks = await fixture.api.tasks(undefined)
    taskReads.mockResolvedValueOnce({
      ...refreshedTasks,
      items: refreshedTasks.items.map((task) => ({ ...task, device_notice: 'cpu_fallback' })),
    })
    await button(current.wrapper, '刷新任务列表').trigger('click')
    await flushPromises()
    expect(current.wrapper.text()).toContain('GPU不可用，本次按自动设备策略使用CPU。')
    const completed = await fixture.api.task('task-one')
    const running = { ...completed, status: 'running' as const }
    const taskDetails = vi.spyOn(fixture.api, 'task').mockResolvedValueOnce(running)
    await button(current.wrapper, '查询最新状态').trigger('click')
    await flushPromises()
    let finishOldRead = () => {}
    let oldSignal: AbortSignal | undefined
    taskDetails.mockImplementationOnce((_id, signal) => {
      oldSignal = signal
      return new Promise((resolve) => {
        finishOldRead = () => resolve(running)
      })
    })
    await button(current.wrapper, '查询最新状态').trigger('click')
    const cancelling = { ...running, cancel_requested: true }
    const cancelTask = vi.spyOn(fixture.api, 'cancel').mockResolvedValueOnce(cancelling)
    taskDetails.mockResolvedValueOnce(cancelling)
    await button(current.wrapper, '取消后续影像').trigger('click')
    await flushPromises()
    expect(oldSignal?.aborted).toBe(true)
    finishOldRead()
    await flushPromises()
    expect(current.wrapper.text()).toContain('已请求取消。如有影像正在推理')
    expect(button(current.wrapper, '取消后续影像').attributes('disabled')).toBeDefined()
    await button(current.wrapper, '取消后续影像').trigger('click')
    expect(cancelTask).toHaveBeenCalledTimes(1)
    taskDetails.mockResolvedValueOnce({ ...completed, cancel_requested: true })
    await button(current.wrapper, '查询最新状态').trigger('click')
    await flushPromises()
    expect(current.wrapper.text()).toContain('已请求取消，任务已结束')
    expect(current.wrapper.text()).not.toContain('等待其安全结束')
    expect(current.wrapper.text()).toContain('Caries')
    expect(current.wrapper.get('[aria-label="已保存任务的参数摘要"]').text()).toContain('0.31')
    await current.wrapper.findAll('input[type="number"]')[0]?.setValue(0.57)
    const summaryText = current.wrapper.get('[aria-label="已保存任务的参数摘要"]').text()
    expect(summaryText).toContain('0.31')
    expect(summaryText).not.toContain('0.57')
    expect(button(current.wrapper, '悬浮放大镜：关').attributes('aria-pressed')).toBe('false')
    await button(current.wrapper, '悬浮放大镜：关').trigger('click')
    await button(current.wrapper, '收起参数摘要').trigger('click')
    await button(current.wrapper, '刷新模型').trigger('click')
    await flushPromises()
    expect(button(current.wrapper, '悬浮放大镜：开').attributes('aria-pressed')).toBe('true')
    expect(button(current.wrapper, '显示参数摘要').attributes('aria-expanded')).toBe('false')
    await button(current.wrapper, '用偏好替换本次配置').trigger('click')
    await flushPromises()
    expect(button(current.wrapper, '悬浮放大镜：关').attributes('aria-pressed')).toBe('false')
    expect(button(current.wrapper, '收起参数摘要').attributes('aria-expanded')).toBe('true')
    expect(current.wrapper.get('.image-stage img').attributes('src')).toBe('blob:fixture-image')
    await button(current.wrapper, '保存病例').trigger('click')
    await flushPromises()
    await dialogButton('保存病例')
    await button(current.wrapper, '重开已保存病例').trigger('click')
    await flushPromises()
    expect(current.wrapper.text()).toContain('显示保存时的病例内容')
    expect(current.wrapper.text()).toContain('revision-one')
    const formalButton = button(current.wrapper, '当前正式版本')
    await formalButton.trigger('click')
    const inspector = current.wrapper.get('[aria-label="结果明细"]')
    const savedRows = inspector.get('tbody').text()
    const savedFormal = await fixture.api.formal(raw.task_id, raw.image_id, raw.model_id)
    const formalReads = vi.spyOn(fixture.api, 'formal')
    formalReads.mockRejectedValueOnce(new ApiFailure('http', 'capability_unavailable', 503))
    await button(current.wrapper, '刷新明细').trigger('click')
    await flushPromises()
    expect(inspector.get('tbody').text()).toBe(savedRows)
    expect(inspector.get('[role="alert"]').text()).toContain('仍显示上次读取的正式版本')
    expect(formalButton.attributes('aria-pressed')).toBe('true')
    formalReads.mockResolvedValueOnce({
      ...savedFormal,
      revision: { ...savedFormal.revision, revision_id: 'revision-updated' },
    })
    await button(current.wrapper, '重新读取结果').trigger('click')
    await flushPromises()
    expect(inspector.get('.revision-details code').text()).toBe('revision-updated')
    vi.spyOn(fixture.api, 'raw').mockRejectedValueOnce(
      new ApiFailure('http', 'operation_forbidden', 403),
    )
    await button(current.wrapper, '刷新明细').trigger('click')
    await flushPromises()
    expect(inspector.find('table').exists()).toBe(false)
    expect(formalButton.attributes('disabled')).toBeDefined()
    await button(current.wrapper, '重新读取结果').trigger('click')
    await flushPromises()
    await formalButton.trigger('click')
    const previousTask = await fixture.api.task('task-one')
    const pending = { ...previousTask, task_id: 'task-two', status: 'running' as const }
    const taskPage = { ...refreshedTasks, items: [pending, previousTask], total: 2 }
    let finishBackground = () => {}
    taskDetails.mockImplementationOnce((id) => {
      expect(id).toBe('task-two')
      return new Promise((resolve) => {
        finishBackground = () => resolve({ ...pending, status: 'succeeded' })
      })
    })
    taskReads.mockResolvedValueOnce(taskPage)
    await button(current.wrapper, '刷新任务列表').trigger('click')
    await flushPromises()
    expect(current.wrapper.text()).toContain('另有检测任务正在执行')
    expect(formalButton.attributes('aria-pressed')).toBe('true')
    let returnOldPage = () => {}
    taskReads.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          returnOldPage = () => resolve(taskPage)
        }),
    )
    await button(current.wrapper, '刷新任务列表').trigger('click')
    finishBackground()
    await flushPromises()
    returnOldPage()
    await flushPromises()
    expect(current.wrapper.text()).not.toContain('已有任务正在执行')
    expect(current.wrapper.text()).not.toContain('另有检测任务正在执行')
    await current.wrapper.get('.task-button[aria-pressed="true"]').trigger('click')
    expect(document.activeElement).toBe(current.wrapper.get('.image-navigation h2').element)
    expect(formalButton.attributes('aria-pressed')).toBe('true')
    expect(current.wrapper.get('[aria-label="当前任务与影像队列"]').text()).toContain('task-one')
    taskReads.mockResolvedValueOnce({ ...refreshedTasks, total: 21 })
    await button(current.wrapper, '刷新任务列表').trigger('click')
    await flushPromises()
    const recent = current.wrapper.get('[aria-label="最近检测任务"]')
    taskReads.mockRejectedValueOnce(new ApiFailure('network', 'network_error'))
    await recent.get('.pagination button:last-child').trigger('click')
    await flushPromises()
    taskDetails.mockRejectedValueOnce(new ApiFailure('timeout', 'response_timeout'))
    await button(current.wrapper, '查询最新状态').trigger('click')
    await flushPromises()
    expect(button(current.wrapper, '重试此任务').exists()).toBe(true)
    taskReads.mockResolvedValueOnce({ ...refreshedTasks, page: 2, total: 21 })
    await button(current.wrapper, '重试第 2 页').trigger('click')
    await flushPromises()
    expect(taskReads.mock.lastCall?.[1]).toBe(2)
    expect(recent.text()).toContain('第 2 页')
    await button(current.wrapper, '重试此任务').trigger('click')
    await flushPromises()
    expect(taskDetails.mock.lastCall?.[0]).toBe('task-one')
    expect(current.wrapper.find('.task-detail-error').exists()).toBe(false)
    expect(formalButton.attributes('aria-pressed')).toBe('true')
    expect(current.router.options.history.state.workbenchPosition).toEqual({
      task: raw.task_id,
      ordinal: 0,
      model: model.model_id,
      page: 2,
    })
    const taskList = recent.get<HTMLElement>('.task-list').element
    taskList.scrollTop = 220
    taskReads.mockResolvedValueOnce({
      ...refreshedTasks,
      items: [{ ...completed, task_id: 'newer-task' }],
      total: 21,
    })
    await recent.get('.pagination button:first-child').trigger('click')
    await flushPromises()
    expect(taskList.scrollTop).toBe(0)
    expect(recent.text()).toContain('当前任务不在本页')
    expect(readWorkbenchPosition(current.router.options.history.state)).toMatchObject({
      task: raw.task_id,
      page: 1,
      taskPage: 2,
    })
    expect(current.wrapper.get('.task-facts').text()).toContain('task-one')
    taskReads.mockResolvedValueOnce({ ...refreshedTasks, page: 2, total: 21 })
    await button(current.wrapper, '回到第 2 页').trigger('click')
    await flushPromises()
    expect(taskReads.mock.lastCall?.[1]).toBe(2)
    expect(recent.text()).not.toContain('当前任务不在本页')
    expect(readWorkbenchPosition(current.router.options.history.state)).not.toHaveProperty(
      'taskPage',
    )
    expect(document.activeElement).toBe(recent.get('h2').element)
    expect(recent.get('[aria-pressed="true"]').text()).toContain('task-one')
    expect(formalButton.attributes('aria-pressed')).toBe('true')
    const submissions = fixture.calls.filter(
      (call) => call.method === 'POST' && call.path === '/api/v1/tasks',
    )
    expect(submissions).toHaveLength(1)
    expect(JSON.parse(submissions[0]?.body ?? '{}')).toMatchObject({
      conf: 0.31,
      iou: 0.62,
      use_clahe: true,
      auto_save: false,
    })
    current.cleanup()
    const location = vi
      .spyOn(fixture.api, 'lifecycle')
      .mockRejectedValueOnce(new ApiFailure('http', 'internal_error', 502))
      .mockResolvedValueOnce({
        case_id: 'case-one',
        state: 'trashed',
        revision: 1,
        updated_at: stamp,
      })
    const reopened = await screen(fixture.api)
    try {
      await flushPromises()
      expect(reopened.wrapper.text()).toContain('暂时无法确认病例是否在档')
      expect(button(reopened.wrapper, '核对并保存病例').attributes('disabled')).toBeDefined()
      await button(reopened.wrapper, '重新核对病例状态').trigger('click')
      await flushPromises()
      expect(reopened.wrapper.text()).toContain('病例已在回收站')
      expect(reopened.wrapper.get('.image-navigation').text()).toContain('查看复核（只读）')
      expect(button(reopened.wrapper, '核对并保存病例').attributes('disabled')).toBeDefined()
      await button(reopened.wrapper, '重开已保存病例').trigger('click')
      await flushPromises()
      expect(reopened.wrapper.text()).toContain('revision-one')
      await button(reopened.wrapper, '重新核对病例状态').trigger('click')
      await flushPromises()
      expect(location.mock.calls.map(([id]) => id)).toEqual(['case-one', 'case-one', 'case-one'])
      expect(button(reopened.wrapper, '核对并保存病例').attributes('disabled')).toBeUndefined()
      const caseReads = vi
        .spyOn(fixture.api, 'case')
        .mockRejectedValueOnce(new TypeError('offline'))
      await button(reopened.wrapper, '刷新病例快照').trigger('click')
      await flushPromises()
      const snapshot = reopened.wrapper.get('[aria-label="已保存病例快照"]')
      expect(snapshot.get('[role="alert"]').text()).toContain('仍显示上次读取的病例快照')
      expect(snapshot.text()).toContain('revision-one')
      caseReads.mockRejectedValueOnce(new ApiFailure('http', 'resource_not_found', 404))
      await button(reopened.wrapper, '重试读取病例').trigger('click')
      await flushPromises()
      expect(snapshot.text()).not.toContain('revision-one')
      expect(snapshot.find('h3').exists()).toBe(false)
      await button(reopened.wrapper, '重试读取病例').trigger('click')
      await flushPromises()
      expect(reopened.wrapper.get('[aria-label="已保存病例快照"]').text()).toContain('revision-one')
      await button(reopened.wrapper, '收起病例快照').trigger('click')
      expect(button(reopened.wrapper, '重开已保存病例').attributes('aria-expanded')).toBe('false')
      expect(reopened.wrapper.get('[aria-label="已保存病例快照"]').isVisible()).toBe(false)
      expect(caseReads).toHaveBeenCalledTimes(3)
      expect(
        fixture.calls.filter((call) => call.method === 'POST' && call.path === '/api/v1/tasks'),
      ).toHaveLength(1)
    } finally {
      reopened.cleanup()
    }
    expect(revoke).toHaveBeenCalled()
  } finally {
    releaseAcceptance()
    if (current.wrapper.exists()) current.cleanup()
    confirm.mockRestore()
    vi.unstubAllGlobals()
  }
})

test('CI04 draft preservation and uncertain save retry keep original identity', async () => {
  // Plain LAN HTTP exposes getRandomValues but may not expose randomUUID.
  const getRandomValues = crypto.getRandomValues.bind(crypto)
  vi.stubGlobal('crypto', { getRandomValues })
  images()
  const fixture = backend(true)
  const task = await fixture.api.task(raw.task_id)
  const first = task.items[0]
  if (!first) throw new Error('Missing fixture image')
  const taskReads = vi.spyOn(fixture.api, 'task').mockResolvedValueOnce({
    ...task,
    items: [first, { ...first, ordinal: 1, image_id: 'second-image', result_refs: {} }],
  })
  const current = await screen(fixture.api)
  try {
    await flushPromises()
    await button(current.wrapper, '保存病例').trigger('click')
    await flushPromises()
    const note = document.querySelector<HTMLTextAreaElement>('[role="dialog"] textarea')
    if (!note) throw new Error('Missing note field')
    note.value = '本次填写的备注\n第二行'
    note.dispatchEvent(new Event('input', { bubbles: true }))
    await dialogButton('保存病例')
    expect(document.querySelector('[role="dialog"]')?.textContent).toContain(
      '没有正式版本时保存未经复核的原始结果',
    )
    await dialogButton('仅保存原始/上次正式结果并保留草稿')
    expect(document.querySelector('[role="dialog"]')?.textContent).toContain('保存结果尚不明确')
    await dialogButton('暂时关闭')
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(false)
    await current.router.push('/cases')
    expect(current.router.currentRoute.value.path).toBe('/')
    await button(current.wrapper, '查看待确认的保存').trigger('click')
    await flushPromises()
    taskReads.mockRejectedValueOnce(new ApiFailure('timeout', 'response_timeout'))
    await dialogButton('重试原保存请求')
    expect(document.querySelector('[role="dialog"]')?.textContent).toContain('未写入')
    const retained = document.querySelector<HTMLTextAreaElement>(
      '[role="dialog"] textarea[readonly]',
    )
    expect(retained?.value).toBe('本次填写的备注\n第二行')
    await dialogButton('选中本次填写内容')
    expect(retained?.selectionStart).toBe(0)
    expect(retained?.selectionEnd).toBe(retained?.value.length)
    await dialogButton('已核对，关闭')
    const queue = current.wrapper.get('[aria-label="选择任务影像"]')
    const [savedImage, otherImage] = queue.findAll('button')
    if (!savedImage || !otherImage) throw new Error('Expected two fixture images')
    expect(savedImage.text()).toContain('已保存，待核对任务状态')
    await otherImage.trigger('click')
    expect(current.wrapper.text()).not.toContain('重开已保存病例')
    await savedImage.trigger('click')
    await button(current.wrapper, '重开已保存病例').trigger('click')
    await flushPromises()
    expect(current.wrapper.get('[aria-label="已保存病例快照"]').text()).toContain('revision-one')
    await button(current.wrapper, '核对保存状态').trigger('click')
    await flushPromises()
    expect(savedImage.text()).toContain('已保存病例')
    expect(current.wrapper.text()).not.toContain('待核对任务状态')
    const saves = fixture.calls.filter(
      (call) => call.method === 'POST' && call.path === '/api/v1/cases',
    )
    expect(saves).toHaveLength(3)
    expect(saves[0]?.key).not.toBe(saves[1]?.key)
    expect(saves[1]?.key).toBe(saves[2]?.key)
    expect(saves[1]?.body).toBe(saves[2]?.body)
    expect(objectValue(JSON.parse(saves[2]?.body ?? '{}')).note).toBe('本次填写的备注\n第二行')
    expect(objectValue(JSON.parse(saves[2]?.body ?? '{}')).preserve_draft).toBe(true)
    expect(fixture.calls.some((call) => call.path.endsWith('/commit'))).toBe(false)
    expect(current.wrapper.text()).toContain('revision-one')
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(true)
    const otherModel = { ...model, model_id: 'second-model', raw_version: 'raw-two' }
    const batch = {
      ...task,
      status: 'partial' as const,
      model_ids: [model.model_id, otherModel.model_id],
      items: [
        { ...first, status: 'partial' as const, error_code: 'model_inference_failed' },
        { ...first, ordinal: 1, status: 'failed' as const, image_id: 'second', result_refs: {} },
        { ...first, ordinal: 2, image_id: 'last', result_refs: { models: [model, otherModel] } },
      ],
    }
    const other = { ...task, task_id: 'other-task', items: [] }
    vi.spyOn(fixture.api, 'tasks').mockResolvedValueOnce({
      page: 1,
      page_size: 20,
      total: 2,
      items: [batch, other],
    })
    vi.spyOn(fixture.api, 'raw').mockImplementation(async (task_id, image_id, model_id) => ({
      ...raw,
      task_id,
      image_id,
      model_id,
      raw_version: model_id === otherModel.model_id ? otherModel.raw_version : model.raw_version,
    }))
    vi.spyOn(fixture.api, 'formal').mockRejectedValue(
      new ApiFailure('http', 'resource_not_found', 404),
    )
    await button(current.wrapper, '刷新任务列表').trigger('click')
    await flushPromises()
    await queue.get('button:last-child').trigger('click')
    const navigation = current.wrapper.get('.image-navigation')
    await navigation.get('select').setValue(otherModel.model_id)
    expect(current.wrapper.get<HTMLSelectElement>('.task-panel select').element.value).toBe(
      otherModel.model_id,
    )
    await button(current.wrapper, '上一张').trigger('click')
    expect(navigation.find('a').exists()).toBe(false)
    await button(current.wrapper, '上一张').trigger('click')
    expect(navigation.text()).toContain('本张没有 second-model 的结果')
    expect(navigation.get('a').attributes('href')).toContain('model=model-main')
    await queue.get('button:last-child').trigger('click')
    expect(navigation.get('a').attributes('href')).toContain('model=second-model')
    taskReads
      .mockResolvedValueOnce(other)
      .mockRejectedValueOnce(new ApiFailure('network', 'network_error'))
      .mockResolvedValueOnce(batch)
    const tasks = current.wrapper.get('.task-list')
    await tasks.get('li:last-child button').trigger('click')
    await flushPromises()
    expect(current.wrapper.find('.image-navigation').exists()).toBe(false)
    await tasks.get('li:first-child button').trigger('click')
    await flushPromises()
    await button(current.wrapper, '重试此任务').trigger('click')
    await flushPromises()
    const restored = current.wrapper.get('.image-navigation')
    expect(restored.text()).toContain('第 3 / 3 张')
    expect(restored.get('a').attributes('href')).toContain('image=last')
    expect(restored.get('a').attributes('href')).toContain('model=second-model')
    expect(restored.get('a').attributes('href')).toContain('raw=raw-two')
    const reviewHref = restored.get('a').attributes('href')
    taskReads
      .mockRejectedValueOnce(new ApiFailure('timeout', 'response_timeout'))
      .mockRejectedValueOnce(new ApiFailure('network', 'network_error'))
      .mockResolvedValueOnce(batch)
    const readsBeforeRetry = taskReads.mock.calls.length
    await button(current.wrapper, '查询最新状态').trigger('click')
    await flushPromises()
    const activeTask = tasks.get('[aria-pressed="true"]')
    expect(activeTask.text()).toContain('重试查询')
    await activeTask.trigger('click')
    await flushPromises()
    expect(restored.text()).toContain('当前显示上次读取的结果')
    await button(current.wrapper, '重试查询').trigger('click')
    await flushPromises()
    expect(taskReads.mock.calls.slice(readsBeforeRetry).map(([id]) => id)).toEqual([
      task.task_id,
      task.task_id,
      task.task_id,
    ])
    expect(document.activeElement).toBe(restored.get('h2').element)
    expect(restored.find('.reading-notice').exists()).toBe(false)
    expect(restored.get('a').attributes('href')).toBe(reviewHref)
    await current.router.push('/cases')
    expect(current.router.currentRoute.value.path).toBe('/cases')
  } finally {
    current.cleanup()
    vi.unstubAllGlobals()
  }
})
