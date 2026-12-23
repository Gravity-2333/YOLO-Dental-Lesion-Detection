import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { expect, test } from 'vitest'
import ReviewOutputs from './ReviewOutputs.vue'
import type { RequestOptions } from '@/shared/api/client'

test('CI37 advice selection is removed when the review target changes before export', async () => {
  const writes: unknown[] = []
  const raw = { source: 'raw' as const, raw_version: 'raw' }
  const source = { task_id: 'task', image_id: 'image', model_id: 'model', target: raw }
  const advice = {
    ...source,
    advice_id: 'advice',
    patient_id: 'patient',
    requested_mode: 'local',
    provider: 'local',
    status: 'succeeded',
    text: '<script>untrusted</script>',
    stale: false,
    warning_code: '',
    created_at: '2026-10-20T00:00:00Z',
  }
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      if (options.method === 'POST') {
        writes.push(structuredClone(options.body))
        if (path === '/advice') return options.decode({ advice_id: 'advice', status: 'queued' })
        return options.decode({ report_id: 'report', status: 'queued' })
      }
      if (path === '/advice/advice') return options.decode(advice)
      if (path === '/advice')
        return options.decode({ page: 1, page_size: 20, total: 1, items: [advice] })
      return options.decode({
        ...source,
        target: { source: 'reviewed', revision_id: 'new' },
        report_id: 'report',
        patient_id: 'patient',
        format: 'docx',
        status: 'queued',
        capability: 'version_bound',
        error_code: '',
        created_at: '2026-10-20T00:00:00Z',
      })
    },
  }
  const wrapper = mount(ReviewOutputs, {
    attachTo: document.body,
    global: { stubs: { RouterLink: RouterLinkStub } },
    props: { client, source, hasDraft: true, writable: true, disabled: false },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await click('生成建议')
    expect(writes).toHaveLength(0)
    await click('确认使用未经复核的原始结果生成本地建议')
    expect(writes).toEqual([{ ...source, mode: 'local' }])
    expect(wrapper.find('script').exists()).toBe(false)
    await wrapper.get('input[type="checkbox"]').setValue(true)
    expect(wrapper.text()).toContain('包含已选择的同版本建议')
    wrapper.get<HTMLButtonElement>('.clear-advice').element.focus()
    await click('取消报告建议选择')
    expect(document.activeElement).toBe(wrapper.get('.report-export h3').element)
    expect(wrapper.get<HTMLInputElement>('input[type="checkbox"]').element.checked).toBe(false)
    expect(wrapper.text()).toContain('未选择建议')
    expect(writes).toHaveLength(1)
    await wrapper.get('input[type="checkbox"]').setValue(true)
    await click('查看已有建议')
    await click('刷新已有建议')
    await wrapper.setProps({ source: { ...source, target: { ...raw } } })
    expect(wrapper.text()).toContain('选择此建议用于新报告')
    await click('收起已有建议')
    expect(wrapper.get<HTMLInputElement>('input[type="checkbox"]').element.checked).toBe(true)
    expect(wrapper.text()).toContain('包含已选择的同版本建议')
    await click('查看已有建议')
    await click('选择此建议用于新报告')
    expect(wrapper.get<HTMLInputElement>('input[type="checkbox"]').element.checked).toBe(false)
    await click('生成另一份建议')
    expect(wrapper.text()).toContain('已选用于新报告')
    expect(wrapper.text()).toContain('包含已选择的同版本建议')
    await click('生成报告')
    expect(wrapper.text()).toContain('存在未提交复核内容')
    await wrapper.setProps({ hasDraft: false })
    expect(wrapper.text()).not.toContain('存在未提交复核内容')
    expect(writes).toHaveLength(1)
    await click('生成建议')
    await wrapper.setProps({
      hasDraft: false,
      source: { ...source, target: { source: 'reviewed', revision_id: 'new' } },
    })
    expect(wrapper.text()).toContain('此建议已过期或来自其他结果版本')
    expect(wrapper.text()).toContain('未选择建议')
    await click('生成报告')
    expect(writes.at(-1)).toEqual({
      ...source,
      target: { source: 'reviewed', revision_id: 'new' },
      format: 'docx',
    })
    expect(wrapper.findComponent(RouterLinkStub).props('to')).toEqual({
      path: '/cases',
      query: { report: 'report' },
    })
  } finally {
    wrapper.unmount()
  }
})
