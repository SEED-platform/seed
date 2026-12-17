import { HttpEventType } from '@angular/common/http'
import type { OnDestroy } from '@angular/core'
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core'
import { FormControl, FormGroup, ReactiveFormsModule } from '@angular/forms'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Subscription } from 'rxjs'
import { catchError, EMPTY, finalize, Subject, take, takeUntil } from 'rxjs'
import type { AgentDefaultKnowledge, AgentKnowledgeSource, AgentKnowledgeUploadKind } from '@seed/api'
import { agentErrorMessage, AgentService } from '@seed/api'
import { AlertComponent, ModalHeaderComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { agentKindClass } from './agent-knowledge.utils'

export type AgentUploadModalData = {
  orgId: number;
  // The default documents the organization can add, and whether it already has each
  defaults: AgentDefaultKnowledge[];
  // Called when a default document is added, which leaves the dialog open for more, so that the page can show it
  changed: () => void;
}

// The files the agent can read
export const AGENT_UPLOAD_EXTENSIONS = ['.pdf', '.docx', '.txt', '.md', '.json', '.csv']

export const isAgentUploadFile = (filename: string): boolean => {
  const name = filename.toLowerCase()
  return AGENT_UPLOAD_EXTENSIONS.some((extension) => name.endsWith(extension))
}

/**
 * Adds documents to the organization's reference library: the default ones, or a file of its own (a technical
 * reference manual, or another reference file). Closes with the new source once an upload is accepted; either indexes
 * in the background.
 */
@Component({
  selector: 'seed-agent-upload-modal',
  templateUrl: './agent-upload-modal.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [AlertComponent, MaterialImports, ModalHeaderComponent, ReactiveFormsModule, TranslocoDirective],
})
export class AgentUploadModalComponent implements OnDestroy {
  private _agentService = inject(AgentService)
  private _data = inject<AgentUploadModalData>(MAT_DIALOG_DATA)
  private _dialogRef = inject<MatDialogRef<AgentUploadModalComponent, AgentKnowledgeSource | undefined>>(MatDialogRef)
  private _subscription: Subscription | null = null
  private _transloco = inject(TranslocoService)
  private readonly _unsubscribeAll$ = new Subject<void>()

  readonly kindClass = agentKindClass
  readonly accept = AGENT_UPLOAD_EXTENSIONS.join(',')
  readonly extensions = AGENT_UPLOAD_EXTENSIONS.map((extension) => extension.slice(1).toUpperCase()).join(', ')
  // The labels are keys, which the template translates
  readonly kinds: { value: AgentKnowledgeUploadKind; label: string }[] = [
    { value: 'trm', label: 'TRM' },
    { value: 'other', label: 'Other' },
  ]

  form = new FormGroup({
    kind: new FormControl<AgentKnowledgeUploadKind>('trm', { nonNullable: true }),
    name: new FormControl('', { nonNullable: true }),
  })
  file = signal<File | null>(null)
  fileError = signal<string | null>(null)
  error = signal<string | null>(null)
  uploading = signal(false)
  // The share of the file sent, from 0 to 100
  progress = signal(0)
  // Once it is sent, the server saves it
  processing = computed(() => this.uploading() && this.progress() >= 100)
  // The default documents with the ones added here marked as added
  addedKeys = signal<ReadonlySet<string>>(new Set())
  addingKeys = signal<ReadonlySet<string>>(new Set())
  defaults = computed(() => this._data.defaults.map((item) => ({ ...item, added: item.added || this.addedKeys().has(item.key) })))

  addDefault(key: string) {
    if (this.addingKeys().has(key) || this.addedKeys().has(key)) return

    this.addingKeys.update((keys) => new Set([...keys, key]))
    this._agentService
      .addDefaultKnowledge({ orgId: this._data.orgId, keys: [key] })
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        finalize(() => {
          this.addingKeys.update((keys) => new Set([...keys].filter((adding) => adding !== key)))
        }),
        // Already reported by the service
        catchError(() => EMPTY),
      )
      .subscribe(() => {
        this.addedKeys.update((keys) => new Set([...keys, key]))
        this._data.changed()
      })
  }

  selectFile(files: FileList | null) {
    const [file] = files ?? []
    if (!file) return

    this.error.set(null)
    if (!isAgentUploadFile(file.name)) {
      this.file.set(null)
      this.fileError.set(this._transloco.translate('Choose a PDF, DOCX, TXT, MD, JSON, or CSV file'))
      return
    }

    this.fileError.set(null)
    this.file.set(file)
  }

  upload() {
    const file = this.file()
    if (!file || this.uploading()) return

    const { kind, name } = this.form.getRawValue()
    this.error.set(null)
    this.progress.set(0)
    this.uploading.set(true)
    this.form.disable()

    this._subscription = this._agentService.uploadKnowledge({ orgId: this._data.orgId, file, kind, name: name.trim() }).subscribe({
      next: (event) => {
        if (event.type === HttpEventType.UploadProgress && event.total) {
          this.progress.set(Math.round((event.loaded / event.total) * 100))
        } else if (event.type === HttpEventType.Response) {
          this._dialogRef.close(event.body ?? undefined)
        }
      },
      error: (error: unknown) => {
        this.uploading.set(false)
        this.form.enable()
        this.error.set(agentErrorMessage(error) ?? this._transloco.translate('The file could not be uploaded'))
      },
    })
  }

  // Cancels an upload under way, which aborts its request. An arrow function, for the header's close button.
  close = () => {
    this._subscription?.unsubscribe()
    this._dialogRef.close()
  }

  ngOnDestroy() {
    this._subscription?.unsubscribe()
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
