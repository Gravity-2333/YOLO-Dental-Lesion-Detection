import { defineComponent, h, ref } from 'vue'
import { createRouter, createMemoryHistory, RouterView } from 'vue-router'
import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import CasesWorkspace from './CasesWorkspace.vue'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'
import type { CaseDetail, CaseSummary } from './casesApi'

test('CI30 case browsing ignores superseded details and releases snapshot images on pagination', async () => {
  const summary = (id: string, legacy = false): CaseSummary => ({
    case_id: id,
    patient_id: `patient-${id}`,
    task_id: legacy ? null : `task-${id}`,
    title: `病例${id}`,
    note: '',
    created_at: '2026-10-19T01:00:00Z',
    capability: legacy ? 'summary_only' : 'snapshot',
    time_basis: legacy ? 'imported' : 'saved',
    legacy_case_number: legacy ? 'SERIES-001' : null,
    legacy_saved_at: legacy ? '2020-02-03 04:05' : null,
  })
  const first = summary('first'),
    second = summary('second'),
    legacy = summary('legacy', true)
  const detail = (item: CaseSummary): CaseDetail => ({
    ...item,
    image_id: null,
    original_asset_id: null,
    model_input_asset_id: null,
    models: [],
    legacy_sources: [],
  })
  const snapshot: CaseDetail = {
    ...detail(second),
    image_id: 'original',
    original_asset_id: 'original',
    models: [
      { model_id: 'model', display_name: '保存的模型', raw_version: 'raw', revision_id: 'formal' },
    ],
  }
  let resolveFirst: (value: CaseDetail) => void = () => {
    throw new Error('No pending request')
  }
  const pending = new Promise<CaseDetail>((resolve) => {
    resolveFirst = resolve
  })
  const calls: string[] = [],
    signals: AbortSignal[] = []
  const searches: RequestOptions<unknown>['query'][] = []
  const patientQueries: RequestOptions<unknown>['query'][] = []
  let releaseSearch!: () => void
  const heldSearch = new Promise<void>((resolve) => {
    releaseSearch = resolve
  })
  let patientTotal = 21
  let allCases = 21,
    legacyInTrash = false
  let secondInTrash = false
  let listFailure: ApiFailure | null = null,
    detailFailure: ApiFailure | null = null
  const client = {
    async request<T>(path: string, options: RequestOptions<T>): Promise<T> {
      expect(options.method ?? 'GET').toBe('GET')
      calls.push(path)
      let value: unknown
      if (path === '/cases') {
        searches.push(options.query)
        if (listFailure) throw listFailure
        const page = options.query?.page
        let items: CaseSummary[]
        let total: number
        if (options.query?.trashed) {
          items = legacyInTrash ? [legacy] : []
          if (secondInTrash) items.push(second)
          total = items.length
        } else if (options.query?.keyword || options.query?.patient_id) {
          items = [second]
          total = 1
        } else {
          items = page === 1 ? [first, second] : allCases > 20 ? [legacy] : []
          total = allCases
        }
        value = { items, total, page, page_size: 20 }
      } else if (path === '/cases/filter-options')
        value = {
          categories: [
            { value: 'Caries', label: '龋齿' },
            { value: 'none', label: '无检测结果' },
          ],
          attention_levels: [
            { value: 'high', label: '重点关注' },
            { value: 'none', label: '无检测结果' },
          ],
        }
      else if (path === '/patients') {
        expect(options.query?.include_archived).toBe(true)
        patientQueries.push(options.query)
        const term = options.query?.keyword
        if (term === '迟到查询') await heldSearch
        const total = term ? (term === 'reference' ? 1 : 0) : patientTotal
        const page = Number(options.query?.page)
        value = {
          items:
            (page - 1) * 20 >= total
              ? []
              : [
                  {
                    patient_id: second.patient_id,
                    display_name: '已归档患者',
                    external_reference: 'reference',
                    notes: '',
                    created_at: second.created_at,
                    updated_at: second.created_at,
                    archived: true,
                  },
                ],
          total,
          page,
          page_size: 20,
        }
      } else if (path === `/patients/${second.patient_id}`) {
        value = {
          patient_id: second.patient_id,
          display_name: '已归档患者',
          external_reference: 'reference',
          notes: '',
          created_at: second.created_at,
          updated_at: second.created_at,
          archived: true,
        }
      } else if (path === '/cases/first') {
        if (options.signal) signals.push(options.signal)
        value = await pending
      } else if (path.endsWith('/lifecycle')) {
        const moved =
          (path === '/cases/legacy/lifecycle' && legacyInTrash) ||
          (path === '/cases/second/lifecycle' && secondInTrash)
        value = {
          case_id: path.split('/')[2],
          state: moved ? 'trashed' : 'active',
          revision: moved ? 1 : 0,
          updated_at: moved ? legacy.created_at : null,
        }
      } else if (path === '/cases/second') {
        if (detailFailure) throw detailFailure
        value = snapshot
      } else if (path === '/cases/legacy') value = detail(legacy)
      else if (path === '/assets/original')
        value = new Blob(['isolated-image'], { type: 'image/png' })
      else throw new Error(`Unexpected request: ${path}`)
      return options.decode(value)
    },
  }
  const create = vi
    .spyOn(URL, 'createObjectURL')
    .mockReturnValueOnce('blob:case-test')
    .mockReturnValue('blob:case-retried')
  const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  const generation = ref(1)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      {
        path: '/cases',
        component: defineComponent({
          name: 'CasesTestPage',
          setup: () => () => h(CasesWorkspace, { client, generation: generation.value }),
        }),
      },
    ],
  })
  await router.push('/cases')
  await router.isReady()
  const wrapper = mount(RouterView, {
    attachTo: document.body,
    global: {
      plugins: [router],
      stubs: { RouterLink: RouterLinkStub },
    },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await flushPromises()
    const buttons = wrapper.findAll('button').filter((node) => node.text() === '打开病例')
    await buttons[0]?.trigger('click')
    await buttons[1]?.trigger('click')
    await flushPromises()
    expect(signals[0]?.aborted).toBe(true)
    expect(wrapper.get('[aria-label="病例快照"]').text()).toContain('病例second')
    expect(document.activeElement).toBe(wrapper.get('[aria-label="病例详情"] h2').element)
    expect(wrapper.get('img').attributes('src')).toBe('blob:case-test')
    const reviewLink = wrapper
      .findAllComponents(RouterLinkStub)
      .find((link) => link.text() === '打开当前复核')
    expect(reviewLink?.props('to')).toMatchObject({
      path: '/review',
      query: { case: 'second', raw: 'raw' },
    })
    expect(wrapper.text()).toContain('formal')
    expect(create).toHaveBeenCalledTimes(1)
    await wrapper.get('img').trigger('error')
    expect(wrapper.get('[aria-label="病例快照"] [role="alert"]').text()).toContain(
      '无法显示这张病例原图',
    )
    await click('重试影像读取')
    expect(revoke).toHaveBeenCalledWith('blob:case-test')
    expect(wrapper.get('img').attributes('src')).toBe('blob:case-retried')
    expect(create).toHaveBeenCalledTimes(2)
    listFailure = new ApiFailure('http', 'internal_error', 503)
    await click('下一页')
    expect(wrapper.text()).toContain('第 2 页病例读取失败')
    expect(document.activeElement?.textContent?.trim()).toBe('重试列表读取')
    expect(wrapper.text()).toContain('保留第 1 页上次读取的结果')
    expect(wrapper.get('#case-open-second').element.matches(':disabled')).toBe(true)
    expect(wrapper.get('img').attributes('src')).toBe('blob:case-retried')
    expect(wrapper.text()).not.toContain('打开当前复核')
    expect(wrapper.text()).not.toContain('移入回收站')
    expect(wrapper.text()).not.toContain('重试详情读取')
    listFailure = null
    detailFailure = new ApiFailure('timeout', 'response_timeout')
    await click('返回第 1 页')
    expect(searches.at(-1)?.page).toBe(1)
    expect(wrapper.text()).toContain('等待读取超时')
    expect(wrapper.get('img').attributes('src')).toBe('blob:case-retried')
    expect(wrapper.text()).not.toContain('打开当前复核')
    detailFailure = null
    snapshot.note = '已重新读取保存的备注'
    await click('重试详情读取')
    expect(wrapper.get('[aria-label="病例快照"]').text()).toContain(snapshot.note)
    expect(wrapper.text()).toContain('打开当前复核')
    expect(create).toHaveBeenCalledTimes(2)
    listFailure = new ApiFailure('network', 'connection_unconfirmed')
    await click('下一页')
    listFailure = null
    await click('重试列表读取')
    expect(searches.at(-1)?.page).toBe(2)
    expect(document.activeElement).toBe(wrapper.get('#case-open-legacy').element)
    expect(wrapper.get('#case-number-legacy').text()).toContain('原编号 SERIES-001')
    expect(wrapper.get('.case-page-indicator').text()).toContain('第 2 页，共 2 页')
    expect(wrapper.get('[aria-label="病例列表"]').text()).toContain('原保存时间 2020-02-03 04:05')
    expect(revoke).toHaveBeenCalledWith('blob:case-retried')
    expect(wrapper.find('[aria-label="病例详情"]').exists()).toBe(false)
    await click('打开病例')
    expect(wrapper.get('[aria-label="病例快照"]').text()).toContain('旧摘要记录')
    resolveFirst(detail(first))
    await flushPromises()
    expect(wrapper.get('[aria-label="病例快照"]').text()).toContain('病例legacy')
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('打开当前复核')
    const readsBeforeReselect = searches.length
    await click('返回筛选')
    const query = wrapper.get('input[type="search"]')
    expect(document.activeElement).toBe(query.element)
    await query.setValue('未应用')
    await click('清空筛选')
    expect(document.activeElement).toBe(query.element)
    expect(wrapper.get('.list-footer').text()).toContain('第 2 页')
    expect(wrapper.get('#case-open-legacy').attributes('aria-pressed')).toBe('true')
    await click('在档病例')
    expect(searches).toHaveLength(readsBeforeReselect)
    expect(wrapper.get('[aria-label="病例详情"]').text()).toContain('病例legacy')
    expect(calls.filter((path) => path.startsWith('/assets/'))).toEqual([
      '/assets/original',
      '/assets/original',
    ])
    generation.value++
    await flushPromises()
    expect(wrapper.get('[aria-label="病例快照"]').text()).toContain('病例legacy')
    await click('返回病例列表')
    expect(document.activeElement).toBe(wrapper.get('#case-open-legacy').element)
    await click('打开病例')
    allCases = 20
    await click('刷新列表')
    expect(searches.slice(-2).map((query) => query?.page)).toEqual([2, 1])
    expect(wrapper.get('[aria-label="病例列表"]').text()).toContain('病例second')
    expect(wrapper.find('[aria-label="病例详情"]').exists()).toBe(false)
    await click('选择患者')
    await click('下一页患者')
    await click('收起患者选择')
    patientTotal = 1
    await click('选择患者')
    expect(patientQueries.slice(-2).map((query) => query?.page)).toEqual([2, 1])
    const chooser = wrapper.get('.patient-filter')
    const patientSearch = chooser.get('form[role="search"]')
    await patientSearch.get('input').setValue('迟到查询')
    await patientSearch.trigger('submit')
    await patientSearch.get('input').setValue(' reference ')
    await patientSearch.trigger('submit')
    await patientSearch.get('input').setValue('另一个编号')
    await flushPromises()
    releaseSearch()
    await flushPromises()
    expect(chooser.find('.patient-choice').exists()).toBe(false)
    expect(chooser.text()).not.toContain('「reference」')
    await click('收起患者选择')
    await click('选择患者')
    const reopenedField = chooser.get('input[type="search"]')
    expect(reopenedField.element).toHaveProperty('value', '另一个编号')
    expect(chooser.find('.patient-choice').exists()).toBe(false)
    const reads = patientQueries.length
    await reopenedField.setValue(' reference ')
    expect(patientQueries).toHaveLength(reads)
    expect(chooser.text()).toContain('「reference」')
    expect(chooser.text()).not.toContain('没有找到符合条件的患者')
    generation.value++
    await flushPromises()
    expect(chooser.get('input[type="search"]').element).toHaveProperty('value', ' reference ')
    expect(patientQueries.at(-1)?.keyword).toBe('reference')
    const patientButton = wrapper.get('.patient-choice')
    expect(patientButton.text()).toContain('已归档')
    await patientButton.trigger('click')
    await flushPromises()
    expect(wrapper.get('#case-list-heading').text()).toBe('已归档患者的病例')
    expect(chooser.text()).toContain('reference')
    expect(chooser.text()).toContain(second.patient_id)
    expect(wrapper.find('[aria-label="患者资料"]').exists()).toBe(false)
    expect(calls).not.toContain(`/patients/${second.patient_id}`)
    expect(document.activeElement?.textContent?.trim()).toBe('选择患者')
    expect(wrapper.find('[aria-label="病例详情"]').exists()).toBe(false)
    expect(wrapper.findAll('[aria-label="病例列表"] li')).toHaveLength(1)
    expect(wrapper.text()).toContain('第 1 页')
    await click('查看患者资料')
    expect(wrapper.get('[aria-label="患者资料"]').text()).toContain('已归档')
    expect(wrapper.get('[aria-label="患者资料"] input').element.matches(':disabled')).toBe(true)
    await click('收起患者资料')
    expect(wrapper.find('[aria-label="患者资料"]').exists()).toBe(false)
    await click('查看全部患者病例')
    expect(wrapper.findAll('[aria-label="病例列表"] li')).toHaveLength(2)
    await wrapper.get('input[type="search"]').setValue(' 病例second ')
    const filters = wrapper.get('form[aria-label="病例筛选"]')
    await filters.findAll('select')[0]?.setValue('Caries')
    await filters.findAll('select')[1]?.setValue('high')
    await filters.findAll('input[type="date"]')[0]?.setValue('2020-02-03')
    await filters.findAll('input[type="date"]')[1]?.setValue('2026-10-24')
    await wrapper.get('form[role="search"]').trigger('submit')
    await flushPromises()
    expect(wrapper.findAll('[aria-label="病例列表"] li')).toHaveLength(1)
    expect(wrapper.get('[aria-label="病例列表"]').text()).toContain('病例second')
    const appliedLabels = () => wrapper.get('[aria-label="已应用的病例筛选"]').text()
    expect(appliedLabels()).toContain('关键词「病例second」')
    expect(appliedLabels()).toContain('类别 龋齿')
    expect(wrapper.find('.list-footer .pager').exists()).toBe(false)
    expect(appliedLabels()).toContain('关注等级 重点关注')
    expect(appliedLabels()).toContain('保存日 2020-02-03 至 2026-10-24')
    expect(wrapper.get<HTMLInputElement>('input[type="search"]').element.value).toBe('病例second')
    expect(wrapper.get('[aria-label="病例列表"]').text()).toContain('UTC 保存日 2026-10-19')
    expect(searches.at(-1)).toMatchObject({
      page: 1,
      keyword: '病例second',
      category: 'Caries',
      attention: 'high',
      date_from: '2020-02-03',
      date_to: '2026-10-24',
    })
    expect(wrapper.text()).toContain('UTC 保存日')
    const applied = searches.at(-1)
    const searchCount = searches.length
    await filters.findAll('input[type="date"]')[0]?.setValue('2026-10-25')
    expect(filters.get('button[type="submit"]').element.matches(':disabled')).toBe(true)
    await filters.trigger('submit')
    expect(searches).toHaveLength(searchCount)
    expect(appliedLabels()).toContain('保存日 2020-02-03 至 2026-10-24')
    await filters.findAll('input[type="date"]')[0]?.setValue('2020-02-03')
    await wrapper.get('input[type="search"]').setValue('尚未应用的新关键词')
    await filters.findAll('select')[1]?.setValue('none')
    expect(filters.text()).toContain('筛选条件有修改')
    generation.value++
    await flushPromises()
    expect(searches.at(-1)).toEqual(applied)
    expect(wrapper.get<HTMLInputElement>('input[type="search"]').element.value).toBe(
      '尚未应用的新关键词',
    )
    expect(wrapper.get<HTMLSelectElement>('select').element.value).toBe('Caries')
    expect(appliedLabels()).toContain('关键词「病例second」')
    expect(appliedLabels()).toContain('关注等级 重点关注')
    const beforeRestore = searches.length
    await filters.findAll('input[type="date"]')[0]?.setValue('2026-10-26')
    await click('还原已应用条件')
    expect(searches).toHaveLength(beforeRestore)
    expect(filters.find('[role="alert"]').exists()).toBe(false)
    expect(filters.text()).not.toContain('筛选条件有修改')
    expect(filters.get<HTMLInputElement>('input[type="search"]').element.value).toBe('病例second')
    expect(filters.findAll('select')[1]?.element.value).toBe('high')
    expect(filters.get<HTMLInputElement>('input[type="date"]').element.value).toBe('2020-02-03')
    await click('清空筛选')
    expect(searches.at(-1)).toMatchObject({
      page: 1,
      keyword: '',
      category: undefined,
      attention: undefined,
      date_from: undefined,
      date_to: undefined,
    })
    expect(wrapper.get<HTMLInputElement>('input[type="search"]').element.value).toBe('')
    expect(wrapper.find('[aria-label="已应用的病例筛选"]').exists()).toBe(false)
    expect(filters.text()).not.toContain('筛选条件有修改')
    expect(wrapper.findAll('[aria-label="病例列表"] li')).toHaveLength(2)
    await wrapper.get('#case-open-second').trigger('click')
    await flushPromises()
    expect(wrapper.find('img').exists()).toBe(true)
    listFailure = new ApiFailure('http', 'operation_forbidden', 403)
    await click('刷新列表')
    expect(wrapper.text()).toContain('当前操作不允许')
    expect(wrapper.find('[aria-label="病例列表"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="病例详情"]').exists()).toBe(false)
    expect(wrapper.find('img').exists()).toBe(false)
    listFailure = null
    await click('重试列表读取')
    expect(wrapper.findAll('[aria-label="病例列表"] li')).toHaveLength(2)
    listFailure = new ApiFailure('http', 'internal_error', 503)
    await click('回收站')
    expect(wrapper.find('[aria-label="病例列表"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('上次读取的结果')
    listFailure = null
    allCases = 21
    await click('在档病例')
    await click('下一页')
    await click('打开病例')
    legacyInTrash = true
    allCases = 20
    await click('核对服务器状态')
    expect(searches.slice(-2).map((query) => query?.page)).toEqual([2, 1])
    expect(wrapper.get('.case-notice').text()).toContain('病例legacy')
    expect(wrapper.find('#case-open-legacy').exists()).toBe(false)
    expect(wrapper.find('[aria-label="病例详情"]').exists()).toBe(false)
    expect(document.activeElement).toBe(wrapper.get('.case-notice [role="status"]').element)
    await click('查看回收站')
    expect(wrapper.get('#case-list-heading').text()).toBe('病例回收站')
    expect(searches.at(-1)).toMatchObject({ page: 1, trashed: true })
    expect(document.activeElement).toBe(wrapper.get('#case-open-legacy').element)
    await wrapper.get('#case-open-legacy').trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('查看复核（只读）')
    secondInTrash = true
    await click('刷新列表')
    await wrapper.get('#case-open-second').trigger('click')
    await flushPromises()
    const readonlyLink = wrapper
      .findAllComponents(RouterLinkStub)
      .find((link) => link.text() === '查看复核（只读）')
    expect(readonlyLink?.props('to')).toMatchObject({
      path: '/review',
      query: {
        case: 'second',
        task: second.task_id,
        image: 'original',
        model: 'model',
        raw: 'raw',
      },
    })
    expect(wrapper.text()).not.toContain('打开当前复核')
    expect(create).toHaveBeenCalledTimes(4)
    wrapper.unmount()
    expect(revoke).toHaveBeenCalledTimes(4)
  } finally {
    if (wrapper.exists()) wrapper.unmount()
    vi.restoreAllMocks()
  }
})
