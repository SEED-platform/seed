import type { HttpErrorResponse, HttpEvent } from '@angular/common/http'
import { HttpEventType, provideHttpClient } from '@angular/common/http'
import type { TestRequest } from '@angular/common/http/testing'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import type { Observable } from 'rxjs'
import { BehaviorSubject, NEVER, of, throwError } from 'rxjs'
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

describe('OrganizationService access levels', () => {
  const url = '/api/v3/organizations/7'
  let currentOrganizationId$: BehaviorSubject<number>
  let service: OrganizationService
  let http: HttpTestingController
  // The level names that each stream last had (for users, the name of the first one's level)
  let latest: { organization?: string[]; tree?: string[]; users?: string }

  // Answers the requests for an organization's level names, wherever they are
  const flushLevels = (level: string, organizationUrl = url) => {
    const names = ['Root', level]
    http.expectOne(`${organizationUrl}/access_levels/tree/`).flush({ access_level_names: names, access_level_tree: [] })
    http.expectOne(`${organizationUrl}/users/`).flush({ users: [{ last_name: 'Smith', access_level: level }] })
    http.expectOne(`${organizationUrl}/`).flush({ organization: { access_level_names: names } })
  }

  beforeEach(() => {
    currentOrganizationId$ = new BehaviorSubject(7)
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: UserService, useValue: { currentOrganizationId$ } },
        { provide: InventoryService, useValue: {} },
        { provide: ErrorService, useValue: { handleError: () => throwError(() => new Error('Failed')) } },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    service = TestBed.inject(OrganizationService)
    http = TestBed.inject(HttpTestingController)
    latest = {}
    service.currentOrganization$.subscribe(({ access_level_names }) => (latest.organization = access_level_names))
    service.accessLevelTree$.subscribe(({ accessLevelNames }) => (latest.tree = accessLevelNames))
    service.organizationUsers$.subscribe(([user]) => (latest.users = user.access_level))
    flushLevels('Building')
  })

  afterEach(() => {
    http.verify()
  })

  const changes: [string, string, () => Observable<unknown>, (request: TestRequest) => void][] = [
    [
      'the levels change',
      'access_level_names/',
      () => service.updateAccessLevels(7, ['Root', 'Site']),
      (request) => {
        request.flush([])
      },
    ],
    [
      'an instance is renamed',
      '3/edit_instance/',
      () => service.editAccessLevelInstance(7, 3, 'North'),
      (request) => {
        request.flush({})
      },
    ],
    [
      'an instance is deleted',
      '3/delete_instance/',
      () => service.deleteAccessLevelInstance(7, 3),
      (request) => {
        request.flush(null)
      },
    ],
    [
      'an instance is deleted with a response the proxy cannot read',
      '3/delete_instance/',
      () => service.deleteAccessLevelInstance(7, 3),
      (request) => {
        request.error(new ProgressEvent('error'))
      },
    ],
  ]

  it.each(changes)('reloads everything with access levels before it completes when %s', (_, path, change, respond) => {
    const completed = vi.fn().mockName('completed')
    change().subscribe({ complete: completed })
    respond(http.expectOne(`${url}/access_levels/${path}`))
    expect(completed).not.toHaveBeenCalled()

    flushLevels('Site')

    expect(latest).toEqual({ organization: ['Root', 'Site'], tree: ['Root', 'Site'], users: 'Site' })
    expect(completed).toHaveBeenCalledTimes(1)
  })

  it("returns another organization's data without replacing the current organization's", () => {
    const returned: unknown[] = []
    service.getAccessLevelTree(8).subscribe(({ accessLevelNames }) => returned.push(accessLevelNames))
    service.getOrganizationUsers(8).subscribe(([user]) => returned.push(user.access_level))
    service.getById(8).subscribe(({ access_level_names }) => returned.push(access_level_names))

    flushLevels('Campus', '/api/v3/organizations/8')

    expect(returned).toEqual([['Root', 'Campus'], 'Campus', ['Root', 'Campus']])
    expect(latest).toEqual({ organization: ['Root', 'Building'], tree: ['Root', 'Building'], users: 'Building' })
  })

  it("ignores the previous organization's new instance if it is saved after a switch", () => {
    service.createAccessLevelInstance(7, 1, 'North').subscribe()
    const request = http.expectOne(`${url}/access_levels/add_instance/`)
    currentOrganizationId$.next(8)
    flushLevels('Campus', '/api/v3/organizations/8')

    request.flush({ access_level_names: ['Root', 'Building'], access_level_tree: [] })

    expect(latest.tree).toEqual(['Root', 'Campus'])
  })

  it('still loads the next organization after one fails to load', () => {
    currentOrganizationId$.next(8)
    http.expectOne('/api/v3/organizations/8/access_levels/tree/').flush({ access_level_names: [], access_level_tree: [] })
    http.expectOne('/api/v3/organizations/8/users/').flush({ users: [{ last_name: 'Smith' }] })
    http.expectOne('/api/v3/organizations/8/').flush(null, { status: 500, statusText: 'Server Error' })

    currentOrganizationId$.next(7)
    flushLevels('Site')

    expect(latest).toEqual({ organization: ['Root', 'Site'], tree: ['Root', 'Site'], users: 'Site' })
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
