import { Component, inject, signal } from '@angular/core'
import { toSignal } from '@angular/core/rxjs-interop'
import { TranslocoService } from '@jsverse/transloco'
import { finalize, map } from 'rxjs'
import { UserService } from '@seed/api'
import { CardComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import type { Scheme } from '@seed/services'
import { ConfigService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'

@Component({
  selector: 'seed-profile-settings',
  templateUrl: './settings.component.html',
  imports: [CardComponent, MaterialImports, SharedImports],
})
export class ProfileSettingsComponent {
  private _configService = inject(ConfigService)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private _userService = inject(UserService)

  readonly saving = signal(false)
  readonly scheme = toSignal(this._configService.config$.pipe(map(({ scheme }) => scheme)))

  setScheme(scheme: Scheme): void {
    const previousScheme = this.scheme()

    // Show the new scheme right away, and go back to the previous one if it can't be saved
    this.saving.set(true)
    this._configService.config = { scheme }
    this._userService
      .updateColorScheme(scheme)
      .pipe(
        finalize(() => {
          this.saving.set(false)
        }),
      )
      .subscribe({
        next: () => {
          this._snackBar.success(this._transloco.translate('Changes Saved'))
        },
        error: () => {
          this._configService.config = { scheme: previousScheme }
        },
      })
  }
}
