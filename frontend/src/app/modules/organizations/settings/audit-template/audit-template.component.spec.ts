import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { of } from 'rxjs'
import type { AuditTemplateConfig, Organization } from '@seed/api'
import { AuditTemplateService, CycleService, OrganizationService } from '@seed/api'
import { AuditTemplateImportModalComponent } from 'app/modules/inventory-list/list/actions/audit-template-import-modal.component'
import { AuditTemplateComponent } from './audit-template.component'

describe('AuditTemplateComponent', () => {
  let updateSettings: jasmine.Spy
  let createConfig: jasmine.Spy
  let fetchCycles: jasmine.Spy
  let openDialog: jasmine.Spy
  let callOrder: string[]

  const createComponent = () => {
    callOrder = []
    updateSettings = jasmine.createSpy('updateSettings').and.callFake(() => {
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
    createConfig = jasmine.createSpy('create').and.callFake(() => {
      callOrder.push('schedule')
      return of(config)
    })
    fetchCycles = jasmine.createSpy('fetchCycles').and.callFake(() => {
      callOrder.push('cycles')
      return of([])
    })
    openDialog = jasmine.createSpy('open')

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

    expect(updateSettings).toHaveBeenCalledOnceWith(jasmine.objectContaining({ audit_template_sync_enabled: true }))
    expect(createConfig).toHaveBeenCalledOnceWith(
      jasmine.objectContaining({
        update_at_day: 4,
        update_at_hour: 5,
        update_at_minute: 6,
        organization: 1,
      }),
    )
    expect(fetchCycles).toHaveBeenCalledOnceWith(1)
    expect(callOrder).toEqual(['organization', 'schedule', 'cycles'])
    expect(openDialog).toHaveBeenCalledOnceWith(
      AuditTemplateImportModalComponent,
      jasmine.objectContaining({ data: jasmine.objectContaining({ orgId: 1, cycles: [] }) }),
    )
    expect(component.auditTemplateForm.pristine).toBeTrue()
  })
})
