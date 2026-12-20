import { ChangeDetectionStrategy, Component, computed, effect, inject, input, output, signal, untracked, viewChild } from '@angular/core'
import { toObservable, toSignal } from '@angular/core/rxjs-interop'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { finalize, of, switchMap } from 'rxjs'
import type {
  AgentBreakdownTable,
  AgentEvent,
  AgentEvidenceKind,
  AgentInconsistencies,
  AgentInconsistencyBasis,
  AgentListScope,
  AgentResult,
} from '@seed/api'
import { agentFileBase, AgentService, breakdownRows, inconsistenciesFilename, recallAgentSession, rememberAgentSession } from '@seed/api'
import type { AgentChatRequest, AgentChatStore } from '@seed/components'
import { AgentChatComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { csvDownloadRows, downloadBlob } from '@seed/utils'

// The labels are keys, which the template translates
const EVIDENCE_LABELS: Record<AgentEvidenceKind, string> = {
  element: 'Element',
  measure: 'Recorded measure',
  document: 'Document',
}

const BASIS_LABELS: Record<AgentInconsistencyBasis, string> = {
  formatting: 'Formatting',
  spelling: 'Spelling',
  meaning: 'Same meaning',
}

/**
 * The "Ask the agent" panel of the inventory list: questions about the portfolio, each answered with a summary and the
 * filter that finds the matching properties, which the user can apply to the grid.
 */
@Component({
  selector: 'seed-inventory-agent-panel',
  templateUrl: './agent-panel.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'flex min-h-0 min-w-0 flex-auto flex-col' },
  imports: [AgentChatComponent, MaterialImports, TranslocoDirective],
})
export class AgentPanelComponent {
  private _agentService = inject(AgentService)
  private _transloco = inject(TranslocoService)

  cycleId = input.required<number>()
  orgId = input.required<number>()
  // The user in the organization, whose conversation is kept for the tab while they look at another page. Without one, none is.
  orgUserId = input<number | null>(null)
  // The panel fills the page, not just its right side
  expanded = input(false)
  // Whether the list is narrowed by filters or labels, so that asking about only its records differs from asking about all
  listNarrowed = input(false)
  // The list's filters and the records its labels keep or leave out, as they are when asked
  listScope = input<() => AgentListScope | null>(() => null)
  // The user wants these filters and sorts on the grid
  applied = output<AgentResult>()
  // The user is done with the agent's result, which the grid may have
  cleared = output()
  closed = output()
  // The user wants the panel to fill the page (true), or to go back to the side (false)
  expandToggled = output<boolean>()
  // The file of an export is being made
  readonly exporting = signal(false)
  // Questions are about the records the list shows, which is what the user expects once they have narrowed it
  readonly withinList = signal(true)

  // Keys, which the chat translates: the questions the properties of the cycle have the data to answer, as the backend finds
  readonly examples = toSignal(
    toObservable(computed(() => ({ orgId: this.orgId(), cycleId: this.cycleId() }))).pipe(
      switchMap(({ orgId, cycleId }) => (cycleId ? this._agentService.getInventoryExamples({ orgId, cycleId }) : of([]))),
    ),
    { initialValue: [] as string[] },
  )

  private readonly _chat = viewChild(AgentChatComponent)
  private _orgId: number | null = null

  // Where the conversation is kept, which is the user's in this organization only
  readonly store = computed<AgentChatStore | null>(() => {
    const [orgUserId, orgId] = [this.orgUserId(), this.orgId()]
    if (!orgUserId) return null

    return {
      load: () => recallAgentSession({ orgUserId, orgId })?.messages ?? [],
      save: (messages) => {
        rememberAgentSession({ orgUserId, orgId, changes: { messages } })
      },
    }
  })

  constructor() {
    // Answers are for an organization's records: the conversation is not for another's (when the page first knows its
    // organization, nothing is forgotten)
    effect(() => {
      const orgId = this.orgId()
      untracked(() => {
        if (this._orgId !== null && this._orgId !== orgId) this._chat()?.reset()
        this._orgId = orgId
      })
    })
  }

  ask = (request: AgentChatRequest): Observable<AgentEvent> => {
    const list = this.listNarrowed() && this.withinList() ? this.listScope()() : null
    return this._agentService.askInventory({
      orgId: this.orgId(),
      cycleId: this.cycleId(),
      ...request,
      suggest: true,
      ...(list ? { list } : {}),
    })
  }

  focus() {
    this._chat()?.focusInput()
  }

  // Escape goes back from full screen to the side, unless it was for something else (an open menu, say)
  onEscape(event: Event) {
    if (!this.expanded() || event.defaultPrevented) return

    event.preventDefault()
    this.expandToggled.emit(false)
  }

  // The result's records are in a cycle, which the grid must also show
  canApply(result: AgentResult): boolean {
    return result.cycle_id === this.cycleId()
  }

  evidenceLabel(kind: AgentEvidenceKind): string {
    return EVIDENCE_LABELS[kind] ?? kind
  }

  basisLabel(basis: AgentInconsistencyBasis): string {
    return BASIS_LABELS[basis] ?? basis
  }

  // The table of a breakdown as a file, as it is shown: the instances the agent listed, and the totals
  exportTable({ field, table }: { field: string; table: AgentBreakdownTable }) {
    const translate = (key: string) => this._transloco.translate(key)
    csvDownloadRows({
      title: agentFileBase([field, 'by', table.level]),
      rows: breakdownRows({ table, labels: { blank: translate('(blank)'), other: translate('Other values'), total: translate('Total') } }),
    })
  }

  // The properties to fix, as a file that SEED can import or an agent can read; the service shows what went wrong
  exportValues(report: AgentInconsistencies) {
    if (!report.export || this.exporting()) return

    this.exporting.set(true)
    this._agentService
      .exportInconsistencies({ orgId: this.orgId(), cycleId: report.cycle_id, data: report.export })
      .pipe(
        finalize(() => {
          this.exporting.set(false)
        }),
      )
      .subscribe({
        next: (file) => {
          downloadBlob(new Blob([file], { type: 'text/csv;charset=utf-8' }), inconsistenciesFilename(report.field))
        },
        error: () => undefined,
      })
  }

  apply(result: AgentResult) {
    this.applied.emit(result)
  }

  clear() {
    this._chat()?.clear()
    this.cleared.emit()
  }
}
