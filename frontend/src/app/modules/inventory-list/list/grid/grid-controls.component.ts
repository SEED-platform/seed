import type { OnChanges, OnDestroy, OnInit, SimpleChanges } from '@angular/core'
import { ChangeDetectionStrategy, ChangeDetectorRef, Component, EventEmitter, inject, Input, Output } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import type { Column, GridApi } from 'ag-grid-community'
import { take, tap } from 'rxjs'
import type { CurrentUser, OrganizationUserSettings } from '@seed/api'
import { OrganizationService } from '@seed/api'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import type { Pagination } from '../../../inventory/inventory.types'

type PageDirection = 'first' | 'previous' | 'next' | 'last'
type ScrollDirection = 'left' | 'right'

// Grid events after which the columns hidden off either side may have changed
const SCROLL_STATE_EVENTS = ['bodyScroll', 'displayedColumnsChanged', 'columnResized', 'gridSizeChanged', 'firstDataRendered'] as const

@Component({
  selector: 'seed-inventory-grid-controls',
  templateUrl: './grid-controls.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, TranslocoDirective],
})
export class InventoryGridControlsComponent implements OnChanges, OnDestroy, OnInit {
  @Input() currentUser!: CurrentUser
  @Input() gridApi: GridApi
  @Input() pagination!: Pagination
  @Input() pageRowCount = 0
  @Input() selectedViewIds: number[]
  @Input() userSettings: OrganizationUserSettings
  @Output() columnsReset = new EventEmitter<void>()
  @Output() pageChange = new EventEmitter<number>()
  @Output() selectAllMatching = new EventEmitter<void>()
  private _changeDetectorRef = inject(ChangeDetectorRef)
  private _configService = inject(ConfigService)
  private _organizationService = inject(OrganizationService)
  canScrollLeft = false
  canScrollRight = false
  scheme: 'dark' | 'light'

  get hasMorePages(): boolean {
    return !!this.pagination && this.pagination.total > this.pageRowCount
  }

  // Every row on this page is checked, but there are more matching records on other pages
  get canSelectAllMatching(): boolean {
    return this.hasMorePages && this.pageRowCount > 0 && this.selectedViewIds.length === this.pageRowCount
  }

  get allMatchingSelected(): boolean {
    return this.hasMorePages && this.selectedViewIds.length === this.pagination.total
  }

  get hasHiddenColumns(): boolean {
    return this.canScrollLeft || this.canScrollRight
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (!changes.gridApi) return
    const previousApi = changes.gridApi.previousValue as GridApi | undefined
    this._removeScrollListeners(previousApi)
    if (this.gridApi) {
      for (const event of SCROLL_STATE_EVENTS) {
        this.gridApi.addEventListener(event, this._updateScrollState)
      }
      this._updateScrollState()
    }
  }

  ngOnDestroy(): void {
    this._removeScrollListeners(this.gridApi)
  }

  ngOnInit(): void {
    this._configService.scheme$.subscribe((scheme) => {
      this.scheme = scheme
    })
  }

  isPageButtonDisabled(direction: PageDirection): boolean {
    const { page, num_pages } = this.pagination
    const atStart = direction === 'first' || direction === 'previous'
    return atStart ? page <= 1 : page >= num_pages
  }

  onPageChange = (direction: PageDirection) => {
    const { page, num_pages } = this.pagination
    const pageLookup = { first: 1, previous: page - 1, next: page + 1, last: num_pages }

    const newPage = pageLookup[direction]
    if (newPage < 1 || newPage > num_pages) return

    this.pageChange.emit(newPage)
  }

  /*
   * Page the grid sideways by about one screen of columns: right brings the first column cut off on the right to the
   * left edge, left brings the last column cut off on the left to the right edge.
   */
  scrollColumns(direction: ScrollDirection) {
    const { left, right } = this.gridApi.getHorizontalPixelRange()
    const columns = this._centerColumns()
    const target
      = direction === 'right'
        ? columns.find((column) => column.getLeft() + column.getActualWidth() > right + 1)
        : columns.findLast((column) => column.getLeft() < left - 1)
    if (target) {
      this.gridApi.ensureColumnVisible(target, direction === 'right' ? 'start' : 'end')
    }
  }

  clearSelection() {
    this.gridApi.deselectAll()
  }

  resetGrid() {
    this.resetPins()
    this.resetFilters()
    this.resetSorts()
    this.updateOrgUser()
  }

  resetFilters() {
    this.gridApi.setFilterModel(null)
    this.userSettings.filters = { ...this.userSettings.filters, properties: {}, taxlots: {} }
  }

  resetSorts() {
    this.userSettings.sorts = { ...this.userSettings.sorts, properties: [], taxlots: [] }
  }

  resetPins() {
    this.userSettings.pins = { ...this.userSettings.pins, properties: { left: [], right: [] }, taxlots: { left: [], right: [] } }
  }

  updateOrgUser() {
    const { org_id, org_user_id } = this.currentUser
    this._organizationService
      .updateOrganizationUser(org_user_id, org_id, this.userSettings)
      .pipe(
        take(1),
        tap(() => {
          // Keeps the order, which is the profile's even after the user moves columns
          const state = this.gridApi.getColumnState().map(({ colId }) => ({ colId, sort: null }))
          this.gridApi.resetColumnState()
          // Including sorts restored on column defs, which resetColumnState keeps
          this.gridApi.applyColumnState({ state, applyOrder: true })
          this.columnsReset.emit()
          this.gridApi.refreshClientSideRowModel()
          this.gridApi.refreshCells({ force: true })
          this.gridApi.onSortChanged()
          this.gridApi.autoSizeAllColumns()
        }),
      )
      .subscribe()
  }

  // Scrollable (unpinned) columns, in display order
  private _centerColumns(): Column[] {
    return (this.gridApi.getAllDisplayedColumns() ?? []).filter((column) => !column.getPinned())
  }

  private _removeScrollListeners(api: GridApi | undefined) {
    if (!api || api.isDestroyed()) return
    for (const event of SCROLL_STATE_EVENTS) {
      api.removeEventListener(event, this._updateScrollState)
    }
  }

  // Grid events fire outside Angular's change detection, so mark the view when the button states change
  private _updateScrollState = () => {
    if (!this.gridApi || this.gridApi.isDestroyed()) return
    const { left, right } = this.gridApi.getHorizontalPixelRange()
    const lastColumn = this._centerColumns().at(-1)
    const totalWidth = lastColumn ? lastColumn.getLeft() + lastColumn.getActualWidth() : 0
    const canScrollLeft = left > 1
    const canScrollRight = right < totalWidth - 1
    if (canScrollLeft === this.canScrollLeft && canScrollRight === this.canScrollRight) return
    this.canScrollLeft = canScrollLeft
    this.canScrollRight = canScrollRight
    this._changeDetectorRef.markForCheck()
  }
}
