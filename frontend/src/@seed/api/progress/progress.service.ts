import type { HttpErrorResponse } from '@angular/common/http'
import { HttpClient } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { catchError, EMPTY, exhaustMap, interval, takeWhile, throwError } from 'rxjs'
import { ErrorService } from '@seed/services'
import type { ProgressResponse, ProgressStatus } from '.'

const finalStatuses: ProgressStatus[] = ['success', 'warning', 'error']

@Injectable({ providedIn: 'root' })
export class ProgressService {
  private _httpClient = inject(HttpClient)
  private _errorService = inject(ErrorService)
  private _transloco = inject(TranslocoService)

  /*
   * Fetches progress for a given progress key
   */
  checkProgress(progressKey: string): Observable<ProgressResponse> {
    return this._httpClient.get<ProgressResponse>(`/api/v3/progress/${progressKey}/`)
  }

  /*
   * Checks a progress key for updates until its final status, which the last response has. The progress doesn't show
   * whether a task is done: it can reach 100% before the task finishes, and it is also 100% if the task fails
   */
  checkProgressLoop$(progressKey: string): Observable<ProgressResponse> {
    return interval(750).pipe(
      // Wait for slow responses instead of canceling them at the next interval
      exhaustMap(() =>
        this.checkProgress(progressKey).pipe(
          catchError((error: HttpErrorResponse) => {
            // Keep polling through network and server errors, since the task continues regardless
            if (error.status === 0 || error.status >= 500) return EMPTY
            // Stop for others, e.g., once the user signs out, and say so, since the task's outcome is unknown
            const message = this._transloco.translate('Progress check failed')
            this._errorService.handleError(error, message)
            return throwError(() => new Error(message))
          }),
        ),
      ),
      takeWhile(({ status }) => !finalStatuses.includes(status), true),
    )
  }
}
