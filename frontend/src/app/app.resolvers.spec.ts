import { HttpErrorResponse } from '@angular/common/http'
import { TestBed } from '@angular/core/testing'
import type { Observable } from 'rxjs'
import { of, throwError } from 'rxjs'
import { OrganizationService, UserService, VersionService } from '@seed/api'
import { initialDataResolver } from './app.resolvers'
import { AuthService } from './core/auth'
import { SnackBarService } from './core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from './core/transloco/transloco-testing'

describe('initialDataResolver', () => {
  const resolve = (getBrief: () => Observable<unknown>, is_superuser = false) => {
    const getCurrentUser = vi.fn(() => of({ is_superuser }))
    const alert = vi.fn().mockName('alert')
    const signOut = vi.fn().mockName('signOut')
    const observer = { next: vi.fn().mockName('next'), error: vi.fn().mockName('error'), complete: vi.fn().mockName('complete') }
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: AuthService, useValue: { signOut } },
        { provide: OrganizationService, useValue: { getBrief } },
        { provide: SnackBarService, useValue: { alert } },
        { provide: UserService, useValue: { getCurrentUser } },
        { provide: VersionService, useValue: { get: () => of({}) } },
      ],
    })
    TestBed.runInInjectionContext(() => initialDataResolver()).subscribe(observer)
    return { alert, getCurrentUser, observer, signOut }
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
    const { alert, getCurrentUser, observer, signOut } = resolve(() => throwError(() => error), true)

    expect(observer.next).toHaveBeenCalledTimes(1)
    expect(getCurrentUser).toHaveBeenCalledTimes(1)
    expect(alert).not.toHaveBeenCalled()
    expect(signOut).not.toHaveBeenCalled()
  })

  it('keeps users signed in when the request fails for another reason', () => {
    const { observer, signOut } = resolve(() => throwError(() => new HttpErrorResponse({ status: 500 })))
    expect(signOut).not.toHaveBeenCalled()
    expect(observer.error).toHaveBeenCalledTimes(1)
  })
})
