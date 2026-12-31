import { AsyncPipe } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core'
import { toSignal } from '@angular/core/rxjs-interop'
import { MatDialog } from '@angular/material/dialog'
import { ActivatedRoute, Router } from '@angular/router'
import { TranslocoDirective } from '@jsverse/transloco'
import type { Observable, Subscription } from 'rxjs'
import { catchError, combineLatest, EMPTY, finalize, startWith, Subject, switchMap, take, takeUntil, takeWhile, tap, timer } from 'rxjs'
import type { AgentDocument, AgentEvent } from '@seed/api'
import { agentFeatureOn, AgentService, OrganizationService, UserService } from '@seed/api'
import type { AgentChatAction, AgentChatRequest } from '@seed/components'
import { AgentChatComponent, AlertComponent, PageComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import type { InventoryType } from 'app/modules/inventory/inventory.types'
import { DocumentUploadModalComponent } from '../detail/modal/document-upload.component'
import { AgentDocumentsComponent } from './agent-documents.component'

// Documents are indexed in the background, so a list with pending ones is fetched again until none are, up to a limit
const POLL_INTERVAL_MS = 5000
const MAX_POLLS = 60

@Component({
  selector: 'seed-inventory-detail-agent',
  templateUrl: './agent.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AgentChatComponent, AgentDocumentsComponent, AlertComponent, AsyncPipe, MaterialImports, PageComponent, TranslocoDirective],
})
export class AgentComponent implements OnDestroy, OnInit {
  private _agentService = inject(AgentService)
  private _dialog = inject(MatDialog)
  private _organizationService = inject(OrganizationService)
  private _route = inject(ActivatedRoute)
  private _router = inject(Router)
  private _userService = inject(UserService)
  private _reindexSubscription: Subscription | null = null
  private readonly _reload$ = new Subject<void>()
  private readonly _unsubscribeAll$ = new Subject<void>()

  // Keys, which the chat translates
  readonly examples = [
    'What heating and cooling systems does this building have?',
    'Summarize the main findings in the uploaded documents.',
    'What energy conservation measures are recommended?',
    'What are the gross floor area and year built?',
    'Where does this building fit among similar buildings?',
    'Plot site EUI over the cycles',
    'Plot gross floor area over time',
  ]
  // The labels are keys, which the chat translates. Recommendations are asked for from the example questions, but the page
  // answers them (a report of the advisor, not an answer to a question).
  readonly actions: AgentChatAction[] = [
    { label: 'Recommend energy efficiency measures', ask: () => this._advise(false) },
    { label: 'Recommend energy efficiency measures (detailed engineering)', ask: () => this._advise(true) },
  ]
  // Questions about the meter data, asked in English whatever the language of the page, as that is what the agent reads
  readonly meterActions: AgentChatAction[] = [
    { label: 'Plot the meter data', ask: (request) => this.ask({ ...request, question: 'Plot the meter data' }) },
    { label: 'Create a change-point model', ask: (request) => this.ask({ ...request, question: 'Create a change-point model of the meter data' }) },
  ]
  // Identifies the property (of the organization) of the conversation, which the page starts again when it changes
  chatKey = signal('')
  documents = signal<AgentDocument[]>([])
  documentsLoaded = signal(false)
  documentsOpen = signal(true)
  reindexing = signal(false)
  // Unknown until the first response
  status = toSignal(this._agentService.status$)
  // What the owner left on: questions typed about the property, and the advice actions
  canAsk = computed(() => agentFeatureOn(this.status(), 'property_questions'))
  chatActions = computed(() => [
    ...(agentFeatureOn(this.status(), 'efficiency_advice') ? this.actions : []),
    ...(agentFeatureOn(this.status(), 'property_questions') ? this.meterActions : []),
  ])
  hasIndexedDocuments = computed(() => this.documents().some((document) => document.status === 'indexed'))
  orgId: number
  type: InventoryType
  viewDisplayField$: Observable<string>
  viewId: number

  // The chat asks with the current property, which can change with the route
  ask = (request: AgentChatRequest): Observable<AgentEvent> => {
    return this._agentService.askProperty({ orgId: this.orgId, viewId: this.viewId, ...request })
  }

  ngOnInit() {
    combineLatest([this._route.parent.paramMap, this._userService.currentOrganizationId$])
      .pipe(
        tap(([params, orgId]) => {
          this.orgId = orgId
          this.viewId = parseInt(params.get('id'))
          this.type = params.get('type') as InventoryType
          this.viewDisplayField$ = this._organizationService.getViewDisplayField(this.viewId, this.type)
          this.documents.set([])
          this.documentsLoaded.set(false)
          // Another property's reindex has nothing to do with this one
          this._reindexSubscription?.unsubscribe()
          this.reindexing.set(false)
          this.chatKey.set(`${orgId}/${this.viewId}`)
          // The agent is only for properties, whose page links to it
          if (this.type !== 'properties') void this._router.navigate(['/', this.type, this.viewId])
        }),
        switchMap(() => this._reload$.pipe(startWith(undefined))),
        switchMap(() => this._pollDocuments()),
        // Last, so that it also ends the polling
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe()
  }

  toggleDocuments() {
    this.documentsOpen.update((open) => !open)
  }

  // Uploads a document to the property with the page's own form. When it closes the documents are listed again, and polled
  // while the new one is indexed
  upload() {
    this._dialog
      .open(DocumentUploadModalComponent, { width: '40rem', data: { orgId: this.orgId, viewId: this.viewId } })
      .afterClosed()
      .pipe(take(1), takeUntil(this._unsubscribeAll$))
      .subscribe(() => {
        this._reload$.next()
      })
  }

  reindex() {
    this.reindexing.set(true)
    this._reindexSubscription = this._agentService
      .reindexDocuments({ orgId: this.orgId, viewId: this.viewId })
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        finalize(() => {
          this.reindexing.set(false)
        }),
        // Already reported by the service
        catchError(() => EMPTY),
      )
      .subscribe(() => {
        this._reload$.next()
      })
  }

  ngOnDestroy() {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  private _advise(detail: boolean): Observable<AgentEvent> {
    return this._agentService.adviseProperty({ orgId: this.orgId, viewId: this.viewId, detail })
  }

  private _pollDocuments(): Observable<AgentDocument[]> {
    return timer(0, POLL_INTERVAL_MS).pipe(
      take(MAX_POLLS),
      switchMap(() => this._agentService.listDocuments({ orgId: this.orgId, viewId: this.viewId })),
      tap((documents) => {
        this.documents.set(documents)
        this.documentsLoaded.set(true)
      }),
      takeWhile((documents) => documents.some((document) => document.status === 'pending'), true),
      // Already reported by the service
      catchError(() => {
        this.documentsLoaded.set(true)
        return EMPTY
      }),
    )
  }
}
