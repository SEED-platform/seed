import { DatePipe, DecimalPipe, PercentPipe } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core'
import { toSignal } from '@angular/core/rxjs-interop'
import { MatDialog } from '@angular/material/dialog'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { catchError, EMPTY, filter, finalize, map, startWith, Subject, switchMap, take, takeUntil, takeWhile, tap, timer } from 'rxjs'
import type { AgentConfig, AgentConfigUpdate, AgentKnowledgeKind, AgentKnowledgeSource, AgentKnowledgeStatus } from '@seed/api'
import { agentEmbeddedFraction, agentIsIndexing, AgentService, UserService } from '@seed/api'
import { PageComponent } from '@seed/components'
import type { Config } from '@seed/components/page/page.types'
import { MaterialImports } from '@seed/materials'
import { ConfirmationService } from '@seed/services'
import { escapeHtml } from '@seed/utils'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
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

const KIND_CLASSES: Record<AgentKnowledgeKind, string> = {
  TKBL: 'bg-teal-100 text-teal-900 dark:bg-teal-900 dark:text-teal-100',
  TRM: 'bg-indigo-100 text-indigo-900 dark:bg-indigo-900 dark:text-indigo-100',
  eTRM: 'bg-amber-100 text-amber-900 dark:bg-amber-900 dark:text-amber-100',
  Other: 'bg-gray-200 text-gray-800 dark:bg-gray-700 dark:text-gray-100',
}

/**
 * The organization's agent: turning it on or off, and the reference library (measure catalogs and technical reference
 * manuals) it answers from, which is private to the organization. Only owners can change them.
 */
@Component({
  selector: 'seed-organizations-agent',
  templateUrl: './agent-config.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [DatePipe, DecimalPipe, MaterialImports, PageComponent, PercentPipe, TranslocoDirective],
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

  readonly columns = ['name', 'kind', 'origin', 'status', 'contexts', 'tokens', 'embedded', 'created', 'actions']
  readonly embeddedFraction = agentEmbeddedFraction
  orgId: number
  config = signal<AgentConfig | null>(null)
  loadFailed = signal(false)
  saving = signal(false)
  // The sources and defaults with a request under way
  busySourceIds = signal<ReadonlySet<number>>(new Set())
  addingKeys = signal<ReadonlySet<string>>(new Set())
  isOwner = toSignal(this._userService.auth$.pipe(map((auth) => auth?.requires_owner ?? false)), { initialValue: false })

  sources = computed(() => this.config()?.knowledge.sources ?? [])
  defaults = computed(() => this.config()?.defaults ?? [])
  // The defaults that the buttons add together, not yet added
  tkblKeys = computed(() => this._keysToAdd(['TKBL']))
  trmKeys = computed(() => this._keysToAdd(['TRM', 'eTRM']))
  hasTkbl = computed(() => this.defaults().some(({ kind }) => kind === 'TKBL'))
  hasTrm = computed(() => this.defaults().some(({ kind }) => kind === 'TRM' || kind === 'eTRM'))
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
  pageConfig = computed<Config>(() => {
    const config: Config = { title: 'Agent', titleIcon: 'fa-solid:robot' }
    if (!this.isOwner()) return config

    return {
      ...config,
      action: this.openUpload,
      actionIcon: 'fa-solid:upload',
      actionText: this._transloco.translate('Upload TRM / eTRM data'),
    }
  })

  ngOnInit() {
    this._userService.currentOrganizationId$
      .pipe(
        tap((orgId) => {
          this.orgId = orgId
          this.config.set(null)
          this.loadFailed.set(false)
        }),
        switchMap((orgId) => this._reload$.pipe(startWith(undefined), map(() => orgId))),
        switchMap((orgId) => this._pollConfig(orgId)),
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

  addTkbl() {
    this.addDefaults(this.tkblKeys())
  }

  addTrm() {
    this.addDefaults(this.trmKeys())
  }

  addDefaults(keys: string[]) {
    if (!this.isOwner() || !keys.length) return

    this.addingKeys.update((adding) => new Set([...adding, ...keys]))
    this._agentService
      .addDefaultKnowledge({ orgId: this.orgId, keys })
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        finalize(() => {
          this.addingKeys.update((adding) => new Set([...adding].filter((key) => !keys.includes(key))))
        }),
        // Already reported by the service
        catchError(() => EMPTY),
      )
      .subscribe(() => {
        this._reload$.next()
      })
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

  // An arrow function, for the page's action
  openUpload = () => {
    this._dialog
      .open(AgentUploadModalComponent, { width: '40rem', data: { orgId: this.orgId } })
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

  isAdding(key: string): boolean {
    return this.addingKeys().has(key)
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

  kindClass(kind: AgentKnowledgeKind): string {
    return KIND_CLASSES[kind] ?? KIND_CLASSES.Other
  }

  trackById(_index: number, { id }: AgentKnowledgeSource): number {
    return id
  }

  ngOnDestroy() {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  // Shows the change at once, and restores the settings if it can't be saved (which the service reports)
  private _save(changes: Omit<AgentConfigUpdate, 'orgId'>) {
    const previous = this.config()
    if (!previous || !this.isOwner()) return

    const agent = { ...previous.agent }
    if (changes.enabled !== undefined) agent.enabled = changes.enabled
    if (changes.useReferenceLibrary !== undefined) agent.use_reference_library = changes.useReferenceLibrary
    this.config.set({ ...previous, agent })

    this.saving.set(true)
    this._agentService
      .updateConfig({ orgId: this.orgId, ...changes })
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        finalize(() => {
          this.saving.set(false)
        }),
        catchError(() => {
          this.config.set(previous)
          return EMPTY
        }),
      )
      .subscribe((config) => {
        this.config.set(config)
      })
  }

  private _keysToAdd(kinds: AgentKnowledgeKind[]): string[] {
    return this.defaults()
      .filter((item) => kinds.includes(item.kind) && !item.added)
      .map(({ key }) => key)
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
