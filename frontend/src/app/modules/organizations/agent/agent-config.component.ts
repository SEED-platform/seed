import { DatePipe, DecimalPipe, PercentPipe } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core'
import { toSignal } from '@angular/core/rxjs-interop'
import { MatDialog } from '@angular/material/dialog'
import { RouterLink } from '@angular/router'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { catchError, EMPTY, filter, finalize, map, of, startWith, Subject, switchMap, take, takeUntil, takeWhile, tap, timer } from 'rxjs'
import type { AgentConfig, AgentConfigUpdate, AgentFailedDocument, AgentFeature, AgentKnowledgeSource, AgentKnowledgeStatus, AgentReadMode } from '@seed/api'
import { agentEmbeddedFraction, agentIsIndexing, AgentService, UserService } from '@seed/api'
import { PageComponent } from '@seed/components'
import type { Config } from '@seed/components/page/page.types'
import { MaterialImports } from '@seed/materials'
import { ConfirmationService } from '@seed/services'
import { escapeHtml } from '@seed/utils'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { agentKindClass } from './agent-knowledge.utils'
import { AgentQuestionMapComponent } from './agent-question-map.component'
import { AgentSetupNoticeComponent } from './agent-setup-notice.component'
import type { AgentUploadModalData } from './agent-upload-modal.component'
import { AgentUploadModalComponent } from './agent-upload-modal.component'

// Sources index in the background (and their contexts are embedded after that), so the config is fetched again until
// that is done, up to a limit
const POLL_INTERVAL_MS = 3000
const MAX_POLLS = 600

type UsageTile = { label: string; value: number }

// The labels are keys, which the template translates
const STATUS_LABELS: Record<AgentKnowledgeStatus, string> = {
  pending: 'Indexing',
  indexed: 'Indexed',
  failed: 'Failed',
}

// The status is always spelled out too, so it isn't conveyed by color alone
const STATUS_CLASSES: Record<AgentKnowledgeStatus, string> = {
  pending: 'bg-blue-100 text-blue-900 dark:bg-blue-900 dark:text-blue-100',
  indexed: 'bg-green-100 text-green-900 dark:bg-green-900 dark:text-green-100',
  failed: 'bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100',
}

// Shown in the page's header, which has no action: documents are added below the table
const PAGE_CONFIG: Config = { title: 'Agent Documents', titleIcon: 'fa-solid:book-open' }

/**
 * The organization's agent: turning it on or off, and the documents (measure catalogs and technical reference
 * manuals) it answers from, which are private to the organization. Only owners can change them. Tells how to set up
 * the agent when the server doesn't have it on, or can't reach its model server.
 */
@Component({
  selector: 'seed-organizations-agent',
  templateUrl: './agent-config.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [
    AgentQuestionMapComponent,
    AgentSetupNoticeComponent,
    DatePipe,
    DecimalPipe,
    MaterialImports,
    PageComponent,
    PercentPipe,
    RouterLink,
    TranslocoDirective,
  ],
})
export class AgentConfigComponent implements OnDestroy, OnInit {
  private _agentService = inject(AgentService)
  private _confirmationService = inject(ConfirmationService)
  private _dialog = inject(MatDialog)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private _userService = inject(UserService)
  private readonly _reload$ = new Subject<void>()
  private readonly _unsubscribeAll$ = new Subject<void>()
  // Which organization's page this is, which changes with the organization: what a request left running should do on return
  private _pageId = 0
  readonly columns = ['name', 'kind', 'origin', 'status', 'contexts', 'tokens', 'embedded', 'created', 'actions']
  // What members can use, each with what it is (keys, which the template translates)
  readonly features: { feature: AgentFeature; label: string; hint: string }[] = [
    {
      feature: 'property_questions',
      label: 'Questions about a property',
      hint: "Members can ask about a property's record and documents on its Agent-Assisted Analysis page.",
    },
    {
      feature: 'inventory_questions',
      label: 'Questions about the inventory',
      hint: 'Members can ask which buildings match on the properties inventory page.',
    },
    {
      feature: 'efficiency_advice',
      label: 'Efficiency measure advice',
      hint: 'Members can ask the agent to recommend energy efficiency measures for a property.',
    },
  ]
  readonly embeddedFraction = agentEmbeddedFraction
  readonly kindClass = agentKindClass
  readonly pageConfig = PAGE_CONFIG
  orgId: number
  config = signal<AgentConfig | null>(null)
  loadFailed = signal(false)
  saving = signal(false)
  // The sources and documents with a request under way
  busySourceIds = signal<ReadonlySet<number>>(new Set())
  // Keyed by source and id, since a document and a BuildingSync file can have the same id
  busyDocuments = signal<ReadonlySet<string>>(new Set())
  readingBusy = signal(false)
  isOwner = toSignal(this._userService.auth$.pipe(map((auth) => auth?.requires_owner ?? false)), { initialValue: false })

  // Fresh when the page opens, and as the organization's agent is switched
  status = toSignal(this._agentService.status$)
  // The server has no agent, so there is nothing here to set up
  serverOff = computed(() => this.status()?.server_enabled === false)
  // The server has the agent on, but not a model server it can use
  modelServerUnavailable = computed(() => {
    const status = this.status()
    return status?.server_enabled === true && status.enabled && (!status.llm || status.llm.reachable === false)
  })
  sources = computed(() => this.config()?.knowledge.sources ?? [])
  defaults = computed(() => this.config()?.defaults ?? [])
  libraryTiles = computed<UsageTile[]>(() => {
    const totals = this.config()?.knowledge.totals
    if (!totals) return []

    return [
      { label: 'Sources', value: totals.sources },
      { label: 'Contexts', value: totals.contexts },
      { label: 'Tokens (estimated)', value: totals.tokens },
      { label: 'Embedded contexts', value: totals.embedded_contexts },
    ]
  })
  documentTiles = computed<UsageTile[]>(() => {
    const documents = this.config()?.documents
    if (!documents) return []

    return [
      { label: 'Documents', value: documents.documents },
      { label: 'Contexts', value: documents.contexts },
      { label: 'Tokens (estimated)', value: documents.tokens },
    ]
  })
  readingTiles = computed<UsageTile[]>(() => {
    const counts = this.config()?.reading?.counts
    if (!counts) return []

    return [
      { label: 'Read', value: counts.indexed },
      { label: 'Not read yet', value: counts.pending },
      { label: 'Failed', value: counts.failed },
      { label: 'Not readable', value: counts.unsupported },
    ]
  })
  ngOnInit() {
    this._userService.currentOrganizationId$
      .pipe(
        tap((orgId) => {
          this._pageId++
          this.orgId = orgId
          this.config.set(null)
          this.loadFailed.set(false)
          // A save under way is for the organization left, and says nothing about this one
          this.saving.set(false)
        }),
        // With no agent on the server, the settings and library aren't there to get, so only the status is
        switchMap((orgId) =>
          this._agentService.getStatus(orgId).pipe(
            switchMap((status) => (status.server_enabled === false ? EMPTY : this._reload$.pipe(startWith(undefined)))),
            switchMap(() => this._pollConfig(orgId)),
          ),
        ),
        // Last, so that it also ends the polling
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe()
  }

  // Fetches the settings and library again, e.g., to try again after a failure
  reload() {
    this.loadFailed.set(false)
    this._reload$.next()
  }

  setEnabled(enabled: boolean) {
    this._save({ enabled })
  }

  setUseReferenceLibrary(useReferenceLibrary: boolean) {
    this._save({ useReferenceLibrary })
  }

  setFeature(feature: AgentFeature, on: boolean) {
    this._save({ features: { [feature]: on } })
  }

  // Everything again asks first: it spends embedding tokens on every document
  readDocuments(mode: AgentReadMode) {
    this._confirmAll({
      mode,
      message: 'Read every document of the buildings you can see again? This spends embedding tokens on each one.',
    }).subscribe(() => {
      this._startReading(this._agentService.readDocuments({ orgId: this.orgId, mode }))
    })
  }

  readLibrary() {
    this._confirmAll({
      mode: 'all',
      message: 'Read every document of the reference library again? This spends embedding tokens on each one.',
    }).subscribe(() => {
      this._startReading(this._agentService.readLibrary({ orgId: this.orgId, mode: 'all' }))
    })
  }

  readDocument(document: AgentFailedDocument) {
    if (!this.isOwner()) return

    const key = this.documentKey(document)
    this.busyDocuments.update((keys) => new Set(keys).add(key))
    this._agentService
      .readDocument({ orgId: this.orgId, documentId: document.id, source: document.source })
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        finalize(() => {
          this.busyDocuments.update((keys) => {
            const next = new Set(keys)
            next.delete(key)
            return next
          })
        }),
        catchError(() => EMPTY),
      )
      .subscribe(() => {
        this._reload$.next()
      })
  }

  documentKey({ source, id }: AgentFailedDocument): string {
    return `${source}-${id}`
  }

  reindex(source: AgentKnowledgeSource) {
    if (!this.canReindex(source)) return

    this._setBusy({ source, busy: true })
    this._agentService
      .reindexKnowledge({ orgId: this.orgId, sourceId: source.id })
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        finalize(() => {
          this._setBusy({ source, busy: false })
        }),
        catchError(() => EMPTY),
      )
      .subscribe(() => {
        this._reload$.next()
      })
  }

  deleteSource(source: AgentKnowledgeSource) {
    if (!this.canDelete(source)) return

    const confirmation = this._confirmationService.open({
      title: this._transloco.translate('Delete reference data'),
      // The message is shown as HTML, and a name is chosen by the user
      message: this._transloco.translate(
        'Delete {{name}} from the reference library? The agent will no longer answer from it. This cannot be undone.',
        { name: escapeHtml(source.name) },
      ),
      actions: {
        confirm: { label: this._transloco.translate('Delete'), color: 'warn' },
        cancel: { show: true, label: this._transloco.translate('Cancel') },
      },
    })

    confirmation
      .afterClosed()
      .pipe(
        take(1),
        filter((result) => result === 'confirmed'),
        tap(() => {
          this._setBusy({ source, busy: true })
        }),
        switchMap(() =>
          this._agentService.deleteKnowledge({ orgId: this.orgId, sourceId: source.id }).pipe(
            finalize(() => {
              this._setBusy({ source, busy: false })
            }),
            catchError(() => EMPTY),
          ),
        ),
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe(() => {
        this._reload$.next()
      })
  }

  // The dialog adds the default documents (and stays open for more), or uploads a file (and closes with it)
  openAddDocuments() {
    if (!this.isOwner()) return

    const data: AgentUploadModalData = {
      orgId: this.orgId,
      defaults: this.defaults(),
      changed: () => {
        this._reload$.next()
      },
    }
    this._dialog
      .open(AgentUploadModalComponent, { width: '44rem', data })
      .afterClosed()
      .pipe(
        take(1),
        filter((source): source is AgentKnowledgeSource => Boolean(source)),
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe(() => {
        this._snackBar.success(this._transloco.translate('Upload complete. Indexing started.'))
        this._reload$.next()
      })
  }

  // A source that is indexing is reindexed when it finishes, but can be deleted, e.g., when it is stuck
  canReindex(source: AgentKnowledgeSource): boolean {
    return this.canDelete(source) && source.status !== 'pending'
  }

  canDelete(source: AgentKnowledgeSource): boolean {
    return this.isOwner() && !this.busySourceIds().has(source.id)
  }

  // The ids of the text that describes a setting, which for someone who can't change it includes why
  describedBy(hintId: string): string {
    return this.isOwner() ? hintId : `${hintId} agent-owner-note`
  }

  statusLabel(status: AgentKnowledgeStatus): string {
    return STATUS_LABELS[status] ?? status
  }

  statusClass(status: AgentKnowledgeStatus): string {
    return STATUS_CLASSES[status] ?? STATUS_CLASSES.failed
  }

  trackById(_index: number, { id }: AgentKnowledgeSource): number {
    return id
  }

  ngOnDestroy() {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  // Shows the change at once, and restores the settings if it can't be saved (which the service reports). A save that ends
  // after the user moved to another organization is for the one left, so it changes nothing of the page shown now.
  private _save(changes: Omit<AgentConfigUpdate, 'orgId'>) {
    const previous = this.config()
    if (!previous || !this.isOwner()) return

    const pageId = this._pageId
    const onThisPage = () => pageId === this._pageId
    const agent = { ...previous.agent }
    if (changes.enabled !== undefined) agent.enabled = changes.enabled
    if (changes.useReferenceLibrary !== undefined) agent.use_reference_library = changes.useReferenceLibrary
    Object.assign(agent, changes.features)
    this.config.set({ ...previous, agent })

    this.saving.set(true)
    this._agentService
      .updateConfig({ orgId: this.orgId, ...changes })
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        finalize(() => {
          if (onThisPage()) this.saving.set(false)
        }),
        catchError(() => {
          if (onThisPage()) this.config.set(previous)
          return EMPTY
        }),
      )
      .subscribe((config) => {
        if (onThisPage()) this.config.set(config)
      })
  }

  private _confirmAll({ mode, message }: { mode: AgentReadMode; message: string }) {
    if (!this.isOwner()) return EMPTY
    if (mode === 'pending') return of(true)

    return this._confirmationService
      .open({
        title: this._transloco.translate('Read again'),
        message: this._transloco.translate(message),
        actions: {
          confirm: { label: this._transloco.translate('Read again'), color: 'primary' },
          cancel: { show: true, label: this._transloco.translate('Cancel') },
        },
      })
      .afterClosed()
      .pipe(
        take(1),
        filter((result) => result === 'confirmed'),
        takeUntil(this._unsubscribeAll$),
      )
  }

  private _startReading(request$: Observable<unknown>) {
    this.readingBusy.set(true)
    request$
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        finalize(() => {
          this.readingBusy.set(false)
        }),
        catchError(() => EMPTY),
      )
      .subscribe(() => {
        this._reload$.next()
      })
  }

  private _setBusy({ source, busy }: { source: AgentKnowledgeSource; busy: boolean }) {
    this.busySourceIds.update((ids) => {
      const next = new Set(ids)
      if (busy) {
        next.add(source.id)
      } else {
        next.delete(source.id)
      }
      return next
    })
  }

  private _pollConfig(orgId: number) {
    return timer(0, POLL_INTERVAL_MS).pipe(
      take(MAX_POLLS),
      switchMap(() => this._agentService.getConfig(orgId)),
      map((config) => {
        // Compared with what the last check (of this poll, or before it) showed
        const indexing = agentIsIndexing({ previous: this.config(), current: config })
        this.config.set(config)
        this.loadFailed.set(false)
        return indexing
      }),
      takeWhile((indexing) => indexing, true),
      // Already reported by the service
      catchError(() => {
        this.loadFailed.set(true)
        return EMPTY
      }),
    )
  }
}
