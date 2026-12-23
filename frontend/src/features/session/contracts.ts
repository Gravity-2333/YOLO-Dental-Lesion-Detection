import type { components } from '@/shared/api/generated/schema'
import {
  booleanValue,
  integerValue,
  invalidResponse,
  objectValue,
  tokenValue,
  utcValue,
} from '@/shared/api/validation'

export type CsrfState = components['schemas']['CsrfState']
export type SessionState = components['schemas']['SessionState']
export type LeaseState = components['schemas']['LeaseState']

export function decodeApplication(
  value: unknown,
): Pick<
  components['schemas']['ApplicationMetadata'],
  'build_id' | 'api_schema_sha256' | 'frontend_schema_sha256' | 'compatible'
> {
  const data = objectValue(value)
  const build = data.build_id
  if (
    build !== null &&
    (typeof build !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(build))
  )
    return invalidResponse()
  const schema = data.api_schema_sha256
  const frontendSchema = data.frontend_schema_sha256
  if (
    typeof schema !== 'string' ||
    !/^[0-9a-f]{64}$/.test(schema) ||
    (frontendSchema !== null &&
      (typeof frontendSchema !== 'string' || !/^[0-9a-f]{64}$/.test(frontendSchema)))
  )
    return invalidResponse()
  return {
    build_id: build,
    api_schema_sha256: schema,
    frontend_schema_sha256: frontendSchema,
    compatible: booleanValue(data.compatible),
  }
}

export function decodeCsrf(value: unknown): CsrfState {
  return { csrf_token: tokenValue(objectValue(value).csrf_token) }
}

export function decodeSession(value: unknown): SessionState {
  const data = objectValue(value)
  const authenticated = booleanValue(data.authenticated)
  if (!authenticated) return { authenticated: false, expires_at: null, absolute_expires_at: null }
  const expires = utcValue(data.expires_at)
  const absolute = utcValue(data.absolute_expires_at)
  if (Date.parse(expires) > Date.parse(absolute)) return invalidResponse()
  return { authenticated, expires_at: expires, absolute_expires_at: absolute }
}

export function decodeLease(value: unknown): LeaseState {
  const data = objectValue(value)
  const writable = booleanValue(data.writable)
  const epoch = integerValue(data.epoch, writable ? 1 : 0)
  const expires =
    data.expires_at === null || data.expires_at === undefined ? null : utcValue(data.expires_at)
  if (writable && expires === null) return invalidResponse()
  return { writable, epoch, expires_at: expires }
}
