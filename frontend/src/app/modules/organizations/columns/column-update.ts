import type { TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { catchError, last, map, of, switchMap } from 'rxjs'
import type { ColumnService, ProgressResponse } from '@seed/api'
import type { UploaderService } from '@seed/services/uploader/uploader.service'
import type { SnackBarService } from 'app/core/snack-bar/snack-bar.service'

type ColumnUpdateParams = {
  columnService: ColumnService;
  snackBar: SnackBarService;
  transloco: TranslocoService;
  uploaderService: UploaderService;
  organizationId: number;
  tableName: string;
  changes: object;
}

/*
 * Saves column changes, which the API applies in a background task (e.g., rehashing the inventory when a column's
 * duplicate check setting changes). Waits for the task, reports the result in a snack bar, and reloads the columns
 * so pages show the saved settings. Emits whether it succeeded.
 *
 * Callers shouldn't stop this when they're destroyed, so the result is still reported after leaving the page.
 */
export const saveColumnChanges = ({
  columnService,
  snackBar,
  transloco,
  uploaderService,
  organizationId,
  tableName,
  changes,
}: ColumnUpdateParams): Observable<boolean> => {
  const progressBarObj = {
    message: '',
    progress: 0,
    complete: false,
    statusMessage: '',
    progressLastUpdated: null,
    progressLastChecked: null,
  }
  const reloadColumns = () =>
    tableName === 'TaxLotState' ? columnService.getTaxLotColumns(organizationId) : columnService.getPropertyColumns(organizationId)

  const taskFailed = () => {
    snackBar.alert(transloco.translate('Failed to update columns'))
    return of(false)
  }

  return columnService.updateMultipleColumns(organizationId, tableName, changes).pipe(
    // The column service already reported a rejected request (e.g., an invalid change)
    catchError(() => of(null)),
    switchMap((response: ProgressResponse | null) => {
      if (!response) return of(false)
      return uploaderService.checkProgressLoop({ progressKey: response.progress_key, progressBarObj }).pipe(
        last(),
        switchMap(({ status }) => {
          if (status !== 'success') return taskFailed()
          snackBar.success(transloco.translate('Columns Updated'))
          return reloadColumns().pipe(
            map(() => true),
            // A refresh error is already reported by the column service; the update still succeeded
            catchError(() => of(true)),
          )
        }),
        catchError(taskFailed),
      )
    }),
  )
}
