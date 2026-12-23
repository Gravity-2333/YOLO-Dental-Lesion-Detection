export type FailureKind = 'http' | 'network' | 'timeout' | 'cancelled' | 'protocol' | 'client'
export type RecoveryAction =
  'sign-in' | 'reload-session' | 'reload-result' | 'check-lease' | 'wait' | 'retry' | 'none'

const messages: Record<string, [string, RecoveryAction]> = {
  invalid_review_context: ['复核上下文不一致，请重新打开对应结果。', 'reload-result'],
  review_no_changes: ['当前没有待提交的复核修改。', 'none'],
  draft_restore_blocked: ['存在新草稿，请先提交复核或明确放弃，再恢复回收内容。', 'none'],
  image_dimensions_mismatch: ['影像尺寸与检测结果不一致，请重新加载并核对来源。', 'reload-result'],
  image_decode_failed: ['影像无法解码，请重新加载或检查保存的影像。', 'reload-result'],
  authentication_required: ['会话已失效，请重新登录。', 'sign-in'],
  authentication_failed: ['密码不正确，请重试。', 'sign-in'],
  csrf_invalid: ['请求校验已失效，请重新确认会话。', 'reload-session'],
  operation_forbidden: ['当前操作不允许，请检查访问地址和权限。', 'none'],
  resource_not_found: ['记录不存在或当前不可访问。', 'reload-result'],
  revision_conflict: ['结果已有新版本，请重新加载后确认。', 'reload-result'],
  case_recycled: ['病例已在回收站，请先恢复病例再修改或保存。', 'reload-result'],
  conversation_recycled: ['对话已在回收站，请先恢复后再修改。', 'reload-result'],
  conversation_in_progress: ['对话正在生成或取消中，结束后才能回收。', 'wait'],
  draft_pending: ['存在未提交草稿，请先提交复核，或明确保存原始/上次正式结果并保留草稿。', 'none'],
  lease_conflict: ['编辑权限已变更，当前已转为只读。', 'check-lease'],
  maintenance_conflict: ['工作区正在维护，请稍后重新确认状态。', 'wait'],
  task_busy: ['已有检测任务正在执行，请查看当前任务。', 'wait'],
  task_state_conflict: ['任务状态已变化，请重新加载。', 'reload-result'],
  report_state_conflict: ['报告尚未完成或状态已变化，请重新加载。', 'reload-result'],
  report_in_progress: ['报告仍在生成，请在生成结束后再调整回收状态。', 'wait'],
  report_recycle_conflict: ['报告回收状态已变化，请核对服务器状态后再操作。', 'reload-result'],
  batch_detection_in_progress: ['本批检测尚未结束，请等待完成、取消或中断后再导出。', 'wait'],
  advice_state_conflict: ['建议状态已变化，请重新加载。', 'reload-result'],
  advice_version_conflict: ['建议与所选结果版本不一致，请核对版本。', 'reload-result'],
  patient_archived: ['患者已归档，请先恢复档案或选择其他患者。', 'reload-result'],
  idempotency_conflict: ['此操作标识已用于其他内容，请核对原操作。', 'none'],
  upload_too_large: ['影像超过上传限制，请检查文件大小和数量。', 'none'],
  validation_error: ['提交内容不符合要求，请检查输入。', 'none'],
  rate_limited: ['请求过于频繁，请稍后重试。', 'wait'],
  capability_unavailable: ['此功能尚未就绪，请检查主机状态。', 'none'],
  model_unavailable: ['所选模型不可用，请检查模型状态。', 'none'],
  cuda_unavailable: ['主机当前无法使用 CUDA，本次检测未受理。', 'none'],
  internal_error: ['主机未能完成操作，请先查询状态再决定是否重试。', 'retry'],
  client_version_mismatch: ['页面版本已过期，请重新加载后再编辑。', 'reload-session'],
  frontend_unavailable: ['前后端构建尚未就绪，当前只能查看。', 'none'],
}

export class ApiFailure extends Error {
  readonly recovery: RecoveryAction

  constructor(
    readonly kind: FailureKind,
    readonly code: string,
    readonly status: number | null = null,
    readonly requestId: string | null = null,
    readonly retryAfterSeconds: number | null = null,
    // Validate operation-specific fields against the request before use. Never render raw details.
    readonly details: Readonly<Record<string, unknown>> = {},
  ) {
    const fallback: Record<FailureKind, [string, RecoveryAction]> = {
      http: ['服务未能完成请求，请核对当前状态。', 'none'],
      network: ['暂时无法连接主机。写入可能已受理，请先查询状态。', 'retry'],
      timeout: ['等待响应超时。后台操作可能仍在执行，请先查询状态。', 'retry'],
      cancelled: ['已停止等待本次响应，后台操作不一定已取消。', 'none'],
      protocol: ['主机返回内容与接口契约不一致，请检查前后端版本。', 'none'],
      client: ['当前不能提交此操作，请先确认会话与编辑权限。', 'none'],
    }
    const [message, recovery] =
      (Object.hasOwn(messages, code) ? messages[code] : undefined) ?? fallback[kind]
    super(message)
    this.name = 'ApiFailure'
    this.recovery = recovery
  }
}

export function asApiFailure(error: unknown): ApiFailure {
  return error instanceof ApiFailure ? error : new ApiFailure('network', 'connection_unconfirmed')
}

export function canKeepReadSnapshot(error: ApiFailure) {
  return (
    error.kind === 'network' ||
    error.kind === 'timeout' ||
    error.status === 429 ||
    (error.status !== null && error.status >= 500)
  )
}

export function readFailureMessage(error: ApiFailure) {
  if (error.kind === 'network') return '暂时无法连接主机，请检查连接后重试。'
  if (error.kind === 'timeout') return '等待读取超时，请重试。'
  if (error.code === 'internal_error') return '主机暂时无法返回数据，请稍后重试。'
  return error.message
}
