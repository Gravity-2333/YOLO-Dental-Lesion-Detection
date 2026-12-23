import type { HistoryState } from 'vue-router'

export type WorkbenchPosition = {
  task: string
  ordinal: number
  model: string
  page: number
  returnToBatch?: true
  /** Last page containing the selected task, if different from the displayed page. */
  taskPage?: number
}

export function readWorkbenchPosition(state: HistoryState): WorkbenchPosition | null {
  const value = state.workbenchPosition
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const { task, ordinal, model, page, taskPage } = value
  if (
    typeof task !== 'string' ||
    !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(task) ||
    typeof ordinal !== 'number' ||
    !Number.isSafeInteger(ordinal) ||
    ordinal < 0 ||
    typeof model !== 'string' ||
    typeof page !== 'number' ||
    !Number.isSafeInteger(page) ||
    page < 1
  )
    return null
  const position: WorkbenchPosition = { task, ordinal, model, page }
  if (value.returnToBatch === true) position.returnToBatch = true
  if (
    typeof taskPage === 'number' &&
    Number.isSafeInteger(taskPage) &&
    taskPage > 0 &&
    taskPage !== page
  )
    position.taskPage = taskPage
  return position
}
