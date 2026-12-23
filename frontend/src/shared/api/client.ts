import { ApiFailure } from './errors'
import { objectValue } from './validation'
import { readImage } from './imageResponse'
import { readReport } from './reportResponse'

export interface AccessSnapshot {
  generation: number
  csrfToken: string | null
  tabId: string
  leaseEpoch: number | null
}

export interface RequestOptions<T> {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  protection?: 'none' | 'session' | 'csrf' | 'lease'
  query?: Readonly<Record<string, string | number | boolean | undefined>>
  body?: unknown
  upload?: FormData
  idempotencyKey?: string
  timeoutMs?: number
  signal?: AbortSignal
  response?: 'json' | 'image' | 'report'
  decode: (value: unknown) => T
}

export interface ClientOptions {
  access: () => AccessSnapshot
  fetch?: typeof fetch
  onFailure?: (error: ApiFailure, access: AccessSnapshot) => void
  build?: { buildId: string; schemaSha256: string }
}

function safeRequestId(value: unknown): string | null {
  return typeof value === 'string' && /^[A-Za-z0-9._-]{1,128}$/.test(value) ? value : null
}

function retryAfter(value: string | null): number | null {
  if (value === null || !/^\d{1,8}$/.test(value)) return null
  return Number(value)
}

function endpoint(path: string, query: RequestOptions<unknown>['query']): string {
  if (
    !path.startsWith('/') ||
    path
      .slice(1)
      .split('/')
      .some((segment) => !/^[A-Za-z0-9_-][A-Za-z0-9._-]*$/.test(segment))
  )
    throw new ApiFailure('client', 'invalid_endpoint')
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query ?? {}))
    if (value !== undefined) params.set(key, String(value))
  const suffix = params.toString()
  return `/api/v1${path}${suffix ? `?${suffix}` : ''}`
}

export function createApiClient(options: ClientOptions) {
  const send = options.fetch ?? ((...args: Parameters<typeof fetch>) => globalThis.fetch(...args))

  async function request<T>(path: string, settings: RequestOptions<T>): Promise<T> {
    const method = settings.method ?? 'GET'
    const protection = settings.protection ?? 'session'
    const access = { ...options.access() }
    const timeout = settings.timeoutMs ?? 15_000
    if (
      !Number.isFinite(timeout) ||
      timeout <= 0 ||
      (settings.body !== undefined && settings.upload !== undefined) ||
      (method === 'GET' && (settings.body !== undefined || settings.upload !== undefined)) ||
      ((settings.response === 'image' || settings.response === 'report') && method !== 'GET')
    )
      throw new ApiFailure('client', 'invalid_request')
    if (method !== 'GET' && protection !== 'csrf' && protection !== 'lease')
      throw new ApiFailure('client', 'csrf_required')
    if ((protection === 'csrf' || protection === 'lease') && !access.csrfToken)
      throw new ApiFailure('client', 'csrf_invalid')
    if (
      protection === 'lease' &&
      (access.leaseEpoch === null ||
        !Number.isSafeInteger(access.leaseEpoch) ||
        access.leaseEpoch < 1)
    )
      throw new ApiFailure('client', 'lease_conflict')
    const url = endpoint(path, settings.query)
    const headers = new Headers({
      Accept:
        settings.response === 'image'
          ? 'image/png,image/jpeg,image/webp,image/bmp'
          : settings.response === 'report'
            ? 'application/zip,image/png,application/vnd.openxmlformats-officedocument.wordprocessingml.document'
            : 'application/json',
    })
    if (options.build) {
      headers.set('X-Client-Build-ID', options.build.buildId)
      headers.set('X-API-Schema-SHA256', options.build.schemaSha256)
    }
    if (protection === 'csrf' || protection === 'lease')
      headers.set('X-CSRF-Token', access.csrfToken ?? '')
    if (protection === 'lease') {
      headers.set('X-Tab-ID', access.tabId)
      headers.set('X-Lease-Epoch', String(access.leaseEpoch))
    }
    if (settings.idempotencyKey !== undefined) {
      if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(settings.idempotencyKey))
        throw new ApiFailure('client', 'invalid_idempotency_key')
      headers.set('Idempotency-Key', settings.idempotencyKey)
    }
    let body: string | FormData | undefined
    if (settings.upload) body = settings.upload
    else if (settings.body !== undefined) {
      try {
        body = JSON.stringify(settings.body)
      } catch {
        throw new ApiFailure('client', 'invalid_request_body')
      }
      headers.set('Content-Type', 'application/json')
    }
    const controller = new AbortController()
    let timedOut = false
    const cancel = () => controller.abort()
    if (settings.signal?.aborted) throw new ApiFailure('cancelled', 'request_cancelled')
    settings.signal?.addEventListener('abort', cancel, { once: true })
    const timer = setTimeout(() => {
      timedOut = true
      controller.abort()
    }, timeout)
    try {
      const response = await send(url, {
        method,
        headers,
        body,
        signal: controller.signal,
        credentials: 'same-origin',
        cache: 'no-store',
        redirect: 'error',
        mode: 'same-origin',
      })
      if (
        response.ok &&
        settings.response !== 'image' &&
        settings.response !== 'report' &&
        !/^application\/json(?:\s*;|$)/i.test(response.headers.get('Content-Type') ?? '')
      )
        throw new ApiFailure('protocol', 'invalid_response', response.status)
      let payload: unknown
      if (response.ok && settings.response === 'image') payload = await readImage(response)
      else if (response.ok && settings.response === 'report') payload = await readReport(response)
      else
        try {
          payload = JSON.parse(await response.text())
        } catch (error) {
          if (controller.signal.aborted) throw error
          if (response.ok)
            throw new ApiFailure(
              'protocol',
              'invalid_response',
              response.status,
              safeRequestId(response.headers.get('X-Request-ID')),
            )
          payload = null
        }
      if (!response.ok) {
        let code = response.status === 401 ? 'authentication_required' : 'http_error'
        let requestId = safeRequestId(response.headers.get('X-Request-ID'))
        let details: Record<string, unknown> | undefined
        try {
          const errorBody = objectValue(payload)
          if (typeof errorBody.code === 'string' && /^[a-z][a-z0-9_]{0,79}$/.test(errorBody.code))
            code = errorBody.code
          requestId = requestId ?? safeRequestId(errorBody.request_id)
          if (errorBody.details != null) details = objectValue(errorBody.details)
        } catch {
          /* Error bodies from proxies are untrusted; never echo their contents. */
        }
        const failure = new ApiFailure(
          'http',
          code,
          response.status,
          requestId,
          retryAfter(response.headers.get('Retry-After')),
          details,
        )
        throw failure
      }
      if (controller.signal.aborted)
        throw new ApiFailure(
          timedOut ? 'timeout' : 'cancelled',
          timedOut ? 'response_timeout' : 'request_cancelled',
        )
      if (protection !== 'none' && options.access().generation !== access.generation)
        throw new ApiFailure('cancelled', 'context_changed')
      try {
        return settings.decode(payload)
      } catch (error) {
        if (error instanceof ApiFailure) throw error
        throw new ApiFailure('protocol', 'invalid_response', response.status)
      }
    } catch (error) {
      const failure = controller.signal.aborted
        ? new ApiFailure(
            timedOut ? 'timeout' : 'cancelled',
            timedOut ? 'response_timeout' : 'request_cancelled',
          )
        : error instanceof ApiFailure
          ? error
          : new ApiFailure('network', 'connection_unconfirmed')
      if (protection !== 'none') options.onFailure?.(failure, access)
      throw failure
    } finally {
      clearTimeout(timer)
      settings.signal?.removeEventListener('abort', cancel)
    }
  }
  return { request }
}

export type ApiClient = ReturnType<typeof createApiClient>
