import { CurrencyPipe, DatePipe, DecimalPipe, NgTemplateOutlet, PercentPipe } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core'
import { MatDialog } from '@angular/material/dialog'
import type { Sort } from '@angular/material/sort'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Observable, Subscription } from 'rxjs'
import { catchError, EMPTY, filter, finalize, of, Subject, switchMap, take, takeUntil, tap } from 'rxjs'
import type { AgentAdminUsage, AgentTokenUsage } from '@seed/api'
import { AgentService } from '@seed/api'
import { AlertComponent, PageComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { ConfirmationService } from '@seed/services'
import { escapeHtml } from '@seed/utils'
import type { AgentAdminRow, AgentAdminSort, AgentAdminSortColumn } from './agent-admin.utils'
import {
  AGENT_TOKEN_COUNTS,
  AGENT_TOKEN_PERIODS,
  AGENT_TOKEN_TABLE_COUNTS,
  agentTokenPeriodDays,
  agentTokenUserLabel,
  DEFAULT_AGENT_ADMIN_SORT,
  DEFAULT_AGENT_TOKEN_PERIOD_ID,
  filterAgentTokenUsers,
  sortAgentAdminRows,
  toAgentAdminRow,
  toAgentAdminTotals,
} from './agent-admin.utils'
import type { AgentBudgetDialogData } from './agent-budget-dialog.component'
import { AgentBudgetDialogComponent } from './agent-budget-dialog.component'
import { AgentServerComponent } from './agent-server.component'

/**
 * For superusers: every organization's agent, and how much it has to search (its reference library and its property
 * documents), largest first. And the tokens it spent, by organization, by user and by kind of request.
 */
@Component({
  selector: 'seed-organizations-agent-admin',
  templateUrl: './agent-admin.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [
    AgentServerComponent,
    AlertComponent,
    CurrencyPipe,
    DatePipe,
    DecimalPipe,
    MaterialImports,
    NgTemplateOutlet,
    PageComponent,
    PercentPipe,
    TranslocoDirective,
  ],
})
export class AgentAdminComponent implements OnDestroy, OnInit {
  private _agentService = inject(AgentService)
  private _confirmationService = inject(ConfirmationService)
  private _dialog = inject(MatDialog)
  private _transloco = inject(TranslocoService)
  private readonly _unsubscribeAll$ = new Subject<void>()
  private _tokenSubscription: Subscription | null = null

  readonly columns: (AgentAdminSortColumn | 'actions')[] = [
    'name',
    'enabled',
    'sources',
    'documents',
    'contexts',
    'libraryTokens',
    'documentTokens',
    'tokens',
    'embeddedFraction',
    'budgetShare',
    'actions',
  ]
  readonly periods = AGENT_TOKEN_PERIODS
  readonly tokenCounts = AGENT_TOKEN_COUNTS
  readonly tokenTableCounts = AGENT_TOKEN_TABLE_COUNTS
  readonly tokenOrganizationColumns = ['organization', 'users', 'requests', 'prompt', 'completion', 'embedding', 'total', 'lastUsed']
  readonly tokenUserColumns = ['organization', 'user', 'requests', 'prompt', 'completion', 'embedding', 'total', 'lastUsed']
  readonly tokenFeatureColumns = ['label', 'requests', 'total']
  readonly userLabel = agentTokenUserLabel
  usage = signal<AgentAdminUsage | null>(null)
  loading = signal(true)
  failed = signal(false)
  sort = signal<AgentAdminSort>(DEFAULT_AGENT_ADMIN_SORT)
  tokenUsage = signal<AgentTokenUsage | null>(null)
  tokensLoading = signal(true)
  tokensFailed = signal(false)
  periodId = signal(DEFAULT_AGENT_TOKEN_PERIOD_ID)
  userFilter = signal('')
  // The organizations with a request under way
  busyIds = signal<ReadonlySet<number>>(new Set())

  unsortedRows = computed(() => (this.usage()?.organizations ?? []).map((organization) => toAgentAdminRow(organization)))
  rows = computed(() => sortAgentAdminRows({ rows: this.unsortedRows(), ...this.sort() }))
  totals = computed(() => {
    const usage = this.usage()
    return usage ? toAgentAdminTotals({ usage, rows: this.unsortedRows() }) : null
  })
  tokenUsers = computed(() => filterAgentTokenUsers({ users: this.tokenUsage()?.users ?? [], text: this.userFilter() }))

  ngOnInit() {
    this.load()
    this.loadTokens()
  }

  load() {
    this.loading.set(true)
    this.failed.set(false)
    this._agentService
      .getAdminUsage()
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        tap((usage) => {
          this.usage.set(usage)
        }),
        // Already reported by the service
        catchError(() => {
          this.failed.set(true)
          return EMPTY
        }),
        finalize(() => {
          this.loading.set(false)
        }),
      )
      .subscribe()
  }

  loadTokens() {
    // A slow answer for the period before must not replace the one for this period
    this._tokenSubscription?.unsubscribe()
    this.tokensLoading.set(true)
    this.tokensFailed.set(false)
    this._tokenSubscription = this._agentService
      .getTokenUsage(agentTokenPeriodDays(this.periodId()))
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        tap((tokenUsage) => {
          this.tokenUsage.set(tokenUsage)
        }),
        // Already reported by the service
        catchError(() => {
          this.tokensFailed.set(true)
          return EMPTY
        }),
        finalize(() => {
          this.tokensLoading.set(false)
        }),
      )
      .subscribe()
  }

  // Switching an organization off asks first; allowing it again doesn't
  toggleAdminDisabled(row: AgentAdminRow) {
    const adminDisabled = !row.adminDisabled
    const confirmed$ = adminDisabled
      ? this._confirmationService
          .open({
            title: this._transloco.translate('Switch the agent off'),
            // The message is shown as HTML, and users choose the name
            message: this._transloco.translate('Switch the agent off for {{name}}? Its owners will not be able to switch it back on.', {
              name: escapeHtml(row.name),
            }),
            actions: {
              confirm: { label: this._transloco.translate('Switch off'), color: 'warn' },
              cancel: { show: true, label: this._transloco.translate('Cancel') },
            },
          })
          .afterClosed()
          .pipe(
            take(1),
            filter((result) => result === 'confirmed'),
          )
      : of(true)
    this._withBusy(row, confirmed$.pipe(switchMap(() => this._agentService.setAdminDisabled({ organizationId: row.id, adminDisabled }))))
  }

  // Sets the tokens the organization may spend each month
  editBudget(row: AgentAdminRow) {
    const dialog = this._dialog.open<AgentBudgetDialogComponent, AgentBudgetDialogData, number | null>(AgentBudgetDialogComponent, {
      data: { name: row.name, budget: row.budget },
    })
    const budget$ = dialog.afterClosed().pipe(
      take(1),
      filter((budget): budget is number | null => budget !== undefined),
    )
    this._withBusy(row, budget$.pipe(switchMap((budget) => this._agentService.setBudget({ organizationId: row.id, budget }))))
  }

  // Reads what the organization never read, or failed to
  readOrganization(row: AgentAdminRow) {
    this._withBusy(row, this._agentService.adminRead({ organizationId: row.id, mode: 'pending' }))
  }

  onPeriodChange(periodId: string) {
    this.periodId.set(periodId)
    this.loadTokens()
  }

  onSort({ active, direction }: Sort) {
    // The sort header clears with a third click, which goes back to the default
    this.sort.set(direction ? { active: active as AgentAdminSortColumn, direction } : DEFAULT_AGENT_ADMIN_SORT)
  }

  trackById(_index: number, { id }: { id: number }): number {
    return id
  }

  ngOnDestroy() {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  private _withBusy(row: AgentAdminRow, request$: Observable<unknown>) {
    this.busyIds.update((ids) => new Set(ids).add(row.id))
    request$
      .pipe(
        takeUntil(this._unsubscribeAll$),
        finalize(() => {
          this.busyIds.update((ids) => {
            const next = new Set(ids)
            next.delete(row.id)
            return next
          })
        }),
        catchError(() => EMPTY),
      )
      .subscribe(() => {
        this.load()
      })
  }
}
