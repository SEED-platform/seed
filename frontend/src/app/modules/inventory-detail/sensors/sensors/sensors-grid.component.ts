import { CommonModule } from '@angular/common'
import type { OnChanges, SimpleChanges } from '@angular/core'
import { ChangeDetectionStrategy, Component, EventEmitter, inject, Input, Output } from '@angular/core'
import { MatDialog } from '@angular/material/dialog'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { AgGridAngular } from 'ag-grid-angular'
import type { CellClickedEvent, ColDef, GridApi, GridOptions, GridReadyEvent, RowNode, Theme } from 'ag-grid-community'
import { filter, type Observable, switchMap } from 'rxjs'
import { type Sensor, SensorService } from '@seed/api'
import { CardComponent, DeleteModalComponent, MODAL_WIDTH } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { escapeHtml } from '@seed/utils'
import { FormModalComponent } from './modal/form-modal.component'

@Component({
  selector: 'seed-inventory-detail-sensors-grid',
  templateUrl: './sensors-grid.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AgGridAngular, CardComponent, CommonModule, MaterialImports, TranslocoDirective],
})
export class SensorsGridComponent implements OnChanges {
  @Input() sensors: Sensor[]
  @Input() gridTheme$: Observable<Theme>
  @Input() excludedDataLoggerIds: number[] = []
  @Input() orgId: number
  @Input() viewId: number
  @Output() excludedIdsChange = new EventEmitter<number[]>()
  private _dialog = inject(MatDialog)
  private _sensorService = inject(SensorService)
  private _transloco = inject(TranslocoService)
  excludedIds: number[] = []
  gridApi: GridApi
  gridHeight = 0
  gridOptions: GridOptions = {
    rowSelection: {
      mode: 'multiRow',
      checkboxes: true,
      headerCheckbox: true,
    },
    onSelectionChanged: () => {
      this.selectionChanged()
    },
  }

  columnDefs: ColDef[] = [
    { field: 'id', hide: true },
    { field: 'display_name', headerName: this._transloco.translate('Display Name') },
    { field: 'data_logger', headerName: this._transloco.translate('Data Logger') },
    { field: 'sensor_type', headerName: this._transloco.translate('Type') },
    { field: 'location_description', headerName: this._transloco.translate('Location Description') },
    { field: 'units', headerName: this._transloco.translate('Units') },
    { field: 'column_name', headerName: this._transloco.translate('Column Name') },
    { field: 'description', headerName: this._transloco.translate('Description') },
    { field: 'actions', headerName: this._transloco.translate('Actions'), cellRenderer: () => this.actionRenderer(), width: 300 },
  ]

  ngOnChanges(changes: SimpleChanges) {
    if (changes.sensors) {
      this.gridHeight = Math.min(this.sensors.length * 35 + 42, 300)

      setTimeout(() => {
        if (this.gridApi && !this.gridApi.isDestroyed()) {
          this.gridApi?.selectAll()
        }
      }, 100)
    }

    if (changes.excludedDataLoggerIds && this.sensors.length && this.gridApi) {
      const sensorIdsToExclude = this.sensors.filter((s) => this.excludedDataLoggerIds.includes(s.data_logger_id)).map((s) => s.id)

      this.gridApi.forEachNode((node: RowNode<Sensor>) => {
        if (sensorIdsToExclude.includes(node.data.id)) {
          node.setSelected(false)
        } else {
          node.setSelected(true)
        }
      })
    }
  }

  actionRenderer() {
    const editTitle = escapeHtml(this._transloco.translate('Edit'))
    const deleteTitle = escapeHtml(this._transloco.translate('Delete'))
    return `
      <div class="mt-2 flex gap-2 align-center">
        <button type="button" class="flex" title="${editTitle}" aria-label="${editTitle}" data-action="edit">
          <span class="material-icons cursor-pointer text-secondary" aria-hidden="true">edit</span>
        </button>
        <button type="button" class="flex" title="${deleteTitle}" aria-label="${deleteTitle}" data-action="delete">
          <span class="material-icons cursor-pointer text-secondary" aria-hidden="true">clear</span>
        </button>
      </div>
    `
  }

  onGridReady(agGrid: GridReadyEvent) {
    this.gridApi = agGrid.api
    this.gridApi.addEventListener('cellClicked', this.onCellClicked.bind(this) as (event: CellClickedEvent) => void)
  }

  onCellClicked(event: CellClickedEvent) {
    if (event.colDef.field !== 'actions') return

    const target = event.event.target as HTMLElement
    const action = target.closest('[data-action]')?.getAttribute('data-action')
    const { id } = event.data as { id: number }
    const sensor = this.sensors.find((s) => s.id === id)

    if (action === 'edit') {
      this.editSensor(sensor)
    } else if (action === 'delete') {
      this.deleteSensor(sensor)
    }
  }

  editSensor(sensor: Sensor) {
    const otherSensors = this.sensors.filter((s) => s.id !== sensor.id)
    const existingColumnNames = otherSensors.map((s) => s.column_name)
    const existingDisplayNames = otherSensors.map((s) => s.display_name)
    this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.md,
      data: { orgId: this.orgId, viewId: this.viewId, sensor, existingColumnNames, existingDisplayNames },
    })
  }

  deleteSensor(sensor: Sensor) {
    const dialogRef = this._dialog.open(DeleteModalComponent, {
      width: MODAL_WIDTH.md,
      data: { model: this._transloco.translate('Sensor'), instance: sensor.display_name },
    })

    dialogRef
      .afterClosed()
      .pipe(
        filter(Boolean),
        switchMap(() => this._sensorService.deleteSensor(this.orgId, this.viewId, sensor.id)),
      )
      .subscribe()
  }

  selectionChanged() {
    const allIds = this.sensors.map((s: Sensor) => s.id)
    const selectedIds = this.gridApi.getSelectedRows().map((r: { id: number }) => r.id)
    const newExcludedIds = allIds.filter((id) => !selectedIds.includes(id))
    if (newExcludedIds.length === this.excludedIds.length) return

    this.excludedIds = newExcludedIds
    this.excludedIdsChange.emit(this.excludedIds)
  }
}
