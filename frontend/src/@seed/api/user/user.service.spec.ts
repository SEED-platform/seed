import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { throwError } from 'rxjs'
import { ErrorService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { UserService } from './user.service'
import type { CurrentUser } from './user.types'

describe('UserService color scheme', () => {
  let service: UserService
  let http: HttpTestingController
  let currentUser: CurrentUser

  const loadUser = (user: Partial<CurrentUser>) => {
    service.getCurrentUser().subscribe()
    http.expectOne('/api/v3/users/current/').flush({ id: 1, settings: {}, ...user })
  }

  beforeEach(() => {
    const handleError = (error: Error) => throwError(() => error)
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [provideHttpClient(), provideHttpClientTesting(), { provide: ErrorService, useValue: { handleError } }],
    })
    service = TestBed.inject(UserService)
    http = TestBed.inject(HttpTestingController)
    service.currentUser$.subscribe((user) => {
      currentUser = user
    })
  })

  it('is saved for the user rather than for an organization', () => {
    loadUser({ org_id: 10, color_scheme: 'auto' })

    service.updateColorScheme('dark').subscribe()
    const { request } = http.expectOne('/api/v4/users/current/color_scheme/')
    expect(request.method).toBe('PUT')
    expect(request.body).toEqual({ color_scheme: 'dark' })
  })

  it('updates the current user, including when they switch organizations during the save', () => {
    loadUser({ org_id: 10, color_scheme: 'auto' })

    service.updateColorScheme('dark').subscribe()
    const save = http.expectOne('/api/v4/users/current/color_scheme/')
    loadUser({ org_id: 20, color_scheme: 'auto' })
    save.flush({ color_scheme: 'dark' })

    expect(currentUser).toMatchObject({ org_id: 20, color_scheme: 'dark' })
  })

  it('leaves the current user as is when the save fails', () => {
    loadUser({ org_id: 10, color_scheme: 'light' })

    const onError = vi.fn()
    service.updateColorScheme('dark').subscribe({ error: onError })
    http.expectOne('/api/v4/users/current/color_scheme/').flush(null, { status: 500, statusText: 'Server Error' })

    expect(onError).toHaveBeenCalledOnce()
    expect(currentUser.color_scheme).toBe('light')
  })
})

describe('UserService without an organization', () => {
  it('waits for an organization, then loads its ID and the authorization', () => {
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [provideHttpClient(), provideHttpClientTesting(), { provide: ErrorService, useValue: {} }],
    })
    const service = TestBed.inject(UserService)
    const http = TestBed.inject(HttpTestingController)
    const organizationIds: number[] = []
    service.currentOrganizationId$.subscribe((id) => organizationIds.push(id))
    const loadUser = (org_id: number | string) => {
      service.getCurrentUser().subscribe()
      http.expectOne('/api/v3/users/current/').flush({ id: 1, settings: {}, org_id })
    }

    // The server sends an empty string
    loadUser('')
    http.verify()
    expect(organizationIds).toEqual([])

    loadUser(5)
    http.expectOne('/api/v3/users/1/is_authorized/?organization_id=5')
    expect(organizationIds).toEqual([5])
  })
})
