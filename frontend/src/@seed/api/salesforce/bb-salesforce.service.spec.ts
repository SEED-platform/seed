import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { firstValueFrom, of } from 'rxjs'
import { ErrorService } from '@seed/services/error/error.service'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { UserService } from '../user'
import { BbSalesforceService } from './bb-salesforce.service'
import type { BbSalesforceConfig } from './salesforce.types'

describe('BbSalesforceService', () => {
  let service: BbSalesforceService
  let http: HttpTestingController
  const stored: BbSalesforceConfig = {
    id: 3,
    organization_id: 1,
    salesforce_url: 'https://example.my.salesforce.com',
    client_id: 'client',
    client_secret: 'secret',
  }

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: UserService, useValue: { currentOrganizationId$: of(1) } },
        { provide: ErrorService, useValue: {} },
        { provide: SnackBarService, useValue: { success: vi.fn() } },
      ],
    })
    service = TestBed.inject(BbSalesforceService)
    http = TestBed.inject(HttpTestingController)
    // the config that the service loads when it's created
    http.expectOne('/api/v3/bb_salesforce/configs/?organization_id=1').flush({ status: 'success', bb_salesforce_configs: stored })
  })

  afterEach(() => {
    http.verify()
  })

  it('replays the saved config from the update response, so a later save does not send blank values', async () => {
    const saved = { ...stored, salesforce_url: 'https://new.my.salesforce.com' }
    const response = firstValueFrom(service.update(1, { salesforce_url: saved.salesforce_url }))

    const request = http.expectOne('/api/v3/bb_salesforce/configs/update_config/?organization_id=1')
    expect(request.request.method).toBe('PUT')
    request.flush({ status: 'success', bb_salesforce_configs: saved })

    expect(await response).toEqual(saved)
    expect(await firstValueFrom(service.config$)).toEqual(saved)
  })
})
