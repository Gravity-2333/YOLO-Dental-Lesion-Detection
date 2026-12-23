import { flushPromises, mount } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import CasePatientEditor from './CasePatientEditor.vue'
import { createCasesApi, type Patient } from './casesApi'
import type { RequestOptions } from '@/shared/api/client'
import { ApiFailure } from '@/shared/api/errors'

test('CI32 patient edit retry retains identity before archive and restore', async () => {
  let patient: Patient = {
    patient_id: 'patient',
    display_name: '原名称',
    external_reference: '',
    notes: '',
    archived: false,
    created_at: '2026-10-19T01:00:00Z',
    updated_at: '2026-10-19T01:00:00Z',
  }
  const writes: { key: string | undefined; body: unknown; path: string }[] = []
  let updateResult: Patient | null = null
  let rejection: ApiFailure | null = null
  let readFails = false
  let reads = 0
  const api = createCasesApi({
    async request<T>(path: string, options: RequestOptions<T>) {
      if (options.method) {
        writes.push({ key: options.idempotencyKey, body: structuredClone(options.body), path })
        expect(options.protection).toBe('lease')
        const body = options.body as {
          display_name?: string
          expected_updated_at: string
          archived?: boolean
        }
        if (writes.length === 2) {
          expect(writes[1]).toEqual(writes[0])
          return options.decode(updateResult)
        }
        if (rejection) throw rejection
        expect(body.expected_updated_at).toBe(patient.updated_at)
        patient = {
          ...patient,
          display_name: body.display_name ?? patient.display_name,
          archived: body.archived ?? patient.archived,
          updated_at: `2026-10-19T01:00:0${writes.length}Z`,
        }
        if (writes.length === 1) {
          updateResult = { ...patient }
          throw new ApiFailure('network', 'connection_unconfirmed')
        }
      } else {
        reads++
        if (readFails) throw new ApiFailure('network', 'connection_unconfirmed')
      }
      return options.decode(patient)
    },
  })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
  const wrapper = mount(CasePatientEditor, {
    props: { api, patientId: 'patient', writable: true, disabled: false },
  })
  async function click(label: string) {
    const button = wrapper.findAll('button').find((node) => node.text() === label)
    expect(button).toBeDefined()
    await button?.trigger('click')
    await flushPromises()
  }
  try {
    await flushPromises()
    await wrapper.get('input').setValue('新名称')
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([true])
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('结果尚未确认')
    expect(writes).toHaveLength(1)
    await click('重试原患者操作')
    expect(writes).toHaveLength(2)
    expect(wrapper.emitted('lock')?.at(-1)).toEqual([false])
    expect(wrapper.get('input').element.value).toBe('新名称')
    await click('归档患者')
    expect(patient.archived).toBe(true)
    await click('恢复患者')
    expect(patient.archived).toBe(false)
    expect(writes).toHaveLength(4)
    expect(new Set(writes.map((item) => item.key)).size).toBe(3)
    expect(wrapper.emitted('updated')?.at(-1)).toEqual([patient])

    const field = wrapper.get('input')
    const lastRead = reads
    await field.setValue(' 新名称 ')
    expect(wrapper.get('button[type="submit"]').element.matches(':disabled')).toBe(true)
    await wrapper.get('form').trigger('submit')
    expect(writes).toHaveLength(4)
    await field.setValue('校验后修改')
    rejection = new ApiFailure('http', 'validation_error', 422)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(field.element.matches(':disabled')).toBe(false)
    expect(field.element.value).toBe('校验后修改')
    expect(wrapper.text()).toContain(rejection.message)
    rejection = null
    await field.setValue('更正后的名称')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(patient.display_name).toBe('更正后的名称')
    expect(writes.at(-1)?.key).not.toBe(writes.at(-2)?.key)
    expect(reads).toBe(lastRead)

    rejection = new ApiFailure('http', 'task_busy', 409)
    await click('归档患者')
    expect(wrapper.text()).toContain(rejection.message)
    expect(field.element.matches(':disabled')).toBe(false)
    rejection = null
    await click('归档患者')
    expect(patient.archived).toBe(true)
    expect(reads).toBe(lastRead)

    await field.setValue('临时改名')
    await click('撤销资料修改')
    expect(field.element.value).toBe(patient.display_name)
    expect(reads).toBe(lastRead)
    await field.setValue('冲突时仍保留的名字')
    rejection = new ApiFailure('http', 'revision_conflict', 409)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(field.element.matches(':disabled')).toBe(true)
    confirm.mockReturnValueOnce(false)
    await click('重新读取患者资料')
    expect(reads).toBe(lastRead)
    readFails = true
    await click('重新读取患者资料')
    expect(field.element.value).toBe('冲突时仍保留的名字')
    expect(field.element.matches(':disabled')).toBe(true)
    patient = { ...patient, display_name: '已在别处保存的名字' }
    readFails = false
    await click('重新读取患者资料')
    expect(field.element.value).toBe(patient.display_name)
    expect(field.element.matches(':disabled')).toBe(false)
    expect(wrapper.findAll('[role="alert"]')).toHaveLength(0)
  } finally {
    wrapper.unmount()
    confirm.mockRestore()
  }
})
