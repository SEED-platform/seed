import type { OnDestroy } from '@angular/core'
import { ChangeDetectionStrategy, Component, ElementRef, inject, ViewChild } from '@angular/core'
import { FormControl, ReactiveFormsModule } from '@angular/forms'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { RouterLink } from '@angular/router'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { catchError, EMPTY, Subject, switchMap, takeUntil, tap } from 'rxjs'
import type { Cycle, Organization, ProgressResponse } from '@seed/api'
import { AuditTemplateService } from '@seed/api'
import { AlertComponent, ModalHeaderComponent, ProgressBarComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { UploaderService } from '@seed/services'

export type AuditTemplateImportResult = {
  success: number;
  failure: number;
  data?: { custom_id_1: string; cycle_name: string; view_id: number }[];
}

/*
 * Imports Audit Template city submissions into property inventory. With view IDs it updates only those properties
 * (inventory list/detail); with an empty list it checks every property in the organization (Audit Template settings)
 */
@Component({
  selector: 'seed-audit-template-import-modal',
  templateUrl: './audit-template-import-modal.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [
    AlertComponent,
    MaterialImports,
    ModalHeaderComponent,
    ProgressBarComponent,
    ReactiveFormsModule,
    RouterLink,
    TranslocoDirective,
  ],
})
export class AuditTemplateImportModalComponent implements OnDestroy {
  private _dialogRef = inject(MatDialogRef<AuditTemplateImportModalComponent>)
  private _auditTemplateService = inject(AuditTemplateService)
  private _transloco = inject(TranslocoService)
  private _uploaderService = inject(UploaderService)
  private readonly _unsubscribeAll$ = new Subject<void>()

  data = inject(MAT_DIALOG_DATA) as { orgId: number; viewIds: number[]; org: Organization; cycles: Cycle[] }
  progressBarObj = this._uploaderService.defaultProgressBarObj
  // As in the old UI the default cycle is optional: submissions that match no cycle's dates are skipped unless one is chosen
  cycleControl = new FormControl<number | null>(null)
  step: 'options' | 'progress' | 'results' = 'options'
  result?: AuditTemplateImportResult
  errorMessage = ''

  // Each step replaces the buttons that had focus; move focus to the new step so keyboard and screen-reader users stay in
  // the dialog
  @ViewChild('progressStatus') set progressStatus(ref: ElementRef<HTMLElement> | undefined) {
    ref?.nativeElement.focus()
  }

  @ViewChild('closeButton', { read: ElementRef }) set closeButton(ref: ElementRef<HTMLElement> | undefined) {
    ref?.nativeElement.focus()
  }

  onSubmit(): void {
    this.step = 'progress'
    this._auditTemplateService
      .batchGetCitySubmissionXml(this.data.orgId, this.data.viewIds, this.cycleControl.value)
      .pipe(
        switchMap(({ progress_key }) =>
          this._uploaderService.checkProgressLoop({
            progressKey: progress_key,
            progressBarObj: this.progressBarObj,
          }),
        ),
        tap((response) => {
          this.onProgress(response)
        }),
        // Start or progress-check failure. A failed start has already shown the server's reason in a snackbar
        catchError(() => {
          this.showError()
          return EMPTY
        }),
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe()
  }

  onProgress(response: ProgressResponse | null): void {
    if (response?.status === 'success') {
      this.result = response.message as AuditTemplateImportResult
      this.step = 'results'
    } else if (response?.status === 'error') {
      this.showError({ message: response.message })
    }
  }

  showError(error?: { message?: unknown }): void {
    const message = error?.message
    this.errorMessage
      = typeof message === 'string' && message ? message : this._transloco.translate('Audit Template submissions could not be imported.')
    this.step = 'results'
  }

  close(success = this.step === 'results' && !this.errorMessage): void {
    this._dialogRef.close(success)
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
