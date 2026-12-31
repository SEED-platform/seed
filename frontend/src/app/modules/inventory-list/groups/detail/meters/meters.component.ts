import { AsyncPipe } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { MatDialog } from '@angular/material/dialog'
import { ActivatedRoute, Router } from '@angular/router'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { AgGridAngular } from 'ag-grid-angular'
import type { CellClickedEvent, ColDef, GridApi, GridReadyEvent, SelectionChangedEvent } from 'ag-grid-community'
import { AllCommunityModule, ModuleRegistry } from 'ag-grid-community'
import { filter, Subject, switchMap, take, takeUntil, tap } from 'rxjs'
import type { GroupMeter, MeterInterval } from '@seed/api'
import { GroupsService, OrganizationService } from '@seed/api'
import { CardComponent, MODAL_WIDTH, PageComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { agGridHeight, escapeHtml } from '@seed/utils'
import { GroupDetailLayoutComponent } from '../group-detail-layout.component'
import type { CreateMeterDialogData } from './dialogs/create-meter-dialog.component'
import { CreateMeterDialogComponent } from './dialogs/create-meter-dialog.component'
import type { DeleteMeterDialogData } from './dialogs/delete-meter-dialog.component'
import { DeleteMeterDialogComponent } from './dialogs/delete-meter-dialog.component'
import type { EditMeterDialogData } from './dialogs/edit-meter-dialog.component'
import { EditMeterDialogComponent } from './dialogs/edit-meter-dialog.component'
import type { MeterReadingsDialogData } from './dialogs/meter-readings-dialog.component'
import { MeterReadingsDialogComponent } from './dialogs/meter-readings-dialog.component'
import type { UploadReadingsDialogData } from './dialogs/upload-readings-dialog.component'
import { UploadReadingsDialogComponent } from './dialogs/upload-readings-dialog.component'

ModuleRegistry.registerModules([AllCommunityModule])

@Component({
  selector: 'seed-group-meters',
  templateUrl: './meters.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AgGridAngular, AsyncPipe, CardComponent, MaterialImports, PageComponent, TranslocoDirective],
})
export class GroupMetersComponent implements OnDestroy, OnInit {
  private _configService = inject(ConfigService)
  private _groupsService = inject(GroupsService)
  private _organizationService = inject(OrganizationService)
  private _route = inject(ActivatedRoute)
  private _router = inject(Router)
  private _transloco = inject(TranslocoService)
  private readonly _unsubscribeAll$ = new Subject<void>()
  private _dialog = inject(MatDialog)

  gridTheme$ = this._configService.gridTheme$
  groupId = parseInt(this._route.parent.snapshot.paramMap.get('groupId'))
  layout = inject(GroupDetailLayoutComponent) // parent route component; supplies breadcrumb links
  inventoryType = this._getInventoryType()
  orgId: number
  meters: GroupMeter[] = []
  meterGridApi: GridApi
  allReadings: Record<string, unknown>[] = []
  allReadingColumnDefs: ColDef[] = []
  readings: Record<string, unknown>[] = []
  readingColumnDefs: ColDef[] = []
  selectedMeter: GroupMeter | null = null
  interval: MeterInterval = 'Month'
  intervals: MeterInterval[] = ['Exact', 'Month', 'Year']
  loadingMeters = true
  loadingReadings = false

  meterColumnDefs: ColDef[] = [
    { headerName: this._transloco.translate('ID'), field: 'id', width: 80 },
    { headerName: this._transloco.translate('Type'), field: 'type', flex: 1 },
    { headerName: this._transloco.translate('Alias'), field: 'alias', flex: 1 },
    { headerName: this._transloco.translate('Source'), field: 'source', width: 130 },
    { headerName: this._transloco.translate('Connection Type'), field: 'connection_type', width: 150 },
    {
      headerName: this._transloco.translate('Property'),
      field: 'property_display_field',
      flex: 1,
      cellRenderer: (params: { value: string; data: GroupMeter }) => {
        if (!params.value || !params.data?.view_id) return escapeHtml(params.value)
        return `<a data-action="navigate-property" class="text-primary-600 hover:underline cursor-pointer dark:text-primary-400">${escapeHtml(params.value)}</a>`
      },
    },
    { headerName: this._transloco.translate('System'), field: 'system_name', width: 130 },
    {
      headerName: this._transloco.translate('Connection'),
      field: 'service_name',
      width: 140,
      cellRenderer: (params: { value: string; data: GroupMeter }) => {
        if (!params.value || !params.data?.service_group) return escapeHtml(params.value)
        return `<a data-action="navigate-connection" class="text-primary-600 hover:underline cursor-pointer dark:text-primary-400">${escapeHtml(params.value)}</a>`
      },
    },
    { headerName: this._transloco.translate('Virtual'), field: 'is_virtual', width: 90 },
    {
      headerName: this._transloco.translate('Actions'),
      field: 'actions',
      width: 180,
      sortable: false,
      filter: false,
      cellRenderer: () => {
        const viewTitle = escapeHtml(this._transloco.translate('View Readings'))
        const editTitle = escapeHtml(this._transloco.translate('Edit Meter Connection'))
        const deleteTitle = escapeHtml(this._transloco.translate('Delete Meter'))
        const uploadTitle = escapeHtml(this._transloco.translate('Upload Meter Readings'))
        return `<div class="flex items-center gap-1 h-full">
          <button type="button" data-action="view-readings" class="cursor-pointer border-none bg-transparent p-1" title="${viewTitle}" aria-label="${viewTitle}">
            <span class="material-icons text-primary-600 dark:text-primary-400" style="font-size:18px" aria-hidden="true">bar_chart</span>
          </button>
          <button type="button" data-action="edit" class="cursor-pointer border-none bg-transparent p-1" title="${editTitle}" aria-label="${editTitle}">
            <span class="material-icons text-cyan-600 dark:text-cyan-400" style="font-size:18px" aria-hidden="true">edit</span>
          </button>
          <button type="button" data-action="delete" class="cursor-pointer border-none bg-transparent p-1" title="${deleteTitle}" aria-label="${deleteTitle}">
            <span class="material-icons text-red-700 dark:text-red-400" style="font-size:18px" aria-hidden="true">delete</span>
          </button>
          <button type="button" data-action="add-readings" class="cursor-pointer border-none bg-transparent p-1" title="${uploadTitle}" aria-label="${uploadTitle}">
            <span class="material-icons text-primary-700 dark:text-primary-400" style="font-size:18px" aria-hidden="true">add</span>
          </button>
        </div>`
      },
    },
  ]

  defaultColDef: ColDef = {
    sortable: true,
    filter: true,
    resizable: true,
  }

  meterGridOptions = {
    rowSelection: {
      mode: 'multiRow' as const,
      checkboxes: true,
      headerCheckbox: true,
    },
  }

  // The page header's action, so an arrow function
  createMeter = () => {
    const data: CreateMeterDialogData = { orgId: this.orgId, groupId: this.groupId }
    this._dialog
      .open(CreateMeterDialogComponent, { data, width: MODAL_WIDTH.md })
      .afterClosed()
      .pipe(
        filter(Boolean),
        switchMap(() => this._refreshMeters()),
      )
      .subscribe()
  }

  get meterGridHeight(): number {
    return agGridHeight(this.meters.length, 400)
  }

  get readingGridHeight(): number {
    return agGridHeight(this.readings.length, 400)
  }

  onMeterGridReady(event: GridReadyEvent) {
    this.meterGridApi = event.api
    // Select all meters by default
    this.meterGridApi.selectAll()
  }

  onMeterSelectionChanged(_event: SelectionChangedEvent) {
    this.applyMeterFilter()
  }

  applyMeterFilter() {
    const selectedMeters = (this.meterGridApi?.getSelectedRows() as GroupMeter[]) ?? []
    const timeColumns = ['start_time', 'end_time', 'month', 'year']
    const meterLabels = selectedMeters.map((m) => this._getMeterLabel(m))

    const selectedColumns = new Set([...timeColumns, ...meterLabels])
    this.readingColumnDefs = this.allReadingColumnDefs.filter((col) => selectedColumns.has(col.field))
    this.readings = this.allReadings.filter((reading) => meterLabels.some((label) => label in reading))
  }

  ngOnInit() {
    this._organizationService.currentOrganization$
      .pipe(
        takeUntil(this._unsubscribeAll$),
        filter((org) => Boolean(org?.org_id)),
        take(1),
        tap(({ org_id }) => {
          this.orgId = org_id
        }),
        switchMap(() => this._groupsService.getMeters(this.orgId, this.groupId)),
        tap((data) => {
          this.meters = data
          this.loadingMeters = false
          this.loadReadings()
        }),
      )
      .subscribe()
  }

  loadReadings() {
    this.loadingReadings = true
    this._groupsService.getMeterUsage(this.orgId, this.groupId, this.interval).subscribe({
      next: (data) => {
        // The backend names reading columns with displayName and leaves the time columns unnamed
        const timeColumnNames: Record<string, string> = {
          end_time: this._transloco.translate('End Time'),
          month: this._transloco.translate('Month'),
          start_time: this._transloco.translate('Start Time'),
          year: this._transloco.translate('Year'),
        }
        this.allReadings = data.readings
        this.allReadingColumnDefs = data.column_defs.map((col) => ({
          headerName: timeColumnNames[col.field] ?? col.displayName ?? col.field,
          field: col.field,
          flex: 1,
          sortable: true,
          filter: true,
        }))
        this.loadingReadings = false
        this.applyMeterFilter()
      },
      error: () => {
        this.allReadings = []
        this.allReadingColumnDefs = []
        this.readings = []
        this.readingColumnDefs = []
        this.loadingReadings = false
      },
    })
  }

  changeInterval(interval: MeterInterval) {
    this.interval = interval
    this.loadReadings()
  }

  onMeterCellClicked(event: CellClickedEvent) {
    const target = event.event?.target as HTMLElement
    const action = target?.closest('[data-action]')?.getAttribute('data-action')
    if (!action) return

    const meter = event.data as GroupMeter
    switch (action) {
      case 'edit':
        this.editMeter(meter)
        break
      case 'delete':
        this.deleteMeter(meter)
        break
      case 'add-readings':
        this.addReadings(meter)
        break
      case 'navigate-property':
        if (meter.view_id) {
          void this._router.navigate(['/', this.inventoryType, meter.view_id, 'meters'])
        }
        break
      case 'navigate-connection':
        if (meter.service_group) {
          void this._router.navigate(['/', this.inventoryType, 'groups', meter.service_group, 'systems'])
        }
        break
      case 'view-readings':
        this.viewMeterReadings(meter)
        break
    }
  }

  editMeter(meter: GroupMeter) {
    const data: EditMeterDialogData = { orgId: this.orgId, groupId: this.groupId, meter }
    this._dialog
      .open(EditMeterDialogComponent, { data, width: MODAL_WIDTH.md })
      .afterClosed()
      .pipe(
        filter(Boolean),
        switchMap(() => this._refreshMeters()),
      )
      .subscribe()
  }

  deleteMeter(meter: GroupMeter) {
    const data: DeleteMeterDialogData = { orgId: this.orgId, groupId: this.groupId, meter }
    this._dialog
      .open(DeleteMeterDialogComponent, { data, width: MODAL_WIDTH.sm })
      .afterClosed()
      .pipe(
        filter(Boolean),
        switchMap(() => this._refreshMeters()),
      )
      .subscribe()
  }

  addReadings(meter: GroupMeter) {
    const data: UploadReadingsDialogData = { orgId: this.orgId, groupId: this.groupId, meter }
    this._dialog
      .open(UploadReadingsDialogComponent, { data, width: MODAL_WIDTH.md })
      .afterClosed()
      .pipe(
        filter(Boolean),
        switchMap(() => this._refreshMeters()),
      )
      .subscribe()
  }

  viewMeterReadings(meter: GroupMeter) {
    const data: MeterReadingsDialogData = { orgId: this.orgId, meter }
    this._dialog.open(MeterReadingsDialogComponent, { data, width: MODAL_WIDTH.lg })
  }

  ngOnDestroy() {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  private _getInventoryType(): string {
    return (
      [...this._route.pathFromRoot]
        .reverse()
        .map((route) => route.snapshot.paramMap.get('type'))
        .find((type): type is string => !!type) ?? 'properties'
    )
  }

  private _getMeterLabel(meter: GroupMeter): string {
    const source = meter.source ?? 'None'
    const sourceId = meter.source_id ?? 'None'
    return `${meter.type} - ${source} - ${sourceId}`
  }

  private _refreshMeters() {
    return this._groupsService.getMeters(this.orgId, this.groupId).pipe(
      tap((data) => {
        this.meters = data
        this.loadReadings()
      }),
    )
  }
}
