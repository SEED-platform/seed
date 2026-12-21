import type { HttpErrorResponse, HttpEvent } from '@angular/common/http'
import { HttpEventType, provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { NEVER, of } from 'rxjs'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { rememberAgentResult } from '../agent/agent-result-store'
import { InventoryService } from '../inventory'
import { UserService } from '../user'
import { OrganizationService } from './organization.service'
import type { UploadAccessLevelInstancesResponse } from './organization.types'

describe('OrganizationService', () => {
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

  it('reports no organizations for users without one, who get a 401', () => {
    const results: unknown[] = []
    service.organizations$.subscribe((organizations) => results.push(organizations))
    service.getBrief().subscribe((organizations) => results.push(organizations))

    http.expectOne('/api/v3/organizations/?brief=true').flush({ status: 'error' }, { status: 401, statusText: 'Unauthorized' })

    expect(results).toEqual([[], []])
  })

  it('does not mistake other errors for having no organizations', () => {
    const results: unknown[] = []
    service.organizations$.subscribe((organizations) => results.push(organizations))
    service.getBrief().subscribe({ error: ({ status }: HttpErrorResponse) => results.push(status) })

    http.expectOne('/api/v3/organizations/?brief=true').flush(null, { status: 500, statusText: 'Server Error' })

    expect(results).toEqual([500])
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

describe('OrganizationService refresh after a deletion', () => {
  // `remaining` is the server's list of organizations (null if there are none), and `next` the one it switches the user to
  const refresh = (current: number | string, remaining: number[] | null, next: number | string) => {
    const reload = vi.fn().mockName('reload')
    vi.stubGlobal('location', { reload })
    const getCurrentUser = vi
      .fn()
      .mockName('getCurrentUser')
      .mockReturnValue(of({ org_id: next }))
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: UserService, useValue: { currentOrganizationId$: NEVER, currentUser$: of({ org_id: current }), getCurrentUser } },
        { provide: InventoryService, useValue: {} },
        { provide: ErrorService, useValue: {} },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    TestBed.inject(OrganizationService)
      .refreshAfterDeletion()
      .subscribe({ error: () => undefined })
    const request = TestBed.inject(HttpTestingController).expectOne('/api/v3/organizations/?brief=true')
    if (remaining) {
      request.flush({ organizations: remaining.map((id) => ({ id, name: `Org ${id}` })) })
    } else {
      request.flush({ message: 'No organizations' }, { status: 401, statusText: 'Unauthorized' })
    }
    return { getCurrentUser, reload }
  }

  it('loads the organization that the server switched the user to', () => {
    const { getCurrentUser, reload } = refresh(4, [5], 5)
    expect(getCurrentUser).toHaveBeenCalledTimes(1)
    expect(reload).not.toHaveBeenCalled()
  })

  it('starts over for users without another organization', () => {
    expect(refresh(4, null, '').reload).toHaveBeenCalledTimes(1)
  })

  it('starts over for superusers without another organization, who can still list all of them', () => {
    expect(refresh(4, [5], '').reload).toHaveBeenCalledTimes(1)
  })

  it('leaves the user alone if their organization was not deleted, or they had none', () => {
    for (const current of [5, '']) {
      const { getCurrentUser, reload } = refresh(current, [5, 6], current)
      expect(getCurrentUser).not.toHaveBeenCalled()
      expect(reload).not.toHaveBeenCalled()
      TestBed.resetTestingModule()
    }
  })
})
