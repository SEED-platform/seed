import { TestBed } from '@angular/core/testing'
import type { ActivatedRouteSnapshot, RouterStateSnapshot } from '@angular/router'
import { provideRouter, RedirectCommand } from '@angular/router'
import type { Observable } from 'rxjs'
import { firstValueFrom, of, ReplaySubject } from 'rxjs'
import type { CurrentUser } from '@seed/api'
import { UserService } from '@seed/api'
import { superuserResolver } from './superuser.resolver'

describe('superuserResolver', () => {
  const resolver = (currentUser$: Observable<Partial<CurrentUser>>) => {
    TestBed.configureTestingModule({ providers: [provideRouter([]), { provide: UserService, useValue: { currentUser$ } }] })
    const result$ = TestBed.runInInjectionContext(() => {
      return superuserResolver('/organizations/agent')({} as ActivatedRouteSnapshot, {} as RouterStateSnapshot)
    })
    return result$ as Observable<boolean | RedirectCommand>
  }

  it('lets a superuser in', async () => {
    expect(await firstValueFrom(resolver(of({ is_superuser: true })))).toBeTrue()
  })

  it('sends anyone else to the page it is given', async () => {
    const result = await firstValueFrom(resolver(of({ is_superuser: false })))

    expect(result).toBeInstanceOf(RedirectCommand)
    expect(String((result as RedirectCommand).redirectTo)).toBe('/organizations/agent')
  })

  it('waits for the current user, which loads after the router checks guards', () => {
    const currentUser$ = new ReplaySubject<Partial<CurrentUser>>(1)
    let resolved: boolean | RedirectCommand | undefined
    resolver(currentUser$).subscribe((result) => (resolved = result))

    expect(resolved).toBeUndefined()

    currentUser$.next({ is_superuser: true })
    expect(resolved).toBeTrue()
  })
})
