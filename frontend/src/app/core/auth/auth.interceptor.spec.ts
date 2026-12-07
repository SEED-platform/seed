import { HttpClient, HttpErrorResponse, provideHttpClient, withInterceptors } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { Router } from '@angular/router'
import { of } from 'rxjs'
import { authInterceptor } from './auth.interceptor'
import { AuthService } from './auth.service'

describe('authInterceptor', () => {
  let http: HttpTestingController
  let client: HttpClient

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
        { provide: AuthService, useValue: { isAuthenticated: () => of(false), signOut: jasmine.createSpy('signOut') } },
        { provide: Router, useValue: {} },
      ],
    })
    http = TestBed.inject(HttpTestingController)
    client = TestBed.inject(HttpClient)
  })

  afterEach(() => {
    http.verify()
  })

  it('passes errors of unauthenticated requests through, so that sign-in can tell rate limits apart', () => {
    let error: unknown
    client.post('/api/token/', {}).subscribe({ error: (e: unknown) => (error = e) })

    http.expectOne('/api/token/').flush({ detail: 'Too many failed login attempts.' }, { status: 429, statusText: 'Too Many Requests' })

    expect(error).toEqual(jasmine.any(HttpErrorResponse))
    expect((error as HttpErrorResponse).status).toBe(429)
  })
})
