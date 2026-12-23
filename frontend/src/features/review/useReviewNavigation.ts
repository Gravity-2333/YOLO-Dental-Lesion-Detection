import { onScopeDispose } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, type RouteLocationNormalized } from 'vue-router'
import type { ModelChangeDecision, ReviewSession } from './useReviewSession'

function nextModelOnSameImage(to: RouteLocationNormalized, from: RouteLocationNormalized) {
  const next = to.query.model
  if (typeof next !== 'string' || typeof from.query.model !== 'string' || next === from.query.model)
    return null
  const sameImage = ['patient', 'task', 'image'].every(
    (key) => typeof from.query[key] === 'string' && to.query[key] === from.query[key],
  )
  return sameImage ? next : null
}

/** Call inside the routed review component, with a real submit/discard/cancel chooser. */
export function useReviewNavigation(
  session: ReviewSession,
  chooseModelChange: (nextModel: string) => Promise<ModelChangeDecision>,
  externallyLocked: () => boolean = () => false,
) {
  let lifetime = 0,
    disposed = false
  onBeforeRouteLeave(() => {
    ++lifetime
    if (externallyLocked()) return false
    return session.prepareLeave()
  })
  onBeforeRouteUpdate(async (to, from) => {
    const token = ++lifetime
    if (externallyLocked()) return false
    const next = nextModelOnSameImage(to, from)
    if (!next || !session.hasReviewDraft.value) return session.prepareLeave()
    try {
      const choice = await chooseModelChange(next)
      if (disposed || token !== lifetime || externallyLocked()) return false
      return session.prepareModelChange(choice)
    } catch {
      return false
    }
  })
  function beforeUnload(event: BeforeUnloadEvent) {
    if (!session.needsUnloadWarning.value && !externallyLocked()) return
    event.preventDefault()
    event.returnValue = ''
  }
  window.addEventListener('beforeunload', beforeUnload)
  onScopeDispose(() => {
    disposed = true
    lifetime++
    window.removeEventListener('beforeunload', beforeUnload)
  })
}
