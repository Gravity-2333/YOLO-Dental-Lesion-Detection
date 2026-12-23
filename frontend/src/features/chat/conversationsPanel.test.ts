import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import { expect, test, vi } from 'vitest'
import ConversationsPanel from './ConversationsPanel.vue'
import type { RequestOptions } from '@/shared/api/client'
import type { ConversationDetail } from './conversationsApi'
import { provideQuestionDrafts } from './questionDrafts'
import { provideTitleDrafts } from './conversationTitleDrafts'

test('CI39 saved conversation search exports its displayed revision and releases it on patient change', async () => {
  const detail: ConversationDetail = {
    conversation_id: 'saved',
    patient_id: 'patient',
    task_id: 'task',
    image_id: 'image',
    model_id: 'model',
    raw_version: 'raw',
    target: { source: 'raw', raw_version: 'raw' },
    title: '复查记录',
    revision: 3,
    stale: true,
    capability: 'version_context',
    lifecycle_state: 'active',
    lifecycle_revision: 0,
    created_at: '2026-10-21T00:00:00Z',
    updated_at: '2026-10-21T01:00:00Z',
    messages: [
      { role: 'user', content: '<script>question</script>' },
      { role: 'assistant', content: '仅供参考' },
    ],
  }
  const { messages, ...summary } = detail
  let revision = detail.revision
  const requests: RequestOptions<unknown>[] = []
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      requests.push(options)
      expect(options.method).toBeUndefined()
      if (path === '/conversations/saved') return options.decode({ ...detail, revision })
      const items = options.query?.patient_id === 'other' ? [] : [{ ...summary, revision }]
      return options.decode({ items, total: items.length, page: 1, page_size: 20 })
    },
  }
  const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:conversation')
  const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  const host = defineComponent({
    props: {
      generation: { type: Number, required: true },
      patientId: { type: String, required: true },
    },
    setup(props) {
      provideQuestionDrafts()
      provideTitleDrafts()
      return () => h(ConversationsPanel, { ...props, client, writable: true })
    },
  })
  const wrapper = mount(host, {
    props: { generation: 1, patientId: 'patient' },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    expect(messages).toHaveLength(2)
    await click('查看对话记录')
    await wrapper.get('input[type="search"]').setValue('  复查  ')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(requests.at(-1)?.query).toMatchObject({
      patient_id: 'patient',
      keyword: '复查',
      page: 1,
    })
    await click('复查记录')
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.text()).toContain('此对话基于旧版本')
    await click('准备对话JSON')
    expect(wrapper.get('a').attributes('download')).toBe('conversation-saved-r3.json')
    const blob = create.mock.calls[0]?.[0]
    expect(blob).toBeInstanceOf(Blob)
    if (!(blob instanceof Blob)) throw new Error('Expected export blob')
    const content = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.onerror = () => reject(reader.error)
      reader.readAsText(blob)
    })
    expect(JSON.parse(content)).toMatchObject({
      ...detail,
      export_format: 'dental-conversation',
      export_version: 1,
    })
    const draft = '尚未发送的提问'
    const editTitle = () => wrapper.get<HTMLInputElement>('article input[maxlength="80"]')
    await editTitle().setValue('未保存的新标题')
    await wrapper.get('textarea').setValue(draft)
    await click('刷新对话记录')
    expect(wrapper.get('textarea').element.value).toBe(draft)
    expect(wrapper.get('a').attributes('href')).toBe('blob:conversation')
    expect(revoke).not.toHaveBeenCalled()
    revision++
    await click('刷新对话记录')
    expect(wrapper.get('textarea').element.value).toBe(draft)
    expect(wrapper.find('a').exists()).toBe(false)
    await click('准备对话JSON')
    expect(wrapper.get('a').attributes('download')).toBe('conversation-saved-r4.json')
    await wrapper.setProps({ generation: 2 })
    await flushPromises()
    expect(wrapper.get('article h3').text()).toBe('复查记录')
    expect(wrapper.find('a').exists()).toBe(false)
    expect(wrapper.get('textarea').element.value).toBe(draft)
    await click('关闭对话详情')
    expect(wrapper.get('.record-list').text()).toContain('标题未保存')
    await click('复查记录')
    expect(editTitle().element.value).toBe('未保存的新标题')
    expect(wrapper.get('textarea').element.value).toBe(draft)
    await click('还原标题')
    expect(editTitle().element.value).toBe('复查记录')
    expect(wrapper.get('.record-list').text()).not.toContain('标题未保存')
    await click('准备对话JSON')
    await wrapper.setProps({ patientId: 'other' })
    await flushPromises()
    expect(revoke).toHaveBeenCalledWith('blob:conversation')
    expect(wrapper.find('a').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('question')
  } finally {
    wrapper.unmount()
    vi.restoreAllMocks()
  }
})
