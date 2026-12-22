import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { FormsModule } from '@angular/forms'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { take } from 'rxjs'
import { ColumnService } from '@seed/api'
import { ModalHeaderComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'

@Component({
  selector: 'seed-columns-create-modal',
  templateUrl: './create-modal.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [FormsModule, MaterialImports, ModalHeaderComponent, TranslocoDirective],
})
export class CreateColumnModalComponent {
  private _dialogRef = inject(MatDialogRef<CreateColumnModalComponent>)
  private _columnService = inject(ColumnService)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)

  data = inject(MAT_DIALOG_DATA) as { orgId: number; tableName: string; existingNames: string[] }

  columnName = ''
  inProgress = false

  get isDuplicate(): boolean {
    return this.data.existingNames.includes(this.columnName.trim())
  }

  get isValid(): boolean {
    return this.columnName.trim().length > 0 && !this.isDuplicate
  }

  create(): void {
    if (!this.isValid) return
    this.inProgress = true
    this._columnService
      .createColumn(this.data.orgId, this.columnName.trim(), this.data.tableName)
      .pipe(take(1))
      .subscribe({
        next: () => {
          this._snackBar.success(this._transloco.translate('Column "{{columnName}}" created.', { columnName: this.columnName.trim() }))
          this._dialogRef.close(true)
        },
        error: () => {
          this.inProgress = false
        },
      })
  }

  close(): void {
    this._dialogRef.close()
  }
}
