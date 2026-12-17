import type { HttpErrorResponse } from '@angular/common/http'
import { HttpClient } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import type { Observable } from 'rxjs'
import { catchError, EMPTY, exhaustMap, interval, takeWhile, throwError } from 'rxjs'
import type { ProgressResponse, ProgressStatus } from '.'

const finalStatuses: ProgressStatus[] = ['success', 'warning', 'error']

@Injectable({ providedIn: 'root' })
export class ProgressService {
  private _httpClient = inject(HttpClient)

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
            // Keep polling through network and server errors, since the task continues regardless, but stop for others,
            // e.g., once the user signs out
            return error.status === 0 || error.status >= 500 ? EMPTY : throwError(() => error)
          }),
        ),
      ),
      takeWhile(({ status }) => !finalStatuses.includes(status), true),
    )
  }
}
