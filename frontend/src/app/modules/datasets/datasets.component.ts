import { CommonModule } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject, ViewEncapsulation } from '@angular/core'
import { MatDialog } from '@angular/material/dialog'
import { ActivatedRoute, Router } from '@angular/router'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { AgGridAngular } from 'ag-grid-angular'
import type { CellClickedEvent, ColDef, GridApi, GridReadyEvent } from 'ag-grid-community'
import { filter, Subject, switchMap, takeUntil, tap } from 'rxjs'
import type { Cycle, Dataset } from '@seed/api'
import { CycleService, DatasetService, UserService } from '@seed/api'
import { AlertComponent, CardComponent, DeleteModalComponent, MODAL_WIDTH, PageComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { escapeHtml, naturalSort } from '@seed/utils'
import { DataUploadModalComponent } from './data-upload/data-upload-modal.component'
import { MeterDataUploadModalComponent } from './data-upload/meter-upload-modal.component'
import { FormModalComponent } from './modal/form-modal.component'

@Component({
  selector: 'seed-data',
  templateUrl: './datasets.component.html',
  encapsulation: ViewEncapsulation.None,
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AgGridAngular, AlertComponent, CardComponent, CommonModule, MaterialImports, PageComponent, TranslocoDirective],
})
export class DatasetsComponent implements OnDestroy, OnInit {
  private _configService = inject(ConfigService)
  private _cycleService = inject(CycleService)
  private _datasetService = inject(DatasetService)
  private _route = inject(ActivatedRoute)
  private _router = inject(Router)
  private _transloco = inject(TranslocoService)
  private _userService = inject(UserService)
  private _dialog = inject(MatDialog)
  private readonly _unsubscribeAll$ = new Subject<void>()
  private readonly _loadDatasetRequests$ = new Subject<number>()
  columnDefs: ColDef[]
  cycles: Cycle[] = []
  datasets: Dataset[] = []
  datasetsColumns = ['name', 'importfiles', 'updated_at', 'last_modified_by', 'actions']
  existingNames: string[] = []
  gridApi: GridApi
  gridTheme$ = this._configService.gridTheme$
  loadError = false
  loading = true
  orgId: number
  // Set via the '?create=true' query param (e.g. linked from the dashboard) to auto-open the create dataset dialog
  private _openCreateOnLoad = false

  ngOnInit(): void {
    this._openCreateOnLoad = this._route.snapshot.queryParamMap.get('create') === 'true'

    this._loadDatasetRequests$
      .pipe(
        tap(() => {
          this.loading = true
          this.loadError = false
        }),
        switchMap((orgId) => this._datasetService.list(orgId)),
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe((datasets) => {
        this.loading = false
        this.loadError = false
        this.setDatasets(datasets)
        if (this._openCreateOnLoad) {
          this._openCreateOnLoad = false
          void this._router.navigate([], { relativeTo: this._route, queryParams: {}, replaceUrl: true })
          this.createDataset()
        }
      })

    this._userService.currentOrganizationId$
      .pipe(
        tap((orgId) => {
          this.orgId = orgId
          this._loadDatasetRequests$.next(orgId)
        }),
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe()

    this._cycleService.cycles$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((cycles) => {
      this.cycles = cycles
    })

    this._datasetService.datasets$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((datasets) => {
      this.setDatasets(datasets)
    })

    this._datasetService.datasetsLoadError$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((loadError) => {
      this.loadError = loadError
      if (loadError) this.loading = false
    })
  }

  loadDatasets(): void {
    this._loadDatasetRequests$.next(this.orgId)
  }

  setDatasets(datasets: Dataset[]): void {
    this.datasets = datasets.toSorted((a, b) => naturalSort(a.name, b.name))
    this.existingNames = datasets.map((ds) => ds.name)
    this.setColumnDefs()
  }

  setColumnDefs() {
    this.columnDefs = [
      { field: 'id', hide: true },
      { field: 'name', headerName: this._transloco.translate('Name'), cellRenderer: this.nameRenderer },
      {
        field: 'importfiles',
        headerName: this._transloco.translate('Files'),
        flex: 0.5,
        valueGetter: ({ data }: { data: Dataset }) => data.importfiles.length,
      },
      {
        field: 'updated_at',
        headerName: this._transloco.translate('Updated At'),
        flex: 0.5,
        minWidth: 180,
        valueFormatter: ({ value }: { value: string }) => (value ? new Date(value).toLocaleString() : ''),
        comparator: (a: string, b: string) => this.toTimestamp(a) - this.toTimestamp(b),
      },
      { field: 'last_modified_by', headerName: this._transloco.translate('Last Modified By') },
      { field: 'actions', headerName: this._transloco.translate('Actions'), cellRenderer: this.actionsRenderer, flex: 1 },
    ]
  }

  // Sort by the full timestamp (not the display string), treating missing/invalid dates as oldest
  toTimestamp(value: string): number {
    const time = value ? new Date(value).getTime() : NaN
    return Number.isNaN(time) ? 0 : time
  }

  nameRenderer = ({ value }: { value: string }) => {
    return `
      <button type="button" class="block w-full text-left text-primary dark:text-primary-300 cursor-pointer" title="${escapeHtml(this._transloco.translate('Dataset Detail'))}" data-action="detail">
        ${escapeHtml(value)}
        <span class="material-icons text-secondary text-sm" aria-hidden="true">open_in_new</span>
      </button>
    `
  }

  actionsRenderer = () => {
    const addDataFilesTitle = escapeHtml(this._transloco.translate('Add Data Files'))
    const dataFiles = escapeHtml(this._transloco.translate('Data Files'))
    const addMeterDataTitle = escapeHtml(this._transloco.translate('Add Meter Data'))
    const meterData = escapeHtml(this._transloco.translate('Meter Data'))
    const renameTitle = escapeHtml(this._transloco.translate('Rename Dataset'))
    const deleteTitle = escapeHtml(this._transloco.translate('Delete Dataset'))

    // Buttons so assistive technology can find and activate the actions; activating one dispatches a click, which
    // reaches onCellClicked like a mouse click
    return `
      <div class="flex gap-2 align-center">
      <button type="button" class="inline-flex items-center gap-1 cursor-pointer border rounded-full bg-primary text-white h-8 mt-1 px-3 hover:bg-primary-800" title="${addDataFilesTitle}" aria-label="${addDataFilesTitle}" data-action="addDataFiles">
        <span class="material-icons text-base" aria-hidden="true">add</span>
        <span class="text-sm">${dataFiles}</span>
      </button>
      <button type="button" class="inline-flex items-center gap-1 cursor-pointer border rounded-full h-8 mt-1 px-3 hover:bg-gray-400" title="${addMeterDataTitle}" aria-label="${addMeterDataTitle}" data-action="addMeterData">
        <span class="material-icons text-base" aria-hidden="true">add</span>
        <span class="text-sm">${meterData}</span>
      </button>
      <button type="button" class="flex cursor-pointer text-cyan-600 my-auto" title="${renameTitle}" aria-label="${renameTitle}" data-action="rename">
        <span class="material-icons" aria-hidden="true">edit</span>
      </button>
      <button type="button" class="flex cursor-pointer text-red-500 my-auto" title="${deleteTitle}" aria-label="${deleteTitle}" data-action="delete">
        <span class="material-icons" aria-hidden="true">delete</span>
      </button>
      </div>
    `
  }

  onGridReady(agGrid: GridReadyEvent) {
    this.gridApi = agGrid.api
    this.gridApi.sizeColumnsToFit()
    this.gridApi.addEventListener('cellClicked', this.onCellClicked.bind(this) as (event: CellClickedEvent) => void)
  }

  onCellClicked(event: CellClickedEvent) {
    if (!['actions', 'name'].includes(event.colDef.field)) return

    const target = event.event.target as HTMLElement
    const action = target.closest('[data-action]')?.getAttribute('data-action')
    const { id } = event.data as { id: number }
    const dataset = this.datasets.find((ds) => ds.id === id)

    if (action === 'addDataFiles' && this.cycles.length) {
      this._dialog.open(DataUploadModalComponent, {
        width: MODAL_WIDTH.md,
        data: { orgId: this.orgId, dataset, cycles: this.cycles },
      })
    } else if (action === 'addMeterData' && this.cycles.length) {
      this._dialog.open(MeterDataUploadModalComponent, {
        width: MODAL_WIDTH.xl,
        data: { orgId: this.orgId, datasetId: dataset.id, cycleId: this.cycles[0].id, file: null },
      })
    } else if (action === 'rename') {
      this.editDataset(dataset)
    } else if (action === 'delete') {
      this.deleteDataset(dataset)
    } else if (action === 'detail') {
      void this._router.navigate([`/data/${id}`])
    }
  }

  editDataset(dataset: Dataset) {
    const existingNames = this.existingNames.filter((n) => n !== dataset.name)
    this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.md,
      data: { orgId: this.orgId, dataset, existingNames },
    })
  }

  deleteDataset(dataset: Dataset) {
    const dialogRef = this._dialog.open(DeleteModalComponent, {
      width: MODAL_WIDTH.md,
      data: { model: this._transloco.translate('Dataset'), instance: dataset.name },
    })

    dialogRef
      .afterClosed()
      .pipe(
        filter(Boolean),
        switchMap(() => this._datasetService.delete(this.orgId, dataset.id)),
      )
      .subscribe()
  }

  createDataset = () => {
    this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.md,
      data: { orgId: this.orgId, dataset: null, existingNames: this.existingNames },
    })
  }

  trackByFn(_index: number, { id }: Dataset) {
    return id
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
