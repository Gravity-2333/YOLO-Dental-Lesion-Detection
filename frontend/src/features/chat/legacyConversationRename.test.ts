import { flushPromises, mount } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import LegacyConversationsPanel from './LegacyConversationsPanel.vue'
import type { LegacyConversationDetail } from './conversationsApi'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'

test('CI45 legacy rename retry preserves its source then refreshes search and export identity', async () => {
  const original: LegacyConversationDetail = {
    record_key: 'old-record',
    patient_id: 'patient',
    title: '旧标题',
    capability: 'legacy_unbound',
    lifecycle_state: 'active',
    lifecycle_revision: 0,
    created_at_text: '2026-10-24',
    updated_at_text: '2026-10-24',
    messages: [{ role: 'user', content: '<script>legacy question</script>' }],
  }
  const { messages, ...summary } = original
  const renamed = { ...original, record_key: 'new-record', title: '新标题' }
  const writes: { path: string; body: unknown; key?: string; query: unknown }[] = []
  let lists = 0
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      if (options.method === 'POST') {
        expect(options.protection).toBe('lease')
        writes.push({
          path,
          body: structuredClone(options.body),
          key: options.idempotencyKey,
          query: options.query,
        })
        if (writes.length === 1) throw new ApiFailure('network', 'connection_unconfirmed')
        return options.decode({ source_record_key: original.record_key, conversation: renamed })
      }
      if (path === '/conversations/legacy/old-record') return options.decode(original)
      expect(path).toBe('/conversations/legacy')
      expect(options.query?.keyword).toBe('旧标题')
      lists += 1
      return options.decode({
        items: lists === 1 ? [summary] : [],
        total: lists === 1 ? 1 : 0,
        page: 1,
        page_size: 20,
      })
    },
  }
  const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:legacy-export')
  const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  const wrapper = mount(LegacyConversationsPanel, {
    props: { client, generation: 1, patientId: 'patient', keyword: '旧标题', writable: true },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await click('查看旧版对话')
    await click('旧标题')
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.text()).toContain(messages[0]?.content)
    await click('准备对话JSON')
    expect(wrapper.get('a').attributes('download')).toContain('old-record')
    expect(wrapper.get<HTMLButtonElement>('button[type="submit"]').element.disabled).toBe(true)
    await wrapper.get('input').setValue('  旧标题  ')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(writes).toHaveLength(0)
    await click('还原标题')
    expect(wrapper.get<HTMLInputElement>('input').element.value).toBe('旧标题')
    await wrapper.get('input').setValue('新标题')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    expect(
      wrapper
        .findAll('button')
        .find((node) => node.text() === '关闭旧对话详情')
        ?.attributes('disabled'),
    ).toBeDefined()
    await wrapper.setProps({ generation: 2 })
    await click('重试原旧对话改名')
    expect(writes).toHaveLength(2)
    expect(writes[1]).toEqual(writes[0])
    expect(writes[0]).toMatchObject({
      path: '/conversations/legacy/old-record/title',
      body: { title: '新标题' },
      query: { patient_id: 'patient' },
    })
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
    expect(wrapper.get('h4').text()).toBe('新标题')
    expect(wrapper.text()).toContain('没有符合条件的旧版对话。')
    expect(wrapper.get<HTMLInputElement>('input').element.value).toBe('新标题')
    expect(revoke).toHaveBeenCalledWith('blob:legacy-export')
    await click('准备对话JSON')
    expect(wrapper.get('a').attributes('download')).toContain('new-record')
    await wrapper.setProps({ patientId: 'other' })
    await flushPromises()
    expect(wrapper.find('a').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('legacy question')
  } finally {
    wrapper.unmount()
    create.mockRestore()
    revoke.mockRestore()
  }
})
