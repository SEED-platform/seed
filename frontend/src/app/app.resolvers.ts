import { Location } from '@angular/common'
import { inject } from '@angular/core'
import type { ActivatedRouteSnapshot, RouterStateSnapshot } from '@angular/router'
import { forkJoin, mergeMap, NEVER, of } from 'rxjs'
import { ConfigService, OrganizationService, UserService, VersionService } from '@seed/api'
import { AuthService } from './core/auth'

export const configResolver = () => {
  const configService = inject(ConfigService)
  return configService.config$
}

export const initialDataResolver = (_route: ActivatedRouteSnapshot, { url }: RouterStateSnapshot) => {
  const authService = inject(AuthService)
  const ngLocation = inject(Location)
  const organizationService = inject(OrganizationService)
  const userService = inject(UserService)
  const versionService = inject(VersionService)

  const user$ = userService.getCurrentUser().pipe(
    mergeMap((user) => {
      authService.pageUserId ??= user.id
      if (user.id === authService.pageUserId) return of(user)
      // Someone else used this page before, and the services still have their data, so load the page again instead
      location.replace(ngLocation.prepareExternalUrl(url))
      return NEVER
    }),
  )

  // Fork join multiple API endpoint calls to wait on all of them to finish
  return forkJoin([versionService.get(), user$, organizationService.getBrief()])
}
