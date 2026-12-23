import { resourceId } from '../../shared/resourceId'
import { createApiClient, type AccessSnapshot, type RequestOptions } from '@/shared/api/client'
import { ApiFailure, asApiFailure } from '@/shared/api/errors'
import {
  decodeCsrf,
  decodeApplication,
  decodeLease,
  decodeSession,
  type LeaseState,
  type SessionState,
} from './contracts'

export type SessionAction =
  'initialize' | 'login' | 'logout' | 'refresh' | 'acquire' | 'heartbeat' | 'release' | 'takeover'
export interface SessionView {
  phase: 'unknown' | 'signed-out' | 'signed-in'
  connection: 'unknown' | 'ready' | 'unconfirmed'
  pending: SessionAction | null
  session: Readonly<SessionState> | null
  lease: Readonly<LeaseState> | null
  error: ApiFailure | null
  generation: number
  compatible: boolean | null
}

export interface SessionControllerOptions {
  fetch?: typeof fetch
  tabId?: string
  build?: { buildId: string; schemaSha256: string }
}

export function createSessionController(options: SessionControllerOptions = {}) {
  const tabId = options.tabId ?? resourceId()
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(tabId))
    throw new ApiFailure('client', 'invalid_tab_id')
  let csrf: string | null = null
  let disposed = false
  const lifetime = new AbortController()
  const subscribers = new Set<(view: Readonly<SessionView>) => void>()
  let view: SessionView = {
    phase: 'unknown',
    connection: 'unknown',
    pending: null,
    session: null,
    lease: null,
    error: null,
    generation: 0,
    compatible: options.build ? null : true,
  }

  function snapshot(): Readonly<SessionView> {
    return Object.freeze({
      ...view,
      session: view.session ? Object.freeze({ ...view.session }) : null,
      lease: view.lease ? Object.freeze({ ...view.lease }) : null,
    })
  }
  function publish(change: Partial<SessionView>) {
    if (disposed) return
    view = { ...view, ...change }
    for (const subscriber of subscribers) subscriber(snapshot())
  }
  const access = (): AccessSnapshot => ({
    generation: view.generation,
    csrfToken: csrf,
    tabId,
    leaseEpoch:
      view.phase === 'signed-in' &&
      view.connection === 'ready' &&
      view.compatible === true &&
      view.lease?.writable
        ? view.lease.epoch
        : null,
  })

  function forgetSession(error: ApiFailure | null, phase: SessionView['phase']) {
    csrf = null
    publish({
      phase,
      session: null,
      lease: null,
      connection: phase === 'signed-out' ? 'ready' : 'unconfirmed',
      error,
      generation: view.generation + 1,
      compatible: options.build ? null : true,
    })
  }
  function handleFailure(error: ApiFailure, source?: AccessSnapshot) {
    if (disposed || (source && source.generation !== view.generation)) return
    if (error.status === 401 || error.code === 'authentication_required')
      forgetSession(error, 'signed-out')
    else if (error.code === 'csrf_invalid') forgetSession(error, 'unknown')
    else if (error.code === 'client_version_mismatch' || error.code === 'frontend_unavailable')
      publish({ lease: null, compatible: false, error, generation: view.generation + 1 })
    else if (error.code === 'lease_conflict' || error.code === 'maintenance_conflict')
      publish({ lease: null, error, generation: view.generation + 1 })
    else if (error.kind === 'network' || error.kind === 'timeout' || error.kind === 'protocol')
      publish({ lease: null, connection: 'unconfirmed', error, generation: view.generation + 1 })
    // Ordinary business errors belong to their request's feature (e.g. no formal
    // revision yet). Session control actions still publish their own errors.
    else if (!source && error.kind !== 'cancelled') publish({ error })
  }
  const transport = createApiClient({ access, fetch: options.fetch, build: options.build })
  const business = createApiClient({
    access,
    fetch: options.fetch,
    build: options.build,
    onFailure: handleFailure,
  })
  function waitForReadReady(generation: number, signal: AbortSignal | undefined, timeout: number) {
    return new Promise<void>((resolve, reject) => {
      let settled = false
      function finish(error?: ApiFailure) {
        if (settled) return
        settled = true
        clearTimeout(timer)
        subscribers.delete(check)
        signal?.removeEventListener('abort', cancel)
        lifetime.signal.removeEventListener('abort', disposeRead)
        if (error) reject(error)
        else resolve()
      }
      function cancel() {
        finish(new ApiFailure('cancelled', 'request_cancelled'))
      }
      function disposeRead() {
        finish(new ApiFailure('cancelled', 'controller_disposed'))
      }
      function check() {
        if (disposed) return disposeRead()
        if (signal?.aborted) return cancel()
        if (generation !== view.generation)
          return finish(new ApiFailure('cancelled', 'context_changed'))
        if (view.phase !== 'signed-in' || !csrf)
          return finish(new ApiFailure('client', 'authentication_required'))
        if (view.pending === 'logout')
          return finish(new ApiFailure('client', 'session_action_pending'))
        if (
          view.pending !== 'initialize' &&
          view.pending !== 'login' &&
          view.connection === 'ready'
        )
          finish()
      }
      subscribers.add(check)
      signal?.addEventListener('abort', cancel, { once: true })
      lifetime.signal.addEventListener('abort', disposeRead, { once: true })
      const timer = setTimeout(() => finish(new ApiFailure('timeout', 'response_timeout')), timeout)
      check()
    })
  }
  const api = {
    request<T>(path: string, settings: RequestOptions<T>) {
      requireSignedIn()
      const write = (settings.method ?? 'GET') !== 'GET'
      const handshaking = view.pending === 'initialize' || view.pending === 'login'
      if (view.pending === 'logout' || (write && handshaking))
        throw new ApiFailure('client', 'session_action_pending')
      if (write && settings.protection !== 'lease')
        throw new ApiFailure('client', 'business_lease_required')
      if (write && view.compatible !== true)
        throw new ApiFailure('client', 'client_version_mismatch')
      if (settings.protection === 'none' || settings.protection === 'csrf')
        throw new ApiFailure('client', 'invalid_business_protection')
      if (!write && (handshaking || view.connection !== 'ready')) {
        const timeout = settings.timeoutMs ?? 15_000
        if (!Number.isFinite(timeout) || timeout <= 0)
          throw new ApiFailure('client', 'invalid_request')
        const generation = view.generation
        const deadline = performance.now() + timeout
        const captured = { ...settings, query: settings.query ? { ...settings.query } : undefined }
        return waitForReadReady(generation, settings.signal, timeout).then(() => {
          if (generation !== view.generation) throw new ApiFailure('cancelled', 'context_changed')
          const remaining = deadline - performance.now()
          if (remaining <= 0) throw new ApiFailure('timeout', 'response_timeout')
          return business.request(path, { ...captured, timeoutMs: remaining })
        })
      }
      return business.request(path, settings)
    },
  }

  async function run<T>(action: SessionAction, operation: () => Promise<T>): Promise<T> {
    if (disposed) throw new ApiFailure('cancelled', 'controller_disposed')
    if (view.pending) throw new ApiFailure('client', 'session_action_pending')
    publish({ pending: action, error: null })
    try {
      const result = await operation()
      if (disposed) throw new ApiFailure('cancelled', 'controller_disposed')
      return result
    } catch (error) {
      const failure = asApiFailure(error)
      handleFailure(failure)
      throw failure
    } finally {
      publish({ pending: null })
    }
  }

  async function bootstrap() {
    const generation = view.generation
    const result = await transport.request('/session/bootstrap', {
      protection: 'none',
      signal: lifetime.signal,
      decode: decodeCsrf,
    })
    if (disposed || generation !== view.generation)
      throw new ApiFailure('cancelled', 'context_changed')
    csrf = result.csrf_token
  }
  function requireSignedIn() {
    if (view.phase !== 'signed-in' || !csrf)
      throw new ApiFailure('client', 'authentication_required')
  }
  async function readSession() {
    const result = await transport.request('/session', {
      signal: lifetime.signal,
      decode: decodeSession,
    })
    if (disposed) throw new ApiFailure('cancelled', 'controller_disposed')
    if (!result.authenticated) {
      forgetSession(null, 'signed-out')
      return result
    }
    publish({ phase: 'signed-in', session: result, connection: 'ready' })
    return result
  }
  async function readLease() {
    const result = await transport.request('/edit-lease', {
      query: { tab_id: tabId },
      signal: lifetime.signal,
      decode: decodeLease,
    })
    publish({ lease: result, connection: 'ready' })
    return result
  }
  async function checkApplication() {
    if (!options.build) return true
    const result = await transport.request('/application', {
      signal: lifetime.signal,
      decode: decodeApplication,
    })
    const compatible =
      result.compatible &&
      result.build_id === options.build.buildId &&
      result.api_schema_sha256 === options.build.schemaSha256 &&
      result.frontend_schema_sha256 === options.build.schemaSha256
    publish({
      compatible,
      lease: null,
      error: compatible ? null : new ApiFailure('client', 'frontend_unavailable'),
    })
    return compatible
  }
  async function leaseAction(
    action: 'acquire' | 'heartbeat' | 'release' | 'takeover',
    confirmed?: true,
  ) {
    return run(action, async () => {
      requireSignedIn()
      if (action !== 'release' && view.compatible !== true)
        throw new ApiFailure('client', 'client_version_mismatch')
      const previous = view.lease
      if (
        (action === 'heartbeat' || action === 'release') &&
        (!previous?.writable || previous.epoch < 1)
      )
        throw new ApiFailure('client', 'lease_conflict')
      if (action === 'takeover' && confirmed !== true)
        throw new ApiFailure('client', 'takeover_confirmation_required')
      if (action === 'release' || action === 'takeover')
        publish({ lease: null, generation: view.generation + 1 })
      const body =
        action === 'heartbeat' || action === 'release'
          ? { tab_id: tabId, epoch: previous?.epoch }
          : action === 'takeover'
            ? { tab_id: tabId, confirmed: true }
            : { tab_id: tabId }
      const result = await transport.request(`/edit-lease/${action}`, {
        method: 'POST',
        protection: 'csrf',
        body,
        signal: lifetime.signal,
        decode: decodeLease,
      })
      publish({ lease: result, connection: 'ready' })
      return result
    })
  }

  return {
    api,
    snapshot,
    subscribe(subscriber: (state: Readonly<SessionView>) => void) {
      subscribers.add(subscriber)
      subscriber(snapshot())
      return () => subscribers.delete(subscriber)
    },
    initialize() {
      return run('initialize', async () => {
        publish({
          lease: null,
          compatible: options.build ? null : true,
          generation: view.generation + 1,
        })
        await bootstrap()
        try {
          const state = await readSession()
          if (state.authenticated && (await checkApplication())) await readLease()
        } catch (error) {
          if (error instanceof ApiFailure && error.status === 401) {
            forgetSession(null, 'signed-out')
            return snapshot()
          }
          throw error
        }
        return snapshot()
      })
    },
    login(password: string) {
      return run('login', async () => {
        if (view.phase !== 'signed-out') throw new ApiFailure('client', 'initialize_before_login')
        publish({ generation: view.generation + 1, lease: null })
        await bootstrap()
        const response = await transport.request('/session/login', {
          method: 'POST',
          protection: 'csrf',
          body: { password },
          signal: lifetime.signal,
          decode: decodeCsrf,
        })
        csrf = response.csrf_token
        const state = await readSession()
        if (!state.authenticated) throw new ApiFailure('http', 'authentication_required', 401)
        if (await checkApplication()) await readLease()
        return snapshot()
      })
    },
    logout() {
      return run('logout', async () => {
        requireSignedIn()
        publish({ lease: null, generation: view.generation + 1 })
        const result = await transport.request('/session/logout', {
          method: 'POST',
          protection: 'csrf',
          signal: lifetime.signal,
          decode: decodeSession,
        })
        if (result.authenticated) throw new ApiFailure('protocol', 'invalid_logout_response')
        forgetSession(null, 'signed-out')
        return snapshot()
      })
    },
    refresh() {
      return run('refresh', async () => {
        requireSignedIn()
        const result = await transport.request('/session/refresh', {
          method: 'POST',
          protection: 'csrf',
          signal: lifetime.signal,
          decode: decodeSession,
        })
        if (!result.authenticated) {
          forgetSession(null, 'signed-out')
          return snapshot()
        }
        publish({ session: result, connection: 'ready' })
        return snapshot()
      })
    },
    acquire: () => leaseAction('acquire'),
    heartbeat: () => leaseAction('heartbeat'),
    release: () => leaseAction('release'),
    takeover: (confirmed: true) => leaseAction('takeover', confirmed),
    suspend() {
      publish({ lease: null, connection: 'unconfirmed', generation: view.generation + 1 })
    },
    dispose() {
      disposed = true
      csrf = null
      lifetime.abort()
      subscribers.clear()
      view = {
        ...view,
        lease: null,
        session: null,
        phase: 'unknown',
        connection: 'unconfirmed',
        generation: view.generation + 1,
      }
    },
  }
}

export type SessionController = ReturnType<typeof createSessionController>
