import { flushPromises, mount } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import ReportsPanel from './ReportsPanel.vue'
import { createApiClient } from '@/shared/api/client'
import type { ReportDetail } from './reportsApi'

test('CI33 report pagination rejects late downloads and releases legacy file links', async () => {
  const report: ReportDetail = {
    report_id: 'first',
    patient_id: 'patient',
    task_id: 'task',
    image_id: 'image',
    model_id: 'model',
    target: { source: 'reviewed', revision_id: 'revision' },
    advice_id: 'first-advice',
    format: 'zip',
    status: 'succeeded',
    error_code: '',
    capability: 'version_bound',
    stale: true,
    created_at: '2026-10-19T01:00:00Z',
  }
  const legacy: ReportDetail = {
    ...report,
    report_id: 'legacy',
    capability: 'legacy_unbound',
    advice_id: null,
    target: null,
    stale: null,
  }
  const batch: ReportDetail = {
    ...report,
    report_id: 'batch',
    capability: 'batch_version_bound',
    advice_id: null,
    image_id: null,
    model_id: null,
    target: null,
    batch_outcomes: [
      {
        ordinal: 2,
        upload_id: 'upload-two',
        image_id: 'two',
        status: 'succeeded',
        persistence_status: 'saved',
        error_code: '',
      },
    ],
    batch_results: [
      {
        image_id: 'one',
        model_id: 'A',
        target: { source: 'raw', raw_version: 'raw-a' },
        raw_version: 'raw-a',
        stale: false,
      },
      {
        image_id: 'two',
        model_id: 'B',
        target: { source: 'reviewed', revision_id: 'formal-b' },
        raw_version: 'raw-b',
        advice_id: 'reviewed-advice',
        stale: true,
      },
    ],
  }
  let release: (value: Response) => void = () => {
    throw new Error('No pending download')
  }
  const pending = new Promise<Response>((resolve) => {
    release = resolve
  })
  const archive = () =>
    new Response(new Uint8Array([80, 75, 5, 6, ...Array<number>(18).fill(0)]), {
      headers: { 'Content-Type': 'application/zip', 'Content-Length': '22' },
    })
  const requests: string[] = []
  let total = 21
  let firstLegacyDownload = true
  let nextDetailStatus = 200
  let failNextPage = false
  let firstReply = pending
  const client = createApiClient({
    access: () => ({ generation: 1, csrfToken: null, tabId: 'tab', leaseEpoch: null }),
    fetch: async (input, init) => {
      const path = String(input)
      requests.push(path)
      expect(init?.method).toBe('GET')
      expect(init?.credentials).toBe('same-origin')
      if (path === '/api/v1/reports/first/download') return firstReply
      if (path === '/api/v1/reports/batch/download') return archive()
      if (path === '/api/v1/reports/legacy/download') {
        if (firstLegacyDownload) {
          firstLegacyDownload = false
          throw new TypeError('interrupted download')
        }
        return archive()
      }
      if (path === '/api/v1/reports/legacy') {
        const status = nextDetailStatus
        nextDetailStatus = 200
        if (status !== 200)
          return Response.json(
            { code: status === 404 ? 'resource_not_found' : 'internal_error' },
            { status },
          )
        return Response.json(legacy)
      }
      const query = new URL(path, 'http://localhost').searchParams
      const page = Number(query.get('page'))
      if (failNextPage) {
        failNextPage = false
        return Response.json({ code: 'internal_error' }, { status: 503 })
      }
      const count = query.get('trashed') === 'true' ? 0 : total
      return Response.json({
        items: count === 0 ? [] : page === 1 ? [report, batch] : count > 20 ? [legacy] : [],
        page,
        page_size: 20,
        total: count,
      })
    },
  })
  const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:verified-report')
  const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  const wrapper = mount(ReportsPanel, { attachTo: document.body, props: { client, generation: 1 } })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    expect(requests).toHaveLength(0)
    await click('查看报告')
    expect(wrapper.text()).toContain('正式修订：revision')
    expect(wrapper.text()).toContain('结果已有新版本')
    expect(wrapper.get('#report-identity-first details').text()).toContain('建议编号 first-advice')
    const versions = wrapper.get('#report-identity-batch details')
    expect(versions.findAll('li').map((item) => item.text().replace(/\s+/g, ''))).toEqual([
      '模型A影像one原始结果：raw-a',
      '模型B已有版本差异第3张影像two正式修订：formal-b建议编号reviewed-advice',
    ])
    await click('准备下载')
    expect(wrapper.get('li [role="status"]').text()).toContain('正在读取下载文件')
    await click('准备下载')
    expect(requests.filter((path) => path.endsWith('/first/download'))).toHaveLength(1)
    await click('下一页报告')
    expect(wrapper.text()).toContain('旧版报告')
    release(archive())
    await flushPromises()
    expect(create).not.toHaveBeenCalled()
    await click('收起报告')
    await click('查看报告')
    expect(wrapper.text()).toContain('第 2 页 · 共 21 份')
    total = 20
    await click('刷新报告')
    expect(wrapper.text()).toContain('第 1 页 · 共 20 份')
    expect(wrapper.text()).toContain('正式修订：revision')
    await click('查看报告回收站')
    expect(wrapper.text()).toContain('报告回收站：文件保留')
    await wrapper.setProps({ requestedReport: { id: 'legacy' } })
    await flushPromises()
    expect(wrapper.get('#report-identity-legacy').text()).toContain('legacy')
    expect(wrapper.text()).not.toContain('下一页报告')
    expect(wrapper.get('h2').element).toBe(document.activeElement)
    expect(wrapper.text()).not.toContain('报告回收站：文件保留')
    expect(requests).toContain('/api/v1/reports/legacy')
    await click('准备下载')
    expect(wrapper.find('li [role="alert"]').exists()).toBe(true)
    wrapper.get<HTMLButtonElement>('li .report-download button').element.focus()
    await click('重试下载')
    expect(create).toHaveBeenCalledTimes(1)
    expect(wrapper.get('li a').element).toBe(document.activeElement)
    expect(wrapper.get('a').attributes('download')).toBe('legacy.zip')
    expect(wrapper.get('a').attributes('href')).toBe('blob:verified-report')
    nextDetailStatus = 503
    await click('刷新报告')
    expect(wrapper.text()).toContain('当前显示上次读取的记录')
    expect(wrapper.get('a').attributes('href')).toBe('blob:verified-report')
    await click('重试读取报告')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(revoke).not.toHaveBeenCalled()
    nextDetailStatus = 404
    await click('刷新报告')
    expect(wrapper.find('a').exists()).toBe(false)
    expect(revoke).toHaveBeenCalledTimes(1)
    await click('重试读取报告')
    await click('准备下载')
    await click('收起报告')
    expect(revoke).toHaveBeenCalledWith('blob:verified-report')
    expect(wrapper.find('a').exists()).toBe(false)
    await click('查看报告')
    await click('返回全部报告')
    expect(wrapper.emitted('clearRequest')).toBeDefined()
    expect(new URL(requests.at(-1)!, 'http://localhost').searchParams.get('trashed')).toBe('false')
    expect(wrapper.text()).toContain('正式修订：revision')
    total = 21
    await click('刷新报告')
    create.mockReturnValueOnce('blob:batch')
    await wrapper.get('#report-prepare-batch').trigger('click')
    await flushPromises()
    const batchReady = () => wrapper.get('#report-file-batch').attributes('href')
    expect(batchReady()).toBe('blob:batch')
    firstReply = Promise.resolve(Response.json({ code: 'internal_error' }, { status: 503 }))
    await click('准备下载')
    expect(wrapper.get('#report-prepare-first').text()).toBe('重试下载')
    expect(batchReady()).toBe('blob:batch')
    firstReply = new Promise<Response>((resolve) => {
      release = resolve
    })
    await click('重试下载')
    await click('取消准备')
    expect(document.activeElement).toBe(wrapper.get('#report-prepare-first').element)
    release(archive())
    await flushPromises()
    expect(batchReady()).toBe('blob:batch')
    expect(wrapper.find('#report-file-first').exists()).toBe(false)
    failNextPage = true
    await click('下一页报告')
    expect(wrapper.text()).toContain('第 2 页读取失败')
    expect(wrapper.text()).toContain('第 1 页 · 共 21 份')
    expect(document.activeElement?.textContent?.trim()).toBe('重试读取报告')
    expect(batchReady()).toBe('blob:batch')
    expect(revoke).not.toHaveBeenCalledWith('blob:batch')
    await click('重试读取报告')
    expect(requests.at(-1)).toBe(requests.at(-2))
    expect(wrapper.text()).toContain('第 2 页 · 共 21 份')
    expect(wrapper.find('#report-file-batch').exists()).toBe(false)
    expect(revoke).toHaveBeenCalledWith('blob:batch')

    await click('上一页报告')
    create.mockReturnValueOnce('blob:previous-session')
    await wrapper.get('#report-prepare-batch').trigger('click')
    await flushPromises()
    expect(batchReady()).toBe('blob:previous-session')
    firstReply = new Promise<Response>((resolve) => {
      release = resolve
    })
    await click('准备下载')
    expect(wrapper.get('li [role="status"]').text()).toContain('正在读取下载文件')
    const fileCount = create.mock.calls.length
    await wrapper.setProps({ generation: 2 })
    await flushPromises()
    expect(revoke).toHaveBeenCalledWith('blob:previous-session')
    expect(wrapper.find('#report-prepare-first').exists()).toBe(true)
    release(archive())
    await flushPromises()
    expect(create).toHaveBeenCalledTimes(fileCount)
    expect(wrapper.find('li a').exists()).toBe(false)
  } finally {
    wrapper.unmount()
    vi.restoreAllMocks()
  }
})
