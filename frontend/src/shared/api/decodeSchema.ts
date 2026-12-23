import definitions from './generated/response-schemas.json'
import type { components } from './generated/schema'
import { invalidResponse } from './validation'

const schemas: Readonly<Record<string, unknown>> = definitions
function record(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

// Supported constraints are checked by the generator; new keywords stop generation.
function matches(schema: unknown, value: unknown, depth = 0): boolean {
  if (depth > 64) return false
  if (typeof schema === 'boolean') return schema
  const rule = record(schema)
  if (!rule) return false
  if (
    typeof rule.$ref === 'string' &&
    !matches(schemas[rule.$ref.replace('#/components/schemas/', '')], value, depth + 1)
  )
    return false
  if (Array.isArray(rule.anyOf) && !rule.anyOf.some((part) => matches(part, value, depth + 1)))
    return false
  if (
    Array.isArray(rule.oneOf) &&
    rule.oneOf.filter((part) => matches(part, value, depth + 1)).length !== 1
  )
    return false
  if (Object.hasOwn(rule, 'const') && value !== rule.const) return false
  if (Array.isArray(rule.enum) && !rule.enum.includes(value)) return false
  if (rule.type === 'null' && value !== null) return false
  if (rule.type === 'boolean' && typeof value !== 'boolean') return false
  if (rule.type === 'string') {
    if (typeof value !== 'string') return false
    const length = Array.from(value).length
    if (typeof rule.minLength === 'number' && length < rule.minLength) return false
    if (typeof rule.maxLength === 'number' && length > rule.maxLength) return false
    if (typeof rule.pattern === 'string' && !new RegExp(rule.pattern, 'u').test(value)) return false
    if (
      rule.format === 'date-time' &&
      (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(value) ||
        !Number.isFinite(Date.parse(value)))
    )
      return false
  }
  if (rule.type === 'number' || rule.type === 'integer') {
    if (typeof value !== 'number' || !Number.isFinite(value)) return false
    if (rule.type === 'integer' && !Number.isSafeInteger(value)) return false
    if (typeof rule.minimum === 'number' && value < rule.minimum) return false
    if (typeof rule.maximum === 'number' && value > rule.maximum) return false
    if (typeof rule.exclusiveMinimum === 'number' && value <= rule.exclusiveMinimum) return false
    if (typeof rule.exclusiveMaximum === 'number' && value >= rule.exclusiveMaximum) return false
  }
  if (rule.type === 'array') {
    if (!Array.isArray(value)) return false
    if (typeof rule.minItems === 'number' && value.length < rule.minItems) return false
    if (typeof rule.maxItems === 'number' && value.length > rule.maxItems) return false
    if (rule.items !== undefined && !value.every((item) => matches(rule.items, item, depth + 1)))
      return false
  }
  if (rule.type === 'object') {
    const data = record(value)
    if (!data) return false
    const properties = record(rule.properties) ?? {}
    if (
      Array.isArray(rule.required) &&
      rule.required.some((key) => typeof key !== 'string' || !Object.hasOwn(data, key))
    )
      return false
    for (const [key, item] of Object.entries(data)) {
      if (Object.hasOwn(properties, key)) {
        if (!matches(properties[key], item, depth + 1)) return false
      } else if (
        rule.additionalProperties === false ||
        (typeof rule.additionalProperties === 'object' &&
          !matches(rule.additionalProperties, item, depth + 1))
      )
        return false
    }
  }
  return true
}

export function decodeSchema<K extends keyof components['schemas'] & keyof typeof definitions>(
  name: K,
  value: unknown,
): components['schemas'][K] {
  if (!Object.hasOwn(schemas, name) || !matches(schemas[name], value)) return invalidResponse()
  // The full response is validated against its generated canonical schema above.
  return value as components['schemas'][K]
}
