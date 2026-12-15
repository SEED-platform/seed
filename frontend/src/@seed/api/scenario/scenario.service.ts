import type { HttpErrorResponse } from '@angular/common/http'
import { HttpClient } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { catchError, tap } from 'rxjs'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'

@Injectable({ providedIn: 'root' })
export class ScenarioService {
  private _httpClient = inject(HttpClient)
  private _errorService = inject(ErrorService)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)

  deleteScenario(orgId: number, viewId: number, scenarioId: number): Observable<unknown> {
    const url = `/api/v3/properties/${viewId}/scenarios/${scenarioId}/?organization_id=${orgId}`
    return this._httpClient.delete<unknown>(url, {}).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('Successfully deleted scenario'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error deleting scenario'))
      }),
    )
  }
}
