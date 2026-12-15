import { HttpClient, type HttpErrorResponse } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import { catchError, from, map, mergeMap, type Observable, ReplaySubject, switchMap, tap, toArray } from 'rxjs'
import { OrganizationService } from '@seed/api'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import type { FullProgressResponse } from '../progress'
import type { DataQualityResults, DataQualityResultsResponse, Rule } from './data-quality.types'

@Injectable({ providedIn: 'root' })
export class DataQualityService {
  private _httpClient = inject(HttpClient)
  private _organizationService = inject(OrganizationService)
  private _snackBar = inject(SnackBarService)
  private _errorService = inject(ErrorService)
  private _transloco = inject(TranslocoService)
  private _rules = new ReplaySubject<Rule[]>()
  orgId: number
  rules$ = this._rules.asObservable()

  constructor() {
    this._organizationService.currentOrganization$.pipe(switchMap(({ org_id }) => this.getRules(org_id))).subscribe()
  }

  getRules(orgId: number): Observable<Rule[]> {
    const url = `/api/v3/data_quality_checks/${orgId}/rules/`
    return this._httpClient.get<Rule[]>(url).pipe(
      tap((dataQualityRules) => {
        this._rules.next(dataQualityRules)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching data quality rules'))
      }),
    )
  }

  putRule({ orgId, id, rule }): Observable<unknown> {
    const url = `/api/v3/data_quality_checks/${orgId}/rules/${id}/`
    return this._httpClient.put<Rule>(url, rule).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('Data quality rule updated'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error updating data quality rule'))
      }),
    )
  }

  /**
   * Enable or disable many rules at once (e.g. "Disable All"). There is no bulk v3 endpoint, so this PUTs each rule
   * whose state differs, a few at a time. Callers refresh the rules afterwards.
   */
  setRulesEnabled({ orgId, rules, enabled }: { orgId: number; rules: Rule[]; enabled: boolean }): Observable<Rule[]> {
    const rulesToUpdate = rules.filter((rule) => rule.enabled !== enabled)
    return from(rulesToUpdate).pipe(
      mergeMap((rule) => this._httpClient.put<Rule>(`/api/v3/data_quality_checks/${orgId}/rules/${rule.id}/`, { ...rule, enabled }), 5),
      toArray(),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error updating data quality rules'))
      }),
    )
  }

  postRule({ orgId, rule }): Observable<unknown> {
    const url = `/api/v3/data_quality_checks/${orgId}/rules/`
    return this._httpClient.post<Rule>(url, rule).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('Data quality rule created'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error creating data quality rule'))
      }),
    )
  }

  deleteRule({ orgId, id }): Observable<unknown> {
    const url = `/api/v3/data_quality_checks/${orgId}/rules/${id}/`
    return this._httpClient.delete(url).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('Rule deleted from organization'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error deleting rule'))
      }),
    )
  }

  resetRules(orgId: number): Observable<unknown> {
    const url = `/api/v3/data_quality_checks/${orgId}/rules/reset/`
    return this._httpClient.put(url, {}).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('Data quality rules reset'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error resetting data quality rules'))
      }),
    )
  }

  startDataQualityCheckForImportFile(orgId: number, importFileId: number): Observable<FullProgressResponse> {
    const url = `/api/v3/import_files/${importFileId}/start_data_quality_checks/?organization_id=${orgId}`
    return this._httpClient.post<FullProgressResponse>(url, {}).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error starting data quality checks for import file'))
      }),
    )
  }

  startDataQualityCheckForOrg(
    orgId: number,
    property_view_ids: number[],
    taxlot_view_ids: number[],
    goal_id: number | null,
  ): Observable<FullProgressResponse> {
    const url = `/api/v3/data_quality_checks/${orgId}/start/`
    const data = {
      property_view_ids,
      taxlot_view_ids,
      goal_id,
    }
    return this._httpClient.post<FullProgressResponse>(url, data).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching data quality results for organization'))
      }),
    )
  }

  getDataQualityResults(orgId: number, runId: number): Observable<DataQualityResults[]> {
    const url = `/api/v3/data_quality_checks/results/?organization_id=${orgId}&run_id=${runId}`
    return this._httpClient.get<DataQualityResultsResponse>(url).pipe(
      map(({ data }) => data),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching data quality results'))
      }),
    )
  }
}
