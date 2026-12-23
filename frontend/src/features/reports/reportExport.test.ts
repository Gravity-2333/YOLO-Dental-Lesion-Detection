import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import ReportExport from './ReportExport.vue'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'

test('CI34 explicit raw export keeps its original request after a lost acceptance', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:prepared-report')
  const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  let finish: () => void = () => {
    throw new Error('No pending download')
  }
  const pending = new Promise<void>((resolve) => {
    finish = resolve
  })
  let downloads = 0
  let cancelled = false
  let reads = 0
  const writes: { body: unknown; key: string | undefined }[] = []
  const client = {
    async request<T>(path: string, options: RequestOptions<T>) {
      if (path === '/reports') {
        writes.push({ body: structuredClone(options.body), key: options.idempotencyKey })
        expect(options.protection).toBe('lease')
        if (writes.length === 1) throw new ApiFailure('network', 'connection_unconfirmed')
        return options.decode({ report_id: 'report', status: 'queued' })
      }
      if (path === '/reports/report/download') {
        if (++downloads === 1) {
          options.signal?.addEventListener('abort', () => (cancelled = true))
          await pending
        }
        return options.decode(
          new Blob(['report'], {
            type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
          }),
        )
      }
      expect(path).toBe('/reports/report')
      reads++
      return options.decode({
        report_id: 'report',
        patient_id: 'patient',
        task_id: 'task',
        image_id: 'image',
        model_id: 'model',
        target: { source: 'raw', raw_version: 'raw' },
        format: 'docx',
        status: reads === 1 ? 'running' : 'succeeded',
        capability: 'version_bound',
        error_code: '',
        created_at: '2026-10-20T00:00:00Z',
      })
    },
  }
  const wrapper = mount(ReportExport, {
    attachTo: document.body,
    global: { stubs: { RouterLink: RouterLinkStub } },
    props: {
      client,
      source: {
        task_id: 'task',
        image_id: 'image',
        model_id: 'model',
        target: { source: 'raw', raw_version: 'raw' },
      },
      hasDraft: true,
      writable: true,
      disabled: false,
    },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await click('生成报告')
    expect(writes).toHaveLength(0)
    expect(wrapper.text()).toContain('存在未提交复核内容')
    await wrapper.setProps({
      source: { ...wrapper.props('source'), target: { source: 'raw', raw_version: 'raw' } },
    })
    expect(wrapper.text()).toContain('存在未提交复核内容')
    await wrapper.get('select').setValue('zip')
    expect(wrapper.text()).not.toContain('存在未提交复核内容')
    await wrapper.get('select').setValue('docx')
    await click('生成报告')
    await click('取消导出')
    expect(writes).toHaveLength(0)
    await click('生成报告')
    await click('仅导出未经复核的原始结果并保留草稿')
    expect(writes).toHaveLength(1)
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    await wrapper.setProps({
      disabled: true,
      adviceId: 'different-advice',
      source: {
        task_id: 'task',
        image_id: 'image',
        model_id: 'model',
        target: { source: 'reviewed', revision_id: 'new-formal' },
      },
    })
    expect(wrapper.text()).toContain('未经复核的原始结果 raw')
    expect(wrapper.text()).not.toContain('包含已选择的同版本建议')
    await click('重试原报告请求')
    expect(writes).toHaveLength(2)
    expect(writes[1]).toEqual(writes[0])
    expect(writes[0]?.body).toEqual({
      task_id: 'task',
      image_id: 'image',
      model_id: 'model',
      target: { source: 'raw', raw_version: 'raw' },
      format: 'docx',
    })
    expect(wrapper.text()).toContain('报告正在生成')
    expect(wrapper.text()).toContain('本次导出与当前结果有版本差异')
    expect(wrapper.text()).toContain('不包含当前未提交的草稿')
    visibility.mockReturnValue('hidden')
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(3000)
    expect(reads).toBe(1)
    visibility.mockReturnValue('visible')
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(1500)
    await flushPromises()
    expect(wrapper.text()).toContain('报告已生成，可下载')
    expect(wrapper.text()).toContain('下载的文件保留生成时的版本')
    expect(wrapper.text()).not.toContain('different-advice')
    expect(wrapper.text()).not.toContain('离开页面后会继续')
    expect(wrapper.findComponent(RouterLinkStub).props('to')).toEqual({
      path: '/cases',
      query: { report: 'report' },
    })
    await vi.advanceTimersByTimeAsync(3000)
    expect(reads).toBe(2)
    await wrapper.setProps({ disabled: false, hasDraft: false })
    expect(wrapper.text()).not.toContain('不包含当前未提交的草稿')
    await click('准备下载生成文件')
    await click('取消准备')
    expect(cancelled).toBe(true)
    expect(wrapper.text()).toContain('已取消准备')
    expect(document.activeElement?.textContent).toContain('准备下载生成文件')
    await click('准备下载生成文件')
    expect(wrapper.get('a[download]').attributes('href')).toBe('blob:prepared-report')
    finish()
    await flushPromises()
    expect(create).toHaveBeenCalledTimes(1)
    expect(revoke).not.toHaveBeenCalled()
    const current = wrapper.props('source')
    await wrapper.setProps({
      source: { ...current, target: { source: 'raw', raw_version: 'raw' } },
    })
    expect(wrapper.text()).toContain('建议选择已更改')
    expect(wrapper.text()).toContain('本次报告 · 未附建议')
    expect(wrapper.text()).toContain('下次导出的建议编号 different-advice')
    expect(wrapper.get('a[download]').attributes('download')).toBe('report.docx')
    await wrapper.setProps({ adviceId: null })
    expect(wrapper.text()).not.toContain('建议选择已更改')
    await wrapper.setProps({ source: current, generation: 2, adviceId: 'different-advice' })
    expect(revoke).toHaveBeenCalledWith('blob:prepared-report')
    expect(wrapper.find('a[download]').exists()).toBe(false)
    expect(wrapper.text()).toContain('准备下载生成文件')
    expect(downloads).toBe(2)
    wrapper.get<HTMLButtonElement>('.report-reset').element.focus()
    await click('开始新的导出')
    expect(document.activeElement).toBe(wrapper.get('select').element)
    expect(wrapper.text()).toContain('new-form')
    expect(wrapper.text()).toContain('different-advice')
    expect(wrapper.text()).not.toContain('版本差异')
    expect(writes).toHaveLength(2)
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
    expect(wrapper.emitted('submitReview')).toBeUndefined()
  } finally {
    wrapper.unmount()
    create.mockRestore()
    revoke.mockRestore()
    visibility.mockRestore()
    vi.useRealTimers()
  }
})
