import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { MatDialog } from '@angular/material/dialog'
import { MatTableDataSource } from '@angular/material/table'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { filter, last, Subject, switchMap, takeUntil, tap } from 'rxjs'
import type { Cycle } from '@seed/api'
import { CycleService } from '@seed/api'
import type { DeleteModalData } from '@seed/components'
import { ActionButtonComponent, DeleteModalComponent, MODAL_WIDTH, PageComponent, TableContainerComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { UploaderService } from '@seed/services'
import { formatDate } from '@seed/utils'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { FormModalComponent } from './modal/form-modal.component'

@Component({
  selector: 'seed-organizations-cycles',
  templateUrl: './cycles.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [ActionButtonComponent, MaterialImports, PageComponent, TableContainerComponent, TranslocoDirective],
})
export class CyclesComponent implements OnDestroy, OnInit {
  protected readonly formatDate = formatDate
  private _cycleService = inject(CycleService)
  private _dialog = inject(MatDialog)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private _uploaderService = inject(UploaderService)
  private _orgId: number
  private _existingNames: string[]
  private readonly _unsubscribeAll$ = new Subject<void>()

  cyclesDataSource = new MatTableDataSource<Cycle>([])
  cyclesColumns = ['id', 'name', 'start', 'end', 'actions']

  ngOnInit(): void {
    this._cycleService.cycles$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((cycles) => {
      this.cyclesDataSource.data = cycles
      this._orgId = cycles[0]?.organization
      this._existingNames = cycles.map((cycle) => cycle.name)
    })
  }

  createCycle = () => {
    this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.md,
      data: { cycle: null, orgId: this._orgId, existingNames: this._existingNames },
    })
  }

  editCycle(cycle: Cycle): void {
    this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.md,
      data: { cycle, orgId: this._orgId, existingNames: this._existingNames },
    })
  }

  deleteCycle(cycle: Cycle): void {
    const orgId = this._orgId
    this._dialog
      .open(DeleteModalComponent, {
        width: MODAL_WIDTH.md,
        data: {
          instance: cycle.name,
          model: this._transloco.translate('Cycle'),
          action: () => this._deleteCycle(cycle.id, orgId),
        } satisfies DeleteModalData,
      })
      .afterClosed()
      .pipe(filter(Boolean))
      .subscribe(() => {
        this._snackBar.success(this._transloco.translate('Cycle deleted'))
        this._cycleService.getCycles(orgId)
      })
  }

  trackByFn(_index: number, { id }: Cycle) {
    return id
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  // Starts the delete task and completes once it finishes, so the delete modal shows its progress until then
  private _deleteCycle(id: number, orgId: number) {
    return this._cycleService.delete(id, orgId).pipe(
      switchMap(({ progress_key }: { progress_key: string }) =>
        this._uploaderService.checkProgressLoop({
          progressKey: progress_key,
          progressBarObj: this._uploaderService.defaultProgressBarObj,
          failureFn: () => {
            this._snackBar.alert(this._transloco.translate('Failed to delete cycle'))
          },
        }),
      ),
      last(),
      tap(({ status }) => {
        if (status !== 'success') throw new Error(status)
      }),
    )
  }
}
