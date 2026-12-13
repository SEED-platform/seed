import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { ErrorService } from '@seed/services'
import { UserService } from './user.service'
import type { CurrentUser } from './user.types'

describe('UserService color scheme', () => {
  let service: UserService
  let http: HttpTestingController
  let latest: CurrentUser

  const user = (id: number, orgId: number, settings: CurrentUser['settings'] | undefined) => ({ id, org_id: orgId, settings }) as CurrentUser

  /** Load the signed-in user as the app does at sign-in and whenever the organization changes */
  const load = (loaded: CurrentUser) => {
    service.getCurrentUser().subscribe()
    http.expectOne('/api/v3/users/current/').flush(loaded)
    return latest
  }

  beforeEach(() => {
    localStorage.clear()
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), { provide: ErrorService, useValue: {} }],
    })
    service = TestBed.inject(UserService)
    http = TestBed.inject(HttpTestingController)
    service.currentUser$.subscribe((current) => {
      latest = current
    })
  })

  afterEach(() => {
    localStorage.clear()
  })

  it('keeps the scheme chosen in one organization when the user switches to one where none was chosen', () => {
    expect(load(user(1, 10, { colorScheme: 'light' })).settings.colorScheme).toBe('light')

    expect(load(user(1, 20, {})).settings.colorScheme).toBe('light')
  })

  it('keeps it across a reload, when the first organization loaded has no scheme', () => {
    load(user(1, 10, { colorScheme: 'dark' }))
    TestBed.resetTestingModule()
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), { provide: ErrorService, useValue: {} }],
    })
    service = TestBed.inject(UserService)
    http = TestBed.inject(HttpTestingController)
    service.currentUser$.subscribe((current) => {
      latest = current
    })

    expect(load(user(1, 20, {})).settings.colorScheme).toBe('dark')
  })

  it('lets an organization that has its own scheme use it, and remembers that one from then on', () => {
    load(user(1, 10, { colorScheme: 'light' }))

    expect(load(user(1, 20, { colorScheme: 'dark' })).settings.colorScheme).toBe('dark')
    expect(load(user(1, 30, {})).settings.colorScheme).toBe('dark')
  })

  it('leaves the scheme unset, for the system to decide, until the user has chosen one', () => {
    expect(load(user(1, 10, {})).settings.colorScheme).toBeUndefined()
    expect(load(user(1, 20, undefined)).settings).toBeUndefined()
  })

  it('does not share one user\'s choice with another user of the same browser', () => {
    load(user(1, 10, { colorScheme: 'light' }))

    expect(load(user(2, 10, {})).settings.colorScheme).toBeUndefined()
  })

  it('keeps it when the user updates their profile and the reply carries no scheme', () => {
    load(user(1, 10, { colorScheme: 'light' }))

    service.updateUser(1, { first_name: 'Ada', last_name: 'Lovelace', email: 'ada@example.com' }).subscribe()
    http.expectOne('/api/v3/users/1/').flush(user(1, 20, {}))

    expect(latest.settings.colorScheme).toBe('light')
  })

  it('forgets a choice when asked to, and ignores the scheme it does not know', () => {
    load(user(1, 10, { colorScheme: 'light' }))
    service.rememberColorScheme(1, null)
    expect(load(user(1, 20, {})).settings.colorScheme).toBeUndefined()

    localStorage.setItem('color_scheme_1', 'sepia')
    expect(load(user(1, 30, {})).settings.colorScheme).toBeUndefined()
  })

  it('still loads the user when the browser will not store anything', () => {
    spyOn(Storage.prototype, 'setItem').and.throwError('blocked')
    spyOn(Storage.prototype, 'getItem').and.throwError('blocked')

    expect(load(user(1, 10, { colorScheme: 'light' })).settings.colorScheme).toBe('light')
    expect(load(user(1, 20, {})).settings.colorScheme).toBeUndefined()
  })
})
