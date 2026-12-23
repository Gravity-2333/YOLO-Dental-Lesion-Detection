import type { HistoryTask } from './taskHistoryApi'
export const taskStatuses: Record<HistoryTask['status'], string> = {
  queued: '排队中',
  running: '执行中',
  succeeded: '完成',
  partial: '部分完成',
  failed: '失败',
  cancelled: '已取消后续影像',
  interrupted: '进程中断',
}
export const persistenceStatuses: Record<
  HistoryTask['items'][number]['persistence_status'],
  string
> = {
  not_requested: '未保存为病例',
  pending: '等待保存',
  saved: '已保存病例',
  failed: '保存失败',
}
