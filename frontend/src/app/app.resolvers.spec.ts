import { Location } from '@angular/common'
import { HttpErrorResponse } from '@angular/common/http'
import { TestBed } from '@angular/core/testing'
import type { RouterStateSnapshot } from '@angular/router'
import type { Observable } from 'rxjs'
import { of, throwError } from 'rxjs'
import { OrganizationService, UserService, VersionService } from '@seed/api'
import { initialDataResolver } from './app.resolvers'
import { AuthService } from './core/auth'
import { SnackBarService } from './core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from './core/transloco/transloco-testing'

describe('initialDataResolver', () => {
  const resolve = (
    getBrief: () => Observable<unknown>,
    { is_superuser = false, pageUserId }: { is_superuser?: boolean; pageUserId?: number } = {},
  ) => {
    const replace = vi.fn().mockName('replace')
    vi.stubGlobal('location', { replace })
    const getCurrentUser = vi.fn(() => of({ id: 1, is_superuser }))
    const alert = vi.fn().mockName('alert')
    const signOut = vi.fn().mockName('signOut')
    const observer = { next: vi.fn().mockName('next'), error: vi.fn().mockName('error'), complete: vi.fn().mockName('complete') }
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: AuthService, useValue: { pageUserId, signOut } },
        { provide: OrganizationService, useValue: { getBrief } },
        { provide: SnackBarService, useValue: { alert } },
        { provide: Location, useValue: { prepareExternalUrl: (url: string) => `/ng-app${url}` } },
        { provide: UserService, useValue: { getCurrentUser } },
        { provide: VersionService, useValue: { get: () => of({}) } },
      ],
    })
    const state = { url: '/organizations/members' } as RouterStateSnapshot
    TestBed.runInInjectionContext(() => initialDataResolver(null, state)).subscribe(observer)
    return { alert, getCurrentUser, observer, replace, signOut }
  }

  it('signs out users without an organization, showing the explanation from the server', () => {
    const error = new HttpErrorResponse({ status: 401, error: { status: 'error', message: 'No organizations' } })
    const { alert, observer, signOut } = resolve(() => throwError(() => error))

    expect(alert).toHaveBeenCalledExactlyOnceWith('No organizations')
    expect(signOut).toHaveBeenCalledTimes(1)
    // Completing without a value cancels the navigation
    expect(observer.next).not.toHaveBeenCalled()
    expect(observer.complete).toHaveBeenCalledTimes(1)
  })

  it('lets superusers in when there are no organizations at all, so that they can create one', () => {
    const error = new HttpErrorResponse({ status: 401, error: { status: 'error', message: 'No organizations' } })
    const { alert, getCurrentUser, observer, signOut } = resolve(() => throwError(() => error), { is_superuser: true })

    expect(observer.next).toHaveBeenCalledTimes(1)
    expect(getCurrentUser).toHaveBeenCalledTimes(1)
    expect(alert).not.toHaveBeenCalled()
    expect(signOut).not.toHaveBeenCalled()
  })

  it('loads the page again if someone else used it before, so that nothing shows their data', () => {
    const { observer, replace } = resolve(() => of([]), { pageUserId: 2 })
    expect(replace).toHaveBeenCalledExactlyOnceWith('/ng-app/organizations/members')
    expect(observer.next).not.toHaveBeenCalled()
  })

  it('leaves the explanation for users without an organization until after that', () => {
    const { alert, replace, signOut } = resolve(() => throwError(() => new HttpErrorResponse({ status: 401 })), { pageUserId: 2 })
    expect(replace).toHaveBeenCalledTimes(1)
    expect(alert).not.toHaveBeenCalled()
    expect(signOut).not.toHaveBeenCalled()
  })

  it('continues if there was no one before, or the same user signs in again', () => {
    for (const pageUserId of [undefined, 1]) {
      const { observer, replace } = resolve(() => of([]), { pageUserId })
      expect(observer.next).toHaveBeenCalledTimes(1)
      expect(replace).not.toHaveBeenCalled()
      TestBed.resetTestingModule()
    }
  })

  it('keeps users signed in when the request fails for another reason', () => {
    const { observer, signOut } = resolve(() => throwError(() => new HttpErrorResponse({ status: 500 })))
    expect(signOut).not.toHaveBeenCalled()
    expect(observer.error).toHaveBeenCalledTimes(1)
  })
})
