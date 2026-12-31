import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, ChangeDetectorRef, Component, inject } from '@angular/core'
import { FormControl, FormGroup, FormsModule, ReactiveFormsModule, Validators } from '@angular/forms'
import { TranslocoService } from '@jsverse/transloco'
import { Subject, takeUntil } from 'rxjs'
import type { CurrentUser } from '@seed/api'
import { UserService } from '@seed/api'
import type { Alert } from '@seed/components'
import { AlertComponent, CardComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
@Component({
  selector: 'seed-profile-info',
  templateUrl: './info.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AlertComponent, CardComponent, FormsModule, MaterialImports, ReactiveFormsModule, SharedImports],
})
export class ProfileInfoComponent implements OnInit, OnDestroy {
  private _userService = inject(UserService)
  private _changeDetectorRef = inject(ChangeDetectorRef)
  private _transloco = inject(TranslocoService)

  alert: Alert
  showAlert = false
  user: CurrentUser

  profileForm = new FormGroup({
    firstName: new FormControl('', Validators.required),
    lastName: new FormControl('', Validators.required),
    email: new FormControl('', [Validators.required, Validators.email]),
  })

  private readonly _unsubscribeAll$ = new Subject<void>()

  ngOnInit(): void {
    // Subscribe to user changes
    this._userService.currentUser$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((currentUser) => {
      this.user = currentUser

      // pre-populate form (here?)
      if (this.user.first_name) this.profileForm.get('firstName')?.setValue(this.user.first_name)
      if (this.user.last_name) this.profileForm.get('lastName')?.setValue(this.user.last_name)
      if (this.user.email) this.profileForm.get('email')?.setValue(this.user.email)

      // Mark for check
      this._changeDetectorRef.markForCheck()
    })
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  // Puts back the saved values
  cancel(): void {
    this.showAlert = false
    this.profileForm.reset({ firstName: this.user.first_name, lastName: this.user.last_name, email: this.user.email })
  }

  onSubmit(): void {
    // Handle form submission
    if (this.profileForm.valid) {
      const userData = {
        first_name: this.profileForm.value.firstName,
        last_name: this.profileForm.value.lastName,
        email: this.profileForm.value.email,
      }

      this._userService.updateUser(this.user.id, userData).subscribe({
        error: (error) => {
          console.error('Error:', error)
          this.alert = {
            type: 'error',
            message: this._transloco.translate('Update User Unsuccessful...'),
          }
          this.showAlert = true
        },
        complete: () => {
          // The saved values are the new baseline, so Cancel has nothing to undo
          this.profileForm.markAsPristine()
          this.alert = {
            type: 'success',
            message: this._transloco.translate('Changes saved!'),
          }
          this.showAlert = true
        },
      })
    }
  }
}
