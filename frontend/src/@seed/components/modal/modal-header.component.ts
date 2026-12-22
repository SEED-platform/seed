import { InteractivityChecker } from '@angular/cdk/a11y'
import {
  booleanAttribute,
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  ElementRef,
  inject,
  input,
  viewChild,
  ViewEncapsulation,
} from '@angular/core'
import { takeUntilDestroyed } from '@angular/core/rxjs-interop'
import { MatDialogRef } from '@angular/material/dialog'
import { TranslocoPipe } from '@jsverse/transloco'
import { take } from 'rxjs'
import { MaterialImports } from '@seed/materials'
import type { ModalIconColor } from './modal.types'

const FOCUSABLE_SELECTOR = 'a[href], button, input, select, textarea, [tabindex]'

// The confirmation dialog's icon badge colors
const ICON_COLOR_CLASSES: Record<ModalIconColor, string> = {
  primary: 'bg-primary-100 text-primary-600 dark:bg-primary-600 dark:text-primary-50',
  accent: 'bg-accent-100 text-accent-600 dark:bg-accent-600 dark:text-accent-50',
  warn: 'bg-warn-100 text-warn-600 dark:bg-warn-600 dark:text-warn-50',
  basic: 'bg-gray-100 text-gray-600 dark:bg-gray-600 dark:text-gray-50',
  info: 'bg-blue-100 text-blue-600 dark:bg-blue-600 dark:text-blue-50',
  success: 'bg-green-100 text-green-500 dark:bg-green-500 dark:text-green-50',
  warning: 'bg-amber-100 text-amber-500 dark:bg-amber-500 dark:text-amber-50',
  error: 'bg-red-100 text-red-600 dark:bg-red-600 dark:text-red-50',
}

/**
 * The dialog header (Fuse's confirmation dialog layout): an icon badge, the title that names the dialog, an optional
 * subtitle, and a close button. Follow it with mat-dialog-content and mat-dialog-actions, as direct children of the
 * dialog component's template, to get the shared dialog shell styled in angular-material.scss.
 */
@Component({
  selector: 'seed-modal-header',
  templateUrl: './modal-header.component.html',
  styleUrl: './modal-header.component.scss',
  // The styles reach the dialog container around the header (see the scss)
  encapsulation: ViewEncapsulation.None,
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, TranslocoPipe],
})
export class ModalHeaderComponent {
  /** Runs when the close button is clicked; without it, the button closes the dialog with no result (see hasCloseButton) */
  close = input<() => void>()
  iconColor = input<ModalIconColor>('primary')
  showClose = input(true, { transform: booleanAttribute })
  subtitle = input<string>()
  title = input<string>()
  titleIcon = input<string>()

  closeButton = viewChild<unknown, ElementRef<HTMLButtonElement>>('closeButton', { read: ElementRef })
  iconClasses = computed(() => ICON_COLOR_CLASSES[this.iconColor()] ?? ICON_COLOR_CLASSES.primary)

  private _dialogRef = inject(MatDialogRef, { optional: true })
  private _elementRef = inject<ElementRef<HTMLElement>>(ElementRef)
  private _interactivityChecker = inject(InteractivityChecker)

  constructor() {
    // The close button comes first in the dialog, so the dialog's autofocus would land on it. Start on the first field
    // or action in the dialog body instead; the close button stays reachable with Tab and the dialog still closes with
    // Escape
    this._dialogRef
      ?.afterOpened()
      .pipe(take(1), takeUntilDestroyed(inject(DestroyRef)))
      .subscribe(() =>
        setTimeout(() => {
          this.moveInitialFocusPastClose()
        }),
      )
  }

  /**
   * Without a close callback, the button closes the dialog itself, unless the dialog was opened with disableClose (a
   * dialog that must not be dismissed, such as the required create-organization dialog)
   */
  hasCloseButton(): boolean {
    if (!this.showClose()) return false
    if (this.close()) return true
    return Boolean(this._dialogRef) && !this._dialogRef.disableClose
  }

  onClose(): void {
    const close = this.close()
    if (close) {
      close()
      return
    }
    this._dialogRef?.close()
  }

  moveInitialFocusPastClose(): void {
    const closeButton = this.closeButton()?.nativeElement
    if (!closeButton || document.activeElement !== closeButton) return

    const header = this._elementRef.nativeElement
    const dialog = header.closest('mat-dialog-container') ?? header.parentElement
    const next = Array.from(dialog?.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR) ?? []).find(
      (el) => !header.contains(el) && this._interactivityChecker.isFocusable(el) && this._interactivityChecker.isTabbable(el),
    )
    next?.focus()
  }
}
