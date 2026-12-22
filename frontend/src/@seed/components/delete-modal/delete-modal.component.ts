import { HttpErrorResponse } from '@angular/common/http'
import { ChangeDetectionStrategy, Component, DestroyRef, inject, signal } from '@angular/core'
import { takeUntilDestroyed } from '@angular/core/rxjs-interop'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { defaultIfEmpty, take } from 'rxjs'
import { MaterialImports } from '@seed/materials'
import { AlertComponent } from '../alert'
import { ModalHeaderComponent } from '../modal'

export type DeleteModalData = {
  instance: string;
  model: string;
  /**
   * Optional delete request. When set, the dialog runs it, shows its progress and any error, and closes with true once
   * it succeeds. Without it, the dialog closes with true right away and the opener deletes.
   */
  action?: () => Observable<unknown>;
}

@Component({
  selector: 'seed-delete-modal',
  templateUrl: './delete-modal.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AlertComponent, MaterialImports, ModalHeaderComponent, TranslocoDirective],
})
export class DeleteModalComponent {
  data = inject(MAT_DIALOG_DATA) as DeleteModalData
  // Mid-sentence, but acronyms such as UBID keep their case
  readonly bodyModel = this.data.model.replace(/\S+/g, (word) => (word === word.toUpperCase() ? word : word.toLowerCase()))
  deleting = signal(false)
  error = signal<string | null>(null)

  private _destroyRef = inject(DestroyRef)
  private _dialogRef = inject(MatDialogRef<DeleteModalComponent>)
  private _transloco = inject(TranslocoService)

  // Bound to the header's close button
  dismiss = () => {
    if (!this.deleting()) this.close()
  }

  onSubmit() {
    if (!this.data.action) {
      this.close(true)
      return
    }

    this.deleting.set(true)
    this.error.set(null)
    this._dialogRef.disableClose = true
    this.data
      .action()
      .pipe(defaultIfEmpty(null), take(1), takeUntilDestroyed(this._destroyRef))
      .subscribe({
        next: () => {
          this.close(true)
        },
        error: (error: unknown) => {
          this.deleting.set(false)
          this._dialogRef.disableClose = false
          this.error.set(this._errorMessage(error))
        },
      })
  }

  close(success = false) {
    this._dialogRef.close(success)
  }

  // The server's message, or the message of an error the action's service already made readable (ErrorService.handleError)
  private _errorMessage(error: unknown): string {
    const detail: unknown
      = error instanceof HttpErrorResponse ? (error.error as { message?: unknown } | null)?.message : error instanceof Error ? error.message : null
    return typeof detail === 'string' && detail ? detail : this._transloco.translate('An error occurred')
  }
}
