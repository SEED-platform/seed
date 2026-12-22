import { CommonModule } from '@angular/common'
import type { OnChanges, SimpleChanges } from '@angular/core'
import { ChangeDetectionStrategy, Component, EventEmitter, inject, Input, Output } from '@angular/core'
import { FormsModule } from '@angular/forms'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { AgGridAngular } from 'ag-grid-angular'
import type { CellClickedEvent, ColDef, GridApi, GridReadyEvent, Theme } from 'ag-grid-community'
import type { Observable } from 'rxjs'
import type { ReadingInterval, SensorReading, SensorUsage } from '@seed/api'
import { SensorService } from '@seed/api'
import { CardComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import type { Pagination } from 'app/modules/inventory/inventory.types'

@Component({
  selector: 'seed-inventory-detail-sensor-readings-grid',
  templateUrl: './sensor-readings-grid.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AgGridAngular, CardComponent, CommonModule, FormsModule, MaterialImports, TranslocoDirective],
})
export class SensorReadingsGridComponent implements OnChanges {
  @Input() usage: SensorUsage
  @Input() gridTheme$: Observable<Theme>
  @Input() excludedSensorIds: number[] = []
  @Input() orgId: number
  @Input() viewId: number
  @Output() occupiedHoursOnlyChange = new EventEmitter<boolean>()
  @Output() intervalChange = new EventEmitter<ReadingInterval>()
  private _sensorService = inject(SensorService)
  private _transloco = inject(TranslocoService)
  gridApi: GridApi
  gridHeight = 0
  columnDefs: ColDef[]
  interval: ReadingInterval = 'Exact'
  occupiedHoursOnly = false
  readings: SensorReading[] = []
  pagination: Pagination
  gridOptions = {
    paginationPageSizeSelector: [500],
  }

  // Whether the card's own filters differ from their defaults, so an empty result can come from them
  get isFiltered(): boolean {
    return this.occupiedHoursOnly || this.interval !== 'Exact'
  }

  ngOnChanges(changes: SimpleChanges) {
    if (changes.usage?.currentValue) {
      this.readings = this.usage.readings
      this.pagination = this.usage.pagination
      // this.columnDefs = this.usage.column_defs // would require a new v4 endpoint (just for displayName -> headerName)
      this.columnDefs = this.usage.column_defs.map((cd) => ({
        field: cd.field,
        headerName: cd.displayName ?? this.fixedHeaderName(cd.field),
      }))

      this.getGridHeight()
    }
  }

  // The API sends the fixed date column (timestamp, month, or year) without a displayName, so ag-grid would
  // derive an English header from the field; translate that header instead
  fixedHeaderName(field: string): string | undefined {
    const headers: Record<string, string> = { timestamp: 'Timestamp', month: 'Month', year: 'Year' }
    return headers[field] ? this._transloco.translate(headers[field]) : undefined
  }

  // Fit the rows, up to 90% of the viewport below the page header
  getGridHeight() {
    if (!this.readings?.length) return
    this.gridHeight = Math.min(this.readings.length * 29 + 97, (window.innerHeight - 265) * 0.9)
  }

  actionRenderer() {
    return `
      <div class="mt-2 flex gap-2 align-center">
        <span class="material-icons cursor-pointer text-secondary" title="Edit" data-action="edit">edit</span>
        <span class="material-icons cursor-pointer text-secondary" title="Delete" data-action="delete">clear</span>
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
    const action = target.getAttribute('data-action')

    if (action === 'edit') {
      // Handle edit action
      console.log('Edit action clicked for sensor:', event.data)
    } else if (action === 'delete') {
      // Handle delete action
      console.log('Delete action clicked for sensor:', event.data)
    }
  }
}
