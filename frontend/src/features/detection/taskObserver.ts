import { asApiFailure, ApiFailure } from '@/shared/api/errors'
import { createRequestScope } from '@/shared/api/requestScope'
import type { DetectionApi, TaskDetail } from './detectionApi'

export function isTaskActive(task: TaskDetail): boolean {
  return task.status === 'queued' || task.status === 'running'
}

// Observation owns no task cancellation: changing a page only aborts its reads.
export function createTaskObserver(
  api: Pick<DetectionApi, 'task'>,
  callbacks: {
    result: (task: TaskDetail) => void
    failure: (error: ApiFailure) => void
  },
) {
  const scope = createRequestScope()
  let timer: ReturnType<typeof setTimeout> | null = null
  let current: string | null = null
  let paused = false
  let disposed = false
  let generation = 0
  function clear() {
    generation++
    if (timer !== null) clearTimeout(timer)
    timer = null
    scope.dispose()
  }
  async function read(task: string, version: number) {
    if (paused || disposed || version !== generation) return
    const ticket = scope.begin()
    try {
      const result = ticket.accept(await api.task(task, ticket.signal))
      if (version !== generation || paused || disposed) return
      if (result.task_id !== task) throw new ApiFailure('protocol', 'invalid_response')
      callbacks.result(result)
      if (version === generation && !paused && !disposed && isTaskActive(result))
        timer = setTimeout(() => {
          void read(task, version)
        }, 1500)
    } catch (error) {
      if (version === generation && ticket.isCurrent() && !paused && !disposed)
        callbacks.failure(asApiFailure(error))
      // No automatic retry after failure; retain the task ID for explicit refresh.
    }
  }
  return {
    observe(task: string, startPaused = false) {
      clear()
      current = task
      paused = startPaused
      void read(task, generation)
    },
    pause() {
      paused = true
      clear()
    },
    resume() {
      if (disposed) return
      paused = false
      clear()
      if (current) void read(current, generation)
    },
    stop() {
      current = null
      clear()
    },
    dispose() {
      disposed = true
      current = null
      clear()
    },
  }
}
