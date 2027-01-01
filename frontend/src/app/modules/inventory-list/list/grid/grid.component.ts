import { CommonModule } from '@angular/common'
import type { OnChanges, SimpleChanges } from '@angular/core'
import { ChangeDetectionStrategy, Component, EventEmitter, inject, Input, Output } from '@angular/core'
import { Router } from '@angular/router'
import { TranslocoService } from '@jsverse/transloco'
import { AgGridAngular } from 'ag-grid-angular'
import type {
  CellClickedEvent,
  CellKeyDownEvent,
  ColDef,
  ColumnState,
  GridApi,
  GridOptions,
  GridReadyEvent,
  ICellRendererParams,
  TooltipCallbackParams,
} from 'ag-grid-community'
import { isEqual, sortBy, sumBy, takeWhile } from 'lodash-es'
import { map } from 'rxjs'
import type { CurrentUser, Label, OrganizationUserSettings } from '@seed/api'
import { OrganizationService } from '@seed/api'
import { FootprintTooltipComponent, labelColor } from '@seed/components'
import { ConfigService } from '@seed/services'
import { escapeHtml } from '@seed/utils'
import type { AgFilter, FiltersSorts, InventoryType, Pagination, State } from '../../../inventory'
import { CellHeaderMenuComponent } from './cell-header-menu.component'
import { InventoryGridControlsComponent } from './grid-controls.component'
import { IconHeaderComponent } from './icon-header.component'
import { InventoryLabelHeaderComponent } from './label-header.component'

const SHORTCUT_COLUMN_WIDTH = 34
// Room for a two-digit count beside the icon
const NOTES_COLUMN_WIDTH = 42
const SHORTCUT_COLUMN_PADDING = { paddingLeft: '0', paddingRight: '0' }

// The shortcut columns the server sorts by (as `sorts` of the inventory request), with their headings
export const SORTABLE_SHORTCUT_COLUMNS: Record<string, string> = {
  merged_indicator: 'Merged',
  meters_exist_indicator: 'Meters',
  notes_count: 'Notes',
  groups_indicator: 'Groups',
}

// Whether the grid sorts by a shortcut column, as tax lots have no meters to sort by
export const isSortableShortcut = (field: string, type: InventoryType): boolean => {
  if (field === 'meters_exist_indicator') return type === 'properties'
  return Object.hasOwn(SORTABLE_SHORTCUT_COLUMNS, field)
}

type ShortcutAction = 'detail' | 'notes' | 'meters'

// Shortcut columns whose icon navigates somewhere (by click, or Enter/Space when the cell has keyboard focus)
const SHORTCUT_ACTIONS: Record<string, ShortcutAction> = {
  property_view_id: 'detail',
  taxlot_view_id: 'detail',
  notes_count: 'notes',
  meters_exist_indicator: 'meters',
}

type ServerFilterType = 'text' | 'number' | 'date' | 'boolean'

type ServerFilterColDef = Pick<ColDef, 'cellDataType' | 'filter' | 'filterParams'>

/*
 * Columns have the server's types, rather than ones AG Grid infers from some rows' values, which would format others
 * as that type (e.g., "Invalid Number" for "12", or times in date-only floating filters) and, until the grid has rows,
 * defer restoring filters. Number and date columns show the values the server compares, and booleans show as
 * checkboxes with true/false filter options.
 */
const SERVER_FILTERS: Record<ServerFilterType, ServerFilterColDef> = {
  text: { cellDataType: 'text', filter: 'agTextColumnFilter' },
  number: { cellDataType: false, filter: 'agNumberColumnFilter' },
  // The server compares dates by day, and date-time columns would otherwise get a time picker
  date: { cellDataType: false, filter: 'agDateColumnFilter', filterParams: { includeTime: false } },
  boolean: { cellDataType: 'boolean', filter: 'agTextColumnFilter' },
}

const toServerFilterType = (filterType?: string): ServerFilterType =>
  Object.hasOwn(SERVER_FILTERS, filterType ?? '') ? (filterType as ServerFilterType) : 'text'

/*
 * The column filter for a server filter type, falling back to text. The grid's filters only build the model sent
 * to the server, which filters each page, so the grid shows every row it receives (see `alwaysPassFilter`).
 */
export const serverFilterColDef = (filterType?: string): ServerFilterColDef => structuredClone(SERVER_FILTERS[toServerFilterType(filterType)])

// The conditions that each column filter offers, i.e., AG Grid's defaults
const FILTER_CONDITIONS: Record<ServerFilterType, string[]> = {
  text: ['contains', 'notContains', 'equals', 'notEqual', 'startsWith', 'endsWith', 'blank', 'notBlank'],
  number: ['equals', 'notEqual', 'greaterThan', 'greaterThanOrEqual', 'lessThan', 'lessThanOrEqual', 'inRange', 'blank', 'notBlank'],
  date: ['equals', 'notEqual', 'greaterThan', 'lessThan', 'inRange', 'blank', 'notBlank'],
  boolean: ['empty', 'true', 'false'],
}

/*
 * Whether a column's filter can show a filter model. AG Grid silently drops one with a condition it doesn't offer, and
 * can drop another type's, e.g., one saved before the column's data type changed.
 */
export const canShowFilter = (model: AgFilter, columnFilterType?: string): boolean => {
  const type = toServerFilterType(columnFilterType)
  const modelType = type === 'boolean' ? 'text' : type
  return (model.conditions ?? [model]).every(
    (condition) => (condition.filterType ?? model.filterType ?? 'text') === modelType && FILTER_CONDITIONS[type].includes(condition.type),
  )
}

// The columns of a footprint, which the API names with the column's id (e.g., `property_footprint_30`)
const FOOTPRINT_FIELD = /^(property|taxlot)_footprint_\d+$/

// A footprint's cell shows a picture of its shape when hovered
const footprintTooltip = (field?: string): Pick<ColDef, 'tooltip' | 'tooltipComponent'> =>
  FOOTPRINT_FIELD.test(field ?? '') ? { tooltip: true, tooltipComponent: FootprintTooltipComponent } : {}

// The API's column context: its filter type, and whether it's a derived column (see `CellHeaderMenuComponent`)
export type ApiColumnContext = { filterType?: string; derived?: boolean }

@Component({
  selector: 'seed-inventory-grid',
  templateUrl: './grid.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AgGridAngular, CommonModule, InventoryGridControlsComponent],
  host: { class: 'flex flex-col flex-auto min-h-0' },
})
export class InventoryGridComponent implements OnChanges {
  @Input() accessLevelNames: string[] = []
  @Input() columnDefs!: ColDef[]
  // Whether the page saves the columns' order (see `columnOrderChange`)
  @Input() columnsMovable = false
  @Input() currentUser: CurrentUser
  @Input() inventoryType: string
  @Input() labelMap: Record<number, Label>
  @Input() orgId: number
  @Input() orgUserId: number
  @Input() pagination!: Pagination
  @Input() rowData!: Record<string, unknown>[]
  @Input() selectedViewIds: number[]
  @Input() type: InventoryType
  @Input() userSettings: OrganizationUserSettings
  // The fields of the API's columns, in their new order
  @Output() columnOrderChange = new EventEmitter<string[]>()
  @Output() pageChange = new EventEmitter<number>()
  @Output() filterSortChange = new EventEmitter<FiltersSorts>()
  @Output() gridReady = new EventEmitter<GridApi>()
  @Output() selectionChanged = new EventEmitter<null>()
  @Output() selectAllMatching = new EventEmitter<void>()
  private _configService = inject(ConfigService)
  private _organizationService = inject(OrganizationService)
  private _router = inject(Router)
  private _transloco = inject(TranslocoService)

  agPageSize = 100
  gridApi!: GridApi
  darkMode: boolean
  // rowHeight trims ~3px off the top and bottom of the default 42px row so more records fit on screen
  gridTheme$ = this._configService.gridTheme$.pipe(map((theme) => theme.withParams({ cellHorizontalPadding: 8, rowHeight: 36 })))
  labelsExpanded = false

  readonly gridContext = {
    labelsExpanded: false,
    toggleLabels: () => {
      this.toggleLabels()
    },
  }

  theme: string

  // Columns opt in to filtering with serverFilterColDef
  defaultColDef: ColDef = {
    sortable: true,
    floatingFilter: true,
    resizable: true,
  }
  // The columns sized to the contents of the current rows, which the grid can only measure while they're in view
  private _sizedColumns = new Set<string>()

  gridOptions: GridOptions = {
    // Size columns to their contents when rows or columns load, and the rest when they first scroll into view. Columns the
    // user resizes keep their width.
    autoSizeStrategy: {
      type: 'fitCellContents',
      continuous: true,
      defaultMinWidth: 120,
      defaultMaxWidth: 400,
      shouldAutoSizeColumns: ({ api, columns }) => {
        const shown = new Set(api.getAllDisplayedVirtualColumns())
        return columns.some((column) => shown.has(column) && !this._sizedColumns.has(column.getColId()))
      },
    },
    onColumnResized: ({ columns, source }) => {
      if (source !== 'autosizeColumns') return
      for (const column of columns ?? []) this._sizedColumns.add(column.getColId())
    },
    // Once the user moves a column with Shift and an arrow key, or drops one, even where the grid doesn't report that it
    // finished moving, e.g., over the pinned columns
    onColumnMoved: ({ finished, source }) => {
      if (finished && source === 'uiColumnMoved') this.onColumnsMoved()
    },
    onDragStopped: () => {
      this.onColumnsMoved()
    },
    // Escape ends a drag, but leaves the column where it was dragged to
    onDragCancelled: ({ api }) => {
      if (!api.isDestroyed()) this.restoreColumnOrder()
    },
    // Dragging only reorders columns: it doesn't hide one dropped outside the grid, or pin one (see `lockPinned`)
    suppressDragLeaveHidesColumns: true,
    // When the pinned columns don't fit (e.g., on a phone), also unpin as many of the user's as needed, which the grid
    // doesn't since they have `lockPinned`. Like the grid, this leaves 50px for the others.
    processUnpinnedColumns: ({ api, columns, viewportWidth }) => {
      const pinned = [...api.getDisplayedLeftColumns(), ...api.getDisplayedRightColumns()].filter((column) => !columns.includes(column))
      let overflow = sumBy(pinned, (column) => column.getActualWidth()) - (viewportWidth - 50)
      const unpinned = takeWhile(
        pinned.filter((column) => !column.getColDef().lockPosition),
        (column) => {
          const isNeeded = overflow > 0
          overflow -= column.getActualWidth()
          return isNeeded
        },
      )
      return [...columns, ...unpinned]
    },
    // The server filters each page, so show every row it returns
    alwaysPassFilter: () => true,
    // As the legacy list shows the picture of a footprint, rather than after the grid's two seconds
    tooltipShowDelay: 500,
    // Always show the horizontal scrollbar so it's clear the grid scrolls right, even where the OS uses hidden overlay
    // scrollbars (see styles.scss)
    alwaysShowHorizontalScroll: true,
    rowSelection: {
      mode: 'multiRow',
      checkboxes: true,
      headerCheckbox: true,
    },
    selectionColumnDef: { pinned: 'left', lockPinned: true, lockPosition: 'left', suppressMovable: true },
    rowClassRules: {
      'even-row': (params) => params.node.rowIndex % 2 === 0,
    },
    onSelectionChanged: () => {
      this.onSelectionChanged()
    },
    onRowDataUpdated: () => {
      this._syncSelectedRows()
      this._updatingRowData = false
    },
  }

  // Raw API column defs — kept separate so getColumnDefs() doesn't clobber them by overwriting this.columnDefs
  private _apiColumnDefs: ColDef[] = []
  private _syncingSelection = false
  private _updatingRowData = false

  ngOnChanges(changes: SimpleChanges) {
    if (changes.rowData) {
      this._sizedColumns.clear()
      this._updatingRowData = true
    }
    if (changes.columnDefs) {
      this._apiColumnDefs = this.columnDefs ?? []
    }
    if (changes.rowData || changes.columnDefs || changes.accessLevelNames) {
      this.getColumnDefs()
    }
    if (changes.selectedViewIds && this.gridApi) {
      this._syncSelectedRows()
    }
  }

  onGridReady(params: GridReadyEvent) {
    this.gridApi = params.api
    this.gridReady.emit(this.gridApi)
    this._syncSelectedRows()
    this._updatingRowData = false
    this.gridApi.addEventListener('cellClicked', this.onCellClicked.bind(this) as (event: CellClickedEvent) => void)
    this.gridApi.addEventListener('cellKeyDown', this.onCellKeyDown.bind(this) as (event: CellKeyDownEvent) => void)
  }

  // Reports the order of the API's columns if it changed
  onColumnsMoved() {
    const position = new Map(this.gridApi.getAllGridColumns().map((column, i) => [column.getColId(), i]))
    const columnDefs = sortBy(this._apiColumnDefs, ({ field }) => position.get(field))
    if (isEqual(columnDefs, this._apiColumnDefs)) return

    this._apiColumnDefs = columnDefs
    this.columnOrderChange.emit(columnDefs.map(({ field }) => field))
  }

  restoreColumnOrder() {
    const apiFields = new Set(this._apiColumnDefs.map(({ field }) => field))
    const locked = this.gridApi.getAllGridColumns().map((column) => column.getColId()).filter((colId) => !apiFields.has(colId))
    this.gridApi.applyColumnState({ state: [...locked, ...apiFields].map((colId) => ({ colId })), applyOrder: true })
  }

  onCellClicked(event: CellClickedEvent) {
    if (!SHORTCUT_ACTIONS[event.colDef.field]) return

    const target = event.event.target as HTMLElement
    const action = target.getAttribute('data-action') as ShortcutAction | null
    if (!action) return
    this.navigateToShortcut(action, event.data as Record<string, unknown>)
  }

  // Keyboard equivalent of clicking a shortcut icon
  onCellKeyDown(event: CellKeyDownEvent) {
    const { key } = event.event as KeyboardEvent
    if (key !== 'Enter' && key !== ' ') return

    const action = SHORTCUT_ACTIONS[event.colDef.field]
    if (!action || !event.value) return
    event.event.preventDefault()
    this.navigateToShortcut(action, event.data as Record<string, unknown>)
  }

  navigateToShortcut(action: ShortcutAction, data: Record<string, unknown>) {
    const viewId = data.property_view_id || data.taxlot_view_id
    const urlMap: Record<ShortcutAction, unknown[]> = {
      detail: [`/${this.inventoryType}`, viewId],
      notes: [`/${this.inventoryType}`, viewId, 'notes'],
      meters: [`/${this.inventoryType}`, viewId, 'meters'],
    }

    void this._router.navigate(urlMap[action])
  }

  onSelectionChanged() {
    if (this._syncingSelection || this._updatingRowData) return
    this.selectionChanged.emit()
  }

  getColumnDefs() {
    // Locked at the left, so the columns the user pins stay to their right. Lock all of them: AG Grid moves locked columns
    // ahead of the rest, though the keyboard could still move them among themselves.
    const lockedColumns = [...this.getShortcutColumns(), ...this.getAccessLevelColumns()].map((c) => ({
      ...c,
      pinned: 'left' as const,
      lockPosition: 'left' as const,
      suppressMovable: true,
    }))
    this.columnDefs = [...lockedColumns, ...this.addHeaderMenu()]
  }

  getAccessLevelColumns(): ColDef[] {
    if (!this.accessLevelNames?.length) return []
    // Skip root level (index 0) — it's always the same for all instances
    const names = this.accessLevelNames.slice(1)
    return names.map((name) => ({
      field: name,
      headerName: name,
      hide: !this.showAccessLevelInstances,
      ...serverFilterColDef('text'),
      sortable: false,
      resizable: true,
      minWidth: 100,
    }))
  }

  // The user's setting, which the page changes
  get showAccessLevelInstances(): boolean {
    return !this.userSettings?.hideAccessLevels
  }

  showAccessLevelColumns(show: boolean) {
    this.gridApi?.setColumnsVisible((this.accessLevelNames ?? []).slice(1), show)
  }

  toggleLabels(): void {
    this.labelsExpanded = !this.labelsExpanded
    this.gridContext.labelsExpanded = this.labelsExpanded
    this.gridApi?.setColumnWidths([{ key: 'labels', newWidth: this.labelsExpanded ? 320 : SHORTCUT_COLUMN_WIDTH }])
    this.gridApi?.refreshHeader()
    this.gridApi?.refreshCells({ force: true, columns: ['labels'] })
  }

  getShortcutColumns(): ColDef[] {
    const shortcutColumns = [
      this.buildInfoCell(),
      this.buildShortcutColumn('merged_indicator', SORTABLE_SHORTCUT_COLUMNS.merged_indicator, SHORTCUT_COLUMN_WIDTH, 'merge'),
      this.buildShortcutColumn(
        'meters_exist_indicator',
        SORTABLE_SHORTCUT_COLUMNS.meters_exist_indicator,
        SHORTCUT_COLUMN_WIDTH,
        'bolt',
        'meters',
      ),
      this.buildNotesColumn(),
      this.buildGroupsColumn(),
      this.buildLabelsCell(),
    ]
    // Their renderers show their values, which need no type (AG Grid would otherwise infer one, deferring restored filters
    // until the grid has rows)
    return shortcutColumns.map((c) => ({ ...c, cellDataType: false }))
  }

  addHeaderMenu() {
    const stateColumns = this._apiColumnDefs.map((c) => ({
      ...c,
      // The API sends `filter: false` for columns it can't filter (e.g., geometry)
      ...(c.filter === false ? { cellDataType: 'text' } : serverFilterColDef((c.context as ApiColumnContext | undefined)?.filterType)),
      ...footprintTooltip(c.field),
      lockPinned: true,
      headerComponent: CellHeaderMenuComponent,
      headerComponentParams: {
        currentUser: this.currentUser,
        // The page's settings, which it can replace
        getUserSettings: () => this.userSettings,
        type: this.type,
      },
    }))
    return stateColumns
  }

  buildShortcutColumn(field: string, headerName: string, maxWidth: number, icon: string, action: string = null): ColDef {
    const heading = this._transloco.translate(headerName)
    const column: ColDef = {
      field,
      headerName: heading,
      headerTooltip: heading,
      headerComponent: IconHeaderComponent,
      headerComponentParams: { icon, tooltip: heading },
      width: maxWidth,
      maxWidth,
      // Narrower than ag-grid's minimum width, so a resize handle couldn't resize it
      resizable: false,
      cellStyle: SHORTCUT_COLUMN_PADDING,
      headerStyle: SHORTCUT_COLUMN_PADDING,
      filter: false,
      sortable: false,
      cellClass: 'overflow-hidden',
      cellRenderer: ({ value }) => this.actionRenderer({ value, icon, action, label: headerName }),
    }
    if (!isSortableShortcut(field, this.type)) return column

    // The records that have it first, then last, and then as they were
    column.sortable = true
    column.sortingOrder = ['desc', 'asc', null]
    /*
     * The saved sort (e.g., after a reload), or none: the grid keeps a column's sort when its new def has none, and
     * these columns are the same for every organization's settings
     */
    return { ...column, ...this._savedSort(field) }
  }

  // Also shows how many notes the record has
  buildNotesColumn(): ColDef {
    const [icon, action, label] = ['mode_comment', 'notes', SORTABLE_SHORTCUT_COLUMNS.notes_count]
    return {
      ...this.buildShortcutColumn('notes_count', label, NOTES_COLUMN_WIDTH, icon, action),
      cellRenderer: ({ value }: ICellRendererParams<unknown, number>) =>
        this.actionRenderer({ value, icon, action, label, details: String(value), subscript: value > 99 ? '99+' : String(value) }),
    }
  }

  // Also names the record's groups, when hovered and to screen readers
  buildGroupsColumn(): ColDef {
    const icon = 'workspaces'
    const groupNames = (data?: { group_names?: string[] }) => data?.group_names?.join(', ') ?? ''
    return {
      ...this.buildShortcutColumn('groups_indicator', SORTABLE_SHORTCUT_COLUMNS.groups_indicator, SHORTCUT_COLUMN_WIDTH, icon),
      tooltip: ({ data }: TooltipCallbackParams<{ group_names?: string[] }>) => groupNames(data),
      cellRenderer: ({ value, data }: ICellRendererParams<{ group_names?: string[] }>) =>
        this.actionRenderer({ value, icon, action: null, label: SORTABLE_SHORTCUT_COLUMNS.groups_indicator, details: groupNames(data) }),
    }
  }

  buildInfoCell() {
    const field = this.type === 'taxlots' ? 'taxlot_view_id' : 'property_view_id'
    const heading = this._transloco.translate('Info')
    return {
      field,
      headerName: heading,
      headerTooltip: heading,
      headerComponent: IconHeaderComponent,
      headerComponentParams: { icon: 'info', tooltip: heading },
      filter: false,
      sortable: false,
      width: SHORTCUT_COLUMN_WIDTH,
      maxWidth: SHORTCUT_COLUMN_WIDTH,
      resizable: false,
      cellStyle: SHORTCUT_COLUMN_PADDING,
      headerStyle: SHORTCUT_COLUMN_PADDING,
      cellRenderer: ({ value }) => this.actionRenderer({ value, icon: 'info', action: 'detail', label: 'Info' }),
    }
  }

  actionRenderer = ({
    value,
    icon,
    action,
    label,
    details,
    subscript = '',
  }: {
    value: unknown;
    icon: string;
    action: string | null;
    label: string;
    details?: string;
    subscript?: string;
  }) => {
    if (!value) return ''

    // Clickable icons are announced as buttons; indicator-only icons as images. Both carry a text alternative.
    const cursorClass = action ? 'cursor-pointer' : ''
    const role = action ? 'button' : 'img'
    const translatedLabel = this._transloco.translate(label)
    const ariaLabel = escapeHtml(details ? `${translatedLabel}: ${details}` : translatedLabel)
    // Same size and centering as IconHeaderComponent so row icons line up with their headers
    return `
      <div class="relative flex h-full items-center justify-center">
        <span class="material-icons-outlined text-base ${cursorClass}" role="${role}" aria-label="${ariaLabel}" data-action="${action}">${icon}</span>
        ${subscript && `<sub class="absolute right-px bottom-1.5 text-[10px] leading-none font-medium ${cursorClass}" aria-hidden="true" data-action="${action}">${subscript}</sub>`}
      </div>
    `
  }

  buildLabelsCell(): ColDef {
    return {
      colId: 'labels',
      field: 'labels',
      headerName: this._transloco.translate('Labels'),
      width: SHORTCUT_COLUMN_WIDTH,
      // The collapsed width must be the minimum: ag-grid ignores a resize below the minimum, which defaults to 36, so the
      // column would stay open when it is collapsed. It is also left out of auto-sizing, which would size it to its icon.
      minWidth: SHORTCUT_COLUMN_WIDTH,
      suppressAutoSize: true,
      filter: false,
      sortable: false,
      cellStyle: SHORTCUT_COLUMN_PADDING,
      headerStyle: SHORTCUT_COLUMN_PADDING,
      headerComponent: InventoryLabelHeaderComponent,
      autoHeight: true,
      valueFormatter: ({ value }: { value: number[] }) => {
        return this.getShownLabels(value)
          .map((label) => label.name)
          .join(', ')
      },
      cellRenderer: ({ value }: { value: number[] }) => {
        const labels = this.getShownLabels(value)
        if (!labels.length) {
          const container = document.createElement('div')
          container.style.minHeight = '36px'
          return container
        }
        if (this.labelsExpanded) {
          const container = document.createElement('div')
          container.style.cssText = 'display:flex;flex-wrap:wrap;gap:4px;align-items:center;align-content:center;min-height:36px;'
          for (const label of labels) {
            const colorClass = label.color === 'light blue' ? 'blue light' : label.color
            const span = document.createElement('span')
            span.className = `label compact ${colorClass} whitespace-nowrap`
            span.textContent = label.name
            container.appendChild(span)
          }
          return container
        }
        const outer = document.createElement('div')
        outer.style.cssText = 'min-height:36px;display:flex;align-items:center;'
        const inner = document.createElement('div')
        inner.style.cssText = 'display:flex;width:26px;height:14px;border-radius:3px;overflow:hidden;'
        for (const label of labels.slice(0, 4)) {
          const bg = labelColor(label.color)
          const span = document.createElement('span')
          span.style.cssText = `flex:1;min-width:0;background-color:${bg};`
          span.title = label.name
          inner.appendChild(span)
        }
        outer.appendChild(inner)
        return outer
      },
    }
  }

  /*
   * The sorts in the order they apply (e.g., as a multi-sort added them), rather than the columns' order:
   * ascending sorts formatted as 'column_id', and descending sorts as '-column_id'
   */
  getSorts() {
    // As the grid orders them, with any that have no index (e.g., restored ones) last, in the columns' order
    const order = ({ sortIndex }: ColumnState) => sortIndex ?? Number.MAX_SAFE_INTEGER
    return this.gridApi
      .getColumnState()
      .filter((col) => col.sort)
      .sort((a, b) => order(a) - order(b))
      .map((col) => `${col.sort === 'desc' ? '-' : ''}${col.colId}`)
  }

  onFilterSortChange() {
    const filters = this.gridApi.getFilterModel()
    const sorts = this.getSorts()
    this.filterSortChange.emit({ sorts, filters })
  }

  onPageChange(page: number) {
    this.pageChange.emit(page)
  }

  getShownLabels(labelIds: number[]): Label[] {
    if (!labelIds?.length) return []
    return labelIds.map((id) => this.labelMap[id]).filter((label) => label?.show_in_list)
  }

  // The user's saved sort of a shortcut column, which the settings save as the field or its negative, in their order
  private _savedSort(field: string): Pick<ColDef, 'sort' | 'sortIndex'> {
    const sorts = this.userSettings?.sorts?.[this.type] ?? []
    const sortIndex = sorts.findIndex((sort) => sort.replace(/^-/, '') === field)
    if (sortIndex === -1) return { sort: null, sortIndex: null }
    return { sort: sorts[sortIndex].startsWith('-') ? 'desc' : 'asc', sortIndex }
  }

  private _syncSelectedRows(): void {
    if (!this.gridApi) return

    const selectedViewIds = new Set(this.selectedViewIds ?? [])
    const viewIdField = this.type === 'taxlots' ? 'taxlot_view_id' : 'property_view_id'

    this._syncingSelection = true
    try {
      this.gridApi.forEachNode((node) => {
        const state = node.data as State | undefined
        const viewId = state?.[viewIdField]
        node.setSelected(selectedViewIds.has(viewId), false)
      })
    } finally {
      this._syncingSelection = false
    }
  }
}
