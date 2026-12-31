import { DOCUMENT } from '@angular/core'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { BehaviorSubject, EMPTY, of } from 'rxjs'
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

describe('ActionsComponent access levels menu', () => {
  let fixture: ComponentFixture<ActionsComponent>

  const open = async ({ levels, type = 'properties', shown = true }: { levels: string[]; type?: 'properties' | 'taxlots'; shown?: boolean }) => {
    await TestBed.configureTestingModule({
      imports: [ActionsComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        { provide: AuditTemplateService, useValue: {} },
        { provide: ConfigService, useValue: { config$: of({ integrations: { salesforce: false, better: false } } as ConfigResponse) } },
        { provide: InventoryService, useValue: {} },
        { provide: MatDialog, useValue: {} },
        { provide: OrganizationService, useValue: { currentOrganization$: of({ access_level_names: levels } as Organization) } },
        { provide: SnackBarService, useValue: {} },
      ],
    }).compileComponents()

    fixture = TestBed.createComponent(ActionsComponent)
    fixture.componentInstance.type = type
    fixture.componentInstance.selectedStateIds = []
    fixture.componentInstance.selectedViewIds = []
    fixture.componentInstance.showAccessLevelInstances = shown
    fixture.detectChanges()
    ;(fixture.nativeElement as HTMLElement).querySelector('button').click()
    fixture.detectChanges()
    await fixture.whenStable()
    return [...document.querySelectorAll('.mat-mdc-menu-panel [mat-menu-item], .mat-mdc-menu-panel #inventory-actions-access-levels')].map(
      (item) => item.textContent.trim(),
    )
  }

  it('offers to hide or show the access levels when the org has levels below its root', async () => {
    expect(await open({ levels: ['Root', 'Building'] })).toContain('Hide')
  })

  it('offers to show them when they are hidden', async () => {
    const items = await open({ levels: ['Root', 'Building'], shown: false })
    expect(items).toContain('Show')
    expect(items).not.toContain('Hide')
  })

  it('has no show / hide item when the org only has a root level, but still lets properties be edited', async () => {
    const items = await open({ levels: ['Root'] })
    expect(items).toContain('Edit')
    expect(items).not.toContain('Hide')
    expect(items).not.toContain('Show')
  })

  it('toggles them', async () => {
    await open({ levels: ['Root', 'Building'] })
    const toggled = vi.fn()
    fixture.componentInstance.toggleAccessLevels.subscribe(toggled)

    const items = [...document.querySelectorAll<HTMLButtonElement>('.mat-mdc-menu-panel [mat-menu-item]')]
    items.find((item) => item.textContent.trim() === 'Hide').click()

    expect(toggled).toHaveBeenCalledTimes(1)
  })

  it('only offers to hide or show them for tax lots', async () => {
    const items = await open({ levels: ['Root', 'Building'], type: 'taxlots' })
    expect(items).toContain('Access Levels')
    expect(items).toContain('Hide')
    expect(items).not.toContain('Edit')
  })

  it('has no empty Access Levels section for tax lots in an org without levels', async () => {
    const items = await open({ levels: ['Root'], type: 'taxlots' })
    expect(items).toContain('Select All')
    expect(items).not.toContain('Access Levels')
  })
})

describe('ActionsComponent delete', () => {
  const keys = ['{{count}} Property', '{{count}} Properties', '{{count}} Tax Lot', '{{count}} Tax Lots']
  const open = vi.fn(() => ({ afterClosed: () => EMPTY }))

  beforeEach(() => {
    open.mockClear()
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule(Object.fromEntries(keys.map((key) => [key, key])))],
      providers: [
        { provide: AuditTemplateService, useValue: {} },
        { provide: ConfigService, useValue: {} },
        { provide: DOCUMENT, useValue: document },
        { provide: InventoryService, useValue: {} },
        { provide: MatDialog, useValue: { open } },
        { provide: OrganizationService, useValue: {} },
        { provide: SnackBarService, useValue: {} },
      ],
    })
  })

  const deleteModel = (type: 'properties' | 'taxlots', viewIds: number[]) => {
    const component = TestBed.runInInjectionContext(() => new ActionsComponent())
    component.type = type
    component.selectedViewIds = viewIds
    component.deleteStates()
    return (open.mock.lastCall as unknown[])[1] as { data: { model: string } }
  }

  it('names one or more properties without "States"', () => {
    expect(deleteModel('properties', [1]).data.model).toBe('1 Property')
    expect(deleteModel('properties', [1, 2, 3]).data.model).toBe('3 Properties')
  })

  it('names one or more tax lots', () => {
    expect(deleteModel('taxlots', [1]).data.model).toBe('1 Tax Lot')
    expect(deleteModel('taxlots', [1, 2]).data.model).toBe('2 Tax Lots')
  })
})
