import type { ElementRef, OnDestroy } from '@angular/core'
import { Component, inject, signal, ViewChild } from '@angular/core'
import type { AbstractControl } from '@angular/forms'
import { FormControl, FormGroup, ReactiveFormsModule } from '@angular/forms'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoService } from '@jsverse/transloco'
import { last, Subject, switchMap, takeUntil, tap } from 'rxjs'
import type { Organization } from '@seed/api'
import { OrganizationService, ProgressService } from '@seed/api'
import { AlertComponent, ModalHeaderComponent, ProgressBarComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'

@Component({
  selector: 'seed-delete-organization-modal',
  templateUrl: './delete-organization-modal.component.html',
  imports: [AlertComponent, MaterialImports, ModalHeaderComponent, ProgressBarComponent, ReactiveFormsModule, SharedImports],
})
export class DeleteOrganizationModalComponent implements OnDestroy {
  private _dialogRef = inject(MatDialogRef<DeleteOrganizationModalComponent>)
  private _organizationService = inject(OrganizationService)
  private _progressService = inject(ProgressService)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private readonly _unsubscribeAll$ = new Subject<void>()

  // Submitting and failing each replace the element that had focus; move focus to its replacement so keyboard and
  // screen-reader users stay in the dialog
  @ViewChild('progressStatus') set progressStatus(ref: ElementRef<HTMLElement> | undefined) {
    ref?.nativeElement.focus()
  }

  @ViewChild('nameInput') set nameInput(ref: ElementRef<HTMLElement> | undefined) {
    ref?.nativeElement.focus()
  }

  readonly organization = (inject(MAT_DIALOG_DATA) as { organization: Organization }).organization
  readonly deleting = signal(false)
  readonly progress = signal(0)

  form = new FormGroup({
    name: new FormControl('', (control: AbstractControl<string>) => (this._isOrganizationName(control.value) ? null : { mismatch: true })),
  })

  onSubmit() {
    if (this.form.invalid || this.deleting()) return

    const { id, name } = this.organization
    this.deleting.set(true)
    this.progress.set(0)
    this._organizationService
      .deleteOrganization(id)
      .pipe(
        switchMap(({ progress_key }) => this._progressService.checkProgressLoop$(progress_key)),
        tap(({ progress }) => {
          this.progress.set(progress)
        }),
        last(),
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe({
        next: ({ status }) => {
          if (status === 'error') {
            this._snackBar.alert(this._transloco.translate('Error deleting organization'))
            this.deleting.set(false)
            return
          }
          this._snackBar.success(this._transloco.translate('Organization "{{orgName}}" deleted', { orgName: name }))
          this.close(true)
        },
        error: () => {
          this.deleting.set(false)
        },
      })
  }

  close(success = false) {
    this._dialogRef.close(success)
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  private _isOrganizationName(value: string | null): boolean {
    return value?.trim().toLowerCase() === this.organization.name.trim().toLowerCase()
  }
}
