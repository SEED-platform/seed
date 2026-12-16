import { Location } from '@angular/common'
import { HttpErrorResponse } from '@angular/common/http'
import { TestBed } from '@angular/core/testing'
import type { RouterStateSnapshot } from '@angular/router'
import type { Observable } from 'rxjs'
import { of, throwError } from 'rxjs'
import { OrganizationService, UserService, VersionService } from '@seed/api'
import { initialDataResolver } from './app.resolvers'
import { AuthService } from './core/auth'

describe('initialDataResolver', () => {
  const resolve = (getBrief: () => Observable<unknown>, pageUserId?: number) => {
    const replace = vi.fn().mockName('replace')
    vi.stubGlobal('location', { replace })
    const observer = { next: vi.fn().mockName('next'), error: vi.fn().mockName('error') }
    TestBed.configureTestingModule({
      providers: [
        { provide: AuthService, useValue: { pageUserId } },
        { provide: OrganizationService, useValue: { getBrief } },
        { provide: Location, useValue: { prepareExternalUrl: (url: string) => `/ng-app${url}` } },
        { provide: UserService, useValue: { getCurrentUser: () => of({ id: 1 }) } },
        { provide: VersionService, useValue: { get: () => of({}) } },
      ],
    })
    const state = { url: '/organizations/members' } as RouterStateSnapshot
    TestBed.runInInjectionContext(() => initialDataResolver(null, state)).subscribe(observer)
    return { observer, replace }
  }

  it('loads the page again if someone else used it before, so that nothing shows their data', () => {
    const { observer, replace } = resolve(() => of([]), 2)
    expect(replace).toHaveBeenCalledExactlyOnceWith('/ng-app/organizations/members')
    expect(observer.next).not.toHaveBeenCalled()
  })

  it('continues if there was no one before, or the same user signs in again', () => {
    for (const pageUserId of [undefined, 1]) {
      const { observer, replace } = resolve(() => of([]), pageUserId)
      expect(observer.next).toHaveBeenCalledTimes(1)
      expect(replace).not.toHaveBeenCalled()
      TestBed.resetTestingModule()
    }
  })

  it('fails if the organizations cannot be loaded', () => {
    const { observer } = resolve(() => throwError(() => new HttpErrorResponse({ status: 500 })))
    expect(observer.next).not.toHaveBeenCalled()
    expect(observer.error).toHaveBeenCalledTimes(1)
  })
})
