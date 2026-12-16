import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms'
import { MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective } from '@jsverse/transloco'
import { switchMap, take } from 'rxjs'
import { OrganizationService, UserService } from '@seed/api'
import { ModalHeaderComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { AuthService } from 'app/core/auth/auth.service'

/**
 * Asks users without an organization to create one, since they can't use the app until they have one.
 * Open it with `disableClose`, unless there are organizations that they can join instead.
 */
@Component({
  selector: 'seed-create-organization-modal',
  templateUrl: './create-organization-modal.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, ModalHeaderComponent, ReactiveFormsModule, TranslocoDirective],
})
export class CreateOrganizationModalComponent {
  private _authService = inject(AuthService)
  private _dialogRef = inject(MatDialogRef<CreateOrganizationModalComponent>)
  private _organizationService = inject(OrganizationService)
  private _userService = inject(UserService)

  // Without this, the header has no close button
  close = this._dialogRef.disableClose
    ? undefined
    : () => {
        this._dialogRef.close()
      }
  submitting = false
  form = new FormGroup({
    // Not blank
    name: new FormControl('', { nonNullable: true, validators: [Validators.required, Validators.pattern(/\S/)] }),
  })

  onSubmit(): void {
    if (this.form.invalid || this.submitting) return

    this.submitting = true
    const name = this.form.controls.name.value.trim()
    this._userService.currentUser$
      .pipe(
        take(1),
        switchMap(({ id }) => this._organizationService.createOrganization(id, name)),
      )
      .subscribe({
        // Start over with the new organization, since the page behind this was opened without one
        next: () => {
          location.reload()
        },
        // The service shows the error
        error: () => {
          this.submitting = false
        },
      })
  }

  signOut(): void {
    this._authService.signOut()
  }
}
