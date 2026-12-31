import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { Router } from '@angular/router'
import { AuthService } from './auth.service'

const token = (expiresIn: number) => `header.${btoa(JSON.stringify({ exp: Date.now() / 1000 + expiresIn }))}.signature`
const valid = { access: token(300), refresh: token(3600) }

describe('AuthService', () => {
  let service: AuthService
  let http: HttpTestingController

  const isAuthenticated = () => {
    let result: boolean
    service.isAuthenticated().subscribe((authenticated) => {
      result = authenticated
    })
    return result
  }

  const signIn = () => {
    const observer = { next: vi.fn().mockName('next'), error: vi.fn().mockName('error') }
    service.signIn({ username: 'user@example.com', password: 'password' }).subscribe(observer)
    for (const request of http.match('/api/token/')) request.flush(valid)
    return observer
  }

  beforeEach(() => {
    localStorage.clear()
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), { provide: Router, useValue: {} }],
    })
    service = TestBed.inject(AuthService)
    http = TestBed.inject(HttpTestingController)
  })

  afterEach(() => {
    localStorage.clear()
  })

  it('uses the tokens from an earlier page load', () => {
    localStorage.setItem('accessToken', valid.access)
    expect(isAuthenticated()).toBe(true)
  })

  it('signs out if the server rejects the refresh token, e.g., because its signing key changed', () => {
    const start = (status: number) => {
      localStorage.setItem('accessToken', token(-1))
      localStorage.setItem('refreshToken', valid.refresh)
      const observer = { next: vi.fn().mockName('next'), error: vi.fn().mockName('error') }
      service.isAuthenticated().subscribe(observer)
      http.expectOne('/api/token/refresh/').flush(null, { status, statusText: 'Error' })
      return observer
    }

    expect(start(401).next).toHaveBeenCalledExactlyOnceWith(false)
    expect(service.refreshToken).toBe('')

    // A brief outage doesn't sign anyone out
    expect(start(502).error).toHaveBeenCalledTimes(1)
    expect(service.refreshToken).toBe(valid.refresh)
  })

  it.each([
    ['has expired', -1],
    ['could expire on the way to the server', 5],
  ])('refreshes an access token that %s', (_name, expiresIn) => {
    localStorage.setItem('accessToken', token(expiresIn))
    localStorage.setItem('refreshToken', valid.refresh)
    let result: boolean
    service.isAuthenticated().subscribe((authenticated) => {
      result = authenticated
    })
    http.expectOne('/api/token/refresh/').flush(valid)
    expect(result).toBe(true)
    expect(service.accessToken).toBe(valid.access)
  })

  it('keeps a newer session, e.g., from another tab, if the server rejects the old refresh token late', () => {
    localStorage.setItem('accessToken', token(-1))
    localStorage.setItem('refreshToken', token(60))
    const next = vi.fn().mockName('next')
    service.isAuthenticated().subscribe(next)

    localStorage.setItem('accessToken', valid.access)
    localStorage.setItem('refreshToken', valid.refresh)
    http.expectOne('/api/token/refresh/').flush(null, { status: 401, statusText: 'Unauthorized' })

    expect(next).toHaveBeenCalledExactlyOnceWith(true)
    expect(service.accessToken).toBe(valid.access)
    expect(service.refreshToken).toBe(valid.refresh)
  })

  for (const [reason, tokens] of [
    ['the session expires', { accessToken: token(-1), refreshToken: token(-1) }],
    ['signing out in another tab', {}],
    ['signing in in another tab', { accessToken: valid.access, refreshToken: valid.refresh }],
  ] as const) {
    it(`can sign in again in the same page after ${reason}`, () => {
      signIn()
      expect(isAuthenticated()).toBe(true)

      localStorage.clear()
      for (const [key, value] of Object.entries(tokens)) localStorage.setItem(key, value)
      expect(isAuthenticated()).toBe(reason === 'signing in in another tab')

      const { next, error } = signIn()
      expect(error).not.toHaveBeenCalled()
      expect(next).toHaveBeenCalledTimes(1)
      expect(isAuthenticated()).toBe(true)
    })
  }
})
