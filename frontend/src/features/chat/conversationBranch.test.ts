import { flushPromises, mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import type { ConversationDetail } from './conversationsApi'
import ConversationBranch from './ConversationBranch.vue'

test('CI44 branch retry preserves the source revision and selected message', async () => {
  const stamp = '2026-10-24T00:00:00Z'
  const detail: ConversationDetail = {
    conversation_id: 'source',
    patient_id: 'patient',
    task_id: 'task',
    image_id: 'image',
    model_id: 'model',
    target: { source: 'raw', raw_version: 'raw' },
    raw_version: 'raw',
    title: '原对话',
    revision: 4,
    stale: true,
    capability: 'version_context',
    lifecycle_state: 'active',
    lifecycle_revision: 0,
    created_at: stamp,
    updated_at: stamp,
    messages: [
      { role: 'user', content: '提问' },
      { role: 'assistant', content: '回复' },
    ],
  }
  const writes: { body: unknown; key?: string }[] = []
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      expect(path).toBe('/conversations/source/branches')
      expect(options.protection).toBe('lease')
      writes.push({ body: structuredClone(options.body), key: options.idempotencyKey })
      if (writes.length === 1) throw new ApiFailure('network', 'connection_unconfirmed')
      return options.decode({
        ...detail,
        conversation_id: 'new-branch',
        revision: 0,
        branch_origin: { conversation_id: 'source', revision: 4, message_index: 1 },
      })
    },
  }
  const wrapper = mount(ConversationBranch, {
    props: { client, detail, writable: true, generation: 1 },
  })
  try {
    await wrapper.get('select').setValue(1)
    await wrapper.setProps({ detail: { ...detail, title: '刷新后的标题' } })
    expect(wrapper.get('select').element.value).toBe('1')
    await wrapper.setProps({
      detail: {
        ...detail,
        messages: [{ role: 'user', content: '被改过的提问' }, ...detail.messages.slice(1)],
      },
    })
    expect(wrapper.get('select').element.value).toBe('-1')
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    await wrapper.setProps({ detail })
    await wrapper.get('select').setValue(1)
    await wrapper.setProps({
      detail: {
        ...detail,
        messages: [...detail.messages, { role: 'user', content: '之后的新提问' }],
      },
    })
    expect(wrapper.get('select').element.value).toBe('1')
    await wrapper.findAll('button')[0]?.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('尚未确认')
    expect(wrapper.emitted('lock')).toContainEqual([true])
    await wrapper.setProps({ generation: 2, detail: { ...detail, revision: 5 } })
    const retry = wrapper.findAll('button').find((button) => button.text() === '重试原分支请求')
    expect(retry).toBeDefined()
    await retry?.trigger('click')
    await flushPromises()
    expect(writes).toHaveLength(2)
    expect(writes[1]).toEqual(writes[0])
    expect(writes[0]?.body).toEqual({ expected_revision: 4, message_index: 1 })
    const changed = wrapper.emitted<[ConversationDetail]>('changed')?.at(-1)?.[0]
    expect(changed?.conversation_id).toBe('new-branch')
    expect(changed?.branch_origin?.revision).toBe(4)
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
  } finally {
    wrapper.unmount()
  }
})
