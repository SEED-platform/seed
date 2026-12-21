import { CommonModule } from '@angular/common'
import type { OnChanges, OnDestroy, SimpleChanges } from '@angular/core'
import { ChangeDetectionStrategy, Component, EventEmitter, inject, Input, Output } from '@angular/core'
import { MatDialog } from '@angular/material/dialog'
import { Router } from '@angular/router'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { AgGridAngular } from 'ag-grid-angular'
import type { ColDef, FirstDataRenderedEvent, GridApi, GridReadyEvent, RowClassParams, RowStyle } from 'ag-grid-community'
import { AllCommunityModule, ModuleRegistry } from 'ag-grid-community'
import { finalize, map, Subject, tap } from 'rxjs'
import type { Column, CurrentUser, OrganizationUserSettings } from '@seed/api'
import { InventoryService } from '@seed/api'
import { FootprintTooltipComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { DIFFERENCE_CELL_STYLE, escapeHtml, naturalSort, valuesDiffer } from '@seed/utils'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import type {
  InventoryType,
  Profile,
  ProfileColumn,
  State,
  ValueGetterParamsData,
  ViewResponse,
} from 'app/modules/inventory/inventory.types'
import { EditStateModalComponent } from '../modal/edit-state.component'

ModuleRegistry.registerModules([AllCommunityModule])

type CellRendererParams = { value: string; data: { derived_column: number; is_extra_data: boolean; changed: boolean } }

// The footprint columns of a property and of a tax lot
const FOOTPRINT_COLUMNS = new Set(['property_footprint', 'taxlot_footprint'])

// The cells of a footprint's row show a picture of its shape when hovered, named for the row's field; no other cell has a tooltip
const footprintTooltip: Pick<ColDef<{ field: string; footprint: boolean }, string>, 'tooltip' | 'tooltipComponentSelector'> = {
  tooltip: ({ data, value }) => (data?.footprint ? value : undefined),
  tooltipComponentSelector: ({ data }) =>
    data?.footprint ? { component: FootprintTooltipComponent, params: { label: data.field } } : undefined,
}

@Component({
  selector: 'seed-inventory-detail-history',
  templateUrl: './history-grid.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AgGridAngular, CommonModule, MaterialImports, TranslocoDirective],
})
export class HistoryGridComponent implements OnChanges, OnDestroy {
  @Input() columns: Column[]
  @Input() currentUser: CurrentUser
  @Input() currentProfile: Profile
  @Input() matchingColumns: string[]
  @Input() orgId: number
  @Input() profiles: Profile[]
  @Input() type: InventoryType
  @Input() view: ViewResponse
  @Input() viewId: number
  @Output() refreshView = new EventEmitter<null>()
  private _configService = inject(ConfigService)
  private _dialog = inject(MatDialog)
  private _inventoryService = inject(InventoryService)
  private _router = inject(Router)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private readonly _unsubscribeAll$ = new Subject<void>()
  columnDefs: ColDef[]
  derivedColumnIds: Set<number>
  extraDataColumnNames: Set<string>
  gridApi: GridApi
  gridColumns: (Column | ProfileColumn)[]
  gridTheme$ = this._configService.gridTheme$.pipe(map((t) => t.withParams({ oddRowBackgroundColor: 'rgba(0,0,0,0.04)' })))
  loading = false
  orgUserId: number
  rowData: Record<string, unknown>[]
  userSettings: OrganizationUserSettings

  defaultProfile = {
    detail: { taxlots: null, properties: null },
    list: { taxlots: null, properties: null },
  }

  defaultColDef = {
    sortable: false,
    filter: false,
    resizable: true,
    suppressMovable: true,
    minWidth: 100,
  }

  getHistory() {
    this.setGridColumns()
    this.setColumnDefs()
    this.setRowData()
  }

  /*
   * 1. find current profile
   * 2. if no profile, set to null
   * 3. set columns to current profile columns or all canonical columns
   */
  setGridColumns() {
    if (this.currentProfile?.columns) {
      this.gridColumns = this.currentProfile.columns
    } else {
      this.gridColumns = this.columns.filter((c) => !c.is_extra_data)
    }
    this.derivedColumnIds = new Set(this.columns.filter((c) => c.derived_column).map((c) => c.id))
    this.extraDataColumnNames = new Set(this.columns.filter((c) => c.is_extra_data).map((c) => c.column_name))
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (changes.view || changes.currentProfile) {
      this.getHistory()
    }
  }

  onGridReady(params: GridReadyEvent) {
    this.gridApi = params.api
  }

  onFirstDataRendered(params: FirstDataRenderedEvent) {
    params.api.sizeColumnsToFit()
  }

  get gridHeight() {
    if (!this.rowData) return
    return Math.min(this.rowData?.length * 70, 500)
  }

  setColumnDefs() {
    this.columnDefs = [
      { field: 'field', headerName: this._transloco.translate('Field'), pinned: true, cellRenderer: this.fieldRenderer },
      // The values' types vary by row, so don't let AG Grid infer one (e.g., 'Invalid Number' for text)
      { field: 'state', headerName: this._transloco.translate('Main'), cellDataType: false, ...footprintTooltip },
      { field: 'derived_column', hide: true },
      { field: 'is_extra_data', hide: true },
    ]

    for (const { filename } of this.view.history) {
      // field names with periods require formatting, otherwise treated as a path
      this.columnDefs.push({
        field: filename,
        headerName: filename,
        cellDataType: false,
        valueGetter: (params: ValueGetterParamsData) => params.data[filename],
        ...footprintTooltip,
      })
    }
  }

  /*
   * Highlight rows whose value differs between the main record and the merged/imported records, as the old UI did.
   * Color alone isn't enough for screen readers, so the Field cell also gets visually hidden text.
   */
  getRowStyle = (params: RowClassParams<{ changed: boolean }>): RowStyle | undefined => {
    return params.data?.changed ? DIFFERENCE_CELL_STYLE : undefined
  }

  fieldRenderer = (params: CellRendererParams) => {
    const value = escapeHtml(params.value)
    const { derived_column, is_extra_data, changed } = params.data
    const changedText = changed
      ? ` <span class="sr-only">(${escapeHtml(this._transloco.translate('Values differ between records'))})</span>`
      : ''
    if (!derived_column && !is_extra_data) return `${value}${changedText}`

    // add icon to extra data and derived columns
    const iconName = derived_column ? 'link' : is_extra_data ? 'emergency' : null
    const textSize = derived_column ? 'text-sm' : 'text-xs'
    return `${value} <span class="material-icons ml-1 mb-2 text-secondary ${textSize}" aria-hidden="true">${iconName}</span>${changedText}`
  }

  /*
   * A profile's columns in its order, as the old UI showed them, or all canonical columns alphabetically when there's
   * no profile. Copies, rather than sorting the profile's own columns in place
   */
  sortedGridColumns(): (Column | ProfileColumn)[] {
    if (this.currentProfile?.columns) {
      return [...(this.gridColumns as ProfileColumn[])].sort((a, b) => a.order - b.order)
    }
    return [...this.gridColumns].sort((a, b) => naturalSort(a.display_name, b.display_name))
  }

  setRowData() {
    // Transposed data. Each row is a column name (address line 1, address line 2, etc.)
    this.rowData = []
    for (const { id, column_name, display_name } of this.sortedGridColumns()) {
      const isExtraData = this.extraDataColumnNames.has(column_name)
      const isDerived = this.derivedColumnIds.has(id)
      const getValue = (state: State) => {
        if (isExtraData) return state.extra_data?.[column_name]
        if (isDerived) return state.derived_data?.[column_name]
        return state[column_name]
      }
      let value = getValue(this.view.state)
      const footprint = !isExtraData && !isDerived && FOOTPRINT_COLUMNS.has(column_name)
      const row = { field: display_name, state: value, is_extra_data: isExtraData, derived_column: isDerived, changed: false, footprint }
      const values = [value]
      for (const item of this.view.history) {
        value = getValue(item.state)
        row[item.filename] = value
        values.push(value)
      }
      row.changed = valuesDiffer(values)
      this.rowData.push(row)
    }
  }

  editMain() {
    const dialogRef = this._dialog.open(EditStateModalComponent, {
      autoFocus: false,
      disableClose: true,
      width: '50rem',
      maxHeight: '75vh',
      data: {
        columns: this.sortedGridColumns(),
        orgId: this.orgId,
        view: this.view,
        matchingColumns: this.matchingColumns,
        extraDataColumnNames: this.extraDataColumnNames,
      },
      panelClass: 'seed-dialog-panel',
    })

    dialogRef
      .afterClosed()
      .pipe(
        tap((updatedFields: Record<string, unknown>) => {
          if (this.updatedFieldsEmpty(updatedFields)) {
            this._snackBar.info(this._transloco.translate('No changes detected'))
          } else if (updatedFields) {
            this.saveItem(updatedFields)
          }
        }),
      )
      .subscribe()
  }

  updatedFieldsEmpty(updatedFields) {
    return JSON.stringify(updatedFields) === JSON.stringify({ extra_data: {} })
  }

  /*
   * save the user's changes to the Property/TaxLot State object.
   */
  saveItem(updatedFields: Record<string, unknown>) {
    // const updatedFields = this.checkStateDifference(this.view.state, this.viewCopy.state)
    this.loading = true
    this._inventoryService
      .updateInventory(this.orgId, this.viewId, this.type, updatedFields)
      .pipe(
        tap((response) => {
          if (response.view_id !== this.viewId) {
            void this._router.navigateByUrl(`${this.type}/${response.view_id}`)
          } else {
            this.refreshView.emit()
          }
        }),
        finalize(() => {
          this.loading = false
        }),
      )
      .subscribe()
  }

  checkExtraDataDifference(
    extraData: Record<string, unknown>,
    extraDataCopy: Record<string, unknown>,
    updatedFields: Record<string, unknown>,
  ) {
    for (const field in extraData) {
      if (extraData[field] !== extraDataCopy[field]) {
        updatedFields[field] = extraData[field]
      }
    }
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
