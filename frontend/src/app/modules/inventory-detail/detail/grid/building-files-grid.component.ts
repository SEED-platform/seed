import { CommonModule } from '@angular/common'
import type { OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject, Input } from '@angular/core'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { AgGridAngular } from 'ag-grid-angular'
import type { CellClickedEvent, ColDef, GridApi, GridReadyEvent } from 'ag-grid-community'
import { MediaService } from '@seed/api'
import type { GridAction } from '@seed/components'
import { actionButtons, CardComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { agGridHeight, formatDateTime } from '@seed/utils'
import type { InventoryType, ViewResponse } from 'app/modules/inventory/inventory.types'

@Component({
  selector: 'seed-inventory-detail-building-files-grid',
  templateUrl: './building-files-grid.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AgGridAngular, CardComponent, CommonModule, MaterialImports, TranslocoDirective],
})
export class BuildingFilesGridComponent implements OnInit {
  @Input() view: ViewResponse
  @Input() type: InventoryType
  private _configService = inject(ConfigService)
  private _mediaService = inject(MediaService)
  private _transloco = inject(TranslocoService)
  gridApi: GridApi
  gridTheme$ = this._configService.gridTheme$
  columnDefs: ColDef[] = []
  rowData: Record<string, unknown>[] = []
  defaultColDef = {
    sortable: false,
    filter: false,
    resizable: true,
  }

  ngOnInit(): void {
    this.setBuildingFilesGrid()
  }

  setBuildingFilesGrid() {
    this.setColumnDefs()
    this.setRowData()
  }

  setColumnDefs() {
    this.columnDefs = [
      { field: 'file_type', headerName: this._transloco.translate('File Type') },
      { field: 'filename', headerName: this._transloco.translate('File Name') },
      {
        field: 'created',
        headerName: this._transloco.translate('Created'),
        valueFormatter: ({ value }: { value: string }) => formatDateTime(value),
      },
      { field: 'actions', headerName: this._transloco.translate('Actions'), ...actionButtons(this.getActions) },
    ]
  }

  getActions = (): GridAction[] => [{ action: 'download', label: this._transloco.translate('Download') }]

  setRowData() {
    const files = this.view.state.files
    for (const { created, file, file_type, filename } of files) {
      this.rowData.push({ created, file, file_type, filename })
    }
  }

  onCellClicked(event: CellClickedEvent) {
    if (event.colDef.field !== 'actions') return
    this.downloadDocument(event.data)
  }

  downloadDocument(data: unknown) {
    const { file, filename } = data as { file: string; filename: string }
    this._mediaService.download(file, filename).subscribe()
  }

  get gridHeight() {
    return agGridHeight(this.rowData.length, 500)
  }

  onGridReady(params: GridReadyEvent) {
    this.gridApi = params.api
    this.gridApi.sizeColumnsToFit()
  }
}
