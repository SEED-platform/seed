import { inject, Injectable } from '@angular/core'
import { MatSnackBar } from '@angular/material/snack-bar'
import { TranslocoService } from '@jsverse/transloco'

@Injectable({ providedIn: 'root' })
export class SnackBarService {
  private _snackBar = inject(MatSnackBar)
  private _transloco = inject(TranslocoService)

  alert(message: string, timeout = false, button?: string, timeoutLength = 3000) {
    this._displaySnackBar(message, button, 'alert', timeout, timeoutLength)
  }

  warning(message: string, timeout = true, button?: string, timeoutLength = 3000) {
    this._displaySnackBar(message, button, 'warning', timeout, timeoutLength)
  }

  success(message: string, timeout = true, button?: string, timeoutLength = 3000) {
    this._displaySnackBar(message, button, 'success', timeout, timeoutLength)
  }

  info(message: string, timeout = true, button?: string, timeoutLength = 3000) {
    this._displaySnackBar(message, button, 'info', timeout, timeoutLength)
  }

  private _displaySnackBar(message: string, button: string | undefined, css_class: string, timeout: boolean, timeoutLength: number) {
    // The action button defaults to a translated "OK"
    const action = button ?? this._transloco.translate('OK')
    if (timeout) {
      this._snackBar.open(message, action, {
        panelClass: `soft-${css_class}-snackbar`,
        duration: timeoutLength,
        horizontalPosition: 'center',
        verticalPosition: 'top',
      })
    } else {
      this._snackBar.open(message, action, {
        panelClass: `soft-${css_class}-snackbar`,
        horizontalPosition: 'center',
        verticalPosition: 'top',
      })
    }
  }
}
