import { AsyncPipe } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject, ViewEncapsulation } from '@angular/core'
import { MatDialog } from '@angular/material/dialog'
import { Router } from '@angular/router'
import { TranslocoService } from '@jsverse/transloco'
import { AgGridAngular } from 'ag-grid-angular'
import type { CellClickedEvent, ColDef, GridApi, GridReadyEvent, RowClassParams } from 'ag-grid-community'
import { BehaviorSubject, combineLatest, filter, finalize, Subject, switchMap, take, takeUntil, tap } from 'rxjs'
import type {
  Column,
  FacilitiesPlan,
  FacilitiesPlanRun,
  FacilitiesPlanRunColumnFilter,
  FacilitiesPlanRunColumnSort,
  FacilitiesPlanRunProperty,
  SerializedColumn,
} from '@seed/api'
import { ColumnService, FacilitiesPlanRunService, FacilitiesPlanService, NUMERIC_DATA_TYPES, UserService } from '@seed/api'
import type { DeleteModalData } from '@seed/components'
import { ActionButtonComponent, clickedAction, DeleteModalComponent, MODAL_WIDTH, NotFoundComponent, PageComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { escapeHtml, formatDateTime } from '@seed/utils'
import { BulkEditModalComponent } from './modal/bulk-edit-modal.component'
import { FormModalComponent } from './modal/form-modal.component'

@Component({
  selector: 'seed-facilities-plan',
  templateUrl: './facilities-plan.component.html',
  encapsulation: ViewEncapsulation.None,
  host: { class: 'flex flex-col flex-auto min-h-0' },
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [ActionButtonComponent, AgGridAngular, AsyncPipe, MaterialImports, NotFoundComponent, PageComponent, SharedImports],
})
export class FacilitiesPlanComponent implements OnInit, OnDestroy {
  protected readonly formatDateTime = formatDateTime
  private _columnService = inject(ColumnService)
  private _configService = inject(ConfigService)
  private _dialog = inject(MatDialog)
  private _router = inject(Router)
  private _facilitiesPlanService = inject(FacilitiesPlanService)
  private _facilitiesPlanRunService = inject(FacilitiesPlanRunService)
  private _transloco = inject(TranslocoService)
  private _userService = inject(UserService)
  private readonly _unsubscribeAll$ = new Subject<void>()

  readonly gridTheme$ = this._configService.gridTheme$

  facilitiesPlans: FacilitiesPlan[] = []
  facilitiesPlanRuns: FacilitiesPlanRun[] = []
  currentRun: FacilitiesPlanRun | null = null
  currentRunId$ = new BehaviorSubject<number | null>(null)
  orgId: number
  allColumns: Column[] = []
  columnDefs: ColDef[] = []
  rowData: FacilitiesPlanRunProperty[] = []
  gridApi: GridApi | null = null
  totalCount = 0
  activeFilters: FacilitiesPlanRunColumnFilter[] = []
  activeSorts: FacilitiesPlanRunColumnSort[] = []
  selectedViewIds: number[] = []
  isLoading = false

  readonly defaultColDef: ColDef = {
    sortable: true,
    filter: true,
    floatingFilter: true,
    resizable: true,
  }

  readonly gridOptions = {
    rowClassRules: {
      'fp-in-plan': (params: RowClassParams<FacilitiesPlanRunProperty>) => {
        const run = this.currentRun
        if (!run?.run_at || params.data?.running_percentage == null) return false
        const plan = this.facilitiesPlans.find((p) => p.id === run.facilities_plan)
        return !!plan && params.data.running_percentage <= plan.energy_running_sum_percentage
      },
    },
    rowSelection: { mode: 'multiRow' as const, checkboxes: true, headerCheckbox: true },
    selectionColumnDef: { pinned: 'left' as const, width: 44, maxWidth: 44 },
    onSelectionChanged: () => {
      const rows = this.gridApi?.getSelectedRows() ?? []
      this.selectedViewIds = rows.map((r) => (r as FacilitiesPlanRunProperty).property_view_id)
    },
  }

  ngOnInit(): void {
    combineLatest([
      this._userService.currentOrganizationId$,
      this._facilitiesPlanService.facilitiesPlans$,
      this._facilitiesPlanRunService.facilitiesPlanRuns$,
    ])
      .pipe(takeUntil(this._unsubscribeAll$))
      .subscribe(([orgId, plans, runs]) => {
        this.orgId = orgId
        this.facilitiesPlans = plans
        this.facilitiesPlanRuns = runs

        // Restore last-selected run from localStorage
        const lastId = Number(localStorage.getItem('last_facilities_plan_run_id'))
        const restoredId = runs.find((r) => r.id === lastId)?.id ?? runs[0]?.id ?? null
        if (restoredId !== this.currentRunId$.value) {
          this.currentRunId$.next(restoredId)
        } else {
          this._syncCurrentRun()
        }
      })

    this.currentRunId$
      .pipe(
        tap((id) => {
          if (id != null) localStorage.setItem('last_facilities_plan_run_id', String(id))
          this._syncCurrentRun()
        }),
        filter((id): id is number => id != null),
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe()

    this._columnService.propertyColumns$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((cols) => {
      this.allColumns = cols
    })
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  onGridReady(event: GridReadyEvent): void {
    this.gridApi = event.api
    this.gridApi.addEventListener('cellClicked', this.onCellClicked.bind(this) as (event: CellClickedEvent) => void)
    if (this.rowData.length > 0) {
      this.gridApi.setGridOption('rowData', this.rowData)
    }
  }

  onCellClicked(event: CellClickedEvent): void {
    if (event.colDef.field !== 'property_view_id') return
    if (clickedAction(event) !== 'detail') return
    const viewId = (event.data as FacilitiesPlanRunProperty).property_view_id
    void this._router.navigate(['/properties', viewId])
  }

  onRunChange(runId: number): void {
    this.currentRunId$.next(runId)
  }

  openCreateModal(): void {
    const ref = this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.md,
      data: { facilitiesPlans: this.facilitiesPlans, allColumns: this.allColumns, existingRun: null },
    })
    ref.afterClosed().subscribe((created) => {
      if (created) this._facilitiesPlanRunService.list()
    })
  }

  openEditModal(): void {
    if (!this.currentRun) return
    const ref = this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.md,
      data: { facilitiesPlans: this.facilitiesPlans, allColumns: this.allColumns, existingRun: this.currentRun },
    })
    ref.afterClosed().subscribe((updated) => {
      if (updated) this._facilitiesPlanRunService.list()
    })
  }

  openDeleteModal(): void {
    const run = this.currentRun
    if (!run) return
    const ref = this._dialog.open(DeleteModalComponent, {
      width: MODAL_WIDTH.md,
      data: {
        instance: run.name,
        model: this._transloco.translate('Facilities Plan Run'),
        action: () => this._facilitiesPlanRunService.delete(run.id),
      } satisfies DeleteModalData,
    })
    ref.afterClosed().subscribe((deleted) => {
      if (deleted) {
        this._facilitiesPlanRunService.list()
        this.currentRunId$.next(null)
      }
    })
  }

  openBulkEditModal(): void {
    if (!this.currentRun || !this.selectedViewIds.length) return
    const ref = this._dialog.open(BulkEditModalComponent, {
      width: MODAL_WIDTH.sm,
      data: { run: this.currentRun, propertyViewIds: this.selectedViewIds },
    })
    ref.afterClosed().subscribe((saved) => {
      if (saved) this._refreshGrid()
    })
  }

  calculatePlan(): void {
    if (!this.currentRun) return
    this.isLoading = true
    this._facilitiesPlanRunService
      .run(this.currentRun.id)
      .pipe(
        finalize(() => {
          this.isLoading = false
        }),
        switchMap(() => this._facilitiesPlanRunService.facilitiesPlanRuns$.pipe(take(1))),
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe(() => {
        this._refreshGrid()
      })
  }

  exportPlan(): void {
    if (!this.currentRun) return
    const runName = this.currentRun.name ?? String(this.currentRun.id)
    this._facilitiesPlanRunService
      .export(this.currentRun.id)
      .pipe(take(1))
      .subscribe((blob) => {
        const url = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = url
        a.download = `facilities_plan_${runName}.xlsx`
        a.click()
        URL.revokeObjectURL(url)
      })
  }

  selectAll(): void {
    this.selectedViewIds = this.rowData.map((r) => r.property_view_id)
    this.gridApi?.selectAll()
  }

  selectNone(): void {
    this.selectedViewIds = []
    this.gridApi?.deselectAll()
  }

  private _syncCurrentRun(): void {
    this.currentRun = this.facilitiesPlanRuns.find((r) => r.id === this.currentRunId$.value) ?? null
    if (this.currentRun) {
      this._buildColumnDefs()
      this._refreshGrid()
    }
  }

  private _buildColumnDefs(): void {
    if (!this.currentRun) return
    const run = this.currentRun
    const detailTitle = escapeHtml(this._transloco.translate('Go to property detail'))
    const cols: ColDef[] = [
      {
        headerName: '',
        field: 'property_view_id',
        width: 50,
        maxWidth: 50,
        sortable: false,
        filter: false,
        floatingFilter: false,
        cellRenderer: ({ value }: { value: number }) =>
          value
            ? `<div class="flex mt-2 align-center"><button type="button" class="flex" title="${detailTitle}" aria-label="${detailTitle}" data-action="detail"><span class="material-icons-outlined cursor-pointer" aria-hidden="true">info</span></button></div>`
            : '',
      },
      {
        headerName:
          run.property_display_field?.display_name || run.property_display_field?.column_name || this._transloco.translate('Property'),
        field: `${run.property_display_field?.column_name}_${run.property_display_field?.id}`,
        cellDataType: 'text',
      },
      ...Object.entries(run.columns ?? {})
        .filter(([k]) => k !== 'compliance_cycle_year_column')
        .map(([, col]) => ({
          ...this._buildColumnDef(col),
          ...(col.data_type === 'boolean'
            ? {
                valueFormatter: (params: { value: unknown }) => {
                  if (params.value === true) return 'true'
                  if (params.value === false) return 'false'
                  return ''
                },
              }
            : {}),
        })),
      {
        headerName: this._transloco.translate('Total Energy Usage'),
        field: 'total_energy_usage',
        sortable: false,
        filter: false,
        floatingFilter: false,
      },
      {
        headerName: this._transloco.translate('% of Total Energy'),
        field: 'percentage_of_total_energy_usage',
        sortable: false,
        filter: false,
        floatingFilter: false,
      },
      {
        headerName: this._transloco.translate('Running %'),
        field: 'running_percentage',
        sortable: false,
        filter: false,
        floatingFilter: false,
      },
      {
        headerName: this._transloco.translate('Running Sq Ft'),
        field: 'running_square_footage',
        sortable: false,
        filter: false,
        floatingFilter: false,
      },
    ]

    if (run.columns?.compliance_cycle_year_column) {
      cols.push(this._buildColumnDef(run.columns.compliance_cycle_year_column))
    }

    cols.push(...(run.display_columns ?? []).map((col) => this._buildColumnDef(col)))

    this.columnDefs = cols
  }

  // Sets types (except dates) since AG Grid infers them from some rows' values, e.g., 'Invalid Number' for text in others
  private _buildColumnDef({ id, column_name, display_name, data_type }: SerializedColumn): ColDef {
    const colDef: ColDef = { headerName: display_name || column_name, field: `${column_name}_${id}` }
    if (data_type === 'date' || data_type === 'datetime') return colDef
    if (NUMERIC_DATA_TYPES.has(data_type)) return { ...colDef, cellDataType: false, filter: 'agNumberColumnFilter' }
    return { ...colDef, cellDataType: 'text' }
  }

  private _refreshGrid(): void {
    if (!this.currentRun) return
    const runId = this.currentRun.id
    this._facilitiesPlanRunService
      .getProperties(runId, 1, 1000, this.activeFilters, this.activeSorts)
      .pipe(
        take(1),
        filter(() => this.currentRun?.id === runId),
      )
      .subscribe({
        next: (res) => {
          this.rowData = res.properties
          this.totalCount = res.pagination.total
          if (this.gridApi) {
            this.gridApi.setGridOption('rowData', this.rowData)
          }
        },
      })
  }
}
