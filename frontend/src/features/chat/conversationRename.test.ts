import { flushPromises, mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import ConversationRename from './ConversationRename.vue'
import type { ConversationDetail } from './conversationsApi'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'

test('CI40 uncertain title retry keeps original revision and reads back a newer result', async () => {
  const detail: ConversationDetail = {
    conversation_id: 'chat',
    patient_id: 'patient',
    task_id: 'task',
    image_id: 'image',
    model_id: 'model',
    target: { source: 'raw', raw_version: 'raw' },
    raw_version: 'raw',
    title: '原题',
    revision: 0,
    stale: false,
    capability: 'version_context',
    lifecycle_state: 'active',
    lifecycle_revision: 0,
    created_at: '2026-10-22T00:00:00Z',
    updated_at: '2026-10-22T00:00:00Z',
    messages: [],
  }
  const writes: { body: unknown; key?: string }[] = []
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      if (path === '/conversations/chat/title') {
        expect(options.protection).toBe('lease')
        writes.push({ body: structuredClone(options.body), key: options.idempotencyKey })
        if (writes.length === 1) throw new ApiFailure('network', 'connection_unconfirmed')
        return options.decode({ ...detail, title: '第一次修改', revision: 1 })
      }
      expect(path).toBe('/conversations/chat')
      return options.decode({ ...detail, title: '服务器较新标题', revision: 3 })
    },
  }
  const wrapper = mount(ConversationRename, {
    props: { client, detail, writable: true, generation: 1 },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await wrapper.get('input').setValue('第一次修改')
    await wrapper.setProps({ detail: { ...detail, stale: true } })
    expect(wrapper.get<HTMLInputElement>('input').element.value).toBe('第一次修改')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    await wrapper.setProps({ detail: { ...detail, title: '较新标题', revision: 2 }, generation: 2 })
    await click('重试原改名请求')
    expect(writes).toHaveLength(2)
    expect(writes[1]).toEqual(writes[0])
    expect(writes[0]?.body).toEqual({ expected_revision: 0, title: '第一次修改' })
    expect(wrapper.emitted('changed')).toBeUndefined()
    await click('读取当前对话')
    expect(wrapper.emitted('changed')?.at(-1)?.[0]).toMatchObject({
      title: '服务器较新标题',
      revision: 3,
    })
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
    await wrapper.setProps({ detail: { ...detail, title: '服务器较新标题', revision: 3 } })
    expect(wrapper.get<HTMLInputElement>('input').element.value).toBe('第一次修改')
    expect(wrapper.text()).not.toContain('读取当前对话')
    expect(wrapper.get<HTMLButtonElement>('button[type="submit"]').element.disabled).toBe(true)
    await wrapper.get('form').trigger('submit')
    await click('保留我的标题')
    expect(writes).toHaveLength(2)
    expect(wrapper.get<HTMLButtonElement>('button[type="submit"]').element.disabled).toBe(false)
    await wrapper.setProps({ detail: { ...detail, title: '再次更新的标题', revision: 4 } })
    await click('使用已保存标题')
    expect(wrapper.get<HTMLInputElement>('input').element.value).toBe('再次更新的标题')
    expect(writes).toHaveLength(2)
    expect(wrapper.get<HTMLButtonElement>('button[type="submit"]').element.disabled).toBe(false)
  } finally {
    wrapper.unmount()
  }
})
