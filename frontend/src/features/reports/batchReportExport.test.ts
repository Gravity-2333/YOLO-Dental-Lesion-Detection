import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h, shallowRef } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { expect, test } from 'vitest'
import type { RequestOptions } from '@/shared/api/client'
import type { components } from '@/shared/api/generated/schema'
import { ApiFailure } from '@/shared/api/errors'
import BatchReportExport from './BatchReportExport.vue'
import { provideBatchSelections } from './batchSelectionDrafts'

test('CI41 batch draft consent and uncertain retry preserve every version across authority change', async () => {
  const writes: { body: unknown; key: string | undefined }[] = []
  const generation = shallowRef(1)
  let firstRevision: string | null = null
  let secondRevision: string | null = null
  let failRead = false
  let delayedRead: ((signal: AbortSignal) => Promise<void>) | undefined
  const task: components['schemas']['TaskDetail'] = {
    task_id: 'task',
    patient_id: 'patient',
    status: 'succeeded',
    cancel_requested: false,
    created_at: '2026-10-22T00:00:00Z',
    items: [
      {
        ordinal: 0,
        upload_id: 'upload',
        image_id: 'image',
        status: 'succeeded',
        persistence_status: 'saved',
        error_code: '',
        result_refs: {
          models: [
            { model_id: 'first', raw_version: 'raw1' },
            { model_id: 'second', raw_version: 'raw2' },
          ],
        },
      },
    ],
  }
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      if (path === '/reports/batch') {
        expect(options.protection).toBe('lease')
        writes.push({ body: structuredClone(options.body), key: options.idempotencyKey })
        if (writes.length === 1) throw new ApiFailure('network', 'connection_unconfirmed')
        return options.decode({ report_id: 'report', status: 'queued' })
      }
      expect(path).toBe('/reports/report')
      return options.decode({
        report_id: 'report',
        patient_id: 'patient',
        task_id: 'task',
        format: 'docx',
        status: 'succeeded',
        capability: 'batch_version_bound',
        stale: true,
        created_at: '2026-10-22T00:00:00Z',
        batch_outcomes: task.items,
        batch_results: [
          {
            image_id: 'image',
            model_id: 'first',
            raw_version: 'raw1',
            target: { source: 'reviewed', revision_id: 'formal1' },
            stale: false,
          },
          {
            image_id: 'image',
            model_id: 'second',
            raw_version: 'raw2',
            target: { source: 'raw', raw_version: 'raw2' },
            advice_id: 'raw-advice',
            stale: true,
          },
        ],
      })
    },
  }
  const Harness = defineComponent({
    setup: () => () =>
      h(
        BatchReportExport,
        {
          client,
          task,
          position: { task: 'task', ordinal: 0, model: 'second', page: 2 },
          writable: true,
          disabled: false,
          generation: generation.value,
          loadOptions: async (_task, signal, progress) => {
            if (failRead) throw new ApiFailure('http', 'internal_error', 503)
            if (delayedRead) {
              progress(1)
              await delayedRead(signal)
              progress(2)
              return []
            }
            return [
              {
                imageId: 'image',
                modelId: 'first',
                rawVersion: 'raw1',
                ordinal: 0,
                formalRevision: firstRevision,
                hasDraft: true,
              },
              {
                imageId: 'image',
                modelId: 'second',
                rawVersion: 'raw2',
                ordinal: 0,
                formalRevision: secondRevision,
                hasDraft: false,
              },
            ]
          },
        },
        {
          advice: ({ select }: { select: (id: string) => void }) =>
            h(
              'button',
              { class: 'select-advice', onClick: () => select('raw-advice') },
              '选用建议',
            ),
        },
      ),
  })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/batch', component: Harness },
      { path: '/other', component: { template: '<p>Other</p>' } },
      { path: '/review', component: { template: '<p>Review</p>' } },
      { path: '/cases', component: { template: '<p>Reports</p>' } },
    ],
  })
  await router.push('/batch')
  await router.isReady()
  const root = mount(
    {
      setup() {
        provideBatchSelections()
        return () => h(RouterView)
      },
    },
    { global: { plugins: [router] } },
  )
  let wrapper = root.findComponent(BatchReportExport)
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await click('读取可导出版本')
    await click('生成批量报告')
    expect(writes).toHaveLength(0)
    const row = (index: number) => wrapper.findAll('.batch-result')[index]!
    const included = (index: number) => row(index).get<HTMLInputElement>('input')
    const format = () => wrapper.get<HTMLSelectElement>('[aria-labelledby="batch-format-label"]')
    const reviewAndReturn = async () => {
      await row(0).get('a[href^="/review"]').trigger('click')
      await flushPromises()
      expect(router.currentRoute.value.path).toBe('/review')
      expect(router.options.history.state.workbenchPosition).toEqual({
        task: 'task',
        ordinal: 0,
        model: 'second',
        page: 2,
        returnToBatch: true,
      })
      router.back()
      await flushPromises()
      wrapper = root.findComponent(BatchReportExport)
      expect(wrapper.find('.batch-result').exists()).toBe(false)
      expect(wrapper.get('#batch-resume').text()).toContain('ZIP')
    }
    await included(1).setValue(false)
    await format().setValue('zip')
    await row(0).get('.select-advice').trigger('click')
    await wrapper.get('.batch-consent input').setValue(true)
    await reviewAndReturn()
    failRead = true
    await click('重新读取版本与草稿')
    expect(wrapper.get('[role="alert"]').text()).toContain('已保留上次选择')
    expect(wrapper.find('.batch-result').exists()).toBe(false)
    failRead = false
    await click('重新读取版本与草稿')
    expect(format().element.value).toBe('zip')
    expect(included(0).element.checked).toBe(true)
    expect(included(1).element.checked).toBe(false)
    expect(row(0).text()).toContain('未选择建议')
    expect(wrapper.get<HTMLInputElement>('.batch-consent input').element.checked).toBe(false)
    await click('生成批量报告')
    expect(writes).toHaveLength(0)
    await included(1).setValue(true)
    await reviewAndReturn()
    firstRevision = 'formal1'
    await click('重新读取版本与草稿')
    expect(included(0).element.checked).toBe(false)
    expect(included(1).element.checked).toBe(true)
    expect(row(0).text()).toContain('版本已更新')
    await click('重新读取版本与草稿')
    expect(included(0).element.checked).toBe(false)
    expect(row(0).text()).toContain('版本已更新')
    await included(0).setValue(true)
    expect(row(0).get<HTMLSelectElement>('select').element.value).toBe('true')
    expect(wrapper.text()).not.toContain('部分已选版本已变更')
    await format().setValue('docx')
    await row(1).get('.select-advice').trigger('click')
    await click('重新读取版本与草稿')
    expect(row(1).text()).toContain('包含所选同版本建议')
    expect(row(1).get('.advice-id').text()).toBe('raw-advice')
    await click('移除所选建议')
    expect(row(1).text()).toContain('未选择建议')
    expect(included(1).element.checked).toBe(true)
    expect(row(1).get<HTMLSelectElement>('select').element.value).toBe('false')
    expect(writes).toHaveLength(0)
    await row(1).get('.select-advice').trigger('click')
    secondRevision = 'first-review-of-second-model'
    await click('重新读取版本与草稿')
    expect(row(1).text()).toContain('未选择建议')
    expect(row(1).get<HTMLSelectElement>('select').element.value).toBe('false')
    expect(included(1).element.checked).toBe(true)
    await included(1).setValue(false)
    await row(0).get('select').setValue('false')
    await click('重新读取版本与草稿')
    expect(included(1).element.checked).toBe(false)
    expect(row(0).get<HTMLSelectElement>('select').element.value).toBe('false')
    await row(0).get('.select-advice').trigger('click')
    generation.value++
    await flushPromises()
    expect(wrapper.text()).toContain('已保留导出范围和格式')
    expect(included(1).element.checked).toBe(false)
    expect(row(0).text()).toContain('未选择建议')
    await click('生成批量报告')
    expect(writes).toHaveLength(0)
    let finishRead: () => void = () => {
      throw new Error('No pending version read')
    }
    let aborted = false
    delayedRead = (signal) =>
      new Promise<void>((resolve) => {
        signal.addEventListener('abort', () => (aborted = true), { once: true })
        finishRead = resolve
      })
    await click('重新读取版本与草稿')
    expect(wrapper.text()).toMatch(/1\s*\/\s*2 份结果/)
    await click('取消读取')
    expect(aborted).toBe(true)
    expect(wrapper.text()).toContain('已取消读取')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
    await click('生成批量报告')
    expect(writes).toHaveLength(0)
    delayedRead = undefined
    await click('重新读取版本与草稿')
    finishRead()
    await flushPromises()
    expect(included(1).element.checked).toBe(false)
    expect(row(0).get<HTMLSelectElement>('select').element.value).toBe('false')
    failRead = true
    await click('重新读取版本与草稿')
    expect(wrapper.text()).toContain('已保留上次选择')
    await click('生成批量报告')
    expect(writes).toHaveLength(0)
    expect(included(1).element.checked).toBe(false)
    failRead = false
    await click('重新读取版本与草稿')
    await row(0).get('select').setValue('true')
    firstRevision = 'formal2'
    await click('重新读取版本与草稿')
    expect(included(0).element.checked).toBe(false)
    expect(wrapper.text()).toContain('部分已选版本已变更')
    firstRevision = 'formal1'
    await click('重新读取版本与草稿')
    await click('全选')
    await click('清空选择')
    expect(included(0).element.checked).toBe(false)
    expect(included(1).element.checked).toBe(false)
    expect(wrapper.get('#batch-export-scope').text()).toContain('请先勾选')
    await click('全选')
    expect(wrapper.get('#batch-export-scope').text()).toBe('将导出第 1 张影像的 2 份模型结果。')
    await row(1).get('.select-advice').trigger('click')
    const consent = wrapper.findAll('input[type="checkbox"]').at(-1)
    await consent?.setValue(true)
    await click('生成批量报告')
    expect(writes).toHaveLength(1)
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    await router.push('/other')
    expect(router.currentRoute.value.path).toBe('/batch')
    generation.value++
    await flushPromises()
    await click('重试原批量请求')
    expect(writes).toHaveLength(2)
    expect(writes[1]).toEqual(writes[0])
    expect(writes[0]?.body).toEqual({
      task_id: 'task',
      format: 'docx',
      selections: [
        {
          image_id: 'image',
          model_id: 'first',
          target: { source: 'reviewed', revision_id: 'formal1' },
        },
        {
          image_id: 'image',
          model_id: 'second',
          target: { source: 'raw', raw_version: 'raw2' },
          advice_id: 'raw-advice',
        },
      ],
    })
    expect(wrapper.text()).toContain('报告已生成，可下载')
    expect(wrapper.text()).toContain('第 1 张影像 image')
    expect(wrapper.text()).toContain('本次导出与当前结果有版本差异')
    const items = wrapper.findAll('.job-status details li')
    expect(items[0]!.text()).not.toContain('已有版本差异')
    expect(items[1]!.text()).toContain('已有版本差异')
    expect(items[1]!.text()).toContain('建议编号 raw-advice')
    expect(wrapper.get('a[href="/cases?report=report"]').text()).toBe('查看这份报告记录')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
    firstRevision = 'formal3'
    await click('沿用选择，准备另一份')
    expect(included(0).element.checked).toBe(false)
    expect(included(1).element.checked).toBe(true)
    expect(wrapper.text()).toContain('部分已选版本已变更')
    expect(writes).toHaveLength(2)
    await router.push('/other')
    expect(router.currentRoute.value.path).toBe('/other')
  } finally {
    root.unmount()
  }
})
