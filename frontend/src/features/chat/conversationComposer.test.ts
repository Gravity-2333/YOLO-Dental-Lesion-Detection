import { flushPromises, mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import type { ConversationDetail } from './conversationsApi'
import ConversationComposer from './ConversationComposer.vue'

test('CI43 uncertain chat send keeps original request and reads the completed reply', async () => {
  const stamp = '2026-10-24T00:00:00Z'
  const detail: ConversationDetail = {
    conversation_id: 'chat',
    patient_id: 'patient',
    task_id: 'task',
    image_id: 'image',
    model_id: 'model',
    target: { source: 'raw', raw_version: 'raw' },
    raw_version: 'raw',
    title: '旧对话',
    revision: 0,
    stale: true,
    capability: 'version_context',
    lifecycle_state: 'active',
    lifecycle_revision: 0,
    created_at: stamp,
    updated_at: stamp,
    messages: [],
    generation: null,
  }
  const writes: { body: unknown; key?: string }[] = []
  const job = {
    generation_id: 'job',
    accepted_revision: 1,
    created_at: stamp,
    updated_at: stamp,
    error_code: '',
  }
  const failed: ConversationDetail = {
    ...detail,
    revision: 7,
    generation: {
      ...job,
      generation_id: 'failed-job',
      accepted_revision: 7,
      status: 'failed',
      error_code: 'ai_failed',
    },
    messages: [{ role: 'user', content: '上次生成失败的提问' }],
  }
  const regenerated: ConversationDetail = {
    ...failed,
    revision: 9,
    generation: {
      ...job,
      generation_id: 'new-job',
      accepted_revision: 8,
      status: 'succeeded',
      error_code: '',
    },
    messages: [...failed.messages, { role: 'assistant', content: '重新生成的回复' }],
  }
  const rewrites: { body: unknown; key?: string }[] = []
  let rewritten = false
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      if (path.endsWith('/messages')) {
        expect(options.protection).toBe('lease')
        writes.push({ body: structuredClone(options.body), key: options.idempotencyKey })
        if (writes.length === 4 || writes.length === 6)
          throw new ApiFailure('network', 'connection_unconfirmed')
        if (writes.length === 5) throw new ApiFailure('http', 'revision_conflict', 409)
        if (writes.length === 7)
          return options.decode({
            conversation_id: 'chat',
            revision: 9,
            generation: regenerated.generation,
          })
        if (writes.length === 1) throw new ApiFailure('network', 'connection_unconfirmed')
        return options.decode({
          conversation_id: 'chat',
          revision: rewritten ? 6 : 2,
          generation: { ...job, accepted_revision: rewritten ? 5 : 1, status: 'succeeded' },
        })
      }
      if (path.endsWith('/rewrite')) {
        rewrites.push({ body: structuredClone(options.body), key: options.idempotencyKey })
        if (rewrites.length === 1) throw new ApiFailure('network', 'connection_unconfirmed')
        rewritten = true
        return options.decode({
          conversation_id: 'chat',
          revision: 4,
          generation: {
            ...job,
            generation_id: 'edit-job',
            accepted_revision: 3,
            status: 'succeeded',
          },
        })
      }
      if (path.endsWith('/message-history/2')) {
        return options.decode({
          conversation_id: 'chat',
          revision: 2,
          reason: 'edit',
          message_index: 0,
          archived_at: stamp,
          message_count: 2,
          messages: [
            { role: 'user', content: '解释旧结果' },
            {
              role: 'assistant',
              content: '固定版本回复',
              metadata: {
                followups: ['还需补充什么？'],
                followup_action: 'fill',
                automation_warnings: [],
              },
            },
          ],
        })
      }
      if (writes.length >= 5) return options.decode(writes.length === 7 ? regenerated : failed)
      if (rewritten && writes.length >= 3)
        return options.decode({
          ...detail,
          revision: 6,
          generation: {
            ...job,
            generation_id: 'followup-job',
            accepted_revision: 5,
            status: 'succeeded',
          },
          messages: [
            { role: 'user', content: '编辑后的问题' },
            { role: 'assistant', content: '新回复' },
            { role: 'user', content: '直接追问' },
            { role: 'assistant', content: '追问回复' },
          ],
        })
      if (rewritten)
        return options.decode({
          ...detail,
          revision: 4,
          generation: {
            ...job,
            generation_id: 'edit-job',
            accepted_revision: 3,
            status: 'succeeded',
          },
          messages: [
            { role: 'user', content: '编辑后的问题' },
            {
              role: 'assistant',
              content: '新回复',
              metadata: {
                followups: ['直接追问'],
                followup_action: 'send',
                automation_warnings: ['title_failed'],
              },
            },
          ],
          message_history: [
            { revision: 2, reason: 'edit', message_index: 0, archived_at: stamp, message_count: 2 },
          ],
        })
      expect(path).toBe('/conversations/chat')
      return options.decode({
        ...detail,
        revision: 2,
        generation: { ...job, status: 'succeeded' },
        messages: [
          { role: 'user', content: '解释旧结果' },
          {
            role: 'assistant',
            content: '固定版本回复',
            metadata: {
              followups: ['还需补充什么？'],
              followup_action: 'fill',
              automation_warnings: [],
            },
          },
        ],
      })
    },
  }
  const wrapper = mount(ConversationComposer, {
    props: { client, detail, writable: true, generation: 1 },
  })
  try {
    await wrapper.get('textarea').setValue('解释旧结果')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(writes).toHaveLength(1)
    expect(wrapper.text()).toContain('发送结果未知')
    expect(wrapper.emitted('lock')).toContainEqual([true])
    await wrapper.setProps({ generation: 2 })
    const retry = wrapper.findAll('button').find((button) => button.text() === '重试原发送请求')
    expect(retry).toBeDefined()
    await retry?.trigger('click')
    await flushPromises()
    expect(writes).toHaveLength(2)
    expect(writes[1]).toEqual(writes[0])
    expect(writes[0]?.body).toEqual({
      expected_revision: 0,
      message: '解释旧结果',
      retry_generation_id: null,
    })
    const changed = wrapper.emitted<[ConversationDetail]>('changed')?.at(-1)?.[0]
    expect(changed?.revision).toBe(2)
    expect(changed?.messages.at(-1)?.content).toBe('固定版本回复')
    expect(wrapper.get('form textarea').element).toHaveProperty('value', '')
    expect(changed?.target).toEqual(detail.target)
    expect(changed?.stale).toBe(true)
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
    if (!changed) throw new Error('Missing completed conversation')
    await wrapper.setProps({ detail: changed })
    await wrapper.get('[aria-label="推荐追问"] button').trigger('click')
    expect(wrapper.get('form textarea').element).toHaveProperty('value', '还需补充什么？')
    expect(writes).toHaveLength(2)
    await wrapper.get('form textarea').setValue('另外写好的问题')
    await wrapper.get('[aria-label="推荐追问"] button').trigger('click')
    expect(wrapper.get('form textarea').element).toHaveProperty('value', '另外写好的问题')
    const replaceGroup = () => wrapper.get('[aria-label="替换未发送的提问"]')
    await replaceGroup().get('button').trigger('click')
    expect(wrapper.get('form textarea').element).toHaveProperty('value', '另外写好的问题')
    await wrapper.get('[aria-label="推荐追问"] button').trigger('click')
    await replaceGroup().get('button:last-child').trigger('click')
    expect(wrapper.get('form textarea').element).toHaveProperty('value', '还需补充什么？')
    expect(writes).toHaveLength(2)
    const editor = wrapper.get('[aria-label="编辑提问与重新生成"]')
    await editor.get('textarea').setValue('编辑后的问题')
    await wrapper.setProps({ detail: { ...changed, title: '刷新后的标题' } })
    expect(editor.get('textarea').element).toHaveProperty('value', '编辑后的问题')
    const editButton = editor.findAll('button').find((button) => button.text() === '保存编辑并生成')
    expect(editButton?.attributes('disabled')).toBeDefined()
    await editor.get('input[type="checkbox"]').setValue(true)
    await editButton?.trigger('click')
    await flushPromises()
    expect(editor.text()).toContain('暂时无法确认是否已开始生成')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    await wrapper.setProps({ generation: 3 })
    await editor
      .findAll('button')
      .find((button) => button.text() === '重试原编辑或生成请求')
      ?.trigger('click')
    await flushPromises()
    expect(rewrites).toHaveLength(2)
    expect(rewrites[1]).toEqual(rewrites[0])
    expect(rewrites[0]?.body).toEqual({
      expected_revision: 2,
      message_index: 0,
      operation: 'edit',
      message: '编辑后的问题',
    })
    const updated = wrapper.emitted<[ConversationDetail]>('changed')?.at(-1)?.[0]
    if (!updated) throw new Error('Missing rewritten conversation')
    expect(updated.revision).toBe(4)
    await wrapper.setProps({ detail: updated })
    await wrapper
      .findAll('button')
      .find((button) => button.text().includes('编辑前'))
      ?.trigger('click')
    await flushPromises()
    expect(wrapper.get('[aria-label="消息历史修订 2"]').text()).toContain('固定版本回复')
    await wrapper.setProps({ detail: { ...updated, title: '同一对话的新标题' } })
    expect(wrapper.get('[aria-label="消息历史修订 2"]').text()).toContain('固定版本回复')
    expect(wrapper.text()).toContain('AI 标题生成失败')
    expect(wrapper.text()).toContain('点击问题将直接发送给 AI')
    await wrapper.get('form textarea').setValue('直接追问')
    await wrapper.get('[aria-label="推荐追问"] button').trigger('click')
    await flushPromises()
    expect(writes).toHaveLength(3)
    expect(wrapper.get('form textarea').element).toHaveProperty('value', '直接追问')
    expect(writes[2]?.body).toEqual({
      expected_revision: 4,
      message: '直接追问',
      retry_generation_id: null,
    })
    expect(wrapper.emitted<[ConversationDetail]>('changed')?.at(-1)?.[0].revision).toBe(6)
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
    const completed = wrapper.emitted<[ConversationDetail]>('changed')?.at(-1)?.[0]
    if (!completed) throw new Error('Missing followup result')
    await wrapper.setProps({ detail: completed })
    expect(wrapper.find('[aria-label="消息历史修订 2"]').exists()).toBe(false)
    await wrapper.get('form textarea').setValue('继续说明')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === '重试原发送请求')
      ?.trigger('click')
    await flushPromises()
    expect(writes).toHaveLength(5)
    expect(writes[4]).toEqual(writes[3])
    expect(wrapper.get('form textarea').attributes('disabled')).toBeDefined()
    expect(wrapper.get('form textarea').element).toHaveProperty('value', '继续说明')
    expect(wrapper.text()).toContain('会话或服务器状态已变化，请先刷新')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === '刷新对话与生成状态')
      ?.trigger('click')
    await flushPromises()
    expect(wrapper.get('form textarea').attributes('disabled')).toBeUndefined()
    const refreshed = wrapper.emitted<[ConversationDetail]>('changed')?.at(-1)?.[0]
    expect(refreshed?.generation?.status).toBe('failed')
    await wrapper.setProps({ detail: refreshed })
    await wrapper
      .findAll('button')
      .find((button) => button.text() === '重新生成上次失败的提问')
      ?.trigger('click')
    await flushPromises()
    expect(writes[5]?.body).toEqual({
      expected_revision: 7,
      message: '上次生成失败的提问',
      retry_generation_id: 'failed-job',
    })
    await wrapper
      .findAll('button')
      .find((button) => button.text() === '重试原发送请求')
      ?.trigger('click')
    await flushPromises()
    expect(writes[6]).toEqual(writes[5])
    expect(wrapper.emitted<[ConversationDetail]>('changed')?.at(-1)?.[0].revision).toBe(9)
    expect(wrapper.get('form textarea').element).toHaveProperty('value', '继续说明')
  } finally {
    wrapper.unmount()
  }
})
