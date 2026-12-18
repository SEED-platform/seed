import { ChangeDetectionStrategy, Component, effect, inject, input, output, untracked, viewChild } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import type { AgentEvent, AgentEvidenceKind, AgentInconsistencyBasis, AgentResult } from '@seed/api'
import { AgentService } from '@seed/api'
import type { AgentChatRequest } from '@seed/components'
import { AgentChatComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'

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

  cycleId = input.required<number>()
  orgId = input.required<number>()
  // The user wants these filters and sorts on the grid
  applied = output<AgentResult>()
  // The user is done with the agent's result, which the grid may have
  cleared = output()
  closed = output()

  // Keys, which the chat translates
  readonly examples = [
    'Which buildings have EUI > 100?',
    'Which buildings have source EUI > 150?',
    'Which buildings are larger than 1,000,000 sqft?',
    'Which buildings have large summer energy use?',
    'Which buildings have boilers?',
    'Which buildings are labeled Compliant and larger than 100,000 sqft?',
    'Give me a breakdown of property types at each access level',
    'List inconsistencies in property type across all the access levels',
  ]

  private readonly _chat = viewChild(AgentChatComponent)

  constructor() {
    // Answers are for an organization's records
    effect(() => {
      this.orgId()
      untracked(() => {
        this._chat()?.reset()
      })
    })
  }

  ask = (request: AgentChatRequest): Observable<AgentEvent> => {
    return this._agentService.askInventory({ orgId: this.orgId(), cycleId: this.cycleId(), ...request })
  }

  focus() {
    this._chat()?.focusInput()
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

  apply(result: AgentResult) {
    this.applied.emit(result)
  }

  clear() {
    this._chat()?.clear()
    this.cleared.emit()
  }
}
