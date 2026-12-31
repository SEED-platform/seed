import { CommonModule } from '@angular/common'
import type { OnChanges, OnDestroy, SimpleChanges } from '@angular/core'
import { ChangeDetectionStrategy, Component, EventEmitter, inject, Input, Output } from '@angular/core'
import { MatDialog } from '@angular/material/dialog'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { AgGridAngular } from 'ag-grid-angular'
import type { CellClickedEvent, ColDef, GridApi, GridReadyEvent } from 'ag-grid-community'
import { Subject, takeUntil, tap } from 'rxjs'
import type { Organization } from '@seed/api'
import { InventoryService, MediaService } from '@seed/api'
import { CardComponent, MODAL_WIDTH } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { agGridHeight, escapeHtml } from '@seed/utils'
import type { InventoryDocument, InventoryType, ViewResponse } from 'app/modules/inventory/inventory.types'
import { DocumentUploadModalComponent } from '../modal/document-upload.component'

@Component({
  selector: 'seed-inventory-detail-documents-grid',
  templateUrl: './documents-grid.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AgGridAngular, CardComponent, CommonModule, MaterialImports, TranslocoDirective],
})
export class DocumentsGridComponent implements OnChanges, OnDestroy {
  @Input() org: Organization
  @Input() type: InventoryType
  @Input() view: ViewResponse
  @Input() viewId: number
  @Output() refreshDetail = new EventEmitter<null>()
  private _configService = inject(ConfigService)
  private _dialog = inject(MatDialog)
  private _inventoryService = inject(InventoryService)
  private _mediaService = inject(MediaService)
  private _transloco = inject(TranslocoService)
  private readonly _unsubscribeAll$ = new Subject<void>()
  gridApi: GridApi
  gridTheme$ = this._configService.gridTheme$
  columnDefs: ColDef[] = []
  rowData: Record<string, unknown>[] = []
  defaultColDef = {
    sortable: false,
    filter: false,
    resizable: true,
    suppressMovable: true,
  }

  documents: InventoryDocument[]

  ngOnChanges(changes: SimpleChanges): void {
    if (changes.view) {
      if (this.gridApi) {
        this.rowData = []
      }
      this.setGrid()
    }
  }

  setGrid() {
    this.columnDefs = [
      { field: 'id', hide: true },
      { field: 'file', hide: true },
      { field: 'category', headerName: this._transloco.translate('Type') },
      { field: 'file_type', headerName: this._transloco.translate('File Type') },
      { field: 'filename', headerName: this._transloco.translate('File Name') },
      { field: 'created', headerName: this._transloco.translate('Created') },
      { field: 'actions', headerName: this._transloco.translate('Actions'), cellRenderer: this.actionRenderer },
    ]

    this.rowData = this.view.property.inventory_documents.map(({ id, file, created, category, file_type, filename }) => ({
      id,
      file,
      created,
      category: category ?? 'Other',
      file_type,
      filename,
    }))
  }

  actionRenderer = () => {
    const downloadTitle = escapeHtml(this._transloco.translate('Download'))
    const deleteTitle = escapeHtml(this._transloco.translate('Delete'))
    return `
      <div class="flex gap-2 mt-2 align-center">
        <button type="button" class="flex" title="${downloadTitle}" aria-label="${downloadTitle}" data-action="download">
          <span class="material-icons cursor-pointer text-secondary" aria-hidden="true">cloud_download</span>
        </button>
        <button type="button" class="flex" title="${deleteTitle}" aria-label="${deleteTitle}" data-action="delete">
          <span class="material-icons cursor-pointer text-secondary" aria-hidden="true">clear</span>
        </button>
      </div>
    `
  }

  get gridHeight() {
    return agGridHeight(this.rowData.length, 500)
  }

  onGridReady(agGrid: GridReadyEvent) {
    this.gridApi = agGrid.api
    this.gridApi.sizeColumnsToFit()
    this.gridApi.addEventListener('cellClicked', this.onCellClicked.bind(this) as (event: CellClickedEvent) => void)
  }

  onCellClicked(event: CellClickedEvent) {
    if (event.colDef.field !== 'actions') return

    const target = event.event.target as HTMLElement
    const action = target.closest('[data-action]')?.getAttribute('data-action')
    const { id, file, filename } = event.data as { id: string; file: string; filename: string }

    if (action === 'download') {
      this.downloadDocument(file, filename)
    } else if (action === 'delete') {
      this.deleteDocument(id)
    }
  }

  downloadDocument(file: string, filename: string) {
    this._mediaService.download(file, filename).subscribe()
  }

  deleteDocument(id: string) {
    if (confirm(this._transloco.translate('Are you sure you want to delete this document?'))) {
      this._inventoryService
        .deletePropertyDocument(this.org.id, this.viewId, id)
        .pipe(
          tap(() => {
            this.refreshDetail.emit()
          }),
        )
        .subscribe()
    }
  }

  addDocument() {
    const dialogRef = this._dialog.open(DocumentUploadModalComponent, {
      width: MODAL_WIDTH.md,
      data: { orgId: this.org.id, viewId: this.viewId },
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap(() => {
          this.refreshDetail.emit()
        }),
      )
      .subscribe()
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
