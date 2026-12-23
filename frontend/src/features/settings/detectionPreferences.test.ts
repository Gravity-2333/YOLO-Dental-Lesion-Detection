import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h, shallowRef } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { expect, test, vi } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import DetectionPreferencesPanel from './DetectionPreferencesPanel.vue'

test('CI42 settings uncertain save retains its request then reads back a newer revision', async () => {
  const confirmation = vi
    .spyOn(window, 'confirm')
    .mockReturnValueOnce(false)
    .mockReturnValueOnce(true)
  const generation = shallowRef(1)
  const values = {
    model_ids: ['model', 'compare'],
    device: 'cpu',
    conf: 0.25,
    iou: 0.7,
    auto_save: false,
    use_clahe: false,
  }
  const chat = {
    title_generation_mode: '本地规则',
    title_generation_prompt: 'title {{MESSAGES}}',
    followup_generation_enabled: true,
    followup_generation_prompt: 'followup {{prompt}}',
    followup_click_action: '填入输入框',
    task_temperature: 0.2,
    task_max_tokens: 180,
  }
  const writes: { body: unknown; key: string | undefined }[] = []
  let revision = 0
  let serverPrompt = 'initial'
  let failRead = false
  const detail = () => ({
    revision,
    updated_at: revision === 0 ? null : '2026-10-23T00:00:00Z',
    detection: { ...values, conf: revision === 0 ? 0.25 : 0.515 },
    viewing: { enable_compare: true, magnifier_enabled: true, show_summary: revision > 0 },
    advice: { advice_style: '简洁版', custom_prompt: serverPrompt },
    chat: { ...chat, task_max_tokens: revision === 0 ? 180 : 384 },
  })
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      expect(path).toBe('/settings')
      if (options.method === 'PUT') {
        writes.push({ body: structuredClone(options.body), key: options.idempotencyKey })
        expect(options.protection).toBe('lease')
        if (writes.length === 1 || writes.length === 4)
          throw new ApiFailure('network', 'connection_unconfirmed')
        if (writes.length === 5) return options.decode(detail())
        throw new ApiFailure('http', 'revision_conflict', 409)
      }
      if (failRead) {
        failRead = false
        throw new ApiFailure('http', 'internal_error', 503)
      }
      return options.decode(detail())
    },
  }
  const Harness = defineComponent({
    setup: () => () =>
      h(DetectionPreferencesPanel, {
        client,
        generation: generation.value,
        writable: true,
        loadModels: async () => ({
          items: [],
          default_model_id: null,
          device_options: ['cpu' as const],
        }),
      }),
  })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/settings', component: Harness },
      { path: '/other', component: { template: '<p>Other</p>' } },
    ],
  })
  await router.push('/settings')
  await router.isReady()
  const wrapper = mount(RouterView, { global: { plugins: [router] } })
  const panel = wrapper.findComponent(DetectionPreferencesPanel)
  async function click(label: string) {
    const node = panel.findAll('button').find((button) => button.text() === label)
    expect(node).toBeDefined()
    await node?.trigger('click')
    await flushPromises()
  }
  try {
    await flushPromises()
    const submit = panel.get<HTMLButtonElement>('button[type="submit"]')
    const prompt = panel.get<HTMLTextAreaElement>('#advice-prompt-preference')
    function unloadPrevented() {
      return !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))
    }
    expect(submit.element.disabled).toBe(true)
    expect(unloadPrevented()).toBe(false)
    await panel.get('form').trigger('submit')
    expect(writes).toHaveLength(0)
    await panel.get('#compare-preference').setValue(false)
    expect(panel.get<HTMLInputElement>('#compare-preference').element.checked).toBe(true)
    await panel.get('#compare-preference').setValue(false)
    expect(panel.text()).toContain('有未保存的偏好修改')
    await panel.get('#case-autosave-preference').setValue(true)
    await panel.get('#magnifier-preference').setValue(false)
    await panel.get('#advice-style-preference').setValue('患者版')
    await panel.get('#advice-prompt-preference').setValue('saved prompt')
    await panel.get('#chat-followup-action').setValue('直接发送')
    await panel.get('#chat-task-tokens').setValue(256)
    await panel.get('#chat-title-mode').setValue('AI 自动生成')
    confirmation.mockReturnValueOnce(false)
    await router.push('/other')
    expect(router.currentRoute.value.path).toBe('/settings')
    expect(unloadPrevented()).toBe(true)
    await click('重新读取偏好')
    expect(prompt.element.value).toBe('saved prompt')
    expect(submit.element.disabled).toBe(false)
    await panel.get('form').trigger('submit')
    await flushPromises()
    expect(writes).toHaveLength(1)
    expect(writes[0]?.body).toEqual({
      expected_revision: 0,
      detection: { ...values, model_ids: ['model'], auto_save: true },
      viewing: { enable_compare: false, magnifier_enabled: false, show_summary: false },
      advice: { advice_style: '患者版', custom_prompt: 'saved prompt' },
      chat: {
        ...chat,
        task_max_tokens: 256,
        followup_click_action: '直接发送',
        title_generation_mode: 'AI 自动生成',
      },
    })
    await router.push('/other')
    expect(router.currentRoute.value.path).toBe('/settings')
    generation.value = 2
    await flushPromises()
    revision = 2
    serverPrompt = 'later'
    await click('重试原偏好保存')
    expect(writes).toHaveLength(2)
    expect(writes[1]).toEqual(writes[0])
    expect(panel.text()).toContain('请读取当前版本')
    await click('重新核对当前版本')
    expect(panel.text()).toContain('工作区偏好已更新到版本 2')
    expect(panel.text()).not.toContain('结果已有新版本')
    expect(prompt.element.value).toBe('saved prompt')
    expect(submit.element.disabled).toBe(true)
    await panel.get('form').trigger('submit')
    await click('保留本页修改')
    expect(panel.get<HTMLInputElement>('input[type="number"]').element.value).toBe('0.515')
    expect(panel.get<HTMLInputElement>('#compare-preference').element.checked).toBe(false)
    expect(panel.get<HTMLInputElement>('#summary-preference').element.checked).toBe(true)
    expect(prompt.element.value).toBe('saved prompt')
    expect(panel.get<HTMLInputElement>('#chat-task-tokens').element.value).toBe('256')
    expect(writes).toHaveLength(2)
    await panel.get('form').trigger('submit')
    await flushPromises()
    expect(writes[2]?.body).toMatchObject({
      expected_revision: 2,
      viewing: { show_summary: true },
      detection: { conf: 0.515, model_ids: ['model'] },
      advice: { custom_prompt: 'saved prompt' },
    })
    expect(writes[2]?.key).not.toBe(writes[1]?.key)
    revision = 3
    serverPrompt = 'newest'
    await click('重新核对当前版本')
    await click('放弃本页修改并载入')
    expect(prompt.element.value).toBe('newest')
    expect(panel.get<HTMLInputElement>('#chat-task-tokens').element.value).toBe('384')
    expect(submit.element.disabled).toBe(true)
    expect(unloadPrevented()).toBe(false)
    await prompt.setValue('also saved by workspace')
    revision = 4
    serverPrompt = 'also saved by workspace'
    await click('重新读取偏好')
    expect(panel.text()).toContain('偏好已保存 · 版本 4')
    expect(submit.element.disabled).toBe(true)
    expect(writes).toHaveLength(3)
    await prompt.setValue('local only')
    confirmation.mockReturnValueOnce(false).mockReturnValueOnce(true)
    await click('撤销本页修改')
    expect(prompt.element.value).toBe('local only')
    await click('撤销本页修改')
    expect(prompt.element.value).toBe(serverPrompt)
    await prompt.setValue('确认回执后再次读取')
    await panel.get('form').trigger('submit')
    await flushPromises()
    generation.value++
    revision = 5
    serverPrompt = '确认回执后再次读取'
    failRead = true
    await click('重试原偏好保存')
    expect(panel.text()).toContain('版本 5 的保存已确认')
    expect(panel.text()).toContain('主机暂时无法返回数据')
    expect(submit.element.disabled).toBe(true)
    await click('重新核对当前版本')
    expect(panel.text()).toContain('偏好已保存 · 版本 5')
    expect(writes[4]).toEqual(writes[3])
    expect(writes).toHaveLength(5)
    await prompt.setValue('离开时放弃')
    confirmation.mockReturnValueOnce(true)
    await router.push('/other')
    expect(router.currentRoute.value.path).toBe('/other')
    expect(unloadPrevented()).toBe(false)
  } finally {
    wrapper.unmount()
    confirmation.mockRestore()
  }
})
