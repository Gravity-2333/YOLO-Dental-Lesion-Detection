import { flushPromises, mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import AdviceHistory from './AdviceHistory.vue'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'

test('CI38 reopened advice selection clears on paging and rejects a late old context page', async () => {
  const source = {
    task_id: 'task',
    image_id: 'image',
    model_id: 'model',
    target: { source: 'raw' as const, raw_version: 'raw' },
  }
  const item = {
    ...source,
    advice_id: 'saved',
    patient_id: 'patient',
    requested_mode: 'local',
    provider: 'local',
    status: 'succeeded',
    text: 'saved advice',
    stale: false,
    warning_code: '',
    created_at: '2026-10-20T00:00:00Z',
  }
  let release: (() => void) | undefined
  const pending = new Promise<void>((resolve) => {
    release = resolve
  })
  let failure: ApiFailure | null = new ApiFailure('http', 'internal_error', 503)
  let wait = false
  let total = 21
  const reads: number[] = []
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      expect(path).toBe('/advice')
      expect(options.method).toBeUndefined()
      const page = Number(options.query?.page)
      reads.push(page)
      expect(options.query?.model_id).toBe('model')
      if (page === 2 && failure) throw failure
      if (page === 2 && wait) await pending
      const items =
        page === 1
          ? [item]
          : total > 20
            ? [{ ...item, advice_id: 'older', text: 'older advice' }]
            : []
      return options.decode({ page, page_size: 20, total, items })
    },
  }
  const wrapper = mount(AdviceHistory, {
    props: { client, source, generation: 1, disabled: false, selectedId: null },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await click('查看已有建议')
    expect(wrapper.text()).toContain('saved advice')
    await click('选择此建议用于新报告')
    expect(wrapper.emitted('select')?.at(-1)).toEqual(['saved'])
    await wrapper.setProps({ selectedId: 'saved' })
    await wrapper.setProps({ source: { ...source, target: { ...source.target } } })
    expect(wrapper.text()).toContain('已选用于新报告')
    expect(wrapper.emitted('select')).toHaveLength(1)
    await click('下一页建议')
    expect(wrapper.emitted('select')?.at(-1)).toEqual([null])
    await wrapper.setProps({ selectedId: null })
    expect(wrapper.get('[role="alert"]').text()).toContain('读取第 2 页建议失败')
    expect(wrapper.text()).toContain('第 1 / 2 页，共 21 条')
    expect(wrapper.text()).toContain('saved advice')
    expect(wrapper.get('article button').attributes('disabled')).toBeDefined()
    await click('返回第 1 页')
    expect(wrapper.get('article button').attributes('disabled')).toBeUndefined()
    await click('下一页建议')
    failure = null
    await click('重试读取建议')
    expect(wrapper.text()).toContain('older advice')
    await click('收起已有建议')
    await click('查看已有建议')
    expect(reads.at(-1)).toBe(2)
    total = 1
    await click('刷新已有建议')
    expect(reads.slice(-2)).toEqual([2, 1])
    expect(wrapper.text()).toContain('第 1 / 1 页，共 1 条')
    total = 21
    await click('刷新已有建议')
    failure = new ApiFailure('http', 'operation_forbidden', 403)
    await click('下一页建议')
    expect(wrapper.find('article').exists()).toBe(false)
    await click('返回第 1 页')
    failure = null
    wait = true
    await click('下一页建议')
    await wrapper.setProps({ selectedId: null, source: { ...source, model_id: 'other-model' } })
    release?.()
    await flushPromises()
    expect(wrapper.text()).not.toContain('saved advice')
    expect(wrapper.findAll('article')).toHaveLength(0)
  } finally {
    wrapper.unmount()
  }
})
