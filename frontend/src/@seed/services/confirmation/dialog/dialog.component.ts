import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { MAT_DIALOG_DATA } from '@angular/material/dialog'
import { ModalHeaderComponent } from '@seed/components/modal'
import { MaterialImports } from '@seed/materials'
import type { ConfirmationConfig } from '..'

@Component({
  selector: 'seed-confirmation-dialog',
  templateUrl: './dialog.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, ModalHeaderComponent],
})
export class ConfirmationDialogComponent {
  data = inject(MAT_DIALOG_DATA) as ConfirmationConfig
}
