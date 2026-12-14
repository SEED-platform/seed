import { Component, input } from '@angular/core'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideRouter } from '@angular/router'
import { of, ReplaySubject, throwError } from 'rxjs'
import type { Organization, SalesforceConfig, SalesforceConfigSaveError } from '@seed/api'
import { BbSalesforceService, ColumnService, LabelService, OrganizationService, SalesforceService } from '@seed/api'
import { AlertComponent } from '@seed/components'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { SalesforceBuildingIntegrationComponent } from './salesforce-building-integration.component'

// The alert's legacy animations need an animation provider, and only its content matters here
@Component({ selector: 'seed-alert', template: '<ng-content />' })
class AlertStubComponent {
  readonly showIcon = input(true)
}

describe('SalesforceBuildingIntegrationComponent', () => {
  let component: SalesforceBuildingIntegrationComponent
  let fixture: ComponentFixture<SalesforceBuildingIntegrationComponent>
  let config$: ReplaySubject<SalesforceConfig>
  let organization$: ReplaySubject<Organization>
  let update: jasmine.Spy
  let testConnection: jasmine.Spy
  const savedConfig = {
    id: 3,
    my_domain_url: 'https://example.my.salesforce.com',
    consumer_key: 'key',
    consumer_secret_configured: true,
  } as SalesforceConfig
  // e.g., a config from an earlier version, whose credentials were removed
  const withoutCredentials = { ...savedConfig, my_domain_url: null, consumer_key: null, consumer_secret_configured: false } as SalesforceConfig
  const fieldError = (field: string, message: string): SalesforceConfigSaveError => {
    return Object.assign(new Error(message), { fieldErrors: { [field]: [message] } })
  }

  const credentialControls = () => component.salesforceForm.controls.salesforceConfig.controls

  const setup = async ({ config = savedConfig, renderTemplate = false } = {}) => {
    config$ = new ReplaySubject<SalesforceConfig>(1)
    config$.next(config)
    // like the service, a successful save publishes the saved config
    update = jasmine.createSpy('update').and.callFake((_organizationId: number, toSave: SalesforceConfig) => {
      const { consumer_secret: _secret, ...saved } = toSave
      config$.next(saved)
      return of(saved)
    })
    testConnection = jasmine.createSpy('test_connection').and.returnValue(of({ status: 'success' }))
    organization$ = new ReplaySubject<Organization>(1)
    organization$.next({ id: 1, salesforce_enabled: true, bb_salesforce_enabled: false } as Organization)

    TestBed.configureTestingModule({
      imports: [SalesforceBuildingIntegrationComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        provideRouter([]),
        {
          provide: OrganizationService,
          useValue: { currentOrganization$: organization$, updateSettings: jasmine.createSpy('updateSettings').and.returnValue(of({})) },
        },
        {
          provide: SalesforceService,
          useValue: { config$, mappings$: of([]), update, create: jasmine.createSpy('create'), test_connection: testConnection },
        },
        { provide: BbSalesforceService, useValue: { config$: of({}) } },
        { provide: LabelService, useValue: { labels$: of([]) } },
        { provide: ColumnService, useValue: { propertyColumns$: of([]) } },
        { provide: MatDialog, useValue: {} },
      ],
    })
    if (renderTemplate) {
      TestBed.overrideComponent(SalesforceBuildingIntegrationComponent, {
        remove: { imports: [AlertComponent] },
        add: { imports: [AlertStubComponent] },
      })
    } else {
      TestBed.overrideComponent(SalesforceBuildingIntegrationComponent, { set: { template: '' } })
    }
    await TestBed.compileComponents()

    fixture = TestBed.createComponent(SalesforceBuildingIntegrationComponent)
    component = fixture.componentInstance
    fixture.detectChanges()
  }

  afterEach(() => {
    fixture.destroy()
  })

  describe('form', () => {
    beforeEach(async () => {
      await setup()
    })

    it('populates the credentials from the config, except the write-only consumer secret', () => {
      config$.next({ ...savedConfig, consumer_secret: 'never returned by the API' })

      expect(credentialControls().my_domain_url.value).toBe('https://example.my.salesforce.com')
      expect(credentialControls().consumer_key.value).toBe('key')
      expect(credentialControls().consumer_secret.value).toBe('')
    })

    it('says whether a consumer secret is stored', () => {
      expect(component.consumerSecretStatus).toBe('SF_CONSUMER_SECRET_CONFIGURED')

      config$.next({ ...savedConfig, consumer_secret_configured: false })
      expect(component.consumerSecretStatus).toBe('SF_CONSUMER_SECRET_NOT_CONFIGURED')
    })

    it('asks to reconfigure an enabled integration without complete credentials', () => {
      expect(component.needsReconfiguration).toBeFalse()

      config$.next(withoutCredentials)
      expect(component.needsReconfiguration).toBeTrue()

      config$.next({ ...savedConfig, consumer_secret_configured: false })
      expect(component.needsReconfiguration).toBeTrue()

      component.salesforceForm.controls.salesforce_enabled.setValue(false)
      expect(component.needsReconfiguration).toBeFalse()
    })

    it('saves a typed consumer secret, then clears it', () => {
      credentialControls().consumer_secret.setValue('new secret')

      component.submit()

      const [, config] = update.calls.mostRecent().args as [number, SalesforceConfig]
      expect(config).toEqual(jasmine.objectContaining({ id: 3, consumer_key: 'key', consumer_secret: 'new secret' }))
      expect(credentialControls().consumer_secret.value).toBe('')
    })

    it('saves a blank (never null) consumer secret to keep the stored one', () => {
      credentialControls().consumer_secret.setValue('typed secret')
      credentialControls().consumer_secret.reset()

      component.submit()

      const [, config] = update.calls.mostRecent().args as [number, SalesforceConfig]
      expect(config.consumer_secret).toBe('')
    })

    it("shows the backend's errors for the credentials until the form changes", () => {
      const message = 'Enter the consumer secret again to change the Salesforce My Domain URL or consumer key.'
      update.and.returnValue(throwError(() => fieldError('consumer_secret', message)))
      credentialControls().consumer_key.setValue('new key')

      component.submit()

      expect(component.fieldError('consumer_secret')).toBe(message)
      expect(component.fieldError('consumer_key')).toBeNull()
      expect(component.salesforceForm.valid).toBeFalse()

      // reverting the consumer key resolves the error
      credentialControls().consumer_key.setValue('key')
      expect(component.fieldError('consumer_secret')).toBeNull()
      expect(component.salesforceForm.valid).toBeTrue()
    })

    it('keeps the errors of a failed save when the organization is reloaded', () => {
      const message = 'Enter the consumer secret again to change the Salesforce My Domain URL or consumer key.'
      update.and.returnValue(throwError(() => fieldError('consumer_secret', message)))
      credentialControls().consumer_key.setValue('new key')

      component.submit()
      // like OrganizationService.updateSettings, which reloads the organization after saving it
      organization$.next({ id: 1, salesforce_enabled: true, bb_salesforce_enabled: false } as Organization)

      expect(component.fieldError('consumer_secret')).toBe(message)
      expect(component.salesforceForm.valid).toBeFalse()
    })

    it('tests the typed credentials, where a blank consumer secret means the stored one', () => {
      credentialControls().my_domain_url.setValue('example.my.salesforce.com')

      component.testConnection()

      expect(testConnection).toHaveBeenCalledOnceWith(1, {
        my_domain_url: 'example.my.salesforce.com',
        consumer_key: 'key',
        consumer_secret: '',
      })
      expect(component.testConnectionStatus).toBe('success')
    })

    it("shows the backend's message when a connection test fails", () => {
      const message = 'Salesforce credentials are not configured. Missing: consumer secret.'
      testConnection.and.returnValue(throwError(() => new Error(message)))

      component.testConnection()

      expect(component.testConnectionStatus).toBe('error')
      expect(component.testConnectionMessage).toBe(message)
    })
  })

  describe('template', () => {
    const text = () => (fixture.nativeElement as HTMLElement).textContent
    const secretInput = () => (fixture.nativeElement as HTMLElement).querySelector<HTMLInputElement>('input[formControlName="consumer_secret"]')

    it('asks to reconfigure removed credentials, and shows the External Client App fields with a hidden, blank secret', async () => {
      await setup({ config: withoutCredentials, renderTemplate: true })

      expect(text()).toContain('SF_RECONFIGURE_TEXT')
      expect(text()).toContain('SF_OAUTH_CREDENTIALS_TEXT')
      expect(text()).toContain('Salesforce My Domain URL')
      expect(text()).toContain('Consumer Key')
      expect(text()).toContain('SF_CONSUMER_SECRET_NOT_CONFIGURED')
      expect(secretInput().type).toBe('password')
      expect(secretInput().value).toBe('')
    })

    it('shows that a consumer secret is stored without asking to reconfigure', async () => {
      await setup({ renderTemplate: true })

      expect(text()).toContain('SF_CONSUMER_SECRET_CONFIGURED')
      expect(text()).not.toContain('SF_RECONFIGURE_TEXT')
      expect(secretInput().value).toBe('')
    })

    it("shows the backend's error with its field", async () => {
      const message = 'The Salesforce My Domain URL must start with https://.'
      await setup({ renderTemplate: true })
      update.and.returnValue(throwError(() => fieldError('my_domain_url', message)))

      component.submit()
      fixture.detectChanges()

      const errors = (fixture.nativeElement as HTMLElement).querySelectorAll('mat-error')
      expect(Array.from(errors, (error) => error.textContent.trim())).toEqual([message])
    })
  })
})
