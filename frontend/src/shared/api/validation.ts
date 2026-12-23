import { ApiFailure } from './errors'

export function invalidResponse(): never {
  throw new ApiFailure('protocol', 'invalid_response')
}

export function objectValue(value: unknown): Record<string, unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return invalidResponse()
  return value as Record<string, unknown>
}

export function booleanValue(value: unknown): boolean {
  if (typeof value !== 'boolean') return invalidResponse()
  return value
}

export function integerValue(value: unknown, minimum: number): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < minimum)
    return invalidResponse()
  return value
}

export function tokenValue(value: unknown): string {
  if (typeof value !== 'string' || !/^[A-Za-z0-9_-]{16,256}$/.test(value)) return invalidResponse()
  return value
}

export function utcValue(value: unknown): string {
  if (
    typeof value !== 'string' ||
    !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(value) ||
    !Number.isFinite(Date.parse(value))
  )
    return invalidResponse()
  return value
}
