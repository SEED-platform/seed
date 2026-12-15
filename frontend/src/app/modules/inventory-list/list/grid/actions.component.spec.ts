import { DOCUMENT } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { BehaviorSubject, of } from 'rxjs'
import type { ConfigResponse, Organization } from '@seed/api'
import { AuditTemplateService, ConfigService, InventoryService, OrganizationService } from '@seed/api'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { ActionsComponent } from './actions.component'

describe('ActionsComponent Salesforce update', () => {
  let component: ActionsComponent
  let organization$: BehaviorSubject<Organization>
  let deploymentSalesforce: boolean

  const org = (overrides: Partial<Organization>) =>
    ({ salesforce_enabled: false, bb_salesforce_enabled: false, ...overrides }) as Organization

  beforeEach(() => {
    organization$ = new BehaviorSubject(org({}))
    deploymentSalesforce = true
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: AuditTemplateService, useValue: {} },
        {
          provide: ConfigService,
          useValue: {
            get config$() {
              return of({ integrations: { salesforce: deploymentSalesforce, better: false } } as ConfigResponse)
            },
          },
        },
        { provide: DOCUMENT, useValue: document },
        { provide: InventoryService, useValue: {} },
        { provide: MatDialog, useValue: {} },
        { provide: OrganizationService, useValue: { currentOrganization$: organization$ } },
        { provide: SnackBarService, useValue: {} },
      ],
    })
  })

  const create = () => {
    component = TestBed.runInInjectionContext(() => new ActionsComponent())
    component.type = 'properties'
    component.ngOnInit()
  }

  it("shows when the org's property-level Salesforce integration is enabled", () => {
    organization$.next(org({ salesforce_enabled: true }))
    create()
    expect(component.showSalesforceUpdate).toBe(true)
  })

  // bb_salesforce_enabled is for the portfolio summary's Salesforce features
  it('hides when only Building Benchmarking Salesforce is enabled', () => {
    organization$.next(org({ bb_salesforce_enabled: true }))
    create()
    expect(component.showSalesforceUpdate).toBe(false)
  })

  it('hides when Salesforce is disabled on the deployment', () => {
    deploymentSalesforce = false
    organization$.next(org({ salesforce_enabled: true }))
    create()
    expect(component.showSalesforceUpdate).toBe(false)
  })

  it('hides for tax lots and in group mode', () => {
    organization$.next(org({ salesforce_enabled: true }))
    create()
    component.type = 'taxlots'
    expect(component.showSalesforceUpdate).toBe(false)
    component.type = 'properties'
    component.groupMode = true
    expect(component.showSalesforceUpdate).toBe(false)
  })
})
