import type { HttpEvent } from '@angular/common/http'
import { HttpClient, HttpErrorResponse, HttpEventType } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { catchError, concat, defer, EMPTY, filter, from, map, mergeMap, of, ReplaySubject, switchMap, tap } from 'rxjs'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { UserService } from '../user'
import type {
  AgentAdminConfig,
  AgentAdminReadRequest,
  AgentAdminReadResponse,
  AgentAdminUsage,
  AgentAdviceRequest,
  AgentConfig,
  AgentConfigUpdate,
  AgentConnectionStep,
  AgentDefaultKnowledgeRequest,
  AgentDefaultKnowledgeResponse,
  AgentDocument,
  AgentDocumentSource,
  AgentDocumentsRequest,
  AgentDocumentsResponse,
  AgentErrorEvent,
  AgentEvent,
  AgentFeatures,
  AgentInconsistencyExportRequest,
  AgentInventoryExamplesRequest,
  AgentInventoryExamplesResponse,
  AgentInventoryQuestion,
  AgentKnowledgeSource,
  AgentKnowledgeSourceRequest,
  AgentKnowledgeUpload,
  AgentPropertyQuestion,
  AgentQuestionMap,
  AgentQueuedResponse,
  AgentReadMode,
  AgentReindexResponse,
  AgentStatus,
  AgentTokenUsage,
} from './agent.types'
import { agentErrorMessage, parseAgentEventChunk } from './agent.utils'

const BASE_URL = '/api/v4/agent'

// What the agent is while its status is unknown or unavailable
const DISABLED: AgentStatus = { enabled: false }

@Injectable({ providedIn: 'root' })
export class AgentService {
  private _errorService = inject(ErrorService)
  private _httpClient = inject(HttpClient)
  private _snackBar = inject(SnackBarService)
  private _status = new ReplaySubject<AgentStatus>(1)
  // The organization the user is in now, whose status is the one to keep
  private _orgId: number | undefined
  private _transloco = inject(TranslocoService)
  private _userService = inject(UserService)

  status$ = this._status.asObservable()

  constructor() {
    // Fetch the status whenever the user's org changes
    this._userService.currentOrganizationId$
      .pipe(
        tap((orgId) => {
          this._orgId = orgId
        }),
        switchMap((orgId) => this.getStatus(orgId)),
      )
      .subscribe()
  }

  /**
   * Whether the agent is on and which models it uses. The agent counts as off when its status can't be fetched,
   * e.g., the backend hides it with a 404, so this never reports an error to the user.
   */
  getStatus(orgId: number): Observable<AgentStatus> {
    const url = `${BASE_URL}/status/?organization_id=${orgId}`
    return this._httpClient.get<AgentStatus>(url).pipe(
      catchError(() => of(DISABLED)),
      tap((status) => {
        // A reply that comes after the user moved to another organization is not about the one they are in
        if (this._orgId === undefined || orgId === this._orgId) this._status.next(status)
      }),
    )
  }

  listDocuments({ orgId, viewId }: AgentDocumentsRequest): Observable<AgentDocument[]> {
    const url = `${BASE_URL}/property_views/${viewId}/documents/?organization_id=${orgId}`
    return this._httpClient.get<AgentDocumentsResponse>(url).pipe(
      map((response) => response.documents ?? []),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching documents'))
      }),
    )
  }

  reindexDocuments({ orgId, viewId }: AgentDocumentsRequest): Observable<AgentReindexResponse> {
    const url = `${BASE_URL}/property_views/${viewId}/documents/reindex/?organization_id=${orgId}`
    return this._httpClient.post<AgentReindexResponse>(url, {}).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('Reindexing documents'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error reindexing documents'))
      }),
    )
  }

  /**
   * The organization's agent settings and its reference library.
   */
  getConfig(orgId: number): Observable<AgentConfig> {
    const url = `${BASE_URL}/config/?organization_id=${orgId}`
    return this._httpClient.get<AgentConfig>(url).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching agent settings'))
      }),
    )
  }

  /**
   * The map of questions the agent is built and tested against: those about the whole portfolio and those about one
   * building, by topic, with what each needs of the organization's data and whether it has it. Only owners can.
   */
  getQuestionMap(orgId: number): Observable<AgentQuestionMap> {
    const url = `${BASE_URL}/questions/?organization_id=${orgId}`
    return this._httpClient.get<AgentQuestionMap>(url).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching the agent questions'))
      }),
    )
  }

  /**
   * Turns the organization's agent, its use of the reference library, or its features on or off. Only owners can.
   */
  updateConfig({ orgId, enabled, useReferenceLibrary, features }: AgentConfigUpdate): Observable<AgentConfig> {
    const url = `${BASE_URL}/config/?organization_id=${orgId}`
    const body: Partial<AgentFeatures> & { enabled?: boolean; use_reference_library?: boolean } = { ...features }
    if (enabled !== undefined) body.enabled = enabled
    if (useReferenceLibrary !== undefined) body.use_reference_library = useReferenceLibrary

    return this._httpClient.put<AgentConfig>(url, body).pipe(
      tap(() => {
        // Whether the agent and its features are on decides where the pages link to it
        this.getStatus(orgId).subscribe()
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error saving agent settings'))
      }),
    )
  }

  /**
   * Adds default libraries (by the keys in the config's defaults) to the reference library. They index in the background.
   */
  addDefaultKnowledge({ orgId, keys }: AgentDefaultKnowledgeRequest): Observable<AgentDefaultKnowledgeResponse> {
    const url = `${BASE_URL}/knowledge/defaults/?organization_id=${orgId}`
    return this._httpClient.post<AgentDefaultKnowledgeResponse>(url, { keys }).pipe(
      tap(({ queued }) => {
        const message = queued.length ? 'Indexing started' : 'Already added'
        this._snackBar.success(this._transloco.translate(message))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error adding reference data'))
      }),
    )
  }

  /**
   * Uploads a file to the reference library. Reports the upload's progress, and the new source (which indexes in the
   * background) in the last event. The caller shows the errors, e.g., the message of a bad file.
   */
  uploadKnowledge({ orgId, file, kind, name }: AgentKnowledgeUpload): Observable<HttpEvent<AgentKnowledgeSource>> {
    const url = `${BASE_URL}/knowledge/upload/?organization_id=${orgId}`
    const body = new FormData()
    body.append('file', file, file.name)
    body.append('kind', kind)
    if (name) body.append('name', name)

    return this._httpClient.post<AgentKnowledgeSource>(url, body, { observe: 'events', reportUploadProgress: true })
  }

  deleteKnowledge({ orgId, sourceId }: AgentKnowledgeSourceRequest): Observable<null> {
    const url = `${BASE_URL}/knowledge/${sourceId}/?organization_id=${orgId}`
    return this._httpClient.delete<null>(url).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('Reference data deleted'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error deleting reference data'))
      }),
    )
  }

  reindexKnowledge({ orgId, sourceId }: AgentKnowledgeSourceRequest): Observable<AgentKnowledgeSource> {
    const url = `${BASE_URL}/knowledge/${sourceId}/reindex/?organization_id=${orgId}`
    return this._httpClient.post<AgentKnowledgeSource>(url, {}).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('Indexing started'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error reindexing reference data'))
      }),
    )
  }

  /**
   * Reads the documents of the buildings the owner may see: those never read, failed or stuck, or all of them.
   */
  readDocuments({ orgId, mode }: { orgId: number; mode: AgentReadMode }): Observable<AgentQueuedResponse> {
    return this._queue(`${BASE_URL}/documents/reindex/?organization_id=${orgId}`, { mode })
  }

  // Reads one document again, e.g., one that failed
  readDocument({ orgId, documentId, source = 'document' }: { orgId: number; documentId: number; source?: AgentDocumentSource }): Observable<AgentQueuedResponse> {
    return this._queue(`${BASE_URL}/documents/${documentId}/reindex/?organization_id=${orgId}`, { source })
  }

  readLibrary({ orgId, mode }: { orgId: number; mode: AgentReadMode }): Observable<AgentQueuedResponse> {
    return this._queue(`${BASE_URL}/knowledge/reindex/?organization_id=${orgId}`, { mode })
  }

  /**
   * The server's agent settings, its model server, and its embedded passages, for superusers.
   */
  getAdminConfig(): Observable<AgentAdminConfig> {
    return this._httpClient.get<AgentAdminConfig>(`${BASE_URL}/admin/config/`).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching agent settings'))
      }),
    )
  }

  // Tries each thing the agent asks of the model server, which spends a few tokens
  testConnection(): Observable<AgentConnectionStep[]> {
    return this._httpClient.post<{ steps: AgentConnectionStep[] }>(`${BASE_URL}/admin/test/`, {}).pipe(
      map(({ steps }) => steps),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error testing the model server'))
      }),
    )
  }

  /**
   * Reads every organization's files, or one organization's, for superusers.
   */
  adminRead({ organizationId, ...body }: AgentAdminReadRequest & { organizationId?: number }): Observable<AgentAdminReadResponse> {
    const url = organizationId ? `${BASE_URL}/admin/organizations/${organizationId}/reindex/` : `${BASE_URL}/admin/reindex/`
    return this._httpClient.post<AgentAdminReadResponse>(url, body).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('Reading started'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error starting to read'))
      }),
    )
  }

  // Sets the tokens an organization may spend each calendar month (null for no limit)
  setBudget({ organizationId, budget }: { organizationId: number; budget: number | null }): Observable<unknown> {
    return this._httpClient.post(`${BASE_URL}/admin/organizations/${organizationId}/`, { monthly_token_budget: budget }).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error saving agent settings'))
      }),
    )
  }

  // Switches an organization's agent off in a way its owner can't undo, or allows it again
  setAdminDisabled({ organizationId, adminDisabled }: { organizationId: number; adminDisabled: boolean }): Observable<unknown> {
    return this._httpClient.post(`${BASE_URL}/admin/organizations/${organizationId}/`, { admin_disabled: adminDisabled }).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error saving agent settings'))
      }),
    )
  }

  /**
   * Every organization's agent and its size, for superusers.
   */
  getAdminUsage(): Observable<AgentAdminUsage> {
    return this._httpClient.get<AgentAdminUsage>(`${BASE_URL}/admin/usage/`).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching agent usage'))
      }),
    )
  }

  /**
   * The tokens the agent spent in the last `days` days (all time without), by organization, by user and by kind of
   * request, for superusers.
   */
  getTokenUsage(days: number | null): Observable<AgentTokenUsage> {
    const params = days === null ? {} : { days }
    return this._httpClient.get<AgentTokenUsage>(`${BASE_URL}/admin/token_usage/`, { params }).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching agent token usage'))
      }),
    )
  }

  /**
   * Streams the answer to a question about a property from its documents and record. Unsubscribing cancels the request.
   */
  askProperty({ orgId, viewId, question, history }: AgentPropertyQuestion): Observable<AgentEvent> {
    const url = `${BASE_URL}/property_views/${viewId}/ask/?organization_id=${orgId}`
    return this._stream({ url, body: { question, history } })
  }

  /**
   * Streams a report of energy efficiency measures for a property, as it streams an answer. The detailed report is the
   * technical one, with an action plan. Unsubscribing cancels the request.
   */
  adviseProperty({ orgId, viewId, detail = false }: AgentAdviceRequest): Observable<AgentEvent> {
    const url = `${BASE_URL}/property_views/${viewId}/advise/?organization_id=${orgId}`
    return this._stream({ url, body: { detail } })
  }

  /**
   * Streams the answer to a question about the portfolio, with the filter it found, and with `suggest` the questions to ask
   * next. With `list`, only the records the inventory list shows are looked at. Unsubscribing cancels the request.
   */
  askInventory({ orgId, cycleId, question, history, suggest, list }: AgentInventoryQuestion): Observable<AgentEvent> {
    const url = `${BASE_URL}/inventory/ask/?organization_id=${orgId}`
    return this._stream({
      url,
      body: { question, cycle_id: cycleId, inventory_type: 'properties', history, ...(suggest ? { suggest } : {}), ...(list ? { list } : {}) },
    })
  }

  /**
   * Questions to try, among those the agent answers, that the properties of the cycle have the data for: none about energy use
   * when few have meter readings, none about boilers when no record mentions them. The user is not told when there are none to
   * offer, or when they can't be fetched.
   */
  getInventoryExamples({ orgId, cycleId }: AgentInventoryExamplesRequest): Observable<string[]> {
    const url = `${BASE_URL}/inventory/examples/?organization_id=${orgId}&cycle_id=${cycleId}`
    return this._httpClient.get<AgentInventoryExamplesResponse>(url).pipe(
      map((response) => response.questions ?? []),
      catchError(() => of([])),
    )
  }

  /**
   * The properties that have the values of an inconsistencies report, as a CSV file to fix them from: with the property
   * view id and what identifies each property, its access levels, the value it has and the one to keep.
   */
  exportInconsistencies({ orgId, cycleId, data }: AgentInconsistencyExportRequest): Observable<Blob> {
    const url = `${BASE_URL}/inventory/export_inconsistencies/?organization_id=${orgId}`
    return this._httpClient.post(url, { cycle_id: cycleId, ...data }, { responseType: 'blob' }).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error exporting the values'))
      }),
    )
  }

  private _queue(url: string, body: object): Observable<AgentQueuedResponse> {
    return this._httpClient.post<AgentQueuedResponse>(url, body).pipe(
      tap(({ queued }) => {
        const message = queued ? 'Reading {{count}} files' : 'Nothing to read'
        this._snackBar.success(this._transloco.translate(message, { count: queued }))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error starting to read'))
      }),
    )
  }

  /*
   * HttpClient reports the partial text of a text response as it arrives, so this goes through the same interceptors
   * (token refresh, CSRF) as every other request, and unsubscribing aborts the request. Errors, including the response
   * ending before the answer finishes, are events rather than errors, which the caller shows in the conversation.
   */
  private _stream({ url, body }: { url: string; body: unknown }): Observable<AgentEvent> {
    return defer(() => {
      // The response text parsed so far, and the unfinished last line
      let parsed = 0
      let pending = ''
      let finished = false
      // An answer that is done can be followed by more, such as the questions to ask next, but not by an error that spoils it
      let answered = false

      const events$ = this._httpClient.post(url, body, { observe: 'events', reportDownloadProgress: true, responseType: 'text' }).pipe(
        mergeMap((httpEvent) => {
          const text = this._responseText(httpEvent)
          if (text === null) return EMPTY

          const { events, rest } = parseAgentEventChunk({
            pending,
            chunk: text.slice(parsed),
            final: httpEvent.type === HttpEventType.Response,
          })
          parsed = text.length
          pending = rest
          return from(events)
        }),
        catchError((error: unknown) => of(this._errorEvent(error))),
        filter((event) => !(answered && event.type === 'error')),
        tap((event) => {
          answered ||= event.type === 'done'
          finished ||= event.type === 'done' || event.type === 'error'
        }),
      )
      const interrupted$ = defer(() => (finished ? EMPTY : of(this._interruptedEvent())))
      return concat(events$, interrupted$)
    })
  }

  private _responseText(httpEvent: HttpEvent<string>): string | null {
    if (httpEvent.type === HttpEventType.DownloadProgress) return httpEvent.partialText ?? null
    if (httpEvent.type === HttpEventType.Response) return httpEvent.body ?? ''
    return null
  }

  private _errorEvent(error: unknown): AgentErrorEvent {
    if (!(error instanceof HttpErrorResponse)) return this._interruptedEvent()
    // Too many questions: the server's text is not translated
    if (error.status === 429) return { type: 'error', message: this._statusMessage(429) }
    return { type: 'error', message: agentErrorMessage(error) ?? this._statusMessage(error.status) }
  }

  private _interruptedEvent(): AgentErrorEvent {
    return { type: 'error', message: this._transloco.translate('The answer was interrupted') }
  }

  private _statusMessage(status: number): string {
    switch (status) {
      case 0:
        return this._transloco.translate('The server could not be reached')
      case 403:
        return this._transloco.translate('You do not have permission to use the agent')
      case 404:
        return this._transloco.translate('The agent is not available')
      case 429:
        return this._transloco.translate('The agent is busy. Try again in a minute')
      default:
        return this._transloco.translate('The agent could not answer')
    }
  }
}
