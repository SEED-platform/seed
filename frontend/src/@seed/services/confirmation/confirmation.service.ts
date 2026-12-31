import { inject, Injectable } from '@angular/core'
import type { MatDialogRef } from '@angular/material/dialog'
import { MatDialog } from '@angular/material/dialog'
import { TranslocoService } from '@jsverse/transloco'
import { MODAL_WIDTH } from '@seed/components/modal'
import type { ConfirmationConfig } from '@seed/services'
import { ConfirmationDialogComponent } from './dialog'

@Injectable({ providedIn: 'root' })
export class ConfirmationService {
  private _matDialog: MatDialog = inject(MatDialog)
  private _transloco = inject(TranslocoService)

  open(config: ConfirmationConfig = {}): MatDialogRef<ConfirmationDialogComponent> {
    const defaultConfig = this._getDefaultConfig()

    // Deep merge the user config with the default config
    const userConfig = {
      ...defaultConfig,
      ...config,
      icon: {
        ...defaultConfig.icon,
        ...config.icon,
      },
      actions: {
        confirm: {
          ...defaultConfig.actions.confirm,
          ...config.actions?.confirm,
        },
        cancel: {
          ...defaultConfig.actions.cancel,
          ...config.actions?.cancel,
        },
      },
    }

    // Open the dialog. The normal width is Fuse's confirmation dialog width (w-128)
    return this._matDialog.open(ConfirmationDialogComponent, {
      width: userConfig.width === 'wide' ? MODAL_WIDTH.xl : '32rem',
      autoFocus: false,
      disableClose: !userConfig.dismissible,
      data: userConfig,
    })
  }

  // Built on each open so the default text uses the active language
  private _getDefaultConfig(): ConfirmationConfig {
    return {
      title: this._transloco.translate('Confirm action'),
      message: this._transloco.translate('Are you sure you want to confirm this action?'),
      width: 'normal',
      icon: {
        show: true,
        name: 'heroicons-outline:exclamation-triangle',
        color: 'warn',
      },
      actions: {
        confirm: {
          show: true,
          label: this._transloco.translate('Confirm'),
          color: 'warn',
        },
        cancel: {
          show: true,
          label: this._transloco.translate('Cancel'),
        },
      },
      dismissible: false,
    }
  }
}
