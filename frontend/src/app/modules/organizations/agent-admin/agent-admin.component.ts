import { DecimalPipe, PercentPipe } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core'
import type { Sort } from '@angular/material/sort'
import { TranslocoDirective } from '@jsverse/transloco'
import { catchError, EMPTY, finalize, Subject, take, takeUntil, tap } from 'rxjs'
import type { AgentAdminUsage } from '@seed/api'
import { AgentService } from '@seed/api'
import { PageComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import type { AgentAdminSort, AgentAdminSortColumn } from './agent-admin.utils'
import { DEFAULT_AGENT_ADMIN_SORT, sortAgentAdminRows, toAgentAdminRow, toAgentAdminTotals } from './agent-admin.utils'

/**
 * For superusers: every organization's agent, and how much it has to search (its reference library and its property
 * documents), largest first.
 */
@Component({
  selector: 'seed-organizations-agent-admin',
  templateUrl: './agent-admin.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [DecimalPipe, MaterialImports, PageComponent, PercentPipe, TranslocoDirective],
})
export class AgentAdminComponent implements OnDestroy, OnInit {
  private _agentService = inject(AgentService)
  private readonly _unsubscribeAll$ = new Subject<void>()

  readonly columns: AgentAdminSortColumn[] = [
    'name',
    'enabled',
    'sources',
    'documents',
    'contexts',
    'libraryTokens',
    'documentTokens',
    'tokens',
    'embeddedFraction',
  ]
  usage = signal<AgentAdminUsage | null>(null)
  loading = signal(true)
  failed = signal(false)
  sort = signal<AgentAdminSort>(DEFAULT_AGENT_ADMIN_SORT)

  unsortedRows = computed(() => (this.usage()?.organizations ?? []).map((organization) => toAgentAdminRow(organization)))
  rows = computed(() => sortAgentAdminRows({ rows: this.unsortedRows(), ...this.sort() }))
  totals = computed(() => {
    const usage = this.usage()
    return usage ? toAgentAdminTotals({ usage, rows: this.unsortedRows() }) : null
  })

  ngOnInit() {
    this.load()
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
}
