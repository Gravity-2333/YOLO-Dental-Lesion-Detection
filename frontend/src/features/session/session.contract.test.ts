// @vitest-environment node
import { expect, test, vi } from 'vitest'
import { ApiFailure } from '@/shared/api/errors'
import { objectValue } from '@/shared/api/validation'
import { createRequestScope } from '@/shared/api/requestScope'
import { createSessionController } from './sessionController'

const preCsrf = 'pre_csrf_fixture_000000000000000000'
const sessionCsrf = 'session_csrf_fixture_00000000000000'
const signedIn = {
  authenticated: true,
  expires_at: '2099-01-01T01:00:00Z',
  absolute_expires_at: '2099-01-01T08:00:00Z',
}
const json = (value: unknown, status = 200) =>
  Response.json(value, { status, headers: { 'X-Request-ID': 'fixture-request' } })
const failure = (code: string, status: number) =>
  json(
    { code, message: 'untrusted remote diagnostic', request_id: 'fixture-request', details: {} },
    status,
  )

interface Call {
  path: string
  init: RequestInit
  headers: Headers
}
function server(override?: (call: Call) => Response | Promise<Response> | undefined) {
  let authenticated = false
  let epoch = 0
  let writable = false
  const calls: Call[] = []
  const lease = () => ({ writable, epoch, expires_at: writable ? '2099-01-01T00:00:45Z' : null })
  const send: typeof fetch = async (input, init = {}) => {
    const path = String(input)
    const call = { path, init, headers: new Headers(init.headers) }
    calls.push(call)
    const replaced = override?.(call)
    if (replaced !== undefined) return replaced
    if (path === '/api/v1/session/bootstrap')
      return json({ csrf_token: authenticated ? sessionCsrf : preCsrf })
    if (path === '/api/v1/session/login') {
      expect(call.headers.get('X-CSRF-Token')).toBe(preCsrf)
      authenticated = true
      return json({ csrf_token: sessionCsrf })
    }
    if (path === '/api/v1/session')
      return authenticated ? json(signedIn) : failure('authentication_required', 401)
    if (!authenticated) return failure('authentication_required', 401)
    if (init.method === 'POST') expect(call.headers.get('X-CSRF-Token')).toBe(sessionCsrf)
    if (path.startsWith('/api/v1/edit-lease?')) return json(lease())
    if (path === '/api/v1/edit-lease/acquire' || path === '/api/v1/edit-lease/takeover') {
      writable = true
      epoch++
      return json(lease())
    }
    if (path === '/api/v1/edit-lease/heartbeat') return json(lease())
    if (path === '/api/v1/edit-lease/release') {
      writable = false
      return json(lease())
    }
    if (path === '/api/v1/session/refresh') return json(signedIn)
    if (path === '/api/v1/session/logout') {
      authenticated = false
      writable = false
      return json({ authenticated: false })
    }
    if (path === '/api/v1/tasks') return json({ task_id: 'accepted-task' }, 202)
    return failure('resource_not_found', 404)
  }
  return { calls, send }
}

async function authenticatedServer(
  override?: (call: Call) => Response | Promise<Response> | undefined,
) {
  const fixture = server(override)
  const controller = createSessionController({ fetch: fixture.send, tabId: 'fixture-tab' })
  await controller.initialize()
  await controller.login('fixture-password-only')
  await controller.acquire()
  return { fixture, controller }
}

test('AC22 session lifecycle and business headers', async () => {
  let bootstrapGate: Promise<void> | null = null
  const fixture = server((call) => {
    if (call.path === '/api/v1/session/bootstrap' && bootstrapGate)
      return bootstrapGate.then(() => json({ csrf_token: sessionCsrf }))
    if (call.path.startsWith('/api/v1/patients?'))
      return json({
        patient_id: new URL(call.path, 'http://127.0.0.1').searchParams.get('patient_id'),
      })
  })
  const controller = createSessionController({ fetch: fixture.send, tabId: 'fixture-tab' })
  try {
    await controller.initialize()
    expect(controller.snapshot().phase).toBe('signed-out')
    await controller.login('fixture-password-only')
    expect(controller.snapshot().lease?.writable).toBe(false)
    await controller.acquire()
    const result = await controller.api.request('/tasks', {
      method: 'POST',
      protection: 'lease',
      idempotencyKey: 'fixed-action-key',
      body: { patient_id: 'patient-a' },
      decode: objectValue,
    })
    expect(result.task_id).toBe('accepted-task')
    const submitted = fixture.calls.find((call) => call.path === '/api/v1/tasks')
    expect(submitted?.headers.get('X-CSRF-Token')).toBe(sessionCsrf)
    expect(submitted?.headers.get('X-Tab-ID')).toBe('fixture-tab')
    expect(submitted?.headers.get('X-Lease-Epoch')).toBe('1')
    expect(submitted?.headers.get('Idempotency-Key')).toBe('fixed-action-key')
    let finishBootstrap: (() => void) | undefined
    bootstrapGate = new Promise<void>((resolve) => {
      finishBootstrap = resolve
    })
    controller.suspend()
    const recheck = controller.initialize()
    const query = { patient_id: 'patient-a' }
    const waiting = controller.api.request('/patients', { query, decode: objectValue })
    query.patient_id = 'later-selection'
    const abort = new AbortController()
    const abandoned = controller.api
      .request('/patients', {
        query: { patient_id: 'abandoned' },
        signal: abort.signal,
        decode: objectValue,
      })
      .catch((error) => error)
    abort.abort()
    await expect(abandoned).resolves.toMatchObject({ kind: 'cancelled', code: 'request_cancelled' })
    expect(() =>
      controller.api.request('/tasks', {
        method: 'POST',
        protection: 'lease',
        decode: objectValue,
      }),
    ).toThrow(ApiFailure)
    expect(fixture.calls.filter((call) => call.path.startsWith('/api/v1/patients?'))).toHaveLength(
      0,
    )
    expect(fixture.calls.filter((call) => call.path === '/api/v1/tasks')).toHaveLength(1)
    finishBootstrap?.()
    await recheck
    await expect(waiting).resolves.toMatchObject({ patient_id: 'patient-a' })
    expect(
      fixture.calls
        .filter((call) => call.path.startsWith('/api/v1/patients?'))
        .map((call) => call.path),
    ).toEqual(['/api/v1/patients?patient_id=patient-a'])
    for (const call of fixture.calls) {
      expect(call.init.credentials).toBe('same-origin')
      expect(call.init.redirect).toBe('error')
      expect(call.init.cache).toBe('no-store')
    }
    await controller.heartbeat()
    await controller.refresh()
    await controller.release()
    await controller.logout()
    expect(controller.snapshot().phase).toBe('signed-out')
    expect(controller.snapshot().lease).toBeNull()
    const before = fixture.calls.length
    expect(() =>
      controller.api.request('/tasks', {
        method: 'POST',
        protection: 'lease',
        decode: objectValue,
      }),
    ).toThrow(ApiFailure)
    expect(fixture.calls).toHaveLength(before)
  } finally {
    controller.dispose()
  }
})

test('AC23 expired session fences a late successful response', async () => {
  let finishOld: ((response: Response) => void) | undefined
  const { fixture, controller } = await authenticatedServer((call) => {
    if (call.path === '/api/v1/cases/old')
      return new Promise((resolve) => {
        finishOld = resolve
      })
    if (call.path === '/api/v1/cases/current') return failure('authentication_required', 401)
  })
  try {
    const pending = controller.api
      .request('/cases/old', { decode: objectValue })
      .catch((error) => error)
    await expect(
      controller.api.request('/cases/current', { decode: objectValue }),
    ).rejects.toMatchObject({ status: 401, recovery: 'sign-in' })
    expect(controller.snapshot().phase).toBe('signed-out')
    finishOld?.(json({ patient_id: 'old-patient' }))
    await expect(pending).resolves.toMatchObject({ kind: 'cancelled', code: 'context_changed' })
    expect(controller.snapshot().phase).toBe('signed-out')
    expect(controller.snapshot().lease).toBeNull()
    expect(fixture.calls.filter((call) => call.path.startsWith('/api/v1/cases/'))).toHaveLength(2)
  } finally {
    controller.dispose()
  }
})

test('AC24 lease conflict stops writes until explicit takeover', async () => {
  let attempted = 0
  const { fixture, controller } = await authenticatedServer((call) => {
    if (call.path === '/api/v1/tasks') {
      attempted++
      return attempted === 1
        ? failure('lease_conflict', 409)
        : json({ task_id: 'new-authorized-task' }, 202)
    }
  })
  const action = {
    method: 'POST',
    protection: 'lease',
    idempotencyKey: 'action-before-takeover',
    body: { patient_id: 'patient-a' },
    decode: objectValue,
  } as const
  try {
    await expect(controller.api.request('/tasks', action)).rejects.toMatchObject({
      status: 409,
      code: 'lease_conflict',
    })
    expect(controller.snapshot().lease).toBeNull()
    await expect(controller.api.request('/tasks', action)).rejects.toMatchObject({
      kind: 'client',
      code: 'lease_conflict',
    })
    expect(attempted).toBe(1)
    await controller.takeover(true)
    const accepted = await controller.api.request('/tasks', {
      ...action,
      idempotencyKey: 'new-confirmed-action',
    })
    expect(accepted.task_id).toBe('new-authorized-task')
    const write = fixture.calls.filter((call) => call.path === '/api/v1/tasks').at(-1)
    expect(write?.headers.get('X-Lease-Epoch')).toBe('2')
  } finally {
    controller.dispose()
  }
})

test('AC25 uncertain write timeout preserves explicit retry identity', async () => {
  vi.useFakeTimers()
  let submissions = 0
  let executions = 0
  const { fixture, controller } = await authenticatedServer((call) => {
    if (call.path !== '/api/v1/tasks') return
    submissions++
    if (submissions === 1) {
      executions++
      return new Promise((_resolve, reject) =>
        call.init.signal?.addEventListener(
          'abort',
          () => reject(new DOMException('Aborted', 'AbortError')),
          { once: true },
        ),
      )
    }
    return json({ task_id: 'same-accepted-task' }, 202)
  })
  try {
    const action = {
      method: 'POST',
      protection: 'lease',
      idempotencyKey: 'same-logical-action',
      body: { patient_id: 'patient-a' },
      timeoutMs: 20,
      decode: objectValue,
    } as const
    const waiting = controller.api.request('/tasks', action).catch((error) => error)
    await vi.advanceTimersByTimeAsync(20)
    await expect(waiting).resolves.toMatchObject({ kind: 'timeout', recovery: 'retry' })
    expect(submissions).toBe(1)
    expect(controller.snapshot().connection).toBe('unconfirmed')
    expect(controller.snapshot().lease).toBeNull()
    await controller.initialize()
    const result = await controller.api.request('/tasks', action)
    expect(result.task_id).toBe('same-accepted-task')
    expect(executions).toBe(1)
    const writes = fixture.calls.filter((call) => call.path === '/api/v1/tasks')
    expect(writes).toHaveLength(2)
    expect(writes[0]?.init.body).toBe(writes[1]?.init.body)
    expect(writes[0]?.headers.get('Idempotency-Key')).toBe(
      writes[1]?.headers.get('Idempotency-Key'),
    )
  } finally {
    controller.dispose()
    vi.useRealTimers()
  }
})

test('AC26 switching context cancels only UI waiting', async () => {
  let reads = 0
  const { controller } = await authenticatedServer((call) => {
    if (call.path !== '/api/v1/cases') return
    reads++
    if (reads === 1)
      return new Promise((_resolve, reject) =>
        call.init.signal?.addEventListener(
          'abort',
          () => reject(new DOMException('Aborted', 'AbortError')),
          { once: true },
        ),
      )
    return json({ patient_id: 'current-patient' })
  })
  const scope = createRequestScope()
  try {
    const previous = scope.begin()
    const waiting = controller.api
      .request('/cases', { signal: previous.signal, decode: objectValue })
      .catch((error) => error)
    const current = scope.begin()
    await expect(waiting).resolves.toMatchObject({ kind: 'cancelled', code: 'request_cancelled' })
    const result = await controller.api.request('/cases', {
      signal: current.signal,
      decode: objectValue,
    })
    expect(current.accept(result).patient_id).toBe('current-patient')
    expect(() => previous.accept({ patient_id: 'old-patient' })).toThrow(ApiFailure)
    expect(controller.snapshot().lease?.writable).toBe(true)
    scope.dispose()
    expect(current.signal.aborted).toBe(true)
  } finally {
    scope.dispose()
    controller.dispose()
  }
})

test('AC30 frontend handshake blocks editing until build is repaired', async () => {
  let repaired = false
  const build = { buildId: 'fixture-build', schemaSha256: 'a'.repeat(64) }
  const fixture = server((call) => {
    if (call.path === '/api/v1/application')
      return json({
        build_id: build.buildId,
        api_schema_sha256: build.schemaSha256,
        frontend_schema_sha256: build.schemaSha256,
        mode: 'application',
        compatible: repaired,
      })
  })
  const controller = createSessionController({ fetch: fixture.send, tabId: 'fixture-tab', build })
  try {
    await controller.initialize()
    await controller.login('fixture-password-only')
    expect(controller.snapshot().phase).toBe('signed-in')
    expect(controller.snapshot().compatible).toBe(false)
    const before = fixture.calls.length
    await expect(controller.acquire()).rejects.toMatchObject({ code: 'client_version_mismatch' })
    expect(fixture.calls).toHaveLength(before)
    repaired = true
    await controller.initialize()
    await controller.acquire()
    const result = await controller.api.request('/tasks', {
      method: 'POST',
      protection: 'lease',
      idempotencyKey: 'repaired-action',
      body: { patient_id: 'patient-a' },
      decode: objectValue,
    })
    expect(result.task_id).toBe('accepted-task')
    const write = fixture.calls.at(-1)
    expect(write?.headers.get('X-Client-Build-ID')).toBe(build.buildId)
    expect(write?.headers.get('X-API-Schema-SHA256')).toBe(build.schemaSha256)
  } finally {
    controller.dispose()
  }
})
