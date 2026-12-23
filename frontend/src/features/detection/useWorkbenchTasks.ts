import { computed, onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { asApiFailure, type ApiFailure } from '@/shared/api/errors'
import { createRequestScope } from '@/shared/api/requestScope'
import { readAvailablePage } from '@/shared/api/pagination'
import { readWorkbenchPosition, type WorkbenchPosition } from '@/shared/workbenchPosition'
import type { DetectionApi, TaskDetail } from './detectionApi'
import { createTaskObserver, isTaskActive } from './taskObserver'

export function useWorkbenchTasks(api: DetectionApi) {
  const route = useRoute()
  const history = useRouter().options.history
  const restored = readWorkbenchPosition(history.state)
  const returnToResult = history.state.focusWorkbenchResult === true ? restored?.task : undefined
  const tasks = shallowRef<TaskDetail[]>([])
  const selected = shallowRef<TaskDetail | null>(null)
  const ordinal = ref(0)
  const preferredModelId = ref('')
  const lastSelections = new Map<string, Pick<WorkbenchPosition, 'ordinal' | 'model'>>()
  const page = ref(restored?.page ?? 1)
  const lastTaskPage = ref<number>()
  const requestedPage = ref(page.value)
  const total = ref(0)
  const loading = ref(false)
  const checking = ref(false)
  const listError = shallowRef<ApiFailure | null>(null)
  const detailError = shallowRef<ApiFailure | null>(null)
  const listScope = createRequestScope()
  const lifetime = new AbortController()
  const cancelling = ref(false)
  const requestedTask = ref<string | null>(null)
  const activity = shallowRef<TaskDetail | null>(null)
  const backgroundError = shallowRef<ApiFailure | null>(null)
  let checkRecentActivity = page.value > 1
  let detailVersion = 0
  function updateActivity(task: TaskDetail) {
    if (isTaskActive(task) || activity.value?.task_id === task.task_id) activity.value = task
  }
  function updateRow(task: TaskDetail) {
    updateActivity(task)
    if (tasks.value.some((value) => value.task_id === task.task_id))
      tasks.value = tasks.value.map((value) => (value.task_id === task.task_id ? task : value))
  }
  function receive(task: TaskDetail) {
    detailVersion++
    checking.value = false
    selected.value = task
    updateRow(task)
    const current = task.items.find((value) => value.ordinal === ordinal.value) ?? task.items[0]
    ordinal.value = current?.ordinal ?? 0
    // A partial or unfinished image must not change the model chosen for the batch.
    if (
      !preferredModelId.value ||
      (task.model_ids?.length && !task.model_ids.includes(preferredModelId.value))
    )
      preferredModelId.value =
        task.model_ids?.[0] ?? current?.result_refs?.models?.[0]?.model_id ?? ''
  }
  const observer = createTaskObserver(api, {
    result: (task) => {
      detailError.value = null
      receive(task)
    },
    failure: (failure) => {
      checking.value = false
      detailError.value = failure
    },
  })
  const item = computed(
    () => selected.value?.items.find((value) => value.ordinal === ordinal.value) ?? null,
  )
  const availableModels = computed(() => item.value?.result_refs?.models ?? [])
  const model = computed(
    () =>
      availableModels.value.find((value) => value.model_id === preferredModelId.value) ??
      availableModels.value[0] ??
      null,
  )
  const modelId = computed({
    get: () => model.value?.model_id ?? '',
    set: (id: string) => {
      if (availableModels.value.some((entry) => entry.model_id === id)) preferredModelId.value = id
    },
  })
  const position = computed<WorkbenchPosition | null>(() =>
    requestedTask.value
      ? {
          task: requestedTask.value,
          ordinal: ordinal.value,
          model: preferredModelId.value,
          page: page.value,
          ...(lastTaskPage.value && lastTaskPage.value !== page.value
            ? { taskPage: lastTaskPage.value }
            : {}),
        }
      : null,
  )
  function remember(focusResult: boolean) {
    if (!position.value || history.location !== route.fullPath) return
    history.replace(history.location, {
      ...history.state,
      workbenchPosition: position.value,
      focusWorkbenchResult: focusResult,
    })
  }
  // A browser may start restoring the history entry before pagehide runs on reload.
  // Record changes to the user's selection, independently of task polling.
  watch(position, () => remember(false), { flush: 'post' })
  onBeforeRouteLeave((to) => remember(to.path === '/review'))
  const active = computed(() => !!activity.value && isTaskActive(activity.value))
  const backgroundId = computed(() =>
    active.value && activity.value?.task_id !== requestedTask.value
      ? activity.value?.task_id
      : null,
  )
  const background = createTaskObserver(api, {
    result: updateRow,
    failure: (failure) => {
      backgroundError.value = failure
    },
  })
  watch(backgroundId, (id) => {
    backgroundError.value = null
    if (id) background.observe(id, document.visibilityState === 'hidden')
    else background.stop()
  })
  function recordTaskPage(list: Awaited<ReturnType<DetectionApi['tasks']>>) {
    if (list.items.some((row) => row.task_id === requestedTask.value))
      lastTaskPage.value = list.page
    else if (
      lastTaskPage.value === list.page ||
      (lastTaskPage.value && lastTaskPage.value > Math.ceil(list.total / list.page_size))
    )
      lastTaskPage.value = undefined
  }
  async function load(target = page.value, canSyncSelection = () => true) {
    const ticket = listScope.begin()
    const selectionWasUnlocked = canSyncSelection()
    const version = detailVersion
    const priorActivity = activity.value
    requestedPage.value = target
    loading.value = true
    listError.value = null
    try {
      // A restored older page can have a newer task running outside its visible rows.
      if (checkRecentActivity && target > 1) {
        const recent = ticket.accept(await api.tasks(undefined, 1, ticket.signal))
        recordTaskPage(recent)
        const running = recent.items.find(isTaskActive)
        if (
          running &&
          activity.value === priorActivity &&
          running.task_id !== selected.value?.task_id
        )
          updateActivity(running)
        checkRecentActivity = false
      }
      const result = ticket.accept(
        await readAvailablePage(target, ticket.signal, (current, signal) =>
          api.tasks(undefined, current, signal),
        ),
      )
      // A detail read can finish while an older list response is in flight.
      const latest = activity.value
      const rows = result.items.map((task) =>
        latest && latest !== priorActivity && latest.task_id === task.task_id ? latest : task,
      )
      const current = rows.find((task) => task.task_id === selected.value?.task_id)
      // A list refresh can advance the selected task, but must not roll back a
      // detail response received after that list request started.
      const syncSelection = selectionWasUnlocked && canSyncSelection()
      if (syncSelection && current && !checking.value && version === detailVersion) receive(current)
      tasks.value = rows.map((task) =>
        (syncSelection || version !== detailVersion) && selected.value?.task_id === task.task_id
          ? selected.value
          : task,
      )
      const known =
        tasks.value.find(isTaskActive) ??
        tasks.value.find((task) => task.task_id === activity.value?.task_id)
      if (known) updateActivity(known)
      page.value = result.page
      requestedPage.value = result.page
      recordTaskPage(result)
      checkRecentActivity = false
      total.value = result.total
      if (syncSelection && !requestedTask.value && rows[0]) select(rows[0].task_id)
    } catch (failure) {
      if (ticket.isCurrent()) {
        listError.value = asApiFailure(failure)
      }
    } finally {
      if (ticket.isCurrent()) loading.value = false
    }
  }
  function select(taskId: string, previous?: WorkbenchPosition) {
    const changed = requestedTask.value !== taskId
    if (!changed && (selected.value || checking.value)) return
    if (backgroundId.value === taskId) background.stop()
    detailVersion++
    detailError.value = null
    checking.value = true
    if (changed) {
      if (selected.value && position.value) {
        const { task, ordinal, model } = position.value
        lastSelections.set(task, { ordinal, model })
      }
      const saved = previous ?? lastSelections.get(taskId)
      lastTaskPage.value = tasks.value.some((row) => row.task_id === taskId)
        ? page.value
        : previous?.taskPage
      ordinal.value = saved?.ordinal ?? 0
      preferredModelId.value = saved?.model ?? ''
    }
    selected.value = null
    requestedTask.value = taskId
    observer.observe(taskId, document.visibilityState === 'hidden')
  }
  async function accepted(taskId: string) {
    select(taskId)
    await load(1)
  }
  async function cancel() {
    if (
      !selected.value ||
      !isTaskActive(selected.value) ||
      selected.value.cancel_requested ||
      cancelling.value
    )
      return
    const taskId = selected.value.task_id
    cancelling.value = true
    detailVersion++
    observer.pause()
    checking.value = false
    detailError.value = null
    let accepted = false
    try {
      const result = await api.cancel(taskId, lifetime.signal)
      if (!lifetime.signal.aborted && selected.value?.task_id === taskId) {
        receive(result)
        accepted = true
      }
    } catch (failure) {
      if (!lifetime.signal.aborted) {
        detailError.value = asApiFailure(failure)
      }
    } finally {
      if (!lifetime.signal.aborted) {
        cancelling.value = false
        if (accepted && document.visibilityState !== 'hidden') observer.resume()
      }
    }
  }
  function visibility() {
    if (document.visibilityState === 'hidden') {
      observer.pause()
      background.pause()
    } else {
      if (!cancelling.value) observer.resume()
      if (backgroundId.value) retryBackground()
    }
  }
  function retryBackground() {
    if (!backgroundId.value || document.visibilityState === 'hidden') return
    backgroundError.value = null
    background.resume()
  }
  onMounted(() => {
    document.addEventListener('visibilitychange', visibility)
    if (restored) select(restored.task, restored)
    void load()
  })
  onScopeDispose(() => {
    lifetime.abort()
    listScope.dispose()
    observer.dispose()
    background.dispose()
    document.removeEventListener('visibilitychange', visibility)
  })
  return {
    tasks,
    selected,
    requestedTask,
    requestedPage,
    position,
    returnToResult,
    ordinal,
    preferredModelId,
    modelId,
    item,
    model,
    active,
    backgroundId,
    backgroundError,
    retryBackground,
    page,
    total,
    loading,
    checking,
    listError,
    detailError,
    cancelling,
    load,
    select,
    accepted,
    cancel,
    refresh() {
      if (cancelling.value) return
      if (requestedTask.value === null) return
      detailError.value = null
      checking.value = true
      observer.resume()
    },
  }
}
