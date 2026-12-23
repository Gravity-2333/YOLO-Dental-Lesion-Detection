import { readFileSync, writeFileSync } from 'node:fs'

const document = JSON.parse(
  readFileSync(new URL('../../docs/api/openapi.json', import.meta.url), 'utf8'),
)
const roots = [
  'CaseFilterOptions',
  'LegacyConversationLifecycleChanged',
  'LegacyConversationRenamed',
  'ConversationHistory',
  'ChatAccepted',
  'SettingsDetail',
  'MaintenanceStatus',
  'LegacyConversationDetail',
  'Page_LegacyConversationSummary_',
  'ConversationDetail',
  'Page_ConversationSummary_',
  'ReportAccepted',
  'AdviceAccepted',
  'AdviceDetail',
  'Page_AdviceDetail_',
  'HistoryLifecycleState',
  'HistoryBatchPreview',
  'HistoryBatchResult',
  'ReportLifecycleState',
  'LegacyHistoryDetail',
  'Page_LegacyHistorySummary_',
  'ReportDetail',
  'Page_ReportDetail_',
  'Patient',
  'Page_Patient_',
  'ModelCatalog',
  'UploadBatch',
  'TaskAccepted',
  'TaskDetail',
  'Page_TaskDetail_',
  'RawResult',
  'FormalResult',
  'DraftState',
  'DiscardedDraft',
  'DraftRecoverySource',
  'RestoredDraft',
  'CaseLifecycleState',
  'CaseSummary',
  'CaseDetail',
  'Page_CaseSummary_',
]
const schemas = {}
const supported = new Set([
  '$ref',
  'type',
  'properties',
  'required',
  'additionalProperties',
  'items',
  'anyOf',
  'oneOf',
  'enum',
  'const',
  'minimum',
  'maximum',
  'exclusiveMinimum',
  'exclusiveMaximum',
  'minLength',
  'maxLength',
  'pattern',
  'minItems',
  'maxItems',
  'format',
  'title',
  'description',
  'default',
  'discriminator',
  'writeOnly',
  'contentMediaType',
])
function visit(schema) {
  if (typeof schema === 'boolean') return
  if (
    schema.type &&
    !['null', 'boolean', 'number', 'integer', 'string', 'object', 'array'].includes(schema.type)
  )
    throw new Error(`Unsupported response type: ${schema.type}`)
  for (const key of Object.keys(schema))
    if (!supported.has(key)) throw new Error(`Unsupported response constraint: ${key}`)
  if (schema.format && schema.format !== 'date-time')
    throw new Error(`Unsupported format: ${schema.format}`)
  if (schema.$ref) {
    const name = schema.$ref.replace('#/components/schemas/', '')
    if (schema.$ref !== `#/components/schemas/${name}`) throw new Error('Unsupported reference')
    include(name)
  }
  for (const child of Object.values(schema.properties ?? {})) visit(child)
  for (const child of [...(schema.anyOf ?? []), ...(schema.oneOf ?? [])]) visit(child)
  if (schema.items) visit(schema.items)
  if (typeof schema.additionalProperties === 'object') visit(schema.additionalProperties)
}
function include(name) {
  if (Object.hasOwn(schemas, name)) return
  const schema = document.components.schemas[name]
  if (!schema) throw new Error(`Missing response schema: ${name}`)
  schemas[name] = schema
  visit(schema)
}
roots.forEach(include)
writeFileSync(
  new URL('../src/shared/api/generated/response-schemas.json', import.meta.url),
  JSON.stringify(schemas, null, 2) + '\n',
)
console.log(`Generated ${Object.keys(schemas).length} response schemas from OpenAPI`)
