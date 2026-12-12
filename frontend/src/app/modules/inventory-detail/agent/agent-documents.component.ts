import { DatePipe } from '@angular/common'
import { ChangeDetectionStrategy, Component, input, output } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import type { AgentDocument, AgentDocumentStatus } from '@seed/api'
import { MaterialImports } from '@seed/materials'

const STATUS_LABELS: Record<AgentDocumentStatus, string> = {
  indexed: 'Indexed',
  pending: 'Pending',
  failed: 'Failed',
  unsupported: 'Unsupported',
}

// The status is always spelled out too, so it isn't conveyed by color alone
const STATUS_CLASSES: Record<AgentDocumentStatus, string> = {
  indexed: 'bg-green-100 text-green-900 dark:bg-green-900 dark:text-green-100',
  pending: 'bg-blue-100 text-blue-900 dark:bg-blue-900 dark:text-blue-100',
  failed: 'bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100',
  unsupported: 'bg-gray-200 text-gray-800 dark:bg-gray-700 dark:text-gray-100',
}

/**
 * The documents the agent can answer from for a property, and whether it has indexed each.
 */
@Component({
  selector: 'seed-inventory-detail-agent-documents',
  templateUrl: './agent-documents.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DatePipe, MaterialImports, TranslocoDirective],
})
export class AgentDocumentsComponent {
  documents = input<AgentDocument[]>([])
  loaded = input(false)
  reindexing = input(false)
  reindex = output()

  statusLabel(status: AgentDocumentStatus): string {
    return STATUS_LABELS[status] ?? status
  }

  statusClass(status: AgentDocumentStatus): string {
    return STATUS_CLASSES[status] ?? STATUS_CLASSES.unsupported
  }
}
