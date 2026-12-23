import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { h, watch } from 'vue'
import { expect, test, vi } from 'vitest'
import ApplicationRoot from './ApplicationRoot.vue'
import { useSessionStore } from '@/features/session/sessionStore'
import { objectValue } from '@/shared/api/validation'
import { asApiFailure } from '@/shared/api/errors'

function backend(alreadyAuthenticated = false, occupied = false) {
  let authenticated = alreadyAuthenticated
  let writable = false
  let epoch = occupied ? 1 : 0
  const paths: string[] = []
  let bootstrapGate: Promise<void> | null = null
  const csrf = 'component_csrf_fixture_000000000000'
  const json = (value: unknown, status = 200) => Response.json(value, { status })
  const error = (code: string, status: number) =>
    json({ code, message: 'unused remote message', request_id: 'component-fixture' }, status)
  const lease = () => ({ writable, epoch, expires_at: epoch > 0 ? '2099-01-01T00:00:45Z' : null })
  const send: typeof fetch = async (input, init = {}) => {
    const path = String(input)
    paths.push(path)
    if (path === '/api/v1/session/bootstrap') {
      if (bootstrapGate) await bootstrapGate
      return json({ csrf_token: csrf })
    }
    if (path === '/api/v1/session/login') {
      const body = objectValue(JSON.parse(String(init.body)))
      if (body.password !== 'component-test-password') return error('authentication_failed', 401)
      authenticated = true
      return json({ csrf_token: csrf })
    }
    if (!authenticated) return error('authentication_required', 401)
    if (path === '/api/v1/patients') return json({ items: [], page: 1, page_size: 50, total: 0 })
    if (path === '/api/v1/cases/unsaved') return error('resource_not_found', 404)
    if (path === '/api/v1/session')
      return json({
        authenticated: true,
        expires_at: '2099-01-01T01:00:00Z',
        absolute_expires_at: '2099-01-01T08:00:00Z',
      })
    if (path === '/api/v1/application')
      return json({
        build_id: __BUILD_ID__,
        api_schema_sha256: __API_SCHEMA_SHA256__,
        frontend_schema_sha256: __API_SCHEMA_SHA256__,
        mode: 'application',
        compatible: true,
      })
    if (path.startsWith('/api/v1/edit-lease?')) return json(lease())
    if (path === '/api/v1/edit-lease/acquire') {
      if (occupied) return error('lease_conflict', 409)
      writable = true
      epoch++
      return json(lease())
    }
    if (path === '/api/v1/edit-lease/takeover') {
      expect(objectValue(JSON.parse(String(init.body))).confirmed).toBe(true)
      writable = true
      occupied = false
      epoch++
      return json(lease())
    }
    if (path === '/api/v1/edit-lease/release') {
      writable = false
      return json(lease())
    }
    if (path === '/api/v1/session/logout') {
      authenticated = false
      writable = false
      return json({ authenticated: false })
    }
    return error('capability_unavailable', 503)
  }
  return {
    send,
    paths,
    pauseBootstrap(gate: Promise<void>) {
      bootstrapGate = gate
    },
  }
}

function button(wrapper: VueWrapper, label: string) {
  const found = wrapper.findAll('button').find((item) => item.text() === label)
  if (!found) throw new Error(`Missing button: ${label}`)
  return found
}

async function screen() {
  const pinia = createPinia()
  const pageFailures: unknown[] = []
  let pageMountCount = 0
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      {
        path: '/:pathMatch(.*)*',
        component: {
          setup() {
            pageMountCount++
            const session = useSessionStore()
            watch(
              () => session.state.generation,
              (generation, _previous, cleanup) => {
                const pending = new AbortController()
                cleanup(() => pending.abort())
                void session.api
                  .request('/patients', { signal: pending.signal, decode: objectValue })
                  .catch((error) => {
                    if (!pending.signal.aborted && generation === session.state.generation)
                      pageFailures.push(error)
                  })
                void session.api
                  .request('/cases/unsaved', { signal: pending.signal, decode: objectValue })
                  .catch((error) => {
                    if (
                      !pending.signal.aborted &&
                      generation === session.state.generation &&
                      asApiFailure(error).code !== 'resource_not_found'
                    )
                      pageFailures.push(error)
                  })
              },
              { immediate: true },
            )
            return () => h('div', '已认证的页面占位')
          },
        },
        meta: { title: '检测工作台' },
      },
    ],
  })
  await router.push('/workbench')
  await router.isReady()
  const container = document.createElement('div')
  document.body.append(container)
  const wrapper = mount(ApplicationRoot, {
    attachTo: container,
    global: { plugins: [pinia, router] },
  })
  await flushPromises()
  return {
    wrapper,
    pageFailures,
    get pageMountCount() {
      return pageMountCount
    },
    session: useSessionStore(pinia),
    cleanup() {
      wrapper.unmount()
      container.remove()
    },
  }
}

test('CI01 login error retry read-only acquire release and logout', async () => {
  const fixture = backend()
  vi.stubGlobal('fetch', fixture.send)
  const current = await screen()
  const actions: unknown[][] = []
  const unsubscribe = current.session.$onAction(({ args }) => {
    actions.push(args)
  })
  try {
    expect(current.wrapper.get('h1').text()).toBe('牙片工作区')
    expect(current.wrapper.text()).not.toContain('已认证的页面占位')
    await current.wrapper.get('input[type="password"]').setValue('wrong-fixture-password')
    await current.wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(current.wrapper.get('[role="alert"]').text()).toContain('密码不正确')
    expect(current.wrapper.get<HTMLInputElement>('input[type="password"]').element.value).toBe('')
    await current.wrapper.get('input[type="password"]').setValue('component-test-password')
    await current.wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(current.wrapper.text()).toContain('已认证的页面占位')
    expect(current.pageFailures).toEqual([])
    expect(current.session.state.error).toBeNull()
    expect(fixture.paths).toContain('/api/v1/patients')
    expect(current.wrapper.text()).toContain('只读浏览')
    expect(fixture.paths.filter((path) => path.endsWith('/acquire'))).toHaveLength(0)
    expect(JSON.stringify(actions)).not.toContain('component-test-password')
    expect(JSON.stringify(actions)).not.toContain('wrong-fixture-password')
    expect(current.wrapper.html()).not.toContain('component-test-password')
    await button(current.wrapper, '获取编辑权限').trigger('click')
    await flushPromises()
    expect(current.session.canWrite).toBe(true)
    const previousReads = fixture.paths.filter((path) => path === '/api/v1/patients').length
    let finishBootstrap: (() => void) | undefined
    fixture.pauseBootstrap(
      new Promise<void>((resolve) => {
        finishBootstrap = resolve
      }),
    )
    current.session.suspend()
    const recheck = current.session.initialize()
    await flushPromises()
    expect(current.session.canWrite).toBe(false)
    expect(current.pageMountCount).toBe(1)
    expect(fixture.paths.filter((path) => path === '/api/v1/patients')).toHaveLength(previousReads)
    finishBootstrap?.()
    await recheck
    await flushPromises()
    expect(fixture.paths.filter((path) => path === '/api/v1/patients')).toHaveLength(
      previousReads + 1,
    )
    expect(current.pageFailures).toEqual([])
    expect(current.pageMountCount).toBe(1)
    expect(current.session.canWrite).toBe(true)
    expect(current.wrapper.text()).not.toContain('设置页面仍为布局样板')
    await button(current.wrapper, '释放编辑权限').trigger('click')
    await flushPromises()
    expect(current.session.canWrite).toBe(false)
    await button(current.wrapper, '退出').trigger('click')
    await flushPromises()
    expect(current.wrapper.get('h1').text()).toBe('牙片工作区')
    expect(current.wrapper.text()).not.toContain('已认证的页面占位')
  } finally {
    unsubscribe()
    current.cleanup()
    vi.unstubAllGlobals()
  }
})

test('CI02 takeover requires dialog confirmation and restores focus', async () => {
  const fixture = backend(true, true)
  vi.stubGlobal('fetch', fixture.send)
  const current = await screen()
  try {
    expect(current.session.canWrite).toBe(false)
    await button(current.wrapper, '接管编辑').trigger('click')
    await flushPromises()
    const dialog = document.querySelector('[role="dialog"]')
    expect(dialog?.textContent).toContain('未同步的内容不会自动合并')
    expect(fixture.paths.filter((path) => path.endsWith('/takeover'))).toHaveLength(0)
    const confirm = Array.from(dialog?.querySelectorAll('button') ?? []).find(
      (item) => item.textContent === '确认接管',
    )
    if (!(confirm instanceof HTMLButtonElement)) throw new Error('Missing takeover confirmation')
    confirm.click()
    await flushPromises()
    expect(fixture.paths.filter((path) => path.endsWith('/takeover'))).toHaveLength(1)
    expect(current.session.canWrite).toBe(true)
    expect(document.activeElement).toBe(button(current.wrapper, '释放编辑权限').element)
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  } finally {
    current.cleanup()
    vi.unstubAllGlobals()
  }
})
