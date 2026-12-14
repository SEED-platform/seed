import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { firstValueFrom, of } from 'rxjs'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { UserService } from '../user'
import { SalesforceService } from './salesforce.service'
import type { SalesforceConfig, SalesforceConfigSaveError } from './salesforce.types'

describe('SalesforceService', () => {
  let service: SalesforceService
  let http: HttpTestingController
  let alert: jasmine.Spy
  const config = {
    id: 3,
    my_domain_url: 'https://example.my.salesforce.com',
    consumer_key: 'key',
    consumer_secret: '',
    consumer_secret_configured: true,
  } as SalesforceConfig
  const badRequest = { status: 400, statusText: 'Bad Request' }

  const saveError = async (save: Promise<SalesforceConfig>): Promise<SalesforceConfigSaveError> => {
    try {
      await save
    } catch (error) {
      return error as SalesforceConfigSaveError
    }
    throw new Error('Expected the save to fail')
  }

  beforeEach(() => {
    alert = jasmine.createSpy('alert')
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: UserService, useValue: { currentOrganizationId$: of(1) } },
        { provide: SnackBarService, useValue: { alert, success: jasmine.createSpy('success') } },
      ],
    })
    service = TestBed.inject(SalesforceService)
    http = TestBed.inject(HttpTestingController)
    // the config and mappings that the service loads when it's created
    http.expectOne('/api/v3/salesforce_configs/?organization_id=1').flush({ status: 'success', salesforce_configs: [] })
    http.expectOne('/api/v3/salesforce_mappings/?organization_id=1').flush({ status: 'success', salesforce_mappings: [] })
  })

  afterEach(() => {
    http.verify()
  })

  it('never sends the read-only consumer_secret_configured, and sends a blank secret to keep the stored one', async () => {
    const saved = firstValueFrom(service.update(1, config))

    const request = http.expectOne('/api/v3/salesforce_configs/3/?organization_id=1')
    expect(request.request.method).toBe('PUT')
    expect(request.request.body).toEqual({
      id: 3,
      my_domain_url: 'https://example.my.salesforce.com',
      consumer_key: 'key',
      consumer_secret: '',
    })
    request.flush({ status: 'success', salesforce_config: config })
    expect(await saved).toEqual(config)
  })

  it('alerts and rethrows the field errors of a rejected save', async () => {
    const message = 'Enter the consumer secret again to change the Salesforce My Domain URL or consumer key.'
    const saved = saveError(firstValueFrom(service.update(1, { ...config, consumer_key: 'new key' })))

    http
      .expectOne('/api/v3/salesforce_configs/3/?organization_id=1')
      .flush({ status: 'error', message: 'Bad Request', errors: { consumer_secret: [message] } }, badRequest)

    const error = await saved
    expect(error.fieldErrors).toEqual({ consumer_secret: [message] })
    expect(alert).toHaveBeenCalledOnceWith(`Error updating Salesforce config: ${message}`)
  })

  it('handles a rejected save without field errors generically', async () => {
    const message = 'Only one Salesforce config can be created per organization'
    const saved = saveError(firstValueFrom(service.create(1, { ...config, id: null })))

    const request = http.expectOne('/api/v3/salesforce_configs/?organization_id=1')
    expect(request.request.method).toBe('POST')
    expect(Object.keys(request.request.body as object)).not.toContain('consumer_secret_configured')
    request.flush({ status: 'error', message }, badRequest)

    const error = await saved
    expect(error.fieldErrors).toBeUndefined()
    expect(alert).toHaveBeenCalledOnceWith(message)
  })

  it('tests the typed credentials and rethrows the backend message of a failure', async () => {
    const message = 'Salesforce rejected the consumer key or consumer secret. Check the External Client App.'
    const credentials = { my_domain_url: 'example.my.salesforce.com', consumer_key: 'key', consumer_secret: '' }
    const tested = firstValueFrom(service.test_connection(1, credentials))

    const request = http.expectOne('/api/v3/salesforce_configs/salesforce_connection/?organization_id=1')
    expect(request.request.method).toBe('POST')
    expect(request.request.body).toEqual({ salesforce_config: credentials })
    request.flush({ status: 'error', message }, badRequest)

    await expectAsync(tested).toBeRejectedWithError(message)
    expect(alert).toHaveBeenCalledOnceWith(`Salesforce Connection Error: ${message}`)
  })
})
