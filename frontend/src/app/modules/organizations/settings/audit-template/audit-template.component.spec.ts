import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { of } from 'rxjs'
import type { Mock } from 'vitest'
import type { AuditTemplateConfig, Organization } from '@seed/api'
import { AuditTemplateService, CycleService, OrganizationService } from '@seed/api'
import { AuditTemplateImportModalComponent } from 'app/modules/inventory-list/list/actions/audit-template-import-modal.component'
import { AuditTemplateComponent } from './audit-template.component'

describe('AuditTemplateComponent', () => {
  let updateSettings: Mock
  let createConfig: Mock
  let fetchCycles: Mock
  let openDialog: Mock
  let callOrder: string[]

  const createComponent = () => {
    callOrder = []
    updateSettings = vi
      .fn()
      .mockName('updateSettings')
      .mockImplementation(() => {
        callOrder.push('organization')
        return of(undefined)
      })
    const config: AuditTemplateConfig = {
      id: '1',
      update_at_day: 4,
      update_at_hour: 5,
      update_at_minute: 6,
      organization: 1,
    }
    createConfig = vi
      .fn()
      .mockName('create')
      .mockImplementation(() => {
        callOrder.push('schedule')
        return of(config)
      })
    fetchCycles = vi
      .fn()
      .mockName('fetchCycles')
      .mockImplementation(() => {
        callOrder.push('cycles')
        return of([])
      })
    openDialog = vi.fn().mockName('open')

    TestBed.configureTestingModule({
      providers: [
        { provide: OrganizationService, useValue: { updateSettings } },
        { provide: AuditTemplateService, useValue: { create: createConfig } },
        { provide: CycleService, useValue: { fetchCycles } },
        { provide: MatDialog, useValue: { open: openDialog } },
      ],
    })
    const component = TestBed.runInInjectionContext(() => new AuditTemplateComponent())
    component.organization = { id: 1, audit_template_status_types: '' } as Organization
    component.auditTemplateForm.patchValue({
      audit_template_sync_enabled: true,
      audit_template_config_day: 4,
      audit_template_config_hour: 5,
      audit_template_config_minute: 6,
    })
    component.auditTemplateForm.markAsDirty()
    return component
  }

  it('saves organization and schedule before opening import with freshly loaded cycles', () => {
    const component = createComponent()

    component.importSubmissions()

    expect(updateSettings).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ audit_template_sync_enabled: true }))
    expect(createConfig).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        update_at_day: 4,
        update_at_hour: 5,
        update_at_minute: 6,
        organization: 1,
      }),
    )
    expect(fetchCycles).toHaveBeenCalledExactlyOnceWith(1)
    expect(callOrder).toEqual(['organization', 'schedule', 'cycles'])
    expect(openDialog).toHaveBeenCalledExactlyOnceWith(
      AuditTemplateImportModalComponent,
      expect.objectContaining<{ data: unknown }>({ data: expect.objectContaining({ orgId: 1, cycles: [] }) }),
    )
    expect(component.auditTemplateForm.pristine).toBe(true)
  })
})
