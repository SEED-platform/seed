import { DatePipe } from '@angular/common'
import { ChangeDetectionStrategy, Component, inject, input, output, signal } from '@angular/core'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { finalize } from 'rxjs'
import type { AgentDocument, AgentDocumentStatus } from '@seed/api'
import { MediaService } from '@seed/api'
import { MaterialImports } from '@seed/materials'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { viewableType } from './agent-documents.utils'

// How long a file shown in a new tab can be reloaded there, before the browser is told to forget it
const OPEN_URL_LIFETIME_MS = 120_000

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
 * The documents the agent can answer from for a property, and whether it has indexed each. Each can be opened in a new
 * tab, if a browser can show it, and downloaded. A new one can be uploaded to the property, which the agent then indexes
 */
@Component({
  selector: 'seed-inventory-detail-agent-documents',
  templateUrl: './agent-documents.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DatePipe, MaterialImports, TranslocoDirective],
})
export class AgentDocumentsComponent {
  private _mediaService = inject(MediaService)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)

  documents = input<AgentDocument[]>([])
  loaded = input(false)
  reindexing = input(false)
  reindex = output()
  // Asks for a document to be uploaded to the property
  upload = output()
  // The documents being fetched, by `key`
  busy = signal<ReadonlySet<string>>(new Set())

  key(document: AgentDocument): string {
    return `${document.source}-${document.id}`
  }

  statusLabel(status: AgentDocumentStatus): string {
    return STATUS_LABELS[status] ?? status
  }

  statusClass(status: AgentDocumentStatus): string {
    return STATUS_CLASSES[status] ?? STATUS_CLASSES.unsupported
  }

  canOpen(document: AgentDocument): boolean {
    return !!document.file && !!viewableType(document.filename)
  }

  download(document: AgentDocument): void {
    if (!document.file) return
    this._fetching(document, this._mediaService.download(document.file, document.filename)).subscribe({ error: () => undefined })
  }

  open(document: AgentDocument): void {
    const type = viewableType(document.filename)
    if (!document.file || !type) return

    // Open the tab now, while the click lets it, and show the file in it when it arrives. The file can't be opened from
    // a link, which couldn't send the user's sign-in
    const tab = window.open('about:blank', '_blank')
    if (!tab) {
      this._snackBar.alert(this._transloco.translate('Allow pop-ups to open documents in a new tab, or download them instead.'))
      return
    }
    // The file is the user's to read, not the page's to reach back into
    tab.opener = null

    this._fetching(document, this._mediaService.getBlob(document.file)).subscribe({
      next: (blob) => {
        // Show it as a PDF or text, whatever it is: see viewableType
        const url = URL.createObjectURL(new Blob([blob], { type }))
        tab.location.href = url
        setTimeout(() => {
          URL.revokeObjectURL(url)
        }, OPEN_URL_LIFETIME_MS)
      },
      error: () => {
        tab.close()
      },
    })
  }

  private _fetching<T>(document: AgentDocument, request: Observable<T>): Observable<T> {
    const key = this.key(document)
    this.busy.update((busy) => new Set(busy).add(key))
    return request.pipe(
      finalize(() => {
        this.busy.update((busy) => {
          const rest = new Set(busy)
          rest.delete(key)
          return rest
        })
      }),
    )
  }
}
