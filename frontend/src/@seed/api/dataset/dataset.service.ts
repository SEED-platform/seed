import type { HttpErrorResponse } from '@angular/common/http'
import { HttpClient } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { BehaviorSubject, catchError, EMPTY, map, ReplaySubject, tap } from 'rxjs'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { UserService } from '../user'
import type { CountDatasetsResponse, Dataset, DatasetResponse, ImportFile, ImportFileResponse, ListDatasetsResponse } from './dataset.types'

@Injectable({ providedIn: 'root' })
export class DatasetService {
  private _httpClient = inject(HttpClient)
  private _userService = inject(UserService)
  private _errorService = inject(ErrorService)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private _datasetCount = new ReplaySubject<number>(1)
  private _datasets = new ReplaySubject<Dataset[]>(1)
  private _datasetsLoadError = new BehaviorSubject<boolean>(false)
  private _datasetListRequestId = 0
  datasetCount$ = this._datasetCount.asObservable()
  datasets$ = this._datasets.asObservable()
  // True when the most recent list() request failed; pages show an inline error with a retry instead of a snackbar
  datasetsLoadError$ = this._datasetsLoadError.asObservable()
  orgId: number

  constructor() {
    // Refresh dataset count only when the organization ID changes
    this._userService.currentOrganizationId$
      .pipe(
        tap((orgId) => {
          this.orgId = orgId
          this.list(this.orgId).subscribe()
          this.countDatasets(this.orgId)
        }),
      )
      .subscribe()
  }

  list(organizationId: number): Observable<Dataset[]> {
    const requestId = ++this._datasetListRequestId
    const url = `/api/v3/datasets/?organization_id=${organizationId}`
    this._datasetsLoadError.next(false)
    return this._httpClient.get<ListDatasetsResponse>(url).pipe(
      map(({ datasets }) => datasets),
      tap((datasets) => {
        if (requestId !== this._datasetListRequestId) return
        this._datasetsLoadError.next(false)
        this._datasets.next(datasets)
      }),
      catchError(() => {
        if (requestId === this._datasetListRequestId) this._datasetsLoadError.next(true)
        return EMPTY
      }),
    )
  }

  get(orgId: number, datasetId: number): Observable<Dataset> {
    const url = `/api/v3/datasets/${datasetId}/?organization_id=${orgId}`
    return this._httpClient.get<DatasetResponse>(url).pipe(
      map(({ dataset }) => dataset),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching dataset'))
      }),
    )
  }

  create(orgId: number, name: string): Observable<Dataset> {
    const url = `/api/v3/datasets/?organization_id=${orgId}`
    return this._httpClient.post<Dataset>(url, { name }).pipe(
      tap((response) => {
        console.log('temp', response)
      }),
      tap(() => {
        this.countDatasets(orgId)
        this.list(orgId).subscribe()
        // this._snackBar.success('Dataset created successfully')
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error creating dataset count'))
      }),
    )
  }

  update(orgId: number, datasetId: number, name: string): Observable<Dataset> {
    const url = `/api/v3/datasets/${datasetId}/?organization_id=${orgId}`
    return this._httpClient.put<Dataset>(url, { dataset: name }).pipe(
      tap((response) => {
        console.log('temp', response)
      }),
      tap(() => {
        this.countDatasets(orgId)
        this.list(orgId).subscribe()
        this._snackBar.success(this._transloco.translate('Dataset updated successfully'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error updating dataset'))
      }),
    )
  }

  delete(orgId: number, datasetId: number) {
    const url = `/api/v3/datasets/${datasetId}/?organization_id=${orgId}`
    return this._httpClient.delete(url).pipe(
      tap(() => {
        this.countDatasets(orgId)
        this.list(orgId).subscribe()
        this._snackBar.success(this._transloco.translate('Dataset deleted successfully'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error deleting dataset'))
      }),
    )
  }

  countDatasets(orgId: number) {
    this._httpClient
      .get<CountDatasetsResponse>(`/api/v3/datasets/count/?organization_id=${orgId}`)
      .pipe(
        map(({ datasets_count }) => datasets_count),
        tap((datasetsCount) => {
          this._datasetCount.next(datasetsCount)
        }),
        catchError((error: HttpErrorResponse) => {
          return this._errorService.handleError(error, this._transloco.translate('Error fetching dataset count'))
        }),
      )
      .subscribe()
  }

  deleteFile(orgId: number, fileId: number) {
    const url = `/api/v3/import_files/${fileId}/?organization_id=${orgId}`
    return this._httpClient.delete(url).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('File deleted successfully'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error deleting file'))
      }),
    )
  }

  getImportFile(orgId: number, fieldId: number): Observable<ImportFile> {
    const url = `/api/v3/import_files/${fieldId}/?organization_id=${orgId}`
    return this._httpClient.get<ImportFileResponse>(url).pipe(
      map(({ import_file }) => import_file),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching import file'))
      }),
    )
  }

  checkMetersTabExists(orgId: number, fileId: number): Observable<boolean> {
    const url = `/api/v3/import_files/${fileId}/check_meters_tab_exists?organization_id=${orgId}`
    return this._httpClient.get<{ status: string; data: boolean }>(url).pipe(
      map(({ data }) => data),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error checking meters tab existence'))
      }),
    )
  }

  reuseInventoryFileForMeters(orgId: number, fileId: number): Observable<number> {
    const url = '/api/v3/import_files/reuse_inventory_file_for_meters/'
    const data = { organization_id: orgId, import_file_id: fileId }
    return this._httpClient.post<{ import_file_id: number }>(url, data).pipe(
      map(({ import_file_id }) => import_file_id),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error reusing file for meter data'))
      }),
    )
  }
}
