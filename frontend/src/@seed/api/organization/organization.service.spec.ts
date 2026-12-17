import type { HttpEvent } from '@angular/common/http'
import { HttpEventType, provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { NEVER } from 'rxjs'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { rememberAgentResult } from '../agent/agent-result-store'
import { InventoryService } from '../inventory'
import { UserService } from '../user'
import { OrganizationService } from './organization.service'
import type { UploadAccessLevelInstancesResponse } from './organization.types'

describe('OrganizationService uploads', () => {
  let service: OrganizationService
  let http: HttpTestingController

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: UserService, useValue: { currentOrganizationId$: NEVER } },
        { provide: InventoryService, useValue: {} },
        { provide: ErrorService, useValue: {} },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    service = TestBed.inject(OrganizationService)
    http = TestBed.inject(HttpTestingController)
  })

  afterEach(() => {
    http.verify()
  })

  it('requests upload progress and forwards progress events and the upload response', () => {
    const file = new File(['name\nBuilding'], 'instances.csv', { type: 'text/csv' })
    const events: HttpEvent<UploadAccessLevelInstancesResponse>[] = []
    service.uploadAccessLevelInstances(7, file).subscribe((event) => events.push(event))

    const request = http.expectOne('/api/v3/organizations/7/access_levels/importer/')
    expect(request.request.method).toBe('PUT')
    expect(request.request.reportUploadProgress).toBe(true)
    expect(request.request.reportDownloadProgress).toBe(false)

    const body: unknown = request.request.body
    expect(body).toBeInstanceOf(FormData)
    if (!(body instanceof FormData)) {
      throw new Error('Expected an upload form')
    }
    expect(body.get('file')).toEqual(file)

    const progress = { type: HttpEventType.UploadProgress, loaded: 50, total: 100 } as const
    request.event(progress)
    expect(events).toContain(progress)

    const response: UploadAccessLevelInstancesResponse = { success: true, tempfile: 'instances.csv' }
    request.flush(response)
    const lastEvent = events.at(-1)
    expect(lastEvent?.type).toBe(HttpEventType.Response)
    if (lastEvent?.type === HttpEventType.Response) {
      expect(lastEvent.body).toEqual(response)
    }
  })
})

describe('OrganizationService user settings', () => {
  let service: OrganizationService
  let http: HttpTestingController
  const own = { filters: { city_2: { filterType: 'text', type: 'contains', filter: 'Denver' } }, sorts: ['city_2'] }
  const agent = { filters: { site_eui_1: { filterType: 'number', type: 'greaterThan', filter: 100 } }, sorts: ['-site_eui_1'] }

  beforeEach(() => {
    sessionStorage.clear()
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: UserService, useValue: { currentOrganizationId$: NEVER } },
        { provide: InventoryService, useValue: {} },
        { provide: ErrorService, useValue: {} },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    service = TestBed.inject(OrganizationService)
    http = TestBed.inject(HttpTestingController)
  })

  afterEach(() => {
    http.verify()
    sessionStorage.clear()
    // The result is also kept in memory, which the storage's clearing leaves
    rememberAgentResult(3, null)
  })

  it("never saves an inventory agent result's filters, from any page", () => {
    rememberAgentResult(3, { cycleId: 2, viewIds: null, shown: agent, before: own })

    service.updateOrganizationUser(3, 1, { filters: { properties: agent.filters }, sorts: { properties: agent.sorts }, pins: {} }).subscribe()

    const request = http.expectOne('/api/v4/organization_users/3/?organization_id=1')
    const sent = (request.request.body as { settings: Record<string, unknown> }).settings
    expect(sent).toEqual({ filters: { properties: own.filters }, sorts: { properties: own.sorts }, pins: {} })
    request.flush({ data: { settings: sent } })
  })

  it('saves the settings as they are without a result', () => {
    service.updateOrganizationUser(3, 1, { filters: { properties: agent.filters } }).subscribe()

    const request = http.expectOne('/api/v4/organization_users/3/?organization_id=1')
    expect(request.request.body).toEqual({ settings: { filters: { properties: agent.filters } } })
    request.flush({ data: { settings: {} } })
  })
})
