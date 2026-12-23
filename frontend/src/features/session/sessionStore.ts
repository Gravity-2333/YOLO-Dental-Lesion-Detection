import { computed, markRaw, onScopeDispose, readonly, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import { createSessionController } from './sessionController'
import { startSessionLifecycle } from './sessionLifecycle'

export const useSessionStore = defineStore('session', () => {
  const controller = createSessionController({
    build: { buildId: __BUILD_ID__, schemaSha256: __API_SCHEMA_SHA256__ },
  })
  let stopLifecycle: (() => void) | null = null
  const state = shallowRef(controller.snapshot())
  const unsubscribe = controller.subscribe((value) => {
    state.value = value
  })
  const canWrite = computed(
    () =>
      state.value.phase === 'signed-in' &&
      state.value.connection === 'ready' &&
      state.value.compatible === true &&
      state.value.lease?.writable === true,
  )
  onScopeDispose(() => {
    stopLifecycle?.()
    unsubscribe()
    controller.dispose()
  })
  return {
    state: readonly(state),
    canWrite,
    api: controller.api,
    initialize: controller.initialize,
    // Nested nonreactive service: passwords are not Pinia action arguments.
    auth: markRaw(Object.freeze({ login: controller.login })),
    logout: controller.logout,
    refresh: controller.refresh,
    acquire: controller.acquire,
    heartbeat: controller.heartbeat,
    release: controller.release,
    takeover: controller.takeover,
    suspend: controller.suspend,
    startLifecycle() {
      if (!stopLifecycle) stopLifecycle = startSessionLifecycle(controller)
    },
    dispose() {
      stopLifecycle?.()
      stopLifecycle = null
      unsubscribe()
      controller.dispose()
    },
  }
})
