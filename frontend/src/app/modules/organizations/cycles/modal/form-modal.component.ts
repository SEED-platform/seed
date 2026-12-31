import { DatePipe } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { FormControl, FormGroup, FormsModule, ReactiveFormsModule, Validators } from '@angular/forms'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective } from '@jsverse/transloco'
import { Subject, takeUntil, tap } from 'rxjs'
import type { Cycle } from '@seed/api'
import { CycleService } from '@seed/api'
import { ModalHeaderComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { parseDate } from '@seed/utils'
import { SEEDValidators } from '@seed/validators'

@Component({
  selector: 'seed-cycles-form-modal',
  templateUrl: './form-modal.component.html',
  providers: [DatePipe],
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [FormsModule, MaterialImports, ModalHeaderComponent, ReactiveFormsModule, TranslocoDirective],
})
export class FormModalComponent implements OnDestroy, OnInit {
  private _cycleService = inject(CycleService)
  private _datePipe = inject(DatePipe)
  private _dialogRef = inject(MatDialogRef<FormModalComponent>)
  private readonly _unsubscribeAll$ = new Subject<void>()

  create = true
  data = inject(MAT_DIALOG_DATA) as { cycle: Cycle | null; orgId: number; existingNames: string[] }
  form = new FormGroup({
    name: new FormControl('', [
      Validators.required,
      SEEDValidators.uniqueValue(this.data.existingNames.filter((name) => name !== this.data.cycle?.name)),
    ]),
    start: new FormControl<Date | null>(null, Validators.required),
    end: new FormControl<Date | null>(null, [Validators.required, SEEDValidators.afterDate('start')]),
  })

  ngOnInit(): void {
    if (this.data.cycle) {
      this.create = false
      const { name, start, end } = this.data.cycle
      this.form.patchValue({ name, start: parseDate(start), end: parseDate(end) })
    }
    this.form
      .get('start')
      ?.valueChanges.pipe(
        takeUntil(this._unsubscribeAll$),
        tap(() => {
          this.form.get('end')?.updateValueAndValidity()
        }),
      )
      .subscribe()
  }

  onSubmit() {
    const { name, start, end } = this.form.value
    const formatDay = (date: Date) => this._datePipe.transform(date, 'yyyy-MM-dd')
    const data = { name, start: formatDay(start), end: formatDay(end) } as Cycle
    const fn = this.create
      ? this._cycleService.post({ data, orgId: this.data.orgId })
      : this._cycleService.put({ data, id: this.data.cycle.id, orgId: this.data.orgId })

    fn.subscribe(() => {
      this.close()
    })
  }

  close() {
    this._dialogRef.close()
  }

  dismiss() {
    this._dialogRef.close()
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
