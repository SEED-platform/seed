import { inject } from '@angular/core'
import type { ResolveFn } from '@angular/router'
import { RedirectCommand, Router } from '@angular/router'
import { map, take } from 'rxjs'
import { UserService } from '@seed/api'

/**
 * Sends everyone but a superuser to another page. This is a resolver rather than a guard, since the router runs guards
 * before the app has loaded the current user (which the parent route's resolver does), e.g., on opening the page's URL.
 */
export const superuserResolver = (redirectTo: string): ResolveFn<boolean> => {
  return () => {
    const router = inject(Router)
    return inject(UserService).currentUser$.pipe(
      take(1),
      map((user) => (user.is_superuser ? true : new RedirectCommand(router.parseUrl(redirectTo)))),
    )
  }
}
