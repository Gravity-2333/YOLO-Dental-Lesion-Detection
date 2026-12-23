import type { SessionController } from './sessionController'

interface LifecycleEnvironment {
  document: Pick<Document, 'visibilityState' | 'addEventListener' | 'removeEventListener'>
  window: Pick<Window, 'addEventListener' | 'removeEventListener'>
  now: () => number
}

export function startSessionLifecycle(
  controller: Pick<
    SessionController,
    'snapshot' | 'initialize' | 'heartbeat' | 'refresh' | 'suspend'
  >,
  environment: LifecycleEnvironment = { document, window, now: () => performance.now() },
) {
  let stopped = false
  let running = false
  let offline = false
  let pageHidden = false
  let dirty = false
  let lastRefresh = environment.now()
  let recheck =
    controller.snapshot().phase === 'unknown' || controller.snapshot().connection !== 'ready'
  const active = () => {
    dirty = true
  }

  async function tick() {
    if (
      stopped ||
      running ||
      offline ||
      pageHidden ||
      environment.document.visibilityState !== 'visible' ||
      controller.snapshot().pending
    )
      return
    running = true
    try {
      const state = controller.snapshot()
      // A business request can invalidate the connection before a heartbeat runs.
      if (
        recheck ||
        state.phase === 'unknown' ||
        (state.phase === 'signed-in' && state.connection !== 'ready')
      ) {
        recheck = false
        await controller.initialize()
        return
      }
      if (state.phase !== 'signed-in') return
      if (state.lease?.writable) await controller.heartbeat()
      const current = controller.snapshot()
      if (
        stopped ||
        offline ||
        pageHidden ||
        environment.document.visibilityState !== 'visible' ||
        current.generation !== state.generation ||
        current.phase !== 'signed-in' ||
        current.connection !== 'ready'
      )
        return
      if (dirty && environment.now() - lastRefresh >= 60_000) {
        dirty = false
        lastRefresh = environment.now()
        await controller.refresh()
      }
    } catch {
      recheck = true /* Controller publishes safe errors; retry only the read-only recheck. */
    } finally {
      running = false
    }
  }
  const resume = () => {
    if (environment.document.visibilityState === 'visible') {
      controller.suspend()
      recheck = true
      void tick()
    }
  }
  const visibility = () => {
    if (environment.document.visibilityState !== 'visible') {
      controller.suspend()
      recheck = true
    } else resume()
  }
  const disconnected = () => {
    offline = true
    controller.suspend()
    recheck = true
  }
  const connected = () => {
    offline = false
    resume()
  }
  const leavePage = () => {
    pageHidden = true
    controller.suspend()
    recheck = true
  }
  const showPage = () => {
    pageHidden = false
    resume()
  }
  environment.document.addEventListener('visibilitychange', visibility)
  environment.document.addEventListener('pointerdown', active, { passive: true })
  environment.document.addEventListener('keydown', active)
  environment.window.addEventListener('focus', resume)
  environment.window.addEventListener('offline', disconnected)
  environment.window.addEventListener('online', connected)
  environment.window.addEventListener('pagehide', leavePage)
  environment.window.addEventListener('pageshow', showPage)
  const interval = setInterval(() => {
    void tick()
  }, 10_000)
  if (recheck) void tick()
  return () => {
    if (stopped) return
    stopped = true
    clearInterval(interval)
    environment.document.removeEventListener('visibilitychange', visibility)
    environment.document.removeEventListener('pointerdown', active)
    environment.document.removeEventListener('keydown', active)
    environment.window.removeEventListener('focus', resume)
    environment.window.removeEventListener('offline', disconnected)
    environment.window.removeEventListener('online', connected)
    environment.window.removeEventListener('pagehide', leavePage)
    environment.window.removeEventListener('pageshow', showPage)
    controller.suspend()
  }
}
