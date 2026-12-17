import { Location } from '@angular/common'
import type { HttpErrorResponse } from '@angular/common/http'
import { inject } from '@angular/core'
import type { ActivatedRouteSnapshot, RouterStateSnapshot } from '@angular/router'
import { TranslocoService } from '@jsverse/transloco'
import { catchError, EMPTY, forkJoin, mergeMap, NEVER, of, shareReplay, throwError } from 'rxjs'
import { ConfigService, OrganizationService, UserService, VersionService } from '@seed/api'
import { ErrorService } from '@seed/services'
import { AuthService } from './core/auth'

export const configResolver = () => {
  const configService = inject(ConfigService)
  return configService.config$
}

export const initialDataResolver = (_route: ActivatedRouteSnapshot, { url }: RouterStateSnapshot) => {
  const authService = inject(AuthService)
  const errorService = inject(ErrorService)
  const ngLocation = inject(Location)
  const transloco = inject(TranslocoService)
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
    shareReplay(1),
  )
  const organizations$ = organizationService.getBrief().pipe(
    catchError((error: HttpErrorResponse) => {
      if (error.status !== 401) return throwError(() => error)
      return user$.pipe(
        mergeMap(({ is_superuser }) => {
          // There are no organizations at all, so let superusers create one from the Admin page
          if (is_superuser) return of([])
          // The user has no organization, which the app can't be used without, so show the server's explanation and sign out
          errorService.handleError(error, transloco.translate('Error fetching organization'))
          authService.signOut()
          return EMPTY
        }),
      )
    }),
  )

  // Fork join multiple API endpoint calls to wait on all of them to finish
  return forkJoin([versionService.get(), user$, organizations$])
}
