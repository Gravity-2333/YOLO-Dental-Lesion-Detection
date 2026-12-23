import { flushPromises, mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import HistoryBatchActions from './HistoryBatchActions.vue'
import { createHistoryRecycleApi } from './historyRecycleApi'
import { createApiClient } from '@/shared/api/client'
test('CI36 history batch confirmation and lost response retry keep the original selection', async () => {
  const writes: { body: string; key: string | null }[] = []
  const client = createApiClient({
    access: () => ({ generation: 1, csrfToken: 'csrf', tabId: 'tab', leaseEpoch: 1 }),
    fetch: async (input, init) => {
      if (init?.method === 'GET') {
        expect(String(input)).toContain('patient_reference=patient')
        return Response.json({
          kind: 'legacy',
          patient_reference: 'patient',
          trashed: true,
          skipped_running: 0,
          entries: [{ resource_id: 'original', expected_revision: 0 }],
        })
      }
      writes.push({
        body: String(init?.body),
        key: new Headers(init?.headers).get('Idempotency-Key'),
      })
      if (writes.length === 1) throw new TypeError('lost response')
      return Response.json({
        kind: 'legacy',
        patient_reference: 'patient',
        trashed: true,
        count: 1,
        request_sha256: 'checksum',
      })
    },
  })
  const wrapper = mount(HistoryBatchActions, {
    props: {
      api: createHistoryRecycleApi(client),
      kind: 'legacy',
      patient: 'patient',
      trashed: true,
      writable: true,
    },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((item) => item.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await wrapper.setProps({ previewDisabled: true })
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    await click('回收当前患者历史')
    expect(wrapper.text()).not.toContain('original')
    expect(wrapper.emitted('lock')).toBeUndefined()
    await wrapper.setProps({ previewDisabled: false })
    await click('回收当前患者历史')
    expect(writes).toHaveLength(0)
    expect(wrapper.text()).toContain('original')
    await click('确认本次操作')
    expect(wrapper.text()).toContain('操作结果尚未确认')
    expect(wrapper.emitted('changed')).toBeUndefined()
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    await wrapper.setProps({ patient: 'different', trashed: false, previewDisabled: true })
    await click('重试原批量操作')
    expect(writes).toHaveLength(2)
    expect(writes[1]).toEqual(writes[0])
    expect(JSON.parse(writes.at(-1)?.body ?? '{}').patient_reference).toBe('patient')
    expect(wrapper.emitted('changed')).toEqual([[true, 1]])
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
  } finally {
    wrapper.unmount()
  }
})
