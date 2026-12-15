import { ChangeDetectionStrategy, Component, inject, type OnDestroy, ViewEncapsulation } from '@angular/core'
import { FormControl, FormGroup, Validators } from '@angular/forms'
import { MatTableDataSource } from '@angular/material/table'
import { TranslocoService } from '@jsverse/transloco'
import { finalize, Subject } from 'rxjs'
import type { Column } from '@seed/api'
import { ColumnService } from '@seed/api'
import { SharedImports } from '@seed/directives'
import { UploaderService } from '@seed/services/uploader/uploader.service'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { saveColumnChanges } from '../column-update'
import { DataTypes } from './data-types.constants'

@Component({
  selector: 'seed-organizations-column-data-types-properties',
  template: '',
  encapsulation: ViewEncapsulation.None,
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [SharedImports],
})
export class DataTypesComponent implements OnDestroy {
  protected _columnService = inject(ColumnService)
  protected readonly _unsubscribeAll$ = new Subject<void>()
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private _uploaderService = inject(UploaderService)
  columns: Column[]
  columnTableDataSource = new MatTableDataSource<Column>([])
  columnTableColumns = ['display_name', 'data_type']
  type: string
  dataTypesForm = new FormGroup({})
  dataTypes = DataTypes
  isLoading = true
  isSaving = false

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  applyFilter(event: Event): void {
    const filterValue = (event.target as HTMLInputElement).value
    this.columnTableDataSource.filter = filterValue.trim().toLowerCase()
  }

  save(): void {
    const changes = {}
    for (const column of this.columns.filter((c) => c.is_extra_data)) {
      const setting = this.dataTypesForm.get(`${column.id}`).value
      if (setting !== column.data_type) {
        changes[column.id] = { data_type: setting }
      }
    }
    if (!Object.keys(changes).length) return

    this.isSaving = true
    saveColumnChanges({
      columnService: this._columnService,
      snackBar: this._snackBar,
      transloco: this._transloco,
      uploaderService: this._uploaderService,
      organizationId: this.columns[0].organization_id,
      tableName: this.type,
      changes,
    })
      .pipe(
        finalize(() => {
          this.isSaving = false
        }),
      )
      .subscribe()
  }

  initializeFormControls() {
    for (const c of this.columns) {
      const stringId = `${c.id}`
      this.dataTypesForm.addControl(stringId, new FormControl(c.data_type, [Validators.required]))
      if (!c.is_extra_data) {
        this.dataTypesForm.get(stringId)?.disable()
      }
    }
  }
}
