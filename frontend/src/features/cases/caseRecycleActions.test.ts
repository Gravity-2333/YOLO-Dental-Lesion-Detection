import { flushPromises, mount } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import CaseRecycleActions from './CaseRecycleActions.vue'
import { createCasesApi } from './casesApi'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'

test('CI31 a lost recycle response requires readback before explicit restoration', async () => {
  let revision = 0,
    trashed = false,
    writes = 0,
    reads = 0
  let readFailure: ApiFailure | null = null
  let reconnect: (() => Promise<void>) | null = null
  const api = createCasesApi({
    async request<T>(_path: string, options: RequestOptions<T>) {
      if (options.method === 'POST') {
        writes++
        const command = options.body as { expected_revision: number; trashed: boolean }
        expect(command.expected_revision).toBe(revision)
        if (writes === 3) throw new ApiFailure('network', 'connection_unconfirmed')
        revision++
        trashed = command.trashed
        if (writes === 1) throw new ApiFailure('network', 'connection_unconfirmed')
      } else {
        reads++
        if (readFailure) throw readFailure
        if (reconnect) {
          const renew = reconnect
          reconnect = null
          await renew()
          throw new ApiFailure('cancelled', 'context_changed')
        }
      }
      return options.decode({
        case_id: 'case',
        state: trashed ? 'trashed' : 'active',
        revision,
        updated_at: revision ? '2026-10-19T03:00:00Z' : null,
      })
    },
  })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
  const wrapper = mount(CaseRecycleActions, {
    props: { api, caseId: 'case', title: '复查记录', writable: true, generation: 1 },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((value) => value.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await flushPromises()
    expect(wrapper.emitted('lock')).toBeUndefined()
    await click('移入回收站')
    expect(confirm.mock.calls[0]?.[0]).toContain('复查记录')
    expect(confirm.mock.calls[0]?.[0]).toContain('病例编号：case')
    expect(writes).toBe(1)
    expect(wrapper.text()).toContain('操作结果尚未确认')
    expect(wrapper.emitted('state')?.at(-1)).toEqual([null])
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    readFailure = new ApiFailure('timeout', 'response_timeout')
    await click('核对服务器状态')
    expect(wrapper.text()).toContain('等待读取超时')
    expect(wrapper.text()).not.toContain('后台操作可能仍在执行')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    expect(writes).toBe(1)
    readFailure = null
    reconnect = () => wrapper.setProps({ generation: 2 })
    await click('核对服务器状态')
    expect(reads).toBe(4)
    expect(writes).toBe(1)
    expect(wrapper.text()).toContain('病例在回收站中')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
    await click('恢复病例')
    expect(writes).toBe(2)
    expect(revision).toBe(2)
    expect(trashed).toBe(false)
    expect(wrapper.emitted('state')?.at(-1)).toEqual([
      expect.objectContaining({ state: 'active', revision: 2 }),
    ])
    await click('移入回收站')
    await click('核对服务器状态')
    expect(writes).toBe(3)
    expect(wrapper.text()).toContain('病例处于正常列表')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
    readFailure = new ApiFailure('network', 'connection_unconfirmed')
    await click('核对服务器状态')
    expect(wrapper.text()).toContain('暂时无法连接主机，请检查连接后重试')
    expect(wrapper.text()).not.toContain('移入回收站')
    expect(wrapper.text()).not.toContain('写入可能已受理')
    readFailure = null
    await click('核对服务器状态')
    await click('移入回收站')
    expect(writes).toBe(4)
    expect(revision).toBe(3)
  } finally {
    wrapper.unmount()
    confirm.mockRestore()
  }
})
