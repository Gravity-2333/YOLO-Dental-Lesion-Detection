import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, ref } from 'vue'
import { expect, test, vi } from 'vitest'
import ConversationRecordDetails from './ConversationRecordDetails.vue'
import ConversationLifecycleActions from './ConversationLifecycleActions.vue'
import LegacyConversationsPanel from './LegacyConversationsPanel.vue'
import type { ConversationDetail, LegacyConversationDetail } from './conversationsApi'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'

test('CI46 versioned recycle retry preserves the request and fences editing until explicit restore', async () => {
  const original: ConversationDetail = {
    conversation_id: 'chat',
    patient_id: 'patient',
    task_id: 'task',
    image_id: 'image',
    model_id: 'model',
    target: { source: 'raw', raw_version: 'raw' },
    raw_version: 'raw',
    title: '对话',
    revision: 1,
    stale: false,
    capability: 'version_context',
    created_at: '2026-10-24T00:00:00Z',
    updated_at: '2026-10-24T00:00:00Z',
    messages: [{ role: 'user', content: 'saved question' }],
    lifecycle_state: 'active',
    lifecycle_revision: 0,
  }
  const displayed = ref(original)
  const writes: { path: string; body: unknown; key?: string }[] = []
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      if (path === '/conversations/chat') return options.decode(displayed.value)
      expect(path).toBe('/conversations/chat/lifecycle')
      expect(options.protection).toBe('lease')
      writes.push({ path, body: structuredClone(options.body), key: options.idempotencyKey })
      if (writes.length === 1) throw new ApiFailure('network', 'connection_unconfirmed')
      return options.decode({
        ...original,
        revision: writes.length,
        lifecycle_revision: writes.length - 1,
        lifecycle_state: writes.length === 2 ? 'trashed' : 'active',
      })
    },
  }
  const host = defineComponent({
    components: { ConversationRecordDetails },
    props: { generation: { type: Number, default: 1 } },
    setup: () => ({ displayed, client }),
    template:
      '<ConversationRecordDetails :client="client" :detail="displayed" :writable="true" :generation="generation" @changed="displayed = $event" />',
  })
  const wrapper = mount(host)
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    expect(wrapper.findComponent(ConversationLifecycleActions).props('writable')).toBe(true)
    await wrapper
      .findComponent(ConversationLifecycleActions)
      .get('input[type=checkbox]')
      .setValue(true)
    expect(
      wrapper
        .findAll('button')
        .find((node) => node.text() === '移入对话回收站')
        ?.attributes('disabled'),
    ).toBeUndefined()
    await click('移入对话回收站')
    expect(wrapper.findComponent(ConversationRecordDetails).emitted('lock')?.at(-1)).toEqual([true])
    await wrapper.setProps({ generation: 2 })
    await click('重试原回收或恢复请求')
    expect(writes[1]).toEqual(writes[0])
    expect(writes[0]?.body).toEqual({
      expected_revision: 1,
      expected_lifecycle_revision: 0,
      trashed: true,
    })
    expect(displayed.value.lifecycle_state).toBe('trashed')
    expect(wrapper.text()).toContain('仅供阅读和导出')
    expect(
      wrapper
        .findAll('button')
        .find((node) => node.text() === '另开同版本空白对话')
        ?.attributes('disabled'),
    ).toBeDefined()
    expect(wrapper.get('input[maxlength="80"]').attributes('disabled')).toBeDefined()
    await wrapper
      .findComponent(ConversationLifecycleActions)
      .get('input[type=checkbox]')
      .setValue(true)
    await click('恢复对话')
    expect(writes).toHaveLength(3)
    expect(writes[2]?.body).toEqual({
      expected_revision: 2,
      expected_lifecycle_revision: 1,
      trashed: false,
    })
    expect(displayed.value.lifecycle_state).toBe('active')
    expect(displayed.value.messages).toEqual(original.messages)
    // The session changed during the uncertain write. Title editing still
    // requires its explicit authenticated readback before a fresh command.
    await click('读取当前对话')
    expect(wrapper.get('input[maxlength="80"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.findComponent(ConversationRecordDetails).emitted('lock')?.at(-1)).toEqual([
      false,
    ])
  } finally {
    wrapper.unmount()
  }
})

test('CI47 legacy recycle retry adopts new keys and restores the readable exported record', async () => {
  const original: LegacyConversationDetail = {
    record_key: 'old',
    patient_id: 'patient',
    title: '旧对话',
    created_at_text: '2026-10-24',
    updated_at_text: '2026-10-24',
    capability: 'legacy_unbound',
    lifecycle_state: 'active',
    lifecycle_revision: 0,
    messages: [{ role: 'user', content: 'old message' }],
  }
  const recycled = {
    ...original,
    record_key: 'trash',
    lifecycle_state: 'trashed' as const,
    lifecycle_revision: 1,
  }
  const restored = {
    ...original,
    record_key: 'restored',
    lifecycle_state: 'active' as const,
    lifecycle_revision: 2,
  }
  const writes: { path: string; body: unknown; key?: string; query: unknown }[] = []
  let current = original
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      if (options.method === 'POST') {
        writes.push({
          path,
          body: structuredClone(options.body),
          key: options.idempotencyKey,
          query: options.query,
        })
        if (writes.length === 1) throw new ApiFailure('network', 'connection_unconfirmed')
        current = writes.length === 2 ? recycled : restored
        return options.decode({
          source_record_key: writes.length === 2 ? 'old' : 'trash',
          conversation: current,
        })
      }
      if (path === '/conversations/legacy/old') return options.decode(original)
      expect(path).toBe('/conversations/legacy')
      const { messages: unused, ...summary } = current
      expect(unused).toHaveLength(1)
      const items = current.lifecycle_state === 'trashed' ? [] : [summary]
      return options.decode({ items, total: items.length, page: 1, page_size: 20 })
    },
  }
  const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:recycled-chat')
  const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  const wrapper = mount(LegacyConversationsPanel, {
    props: { client, patientId: 'patient', keyword: '', generation: 1, writable: true },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await click('查看旧版对话')
    await click('旧对话')
    await wrapper
      .findComponent(ConversationLifecycleActions)
      .get('input[type=checkbox]')
      .setValue(true)
    await click('移入对话回收站')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    await wrapper.setProps({ generation: 2 })
    await click('重试原回收或恢复请求')
    expect(writes[1]).toEqual(writes[0])
    expect(writes[0]).toMatchObject({
      path: '/conversations/legacy/old/lifecycle',
      body: { expected_lifecycle_revision: 0, trashed: true },
      query: { patient_id: 'patient' },
    })
    expect(wrapper.get('input[maxlength="80"]').attributes('disabled')).toBeDefined()
    await click('准备对话JSON')
    expect(wrapper.get('a').attributes('download')).toContain('trash')
    await wrapper
      .findComponent(ConversationLifecycleActions)
      .get('input[type=checkbox]')
      .setValue(true)
    await click('恢复对话')
    expect(writes[2]).toMatchObject({
      path: '/conversations/legacy/trash/lifecycle',
      body: { expected_lifecycle_revision: 1, trashed: false },
    })
    expect(wrapper.get('input[maxlength="80"]').attributes('disabled')).toBeUndefined()
    expect(revoke).toHaveBeenCalledWith('blob:recycled-chat')
    await click('准备对话JSON')
    expect(wrapper.get('a').attributes('download')).toContain('restored')
    expect(wrapper.text()).toContain('old message')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
  } finally {
    wrapper.unmount()
    create.mockRestore()
    revoke.mockRestore()
  }
})
