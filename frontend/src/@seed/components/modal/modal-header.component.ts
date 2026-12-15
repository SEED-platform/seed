import { InteractivityChecker } from '@angular/cdk/a11y'
import { ChangeDetectionStrategy, Component, DestroyRef, ElementRef, inject, Input, ViewChild } from '@angular/core'
import { takeUntilDestroyed } from '@angular/core/rxjs-interop'
import { MatDialogRef } from '@angular/material/dialog'
import { TranslocoPipe } from '@jsverse/transloco'
import { take } from 'rxjs'
import { MaterialImports } from '@seed/materials'

const FOCUSABLE_SELECTOR = 'a[href], button, input, select, textarea, [tabindex]'

@Component({
  selector: 'seed-modal-header',
  templateUrl: './modal-header.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, TranslocoPipe],
})
export class ModalHeaderComponent {
  @Input() close: () => void
  @Input() title: string
  @Input() titleIcon: string
  @ViewChild('closeButton') closeButton?: ElementRef<HTMLButtonElement>

  private _dialogRef = inject(MatDialogRef, { optional: true })
  private _elementRef = inject<ElementRef<HTMLElement>>(ElementRef)
  private _interactivityChecker = inject(InteractivityChecker)

  constructor() {
    // The close button is a real (focusable) button, so the dialog's autofocus would now land on it. Keep the earlier
    // behavior of starting on the first field or action in the dialog body; the close button stays reachable with Tab
    // and the dialog still closes with Escape
    this._dialogRef
      ?.afterOpened()
      .pipe(take(1), takeUntilDestroyed(inject(DestroyRef)))
      .subscribe(() =>
        setTimeout(() => {
          this.moveInitialFocusPastClose()
        }),
      )
  }

  moveInitialFocusPastClose(): void {
    const closeButton = this.closeButton?.nativeElement
    if (!closeButton || document.activeElement !== closeButton) return

    const header = this._elementRef.nativeElement
    const dialog = header.closest('mat-dialog-container') ?? header.parentElement
    const next = Array.from(dialog?.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR) ?? []).find(
      (el) => !header.contains(el) && this._interactivityChecker.isFocusable(el) && this._interactivityChecker.isTabbable(el),
    )
    next?.focus()
  }
}
