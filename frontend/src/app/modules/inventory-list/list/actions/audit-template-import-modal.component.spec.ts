import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { of, throwError } from 'rxjs'
import type { Mock } from 'vitest'
import type { Cycle, Organization, ProgressResponse } from '@seed/api'
import { AuditTemplateService } from '@seed/api'
import { UploaderService } from '@seed/services'
import { AuditTemplateImportModalComponent } from './audit-template-import-modal.component'

describe('AuditTemplateImportModalComponent', () => {
  let batchGetCitySubmissionXml: Mock
  let progress$: Observable<ProgressResponse | null>
  let close: Mock

  const create = (viewIds: number[] = []) => {
    close = vi.fn().mockName('close')
    TestBed.configureTestingModule({
      providers: [
        {
          provide: MAT_DIALOG_DATA,
          useValue: { orgId: 1, viewIds, org: {} as Organization, cycles: [{ id: 3, name: '2024' }] as Cycle[] },
        },
        { provide: MatDialogRef, useValue: { close } },
        { provide: AuditTemplateService, useValue: { batchGetCitySubmissionXml } },
        { provide: TranslocoService, useValue: { translate: (key: string) => key } },
        { provide: UploaderService, useValue: { defaultProgressBarObj: {}, checkProgressLoop: () => progress$ } },
      ],
    })
    return TestBed.runInInjectionContext(() => new AuditTemplateImportModalComponent())
  }

  beforeEach(() => {
    batchGetCitySubmissionXml = vi
      .fn()
      .mockName('batchGetCitySubmissionXml')
      .mockReturnValue(of({ progress_key: 'k' }))
  })

  it('imports every property with no default cycle unless one is chosen, then shows the results', () => {
    const result = { success: 2, failure: 1, data: [{ custom_id_1: 'A1', cycle_name: '2024', view_id: 9 }] }
    progress$ = of({ status: 'in-progress' } as ProgressResponse, { status: 'success', message: result } as unknown as ProgressResponse)
    const component = create()

    component.onSubmit()

    expect(batchGetCitySubmissionXml).toHaveBeenCalledExactlyOnceWith(1, [], null)
    expect(component.step).toBe('results')
    expect(component.result).toEqual(result)
    expect(component.errorMessage).toBe('')
  })

  it('shows the error the import task reports', () => {
    progress$ = of({ status: 'error', message: 'Invalid Audit Template credentials' } as unknown as ProgressResponse)
    const component = create([5])
    component.cycleControl.setValue(3)

    component.onSubmit()

    expect(batchGetCitySubmissionXml).toHaveBeenCalledExactlyOnceWith(1, [5], 3)
    expect(component.step).toBe('results')
    expect(component.errorMessage).toBe('Invalid Audit Template credentials')
  })

  it('shows a general error when the import cannot be started', () => {
    batchGetCitySubmissionXml.mockReturnValue(throwError(() => new Error('400')))
    const component = create()

    component.onSubmit()

    expect(component.errorMessage).toBe('Audit Template submissions could not be imported.')
  })

  it('returns success when dismissed from successful results', () => {
    progress$ = of({ status: 'success', message: { success: 1, failure: 0 } } as unknown as ProgressResponse)
    const component = create()

    component.onSubmit()
    component.close()

    expect(close).toHaveBeenCalledExactlyOnceWith(true)
  })
})
