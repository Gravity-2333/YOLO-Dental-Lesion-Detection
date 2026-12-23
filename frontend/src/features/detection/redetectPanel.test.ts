import { flushPromises, mount } from '@vue/test-utils'
import { createRouter, createMemoryHistory } from 'vue-router'
import { expect, test } from 'vitest'
import RedetectPanel from './RedetectPanel.vue'
import { createDetectionApi, type TaskDetail } from './detectionApi'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'

test('CI48 redetection keeps the original source items and options across an uncertain acceptance', async () => {
  const task: TaskDetail = {
    task_id: 'source',
    patient_id: 'patient',
    status: 'cancelled',
    cancel_requested: true,
    created_at: '2026-10-24T00:00:00Z',
    model_ids: ['model', 'old-compare'],
    items: [
      {
        ordinal: 0,
        upload_id: 'upload-one',
        image_id: 'original',
        status: 'succeeded',
        persistence_status: 'saved',
        error_code: '',
        result_refs: { models: [] },
      },
      {
        ordinal: 1,
        upload_id: 'upload-two',
        image_id: null,
        status: 'cancelled',
        persistence_status: 'not_requested',
        error_code: '',
        result_refs: { models: [] },
      },
    ],
    parameters: {
      conf: 0.25,
      iou: 0.7,
      device: 'cpu',
      use_clahe: false,
      auto_save: false,
      models: [],
    },
  }
  const writes: { path: string; body: unknown; key?: string }[] = []
  let failModelRead = false
  let missingSource = true
  let damagedSource = true
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      if (path === '/models') {
        if (failModelRead) throw new ApiFailure('network', 'connection_unconfirmed')
        return options.decode({
          default_model_id: 'model',
          device_options: ['cpu', 'cuda'],
          items: [
            {
              model_id: 'model',
              display_name: 'Fixture model',
              architecture: 'fixture',
              role: 'main',
              weights_sha256: 'a'.repeat(64),
              class_map: { '0': 'Caries', '1': 'Periapical_Lesion', '2': 'Impacted' },
              input_size: 1280,
              available: true,
              unavailable_code: null,
            },
          ],
        })
      }
      expect(options.protection).toBe('lease')
      if (missingSource) {
        missingSource = false
        throw new ApiFailure('http', 'resource_not_found', 404)
      }
      if (damagedSource) {
        damagedSource = false
        throw new ApiFailure('http', 'capability_unavailable', 503, null, null, {
          unavailable_ordinals: '1',
        })
      }
      writes.push({ path, body: structuredClone(options.body), key: options.idempotencyKey })
      if (writes.length === 1) throw new ApiFailure('http', 'cuda_unavailable', 503)
      if (writes.length === 2) throw new ApiFailure('network', 'connection_unconfirmed')
      if (writes.length === 3) throw new ApiFailure('client', 'session_action_pending')
      if (writes.length === 4) throw new ApiFailure('http', 'capability_unavailable', 503)
      if (writes.length === 5)
        throw new ApiFailure('http', 'capability_unavailable', 503, null, null, {
          unavailable_ordinals: '0,4',
        })
      return options.decode({ task_id: 'new-task', status: 'queued' })
    },
  }
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', component: { template: '<div />' } }],
  })
  await router.push('/')
  await router.isReady()
  const wrapper = mount(RedetectPanel, {
    props: {
      api: createDetectionApi(client),
      task,
      ordinal: 0,
      writable: true,
      active: false,
      generation: 1,
      compareEnabled: false,
    },
    global: { plugins: [router] },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await click('使用原始影像重新检测')
    expect(wrapper.text()).toContain('来源包含双模型')
    await wrapper.get('input[value="old-compare"]').setValue(false)
    const confirmation = () => wrapper.findAll<HTMLInputElement>('input[type=checkbox]').at(-1)!
    const checked = () =>
      wrapper.findAll('.source-images input:checked').map((box) => box.attributes('value'))
    await confirmation().setValue(true)
    await wrapper.setProps({ ordinal: 1 })
    expect(checked()).toEqual(['1'])
    expect(confirmation().element.checked).toBe(false)
    expect(wrapper.text()).toContain('本次重检第 2 张')
    await click('仅选未完成检测的 1 张')
    await confirmation().setValue(true)
    await wrapper.setProps({ ordinal: 0 })
    expect(checked()).toEqual(['1'])
    expect(wrapper.text()).toContain('当前影像 1 不在本次重检范围内')
    expect(confirmation().element.checked).toBe(false)
    await click('仅选当前影像')
    expect(checked()).toEqual(['0'])
    await click('全选来源影像')
    expect(wrapper.text()).toContain('已选 2 / 2 张')
    await click('仅选当前影像')
    expect(wrapper.get<HTMLInputElement>('input[value="1"]').element.checked).toBe(false)
    await wrapper.get('input[value="1"]').setValue(true)
    await wrapper.get('select').setValue('cuda')
    await wrapper.get('input[type=number][max="0.99"]').setValue('0.42')
    await confirmation().setValue(true)
    await click('创建重新检测任务')
    expect(wrapper.text()).toContain('上次提交的来源任务或原图未找到')
    expect(confirmation().element.checked).toBe(false)
    expect(wrapper.get('fieldset').element.disabled).toBe(false)
    await wrapper.get('input[value="0"]').setValue(false)
    await wrapper.get('input[value="0"]').setValue(true)
    const order = () => wrapper.findAll('[aria-label="本次重检顺序"] li').map((row) => row.text())
    expect(order()).toEqual(['新任务影像 1 · 来源影像 2', '新任务影像 2 · 来源影像 1'])
    await confirmation().setValue(true)
    await click('按来源影像序号排序')
    expect(order()).toEqual(['新任务影像 1 · 来源影像 1', '新任务影像 2 · 来源影像 2'])
    expect(confirmation().element.checked).toBe(false)
    await confirmation().setValue(true)
    await click('创建重新检测任务')
    expect(wrapper.get('fieldset').element.disabled).toBe(false)
    expect(confirmation().element.checked).toBe(false)
    expect(wrapper.get('[role="alert"]').text()).toContain('第 2 张原图未能读取')
    expect(wrapper.get('.source-images .unavailable').text()).toContain('影像 2')
    expect(checked()).toEqual(['0', '1'])
    await wrapper.get('input[value="0"]').setValue(false)
    expect(wrapper.get('a[href="#detection-setup"]').text()).toBe('前往新建检测')
    expect(wrapper.text()).not.toContain('取消勾选这')
    await wrapper.get('input[value="0"]').setValue(true)
    expect(wrapper.find('a[href="#detection-setup"]').exists()).toBe(false)
    await click('取消勾选这 1 张')
    expect(checked()).toEqual(['0'])
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(confirmation().element.checked).toBe(false)
    expect(wrapper.get('select').element.value).toBe('cuda')
    expect(writes).toHaveLength(0)
    await wrapper.get('input[value="1"]').setValue(true)
    await confirmation().setValue(true)
    await click('收起重新检测配置')
    await wrapper.setProps({ ordinal: 1 })
    failModelRead = true
    await click('使用原始影像重新检测')
    expect(wrapper.text()).toContain('读取当前模型失败')
    expect(confirmation().element.checked).toBe(false)
    expect(wrapper.get('fieldset').element.disabled).toBe(true)
    await click('创建重新检测任务')
    expect(writes).toHaveLength(0)
    failModelRead = false
    await click('重试读取当前模型')
    expect(order()).toEqual(['新任务影像 1 · 来源影像 1', '新任务影像 2 · 来源影像 2'])
    await confirmation().setValue(true)
    await click('创建重新检测任务')
    expect(confirmation().element.checked).toBe(false)
    await click('改用 CPU')
    expect(wrapper.get('select').element.value).toBe('cpu')
    expect(wrapper.text()).toContain('已选 2 / 2 张')
    await confirmation().setValue(true)
    await click('创建重新检测任务')
    expect(wrapper.emitted('uncertain')?.at(-1)).toEqual([true])
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    expect(wrapper.emitted('accepted')).toBeUndefined()
    await wrapper.setProps({
      task: { ...task, task_id: 'later-source' },
      ordinal: 1,
      generation: 2,
      active: true,
    })
    await click('重试原重新检测请求')
    expect(wrapper.emitted('accepted')).toBeUndefined()
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    await click('重试原重新检测请求')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    await click('重试原重新检测请求')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    expect(wrapper.find('.source-images .unavailable').exists()).toBe(false)
    await click('重试原重新检测请求')
    expect(writes).toHaveLength(6)
    expect(writes[1]?.key).not.toBe(writes[0]?.key)
    for (const replay of writes.slice(2)) expect(replay).toEqual(writes[1])
    expect(writes[1]).toMatchObject({
      path: '/tasks/source/redetections',
      body: { item_ordinals: [0, 1], model_ids: ['model'], conf: 0.42, device: 'cpu' },
    })
    expect(wrapper.emitted('accepted')?.at(-1)).toEqual(['new-task'])
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
    expect(task.items[0]?.image_id).toBe('original')
    expect(task.parameters?.conf).toBe(0.25)
  } finally {
    wrapper.unmount()
  }
})
