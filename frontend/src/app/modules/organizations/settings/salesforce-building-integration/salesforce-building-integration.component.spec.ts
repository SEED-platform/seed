import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideNoopAnimations } from '@angular/platform-browser/animations'
import { provideRouter } from '@angular/router'
import { BehaviorSubject, of } from 'rxjs'
import { BbSalesforceService, ColumnService, LabelService, OrganizationService, SalesforceService } from '@seed/api'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { SalesforceBuildingIntegrationComponent } from './salesforce-building-integration.component'

describe('SalesforceBuildingIntegrationComponent', () => {
  let fixture: ComponentFixture<SalesforceBuildingIntegrationComponent>
  const organizationService = {
    currentOrganization$: new BehaviorSubject({ id: 1, salesforce_enabled: true, bb_salesforce_enabled: false }),
    updateSettings: vi.fn(() => of(null)),
  }
  const salesforceService = {
    config$: of({ id: 5, update_at_hour: 0, update_at_minute: 0 }),
    mappings$: of([]),
    update: vi.fn((_orgId: number, config: unknown) => of(config)),
  }
  const bbSalesforceService = { config$: of({}), update: vi.fn((_orgId: number, config: unknown) => of(config)), verifyToken: vi.fn() }

  const element = () => fixture.nativeElement as HTMLElement
  const button = (text: string) => [...element().querySelectorAll('button')].find((b) => b.textContent.trim() === text)
  const toggle = (integration: string) => {
    const toggles = [...element().querySelectorAll('mat-slide-toggle')]
    toggles
      .find(({ textContent }) => textContent.includes(integration))
      .querySelector('button')
      .click()
    fixture.detectChanges()
  }

  beforeEach(async () => {
    vi.clearAllMocks()
    await TestBed.configureTestingModule({
      imports: [SalesforceBuildingIntegrationComponent, MatIconTestingModule, getTranslocoTestingModule({})],
      providers: [
        // eslint-disable-next-line @typescript-eslint/no-deprecated -- seed-alert still animates with @angular/animations triggers
        provideNoopAnimations(),
        provideRouter([]),
        { provide: OrganizationService, useValue: organizationService },
        { provide: SalesforceService, useValue: salesforceService },
        { provide: BbSalesforceService, useValue: bbSalesforceService },
        { provide: LabelService, useValue: { labels$: of([]) } },
        { provide: ColumnService, useValue: { propertyColumns$: of([]) } },
        { provide: SnackBarService, useValue: {} },
      ],
    }).compileComponents()
    fixture = TestBed.createComponent(SalesforceBuildingIntegrationComponent)
    fixture.detectChanges()
    await fixture.whenStable()
    fixture.detectChanges()
  })

  it('saves the toggles with Save Changes, not on their own', () => {
    toggle('Individual Properties')
    toggle('Portfolio of Properties')
    expect(organizationService.updateSettings).not.toHaveBeenCalled()

    button('Save Changes').click()
    expect(organizationService.updateSettings).toHaveBeenCalledExactlyOnceWith({
      id: 1,
      salesforce_enabled: false,
      bb_salesforce_enabled: true,
    })
  })

  it("saves only the configuration of an integration that's on", () => {
    // An invalid value that turning the integration off then hides
    fixture.componentInstance.salesforceForm.controls.salesforceConfig.controls.update_at_hour.setValue(99)
    toggle('Individual Properties')
    toggle('Portfolio of Properties')

    button('Save Changes').click()
    expect(salesforceService.update).not.toHaveBeenCalled()
    expect(bbSalesforceService.update).toHaveBeenCalledOnce()
  })

  it("can't log in to the portfolio integration until it's saved", () => {
    toggle('Portfolio of Properties')
    expect(button('Login').disabled).toBe(true)
  })
})
