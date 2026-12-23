// @vitest-environment node
import { expect, test, vi } from 'vitest'
import type { SessionView } from './sessionController'
import { startSessionLifecycle } from './sessionLifecycle'

test('UL26 heartbeat visibility recovery and lifecycle cleanup', async () => {
  vi.useFakeTimers()
  class VisibleDocument extends EventTarget {
    visibilityState: DocumentVisibilityState = 'visible'
  }
  const document = new VisibleDocument()
  const window = new EventTarget()
  let view: SessionView = {
    phase: 'signed-in',
    connection: 'ready',
    pending: null,
    session: null,
    lease: { writable: true, epoch: 1, expires_at: '2099-01-01T00:00:45Z' },
    error: null,
    generation: 1,
    compatible: true,
  }
  const lease = { writable: true, epoch: 1, expires_at: '2099-01-01T00:00:45Z' }
  const heartbeat = vi.fn(async () => lease)
  const initialize = vi.fn(async () => {
    view = { ...view, lease, connection: 'ready' }
    return view
  })
  const refresh = vi.fn(async () => view)
  const suspend = vi.fn(() => {
    view = { ...view, lease: null, connection: 'unconfirmed', generation: view.generation + 1 }
  })
  const stop = startSessionLifecycle(
    { snapshot: () => view, heartbeat, initialize, refresh, suspend },
    { document, window, now: () => Date.now() },
  )
  try {
    await vi.advanceTimersByTimeAsync(10_000)
    expect(heartbeat).toHaveBeenCalledTimes(1)
    document.visibilityState = 'hidden'
    document.dispatchEvent(new Event('visibilitychange'))
    expect(view.lease).toBeNull()
    await vi.advanceTimersByTimeAsync(20_000)
    expect(heartbeat).toHaveBeenCalledTimes(1)
    document.visibilityState = 'visible'
    document.dispatchEvent(new Event('visibilitychange'))
    await Promise.resolve()
    expect(initialize).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(10_000)
    expect(heartbeat).toHaveBeenCalledTimes(2)
    // A separate business request fails while visible; heartbeat never threw.
    view = { ...view, lease: null, connection: 'unconfirmed', generation: view.generation + 1 }
    initialize.mockRejectedValueOnce(new Error('Synthetic offline recheck'))
    await vi.advanceTimersByTimeAsync(9_999)
    expect(initialize).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(initialize).toHaveBeenCalledTimes(2)
    expect(view.connection).toBe('unconfirmed')
    expect(view.lease).toBeNull()
    expect(heartbeat).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(10_000)
    expect(initialize).toHaveBeenCalledTimes(3)
    expect(view.connection).toBe('ready')
    expect(view.lease).toEqual(lease)
    expect(heartbeat).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(10_000)
    expect(heartbeat).toHaveBeenCalledTimes(3)
    window.dispatchEvent(new Event('offline'))
    expect(view.lease).toBeNull()
    await vi.advanceTimersByTimeAsync(20_000)
    expect(initialize).toHaveBeenCalledTimes(3)
    expect(heartbeat).toHaveBeenCalledTimes(3)
    window.dispatchEvent(new Event('online'))
    await vi.advanceTimersByTimeAsync(0)
    expect(initialize).toHaveBeenCalledTimes(4)
    expect(view.connection).toBe('ready')
    window.dispatchEvent(new Event('pagehide'))
    expect(view.lease).toBeNull()
    await vi.advanceTimersByTimeAsync(20_000)
    expect(heartbeat).toHaveBeenCalledTimes(3)
    window.dispatchEvent(new Event('pageshow'))
    await vi.advanceTimersByTimeAsync(0)
    expect(initialize).toHaveBeenCalledTimes(5)
    expect(view.connection).toBe('ready')
    // A page transition can occur as an in-flight heartbeat finishes, while
    // visibilityState still reports visible. Do not follow it with refresh.
    document.dispatchEvent(new Event('pointerdown'))
    heartbeat.mockImplementationOnce(async () => {
      window.dispatchEvent(new Event('pagehide'))
      return lease
    })
    await vi.advanceTimersByTimeAsync(10_000)
    expect(heartbeat).toHaveBeenCalledTimes(4)
    expect(view.lease).toBeNull()
    expect(refresh).not.toHaveBeenCalled()
    window.dispatchEvent(new Event('pageshow'))
    await vi.advanceTimersByTimeAsync(0)
    expect(initialize).toHaveBeenCalledTimes(6)
    stop()
    const calls = suspend.mock.calls.length
    window.dispatchEvent(new Event('focus'))
    document.dispatchEvent(new Event('visibilitychange'))
    window.dispatchEvent(new Event('offline'))
    window.dispatchEvent(new Event('online'))
    window.dispatchEvent(new Event('pagehide'))
    window.dispatchEvent(new Event('pageshow'))
    await vi.advanceTimersByTimeAsync(20_000)
    expect(heartbeat).toHaveBeenCalledTimes(4)
    expect(initialize).toHaveBeenCalledTimes(6)
    expect(suspend).toHaveBeenCalledTimes(calls)
    expect(refresh).not.toHaveBeenCalled()
  } finally {
    stop()
    vi.useRealTimers()
  }
})
