import type { HttpErrorResponse } from '@angular/common/http'
import { HttpClient } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import type { Observable, Subscription } from 'rxjs'
import { BehaviorSubject, catchError, interval, map, Subject, takeUntil, takeWhile, tap, withLatestFrom } from 'rxjs'
import type { FullProgressResponse } from '@seed/api'
import { OrganizationService } from '@seed/api'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { UserService } from '../user'
import type {
  AnalysesMessage,
  Analysis,
  AnalysisCreateData,
  AnalysisResponse,
  AnalysisServiceType,
  AnalysisSummary,
  AnalysisView,
  AnalysisViews,
  ListAnalysesResponse,
  ListMessagesResponse,
  PropertyAnalysesResponse,
  UsedColumn,
  UsedColumnsResponse,
  View,
} from './analysis.types'

@Injectable({ providedIn: 'root' })
export class AnalysisService {
  private _httpClient = inject(HttpClient)
  private _organizationService = inject(OrganizationService)
  private _userService = inject(UserService)
  private _snackBar = inject(SnackBarService)
  private _errorService = inject(ErrorService)
  private _transloco = inject(TranslocoService)
  private _analyses = new BehaviorSubject<Analysis[]>([])
  private _analysis = new BehaviorSubject<Analysis>(null)
  private _views = new BehaviorSubject<View[]>([])
  private _view = new BehaviorSubject<View>(null)
  private _originalView = new BehaviorSubject<number>(null)
  private _originalViews = new BehaviorSubject<Record<number, number>>(null)
  private _messages = new BehaviorSubject<AnalysesMessage[]>([])
  private readonly _unsubscribeAll$ = new Subject<void>()
  orgId: number
  analyses$ = this._analyses.asObservable()
  analysis$ = this._analysis.asObservable()
  views$ = this._views.asObservable()
  view$ = this._view.asObservable()
  originalView$ = this._originalView.asObservable()
  originalViews$ = this._originalViews.asObservable()
  messages$ = this._messages.asObservable()
  pollingStatuses?: Subscription

  constructor() {
    this._userService.currentOrganizationId$
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap((orgId) => {
          this.orgId = orgId
          this.getAnalyses(orgId)
        }),
      )
      .subscribe()
  }

  // Method to update the analyses list
  updateAnalyses(analyses: Analysis[]): void {
    this._analyses.next(analyses)
  }

  getAnalyses(orgId: number) {
    // Views come from `getAnalysisViews` instead: the list endpoint's output files are server paths rather than URLs,
    // and pushing its views into `views$` could replace an analysis's views (e.g., while polling statuses)
    const url = `/api/v3/analyses/?organization_id=${orgId}&include_views=false`
    this._httpClient
      .get<ListAnalysesResponse>(url)
      .pipe(
        tap((response) => {
          this._analyses.next(response.analyses)
        }),
        catchError((error: HttpErrorResponse) => {
          return this._errorService.handleError(error, this._transloco.translate('Error fetching analyses'))
        }),
      )
      .subscribe()
  }

  // get AnalysesMessages (for all analyses or for a single one)
  getMessages(orgId: number, analysisId: number) {
    const url = `/api/v3/analyses/${analysisId}/messages/?organization_id=${orgId}`
    this._httpClient
      .get<ListMessagesResponse>(url)
      .pipe(
        map((response) => response.messages),
        tap((response) => {
          this._messages.next(response)
        }),
        catchError((error: HttpErrorResponse) => {
          return this._errorService.handleError(error, this._transloco.translate('Error fetching analyses messages'))
        }),
      )
      .subscribe()
  }

  // get single analysis
  getAnalysis(orgId: number, analysisId: number) {
    const url = `/api/v3/analyses/${analysisId}?organization_id=${orgId}`
    this._httpClient
      .get<AnalysisResponse>(url)
      .pipe(
        map((response) => response.analysis),
        tap((analysis) => {
          this._analysis.next(analysis)
        }),
        catchError((error: HttpErrorResponse) => {
          return this._errorService.handleError(error, this._transloco.translate('Error fetching analyses'))
        }),
      )
      .subscribe()
  }

  // get analyses for a property (by property ID)
  getPropertyAnalyses(_propertyId): Observable<Analysis[]> {
    const url = `/api/v3/properties/${_propertyId}/analyses/?organization_id=${this.orgId}`
    return this._httpClient.get<PropertyAnalysesResponse>(url).pipe(
      map((response) => response.analyses),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching analyses for this property'))
      }),
    )
  }

  // get analysis views
  getAnalysisViews(orgId: number, analysisId: number) {
    const url = `/api/v3/analyses/${analysisId}/views?organization_id=${orgId}`
    this._httpClient
      .get<AnalysisViews>(url)
      .pipe(
        tap((response) => {
          this._views.next(response.views)
          this._originalViews.next(response.original_views)
        }),
        catchError((error: HttpErrorResponse) => {
          return this._errorService.handleError(error, this._transloco.translate('Error fetching analyses'))
        }),
      )
      .subscribe()
  }

  // get analysis view
  getAnalysisView(orgId: number, analysisId: number, viewId: number): Observable<AnalysisView> {
    const url = `/api/v3/analyses/${analysisId}/views/${viewId}/?organization_id=${orgId}`
    return this._httpClient.get<AnalysisView>(url).pipe(
      tap(({ view, original_view }) => {
        this._view.next(view)
        this._originalView.next(original_view)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching analysis view'))
      }),
    )
  }

  // delete analysis
  delete(orgId: number, id: number) {
    const url = `/api/v3/analyses/${id}/?organization_id=${this.orgId}`
    return this._httpClient.delete(url).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('Analysis deleted successfully'))
        this.getAnalyses(orgId)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error deleting analysis'))
      }),
    )
  }

  create(orgId: number, data: AnalysisCreateData): Observable<FullProgressResponse> {
    const url = `/api/v3/analyses/?organization_id=${orgId}&start_analysis=true`
    return this._httpClient.post<FullProgressResponse>(url, data).pipe(
      tap((response) => {
        if (response.status === 'error') {
          return this._errorService.handleError(response.errors as HttpErrorResponse, this._transloco.translate('Error creating analysis'))
        }
        this._snackBar.success(this._transloco.translate('Running Analysis'))
        this.getAnalyses(orgId)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error creating analysis'))
      }),
    )
  }

  // Get all property and taxlot columns that have data in them for an org (used by Public Data Sharing)
  getUsedColumns(orgId: number): Observable<UsedColumn[]> {
    const url = `/api/v3/analyses/used_columns/?organization_id=${orgId}`
    return this._httpClient.get<UsedColumnsResponse>(url).pipe(
      map((response) => response.columns),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching used columns'))
      }),
    )
  }

  summary(orgId: number, cycleId: number): Observable<AnalysisSummary> {
    const url = `/api/v4/analyses/stats/?cycle_id=${cycleId}&organization_id=${orgId}`
    return this._httpClient.get<AnalysisSummary>(url).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching analysis summary'))
      }),
    )
  }

  stopAnalysis(orgId: number, analysisId: number): Observable<Analysis> {
    const url = `/api/v3/analyses/${analysisId}/stop/?organization_id=${orgId}`
    return this._httpClient.post<Analysis>(url, {}).pipe(
      tap((data) => {
        console.log('Analysis stopped:', data)
        this._snackBar.success(this._transloco.translate('Analysis stopped successfully'))
        this.getAnalyses(orgId)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error stopping analysis'))
      }),
    )
  }

  startAnalysis(orgId: number, analysisId: number): Observable<Analysis> {
    const url = `/api/v3/analyses/${analysisId}/start/?organization_id=${orgId}`
    return this._httpClient.post<Analysis>(url, {}).pipe(
      tap((data) => {
        console.log('Analysis started:', data)
        this._snackBar.success(this._transloco.translate('Analysis started'))
        this.getAnalyses(orgId)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error starting analysis'))
      }),
    )
  }

  /*
   * Poll for analysis statuses
   * Fetch analyses every 5 seconds until all analyses are in a terminal state
   */
  pollStatuses(orgId: number) {
    const isPolling = this.pollingStatuses && !this.pollingStatuses.closed
    if (isPolling) return

    const runningStatuses = new Set(['Pending Creation', 'Creating', 'Queued', 'Running'])
    this.pollingStatuses = interval(5000)
      .pipe(
        withLatestFrom(this.analyses$),
        takeWhile(([_, analyses]) => analyses.some((a) => runningStatuses.has(a.status)), true),
        tap(() => {
          this.getAnalyses(orgId)
        }),
      )
      .subscribe()
  }

  getAnalysisDescription(analysis: Analysis): string {
    // Translation keys: the existing ANALYSIS_DESCRIPTION_* keys (shared with the legacy app) hold the English descriptions
    const descriptionKeys: Record<AnalysisServiceType, string> = {
      BETTER: 'ANALYSIS_DESCRIPTION_BETTER',
      BSyncr: 'ANALYSIS_DESCRIPTION_BSyncr',
      'Building Upgrade Recommendation': 'ANALYSIS_DESCRIPTION_BuildingUpgradeRecommendation',
      CO2: 'ANALYSIS_DESCRIPTION_CO2',
      EEEJ: 'ANALYSIS_DESCRIPTION_EEEJ',
      EUI: 'ANALYSIS_DESCRIPTION_EUI',
      'Element Statistics': 'ANALYSIS_DESCRIPTION_ElementStatistics',
      'HVAC Metrics':
        'The HVAC Metrics analysis calculates HVAC-related metrics for the property based on floor area and available meter data.',
    }
    return this._transloco.translate(descriptionKeys[analysis.service] ?? 'No description available for this analysis.')
  }

  getRunDuration({ data }: { data: Analysis }) {
    if (!data.start_time || !data.end_time) return ''

    const start = new Date(data.start_time)
    const end = new Date(data.end_time)
    const duration = Math.abs(end.getTime() - start.getTime())
    const minutes = Math.floor((duration % (1000 * 60 * 60)) / (1000 * 60))
    const seconds = Math.floor((duration % (1000 * 60)) / 1000)
    return `${minutes}m ${seconds}s`
  }
}
