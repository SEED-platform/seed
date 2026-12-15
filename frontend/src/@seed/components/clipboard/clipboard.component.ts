import { Clipboard } from '@angular/cdk/clipboard'
import { ChangeDetectionStrategy, Component, inject, input } from '@angular/core'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { MaterialImports } from '@seed/materials'
import { SnackBarService } from '../../../app/core/snack-bar/snack-bar.service'

@Component({
  selector: 'seed-clipboard',
  templateUrl: './clipboard.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, TranslocoDirective],
})
export class ClipboardComponent {
  private _clipboard = inject(Clipboard)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)

  text = input<string>()

  // Called when the user clicks the icon button.
  copyText(): void {
    this._clipboard.copy(this.text())
    this._snackBar.success(this._transloco.translate('Copied!'))
  }
}
