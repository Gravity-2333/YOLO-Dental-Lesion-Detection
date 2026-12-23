import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { asApiFailure, canKeepReadSnapshot, type ApiFailure } from '@/shared/api/errors'
import { readAvailablePage } from '@/shared/api/pagination'
import { createRequestScope } from '@/shared/api/requestScope'
import type { components } from '@/shared/api/generated/schema'
import type { Patient } from './casesApi'

type PatientPage = components['schemas']['Page_Patient_']
type ReadPatients = (page: number, signal: AbortSignal, keyword: string) => Promise<PatientPage>

export function usePatientDirectory(
  read: ReadPatients,
  checkSelection?: (items: Patient[], signal: AbortSignal) => Promise<void>,
) {
  const scope = createRequestScope()
  const snapshot = shallowRef<PatientPage | null>(null)
  const error = shallowRef<ApiFailure | null>(null)
  const loading = ref(false)
  const input = ref('')
  const keyword = ref('')
  const editing = computed(() => input.value.trim() !== keyword.value)
  const result = computed(() => (editing.value ? null : snapshot.value))
  const requestedPage = ref(1)

  // Both the native search control and the clear button can empty the field.
  watch(input, (value) => {
    if (!value.trim() && keyword.value) void load(1, '')
  })

  async function load(page = requestedPage.value, term = keyword.value) {
    const ticket = scope.begin()
    term = term.trim()
    if (term !== keyword.value) snapshot.value = null
    keyword.value = term
    requestedPage.value = page
    error.value = null
    loading.value = true
    try {
      const next = ticket.accept(
        await readAvailablePage(page, ticket.signal, (n, signal) => read(n, signal, term)),
      )
      if (checkSelection) await checkSelection(next.items, ticket.signal)
      snapshot.value = ticket.accept(next)
      requestedPage.value = next.page
    } catch (cause) {
      if (ticket.isCurrent()) {
        error.value = asApiFailure(cause)
        if (!canKeepReadSnapshot(error.value)) snapshot.value = null
      }
    } finally {
      if (ticket.isCurrent()) loading.value = false
    }
  }

  function cancel() {
    scope.dispose()
    loading.value = false
  }
  onScopeDispose(cancel)
  return { input, editing, result, error, loading, keyword, requestedPage, load, cancel }
}
