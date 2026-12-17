import type { HttpErrorResponse } from '@angular/common/http'
import { inject } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import { catchError, EMPTY, forkJoin, mergeMap, of, shareReplay, throwError } from 'rxjs'
import { ConfigService, OrganizationService, UserService, VersionService } from '@seed/api'
import { ErrorService } from '@seed/services'
import { AuthService } from './core/auth'

export const configResolver = () => {
  const configService = inject(ConfigService)
  return configService.config$
}

export const initialDataResolver = () => {
  const authService = inject(AuthService)
  const errorService = inject(ErrorService)
  const transloco = inject(TranslocoService)
  const organizationService = inject(OrganizationService)
  const userService = inject(UserService)
  const versionService = inject(VersionService)

  const user$ = userService.getCurrentUser().pipe(shareReplay(1))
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
