import { ChangeDetectionStrategy, Component, inject, type OnDestroy, ViewEncapsulation } from '@angular/core'
import { MatDialog } from '@angular/material/dialog'
import { MatTableDataSource } from '@angular/material/table'
import { TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { filter, last, Subject, switchMap, takeUntil, tap } from 'rxjs'
import type { Column, Organization, ProgressResponse } from '@seed/api'
import { ColumnService, OrganizationService, ProgressService } from '@seed/api'
import type { DeleteModalData } from '@seed/components'
import { DeleteModalComponent, MODAL_WIDTH } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { CreateColumnModalComponent } from './modal/create-modal.component'
import { FormModalComponent } from './modal/form-modal.component'
import { RenameModalComponent } from './modal/rename-modal.component'

@Component({
  selector: 'seed-organizations-columns-list-properties',
  template: '',
  encapsulation: ViewEncapsulation.None,
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [SharedImports],
})
export class ListComponent implements OnDestroy {
  protected _columnService = inject(ColumnService)
  protected _organizationService = inject(OrganizationService)
  protected readonly _unsubscribeAll$ = new Subject<void>()
  private _dialog = inject(MatDialog)
  private _progressService = inject(ProgressService)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  columnTableDataSource = new MatTableDataSource<Column>([])
  columnTableColumns: string[]
  type: string
  organization: Organization

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  createColumn(): void {
    const tableName = this.type === 'taxlots' ? 'TaxLotState' : 'PropertyState'
    const existingNames = this.columnTableDataSource.data.map((c) => c.column_name)
    const dialogRef = this._dialog.open(CreateColumnModalComponent, {
      width: MODAL_WIDTH.sm,
      data: { orgId: this.organization.id, tableName, existingNames },
    })
    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        filter(Boolean),
        switchMap(() => {
          if (tableName === 'PropertyState') return this._columnService.getPropertyColumns(this.organization.id)
          return this._columnService.getTaxLotColumns(this.organization.id)
        }),
      )
      .subscribe()
  }

  delete(column: Column): void {
    const dialogRef = this._dialog.open(DeleteModalComponent, {
      width: MODAL_WIDTH.md,
      data: {
        model: this._transloco.translate('Column'),
        instance: column.display_name,
        action: () => this._deleteColumn(column),
      } satisfies DeleteModalData,
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        filter(Boolean),
        tap(() => {
          this._snackBar.success(this._transloco.translate('Column deleted'))
        }),
        switchMap(() => {
          if (column.table_name === 'PropertyState') {
            return this._columnService.getPropertyColumns(column.organization_id)
          }
          return this._columnService.getTaxLotColumns(column.organization_id)
        }),
      )
      .subscribe()
  }

  rename(column: Column) {
    const allColumnNames = this.columnTableDataSource.data.map((c) => c.column_name)
    const dialogRef = this._dialog.open(RenameModalComponent, {
      width: MODAL_WIDTH.md,
      data: { column, allColumnNames },
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        filter(Boolean),
        switchMap(() => {
          if (column.table_name === 'PropertyState') {
            return this._columnService.getPropertyColumns(column.organization_id)
          }
          return this._columnService.getTaxLotColumns(column.organization_id)
        }),
      )
      .subscribe()
  }

  buildColumnList() {
    if (this.organization.comstock_enabled) {
      this.columnTableColumns = ['canonical', 'display_name', 'column_name', 'column_description', 'comstock_mapping', 'actions']
    } else {
      this.columnTableColumns = ['canonical', 'display_name', 'column_name', 'column_description', 'actions']
    }
  }

  edit(column: Column) {
    const dialogRef = this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.md,
      data: { column, organization: this.organization },
    })

    dialogRef.afterClosed().pipe(takeUntil(this._unsubscribeAll$)).subscribe()
  }

  applyFilter(event: Event): void {
    const filterValue = (event.target as HTMLInputElement).value
    this.columnTableDataSource.filter = filterValue.trim().toLowerCase()
  }

  /*
   * Deletes a column in a background task and waits for it. Errors if the task fails, so the delete dialog stays open
   * and shows the error
   */
  private _deleteColumn(column: Column): Observable<ProgressResponse> {
    return this._columnService.deleteColumn(column).pipe(
      switchMap(({ progress_key }) => this._progressService.checkProgressLoop$(progress_key)),
      last(),
      tap(({ status }) => {
        if (status !== 'success') {
          const message = this._transloco.translate('Failed to delete column')
          this._snackBar.alert(message)
          throw new Error(message)
        }
      }),
    )
  }
}
