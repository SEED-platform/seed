import { CommonModule } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { MatDialog } from '@angular/material/dialog'
import { ActivatedRoute, Router } from '@angular/router'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { AgGridAngular } from 'ag-grid-angular'
import type { CellClickedEvent, ColDef, GridApi, GridReadyEvent } from 'ag-grid-community'
import type { Observable } from 'rxjs'
import { catchError, EMPTY, filter, finalize, of, Subject, switchMap, takeUntil, tap } from 'rxjs'
import type { Cycle, Dataset, ImportFile } from '@seed/api'
import { CycleService, DatasetService, MediaService, UserService } from '@seed/api'
import type { GridAction } from '@seed/components'
import {
  actionButtons,
  AlertComponent,
  clickedAction,
  DeleteModalComponent,
  MODAL_WIDTH,
  NotFoundComponent,
  PageComponent,
} from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { AUTO_SIZE_COLUMNS, escapeHtml, formatDateTime } from '@seed/utils'
import { DataUploadModalComponent } from '../data-upload/data-upload-modal.component'
import { MeterDataUploadModalComponent } from '../data-upload/meter-upload-modal.component'

@Component({
  selector: 'seed-dataset',
  templateUrl: './dataset.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AgGridAngular, AlertComponent, CommonModule, MaterialImports, NotFoundComponent, PageComponent, TranslocoDirective],
})
export class DatasetComponent implements OnDestroy, OnInit {
  protected readonly autoSizeStrategy = AUTO_SIZE_COLUMNS
  private _configService = inject(ConfigService)
  private _cycleService = inject(CycleService)
  private _datasetService = inject(DatasetService)
  private _dialog = inject(MatDialog)
  private _mediaService = inject(MediaService)
  private _route = inject(ActivatedRoute)
  private _router = inject(Router)
  private _transloco = inject(TranslocoService)
  private _userService = inject(UserService)
  private readonly _unsubscribeAll$ = new Subject<void>()
  columnDefs: ColDef[] = []
  cycles: Cycle[] = []
  cyclesMap: Record<number, string>
  dataset: Dataset
  datasetId = this._route.snapshot.params?.id as number
  datasetName$: Observable<string>
  importFiles: ImportFile[] = []
  gridApi: GridApi
  gridTheme$ = this._configService.gridTheme$
  loadError = false
  loading = true
  orgId: number

  ngOnInit(): void {
    this._userService.currentOrganizationId$
      .pipe(
        tap((orgId) => {
          this.orgId = orgId
        }),
        switchMap(() => this.getCycles()),
        switchMap(() => this.getDataset()),
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe()
  }

  loadDataset(): void {
    this.loading = true
    this.loadError = false
    this.getDataset().pipe(takeUntil(this._unsubscribeAll$)).subscribe()
  }

  getCycles() {
    return this._cycleService.cycles$.pipe(
      tap((cycles) => {
        this.cycles = cycles
        this.cyclesMap = cycles.reduce((acc, c) => ({ ...acc, [c.id]: c.name }), {})
      }),
    )
  }

  getDataset() {
    return this._datasetService.get(this.orgId, this.datasetId).pipe(
      tap((dataset) => {
        this.loadError = false
        this.dataset = dataset
        this.formatImportFiles(dataset)
        this.datasetName$ = of(dataset.name)
        this.setColumnDefs()
      }),
      // The service already shows the error in a snackbar. Show the inline error (with Retry) only if there is nothing
      // to display; a failed refresh after a delete or upload keeps the files already shown
      catchError(() => {
        this.loadError = !this.dataset
        return EMPTY
      }),
      finalize(() => {
        this.loading = false
      }),
    )
  }

  formatImportFiles(dataset: Dataset) {
    const { importfiles } = dataset
    this.importFiles = importfiles.map((f) => ({ ...f, cycle_name: this.cyclesMap[f.cycle] }))
    this.importFiles.sort((a, b) => this.toTimestamp(b.created) - this.toTimestamp(a.created))
  }

  // Sort by the full timestamp (not the display string), treating missing/invalid dates as oldest
  toTimestamp(value: string): number {
    const time = value ? new Date(value).getTime() : NaN
    return Number.isNaN(time) ? 0 : time
  }

  setColumnDefs() {
    this.columnDefs = [
      { field: 'id', hide: true },
      { field: 'uploaded_filename', headerName: this._transloco.translate('File Name'), flex: 1, minWidth: 120 },
      {
        field: 'created',
        headerName: this._transloco.translate('Date Imported'),
        valueFormatter: ({ value }: { value: string }) => formatDateTime(value),
        comparator: (a: string, b: string) => this.toTimestamp(a) - this.toTimestamp(b),
      },
      { field: 'source_type', headerName: this._transloco.translate('Source Type') },
      { field: 'num_rows', headerName: this._transloco.translate('Record Count') },
      { field: 'cycle_name', headerName: this._transloco.translate('Cycle') },
      {
        field: 'actions',
        headerName: this._transloco.translate('Actions'),
        cellRenderer: this.actionsRenderer,
      },
      { field: 'rowActions', headerName: '', width: 110, pinned: 'right', resizable: false, suppressSizeToFit: true, ...actionButtons(this.getActions) },
    ]
  }

  actionsRenderer = ({ data }: { data: ImportFile }) => {
    const enableMapping = data.num_rows > 0 && Boolean(data.cached_second_to_fifth_row?.length)
    const enablePairing = data.num_rows > 0 && data.mapping_done && data.matching_done && data.cycle_name !== undefined
    const dataMapping = escapeHtml(this._transloco.translate('Data Mapping'))
    const dataPairing = escapeHtml(this._transloco.translate('Data Pairing'))

    // Buttons (aria-disabled when the step isn't available) so assistive technology can find and activate the actions;
    // activating one dispatches a click, which reaches onCellClicked like a mouse click
    const mappingButton = `<button type="button" class="inline-flex items-center gap-1 border rounded-full bg-primary text-white h-8 mt-1 px-3 ${enableMapping ? 'cursor-pointer hover:bg-primary-800' : 'opacity-25'}" title="${dataMapping}" ${enableMapping ? 'data-action="dataMapping"' : 'aria-disabled="true"'}>`
    const pairingButton = `<button type="button" class="inline-flex items-center gap-1 border rounded-full h-8 mt-1 px-3 ${enablePairing ? 'cursor-pointer hover:bg-gray-800/10 dark:hover:bg-white/12' : 'opacity-25'}" title="${dataPairing}" ${enablePairing ? 'data-action="dataPairing"' : 'aria-disabled="true"'}>`

    return `
      <div class="flex gap-2 align-center">
        ${mappingButton}
          <span class="text-sm">${dataMapping}</span>
        </button>
        ${pairingButton}
          <span class="text-sm">${dataPairing}</span>
        </button>
      </div>
    `
  }

  getActions = (): GridAction[] => [
    { action: 'download', label: this._transloco.translate('Download File') },
    { action: 'delete', label: this._transloco.translate('Delete File') },
  ]

  onGridReady(agGrid: GridReadyEvent) {
    this.gridApi = agGrid.api
    this.gridApi.addEventListener('cellClicked', this.onCellClicked.bind(this) as (event: CellClickedEvent) => void)
  }

  onCellClicked(event: CellClickedEvent) {
    if (!['actions', 'rowActions'].includes(event.colDef.field)) return

    const action = clickedAction(event)
    const { id } = event.data as { id: number }

    const importFile = this.importFiles.find((f) => f.id === id)

    if (action === 'delete') {
      this.deleteImportFile(importFile)
    } else if (action === 'download') {
      this.downloadDocument(importFile.file, importFile.uploaded_filename)
    } else if (action === 'dataMapping') {
      void this._router.navigate(['/data/mappings/', importFile.id])
    } else if (action === 'dataPairing') {
      void this._router.navigate(['/data/pairing', importFile.id, 'properties'])
    }
  }

  deleteImportFile(importFile: ImportFile) {
    const dialogRef = this._dialog.open(DeleteModalComponent, {
      width: MODAL_WIDTH.md,
      data: { model: this._transloco.translate('Import File'), instance: importFile.uploaded_filename },
    })

    dialogRef
      .afterClosed()
      .pipe(
        filter(Boolean),
        switchMap(() => this._datasetService.deleteFile(this.orgId, importFile.id)),
        switchMap(() => this.getDataset()),
      )
      .subscribe()
  }

  addDataFile = () => {
    if (!this.dataset || !this.cycles.length) return
    this._dialog
      .open(DataUploadModalComponent, {
        width: MODAL_WIDTH.md,
        data: { orgId: this.orgId, dataset: this.dataset, cycles: this.cycles },
      })
      .afterClosed()
      .pipe(
        filter(Boolean),
        switchMap(() => this.getDataset()),
      )
      .subscribe()
  }

  addMeterData = () => {
    if (!this.dataset || !this.cycles.length) return
    this._dialog
      .open(MeterDataUploadModalComponent, {
        width: MODAL_WIDTH.xl,
        data: { orgId: this.orgId, datasetId: this.dataset.id, cycleId: this.cycles[0].id, file: null },
      })
      .afterClosed()
      .pipe(
        filter(Boolean),
        switchMap(() => this.getDataset()),
      )
      .subscribe()
  }

  // `file` is the import file's path on the server, which the media service maps to the media endpoint
  downloadDocument(file: string, filename: string) {
    this._mediaService.download(file, filename).subscribe()
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
