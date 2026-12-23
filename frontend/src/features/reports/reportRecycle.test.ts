import { flushPromises, mount } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import ReportRecycleActions from './ReportRecycleActions.vue'
import { createReportsApi } from './reportsApi'
import { createApiClient } from '@/shared/api/client'

test('CI35 lost report recycle response is read back before explicit restore', async () => {
  let revision = 0,
    trashed = false,
    writes = 0
  const client = createApiClient({
    access: () => ({ generation: 1, csrfToken: 'csrf', tabId: 'tab', leaseEpoch: 1 }),
    fetch: async (input, init) => {
      expect(String(input)).toBe('/api/v1/reports/report/lifecycle')
      if (init?.method === 'POST') {
        const body = JSON.parse(String(init.body))
        expect(body.expected_revision).toBe(revision)
        trashed = body.trashed
        revision++
        writes++
        if (writes === 1) throw new TypeError('lost response')
      }
      return Response.json({
        report_id: 'report',
        state: trashed ? 'trashed' : 'active',
        revision,
        updated_at: revision ? '2026-10-20T01:00:00Z' : null,
      })
    },
  })
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  const wrapper = mount(ReportRecycleActions, {
    props: { api: createReportsApi(client), reportId: 'report', writable: true },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((item) => item.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await flushPromises()
    await click('移入回收站')
    expect(wrapper.text()).toContain('操作结果尚未确认')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    expect(wrapper.emitted('changed')).toBeUndefined()
    expect(writes).toBe(1)
    await click('核对服务器状态')
    expect(wrapper.text()).toContain('报告在回收站中')
    expect(wrapper.emitted('changed')).toEqual([['trashed']])
    expect(writes).toBe(1)
    await click('恢复报告')
    expect(writes).toBe(2)
    expect(trashed).toBe(false)
    expect(wrapper.emitted('changed')).toEqual([['trashed'], ['active']])
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
  } finally {
    wrapper.unmount()
    vi.restoreAllMocks()
  }
})
