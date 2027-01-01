import 'app/ag-grid-modules'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideRouter } from '@angular/router'
import type { ColDef, DragCancelledEvent, DragStoppedEvent, FilterModel } from 'ag-grid-community'
import { themeQuartz } from 'ag-grid-community'
import { of } from 'rxjs'
import type { CurrentUser } from '@seed/api'
import { OrganizationService } from '@seed/api'
import { FootprintTooltipComponent } from '@seed/components'
import { ConfigService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import type { AgFilter, FiltersSorts, Pagination } from 'app/modules/inventory/inventory.types'
import { canShowFilter, InventoryGridComponent, serverFilterColDef } from './grid.component'

describe('serverFilterColDef', () => {
  it('maps each server filter type to its filter', () => {
    expect(serverFilterColDef('text')).toEqual({ cellDataType: 'text', filter: 'agTextColumnFilter' })
    expect(serverFilterColDef('boolean')).toEqual({ cellDataType: 'boolean', filter: 'agTextColumnFilter' })
    expect(serverFilterColDef('number')).toEqual({ cellDataType: false, filter: 'agNumberColumnFilter' })
    expect(serverFilterColDef('date')).toEqual({ cellDataType: false, filter: 'agDateColumnFilter', filterParams: { includeTime: false } })
  })

  it('falls back to a text filter for a missing or unknown filter type', () => {
    for (const filterType of [undefined, '', 'set', 'toString']) {
      expect(serverFilterColDef(filterType)).toEqual(serverFilterColDef('text'))
    }
  })

  it('returns new filter params for each column', () => {
    const { filterParams } = serverFilterColDef('date') as { filterParams: Record<string, unknown> }
    filterParams.includeTime = true
    expect(serverFilterColDef('date').filterParams).toEqual({ includeTime: false })
  })
})

describe('InventoryGridComponent server-side filtering', () => {
  const apiColumnDefs: ColDef[] = [
    { field: 'address_line_1_1', headerName: 'Address Line 1', context: { filterType: 'text' } },
    { field: 'gross_floor_area_2', headerName: 'Gross Floor Area', context: { filterType: 'number' } },
    { field: 'year_ending_3', headerName: 'Year Ending', context: { filterType: 'date' } },
    { field: 'long_lat_4', headerName: 'Longitude Latitude', filter: false },
    { field: 'has_solar_5', headerName: 'Has Solar', context: { filterType: 'boolean' } },
  ]
  // Date-time strings, which AG Grid would otherwise give a time picker, and a number stored as text
  const rowData = [
    { property_view_id: 1, address_line_1_1: '1 Main St', gross_floor_area_2: 1000, year_ending_3: '2020-12-31T10:00:00', Building: 'A' },
    {
      property_view_id: 2,
      address_line_1_1: '2 Oak Ave',
      gross_floor_area_2: '2,500',
      year_ending_3: '2021-12-31T10:00:00',
      Building: 'B',
    },
    { property_view_id: 3, address_line_1_1: '3 Elm Rd', gross_floor_area_2: 4000, year_ending_3: '2022-12-31T10:00:00', Building: 'B' },
  ]
  // Each filter excludes every row, if the grid filtered them itself
  const excludingFilters: FilterModel = {
    address_line_1_1: { filterType: 'text', type: 'contains', filter: 'nowhere' },
    gross_floor_area_2: { filterType: 'number', type: 'greaterThan', filter: 1e9 },
    year_ending_3: { filterType: 'date', type: 'equals', dateFrom: '1900-01-01 00:00:00', dateTo: null },
    Building: { filterType: 'text', type: 'equals', filter: 'nowhere' },
  }
  const pagination: Pagination = { start: 1, end: 3, total: 3, page: 1, num_pages: 1, has_next: false, has_previous: false }

  let fixture: ComponentFixture<InventoryGridComponent>
  let component: InventoryGridComponent

  const floatingFilterInput = (colId: string, selector = 'input') => {
    return (fixture.nativeElement as HTMLElement).querySelector<HTMLInputElement>(`.ag-floating-filter[col-id="${colId}"] ${selector}`)
  }

  const typeInto = async (input: HTMLInputElement, value: string) => {
    input.value = value
    input.dispatchEvent(new Event('input', { bubbles: true }))
    // Waits for the floating filter's debounce
    await fixture.whenStable()
  }

  const createGrid = async (rows: Record<string, unknown>[]) => {
    await TestBed.configureTestingModule({
      imports: [InventoryGridComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        provideRouter([]),
        { provide: ConfigService, useValue: { gridTheme$: of(themeQuartz), scheme$: of('light') } },
        { provide: OrganizationService, useValue: { updateOrganizationUser: () => of({}) } },
      ],
    }).compileComponents()

    fixture = TestBed.createComponent(InventoryGridComponent)
    component = fixture.componentInstance
    // jsdom has no layout, so make the grid wide enough to size its columns and render every floating filter
    const style = document.createElement('style')
    style.textContent = '.inventory-grid, .inventory-grid .ag-root, .inventory-grid .ag-grid-viewport { width: 2500px }'
    ;(fixture.nativeElement as HTMLElement).append(style)
    const inputs = {
      accessLevelNames: ['Root', 'Building'],
      columnDefs: apiColumnDefs,
      currentUser: { org_id: 1, org_user_id: 2, settings: {} } as CurrentUser,
      inventoryType: 'properties',
      labelMap: {},
      pagination,
      rowData: rows,
      selectedViewIds: [],
      type: 'properties',
      userSettings: {},
    }
    for (const [name, value] of Object.entries(inputs)) {
      fixture.componentRef.setInput(name, value)
    }
    fixture.detectChanges()
    await fixture.whenStable()
  }

  beforeEach(async () => {
    await createGrid(rowData)
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('only offers the filters the server supports', () => {
    expect(component.columnDefs.some(({ filter }) => filter === true)).toBe(false)

    const columns = component.gridApi.getColumns()
    expect(columns.some((column) => column.getColDef().filter === true)).toBe(false)
    expect(columns.filter((column) => column.isFilterAllowed()).map((column) => column.getColId())).toEqual([
      'Building',
      'address_line_1_1',
      'gross_floor_area_2',
      'year_ending_3',
      'has_solar_5',
    ])
  })

  it('shows the access level columns unless the user hid them', () => {
    const accessLevelColumn = () => component.gridApi.getColumn('Building')
    expect(accessLevelColumn().isVisible()).toBe(true)
    expect(component.getAccessLevelColumns().map(({ hide }) => hide)).toEqual([false])

    component.userSettings = { hideAccessLevels: true }
    expect(component.getAccessLevelColumns().map(({ hide }) => hide)).toEqual([true])

    component.showAccessLevelColumns(false)
    expect(accessLevelColumn().isVisible()).toBe(false)
    component.showAccessLevelColumns(true)
    expect(accessLevelColumn().isVisible()).toBe(true)
  })

  it("keeps the user's pins on new column defs, and resets them to the profile's", async () => {
    const pinnedOf = (colId: string) => component.gridApi.getColumn(colId).getPinned()
    // As the page moves the profile's pins of the columns that the user pinned
    const columnDefs = apiColumnDefs.map((colDef, i) => (i < 2 ? { ...colDef, initialPinned: i === 0 ? ('left' as const) : null } : colDef))
    component.gridApi.setColumnsPinned(['address_line_1_1', 'gross_floor_area_2'], 'right')
    fixture.componentRef.setInput('columnDefs', columnDefs)
    fixture.detectChanges()
    await fixture.whenStable()
    expect([pinnedOf('address_line_1_1'), pinnedOf('gross_floor_area_2')]).toEqual(['right', 'right'])

    component.gridApi.resetColumnState()
    expect([pinnedOf('address_line_1_1'), pinnedOf('gross_floor_area_2')]).toEqual(['left', null])
  })

  it('keeps the access level columns hidden when new rows arrive', async () => {
    fixture.componentRef.setInput('userSettings', { hideAccessLevels: true })
    component.showAccessLevelColumns(false)
    expect(component.gridApi.getColumn('Building').isVisible()).toBe(false)

    fixture.componentRef.setInput(
      'rowData',
      rowData.map((row) => ({ ...row })),
    )
    fixture.detectChanges()
    await fixture.whenStable()

    expect(component.gridApi.getColumn('Building').isVisible()).toBe(false)
  })

  describe('resetting the grid', () => {
    const resetGrid = async () => {
      // For the controls to get the grid's API
      fixture.detectChanges()
      ;(fixture.nativeElement as HTMLElement).querySelector<HTMLButtonElement>('button[aria-label="Reset Grid"]').click()
      fixture.detectChanges()
      await fixture.whenStable()
    }

    it.each([
      { loaded: 'shown', hidden: false },
      { loaded: 'hidden', hidden: true },
    ])('keeps the choice to show or hide the access levels since they were loaded $loaded', async ({ hidden }) => {
      const userSettings = { hideAccessLevels: hidden }
      fixture.componentRef.setInput('userSettings', userSettings)
      fixture.componentRef.setInput('columnDefs', [...apiColumnDefs])
      fixture.detectChanges()

      userSettings.hideAccessLevels = !hidden
      component.showAccessLevelColumns(hidden)
      await resetGrid()

      expect(component.gridApi.getColumn('Building').isVisible()).toBe(hidden)
    })

    it("clears the user's pins and sorts, but not the pins of the profile or of the grid's own columns", async () => {
      const pinnedColumns = () => component.gridApi.getDisplayedLeftColumns().map((column) => column.getColId())
      const [address, ...others] = apiColumnDefs
      fixture.componentRef.setInput('columnDefs', [{ ...address, pinned: 'left' }, ...others])
      fixture.detectChanges()
      const pinned = pinnedColumns()
      expect(pinned).toEqual(expect.arrayContaining(['property_view_id', 'labels', 'Building', 'address_line_1_1']))

      component.gridApi.setColumnsPinned(['gross_floor_area_2'], 'left')
      component.gridApi.applyColumnState({ state: [{ colId: 'year_ending_3', sort: 'asc' }] })
      await resetGrid()

      expect(pinnedColumns()).toEqual(pinned)
      expect(component.getSorts()).toEqual([])
    })
  })

  it('keeps every row the server returned, including after new rows arrive', async () => {
    component.gridApi.setFilterModel(excludingFilters)
    await fixture.whenStable()

    expect(component.gridApi.isColumnFilterPresent()).toBe(true)
    expect(component.gridApi.getFilterModel()).toEqual(excludingFilters)
    expect(component.gridApi.getDisplayedRowCount()).toBe(rowData.length)

    // A new page rebuilds the column defs
    fixture.componentRef.setInput(
      'rowData',
      rowData.map((row) => ({ ...row })),
    )
    fixture.detectChanges()
    await fixture.whenStable()

    expect(component.gridApi.getFilterModel()).toEqual(excludingFilters)
    expect(component.gridApi.getDisplayedRowCount()).toBe(rowData.length)
  })

  it('builds the server filter model from each floating filter', async () => {
    let emitted: FiltersSorts
    component.filterSortChange.subscribe((filtersSorts) => (emitted = filtersSorts))

    await typeInto(floatingFilterInput('address_line_1_1'), 'nowhere')
    await typeInto(floatingFilterInput('Building'), 'nowhere')
    await typeInto(floatingFilterInput('gross_floor_area_2', 'input[type="number"]'), '1000000000')
    const dateInput = floatingFilterInput('year_ending_3', '.ag-date-floating-filter-wrapper input')
    expect(dateInput.type).toBe('date')
    await typeInto(dateInput, '1900-01-01')

    const expected = {
      address_line_1_1: { filterType: 'text', type: 'contains', filter: 'nowhere' },
      Building: { filterType: 'text', type: 'contains', filter: 'nowhere' },
      gross_floor_area_2: { filterType: 'number', type: 'equals', filter: 1e9 },
      year_ending_3: { filterType: 'date', type: 'equals', dateFrom: '1900-01-01', dateTo: null },
    }
    expect(component.gridApi.getFilterModel()).toEqual(expected)
    expect(emitted.filters).toEqual(expected)
    expect(component.gridApi.getDisplayedRowCount()).toBe(rowData.length)
  })

  it('shows a saved date filter in its date-only floating filter', async () => {
    component.gridApi.setFilterModel({ year_ending_3: excludingFilters.year_ending_3 as object })
    await fixture.whenStable()

    expect(floatingFilterInput('year_ending_3', '.ag-date-floating-filter-wrapper input').value).toBe('1900-01-01')
  })

  // Whether AG Grid keeps a filter, rather than silently dropping it, decides if the page leaves it to the server
  it('can show exactly the conditions that AG Grid keeps', () => {
    const values = {
      text: { filter: '1' },
      number: { filter: 1, filterTo: 2 },
      date: { dateFrom: '2020-12-31', dateTo: '2021-12-31' },
    }
    const conditions = [
      ...['contains', 'notContains', 'equals', 'notEqual', 'startsWith', 'endsWith', 'blank', 'notBlank'],
      ...['greaterThan', 'greaterThanOrEqual', 'lessThan', 'lessThanOrEqual', 'inRange', 'empty', 'true', 'false'],
    ]
    const columns = { address_line_1_1: 'text', gross_floor_area_2: 'number', year_ending_3: 'date', has_solar_5: 'boolean' } as const

    for (const [colId, type] of Object.entries(columns)) {
      const filterType = type === 'boolean' ? 'text' : type
      for (const condition of conditions) {
        const model = { filterType, type: condition, ...values[filterType] } as AgFilter
        component.gridApi.setFilterModel({ [colId]: structuredClone(model) })
        const kept = Object.hasOwn(component.gridApi.getFilterModel(), colId)
        expect([type, condition, canShowFilter(model, type)]).toEqual([type, condition, kept])
      }
    }
  })

  it('shows the values the server filters on', () => {
    const values: unknown[] = []
    component.gridApi.forEachNode((rowNode) => {
      values.push(component.gridApi.getCellValue({ rowNode, colKey: 'gross_floor_area_2', useFormatter: true }))
    })
    expect(values).toEqual(['1000', '2,500', '4000'])
  })

  it("names a record's groups in the tooltip and to screen readers", async () => {
    TestBed.resetTestingModule()
    await createGrid([
      { ...rowData[0], groups_indicator: true, group_names: ['Campus', 'R&D "East"'] },
      { ...rowData[1], groups_indicator: false, group_names: [] },
    ])
    const { tooltip } = component.gridApi.getColumnDef('groups_indicator')
    const tooltips: unknown[] = []
    component.gridApi.forEachNode(({ data }) => {
      tooltips.push((tooltip as (params: { data: unknown }) => unknown)({ data }))
    })
    expect(tooltips).toEqual(['Campus, R&D "East"', ''])

    const icons = (fixture.nativeElement as HTMLElement).querySelectorAll('.ag-row [col-id="groups_indicator"] [role="img"]')
    expect([...icons].map((icon) => icon.getAttribute('aria-label'))).toEqual(['Groups: Campus, R&D "East"'])
  })

  it('restores filters before it has rows', async () => {
    // e.g., saved filters that the cycle's inventory doesn't match
    TestBed.resetTestingModule()
    await createGrid([])
    component.gridApi.setFilterModel(excludingFilters)
    await fixture.whenStable()

    expect(component.gridApi.getFilterModel()).toEqual(excludingFilters)
  })

  it('sizes columns to their contents once rows load, and keeps the width of one that the user resizes', async () => {
    const width = (colId: string) => component.gridApi.getColumn(colId).getActualWidth()
    // jsdom has no layout, so give the form that ag-grid measures cloned cells in a width
    const contentWidth = vi.spyOn(HTMLFormElement.prototype, 'offsetWidth', 'get').mockReturnValue(300)
    TestBed.resetTestingModule()
    await createGrid(rowData)
    await vi.waitFor(() => {
      expect(width('address_line_1_1')).toBeGreaterThanOrEqual(300)
    })

    component.gridApi.setColumnWidths([{ key: 'address_line_1_1', newWidth: 150 }], true, 'uiColumnResized')
    contentWidth.mockReturnValue(350)
    fixture.componentRef.setInput('rowData', [...rowData])
    fixture.detectChanges()
    await vi.waitFor(() => {
      expect(width('gross_floor_area_2')).toBeGreaterThanOrEqual(350)
    })
    expect(width('address_line_1_1')).toBe(150)
  })

  it('keeps the shortcut and access level columns in place, ahead of any column the user moves', () => {
    const locked = [
      'ag-Grid-SelectionColumn',
      'property_view_id',
      'merged_indicator',
      'meters_exist_indicator',
      'notes_count',
      'groups_indicator',
      'labels',
      'Building',
    ]
    const { gridApi } = component
    const order = () => gridApi.getAllGridColumns().map((column) => column.getColId())
    const initialOrder = order()
    expect(initialOrder.slice(0, locked.length)).toEqual(locked)

    // Moved elsewhere
    gridApi.moveColumns(['Building'], initialOrder.length - 1)
    gridApi.moveColumns(['labels'], initialOrder.length - 1)
    expect(order()).toEqual(initialOrder)

    // Another pinned column moved before or among them
    gridApi.setColumnsPinned(['year_ending_3'], 'left')
    gridApi.moveColumns(['year_ending_3'], 1)
    gridApi.moveColumns(['year_ending_3'], locked.length - 1)
    expect(order()).toEqual(initialOrder)

    // The other columns still move
    gridApi.moveColumns(['year_ending_3'], locked.length)
    expect(order().slice(0, locked.length + 1)).toEqual([...locked, 'year_ending_3'])
  })

  describe('moving columns', () => {
    let orders: string[][]
    const order = () => component.gridApi.getAllGridColumns().map((column) => column.getColId())
    const apiOrder = () => order().filter((colId) => apiColumnDefs.some(({ field }) => field === colId))
    const move = async (colId: string, key: 'ArrowLeft' | 'ArrowRight') => {
      const header = (fixture.nativeElement as HTMLElement).querySelector<HTMLElement>(`.ag-header-cell[col-id="${colId}"]`)
      // jsdom has no layout, so place it in its section (pinned or not), where ag-grid moves it from
      const column = component.gridApi.getColumn(colId)
      const left = column.getLeft()
      header.getBoundingClientRect = () => new DOMRect(left, 0, column.getActualWidth(), 40)
      header.focus()
      header.dispatchEvent(new KeyboardEvent('keydown', { key, shiftKey: true, bubbles: true }))
      // ag-grid reports moves asynchronously
      await fixture.whenStable()
      await new Promise((resolve) => setTimeout(resolve))
    }

    beforeEach(() => {
      orders = []
      component.columnOrderChange.subscribe((fields) => orders.push(fields))
      fixture.componentRef.setInput('columnsMovable', true)
      fixture.detectChanges()
    })

    it("reports the new order of the API's columns", async () => {
      await move('gross_floor_area_2', 'ArrowLeft')

      const moved = ['gross_floor_area_2', 'address_line_1_1', 'year_ending_3', 'long_lat_4', 'has_solar_5']
      expect(orders).toEqual([moved])
      expect(apiOrder()).toEqual(moved)
    })

    it("doesn't move the shortcut and access level columns", async () => {
      const initialOrder = order()
      await move('property_view_id', 'ArrowLeft')
      await move('notes_count', 'ArrowRight')
      await move('Building', 'ArrowLeft')

      expect(order()).toEqual(initialOrder)
      expect(orders).toEqual([])
    })

    it('reports a drop once, wherever it ends, and puts a canceled drag back', () => {
      const initialOrder = apiOrder()
      // As the grid moves a column while it's dragged
      const dragToFront = (colId: string) => {
        component.gridApi.moveColumns([colId], order().indexOf(apiOrder()[0]))
        expect(apiOrder()[0]).toBe(colId)
        expect(orders).toEqual([])
      }
      dragToFront('has_solar_5')
      component.gridOptions.onDragCancelled({ api: component.gridApi } as DragCancelledEvent)
      expect(apiOrder()).toEqual(initialOrder)

      dragToFront('has_solar_5')
      component.gridOptions.onDragStopped({} as DragStoppedEvent)
      component.gridOptions.onDragStopped({} as DragStoppedEvent)
      expect(orders).toEqual([['has_solar_5', ...initialOrder.slice(0, -1)]])
    })

    it("doesn't move any when the page can't save their order", async () => {
      fixture.componentRef.setInput('columnsMovable', false)
      fixture.detectChanges()
      const initialOrder = order()
      await move('gross_floor_area_2', 'ArrowLeft')

      expect(order()).toEqual(initialOrder)
      expect(orders).toEqual([])
    })

    it('keeps the new order when access levels load, or the grid is reset', async () => {
      await move('gross_floor_area_2', 'ArrowLeft')
      const moved = apiOrder()

      fixture.componentRef.setInput('accessLevelNames', ['Root', 'Building', 'Floor'])
      fixture.detectChanges()
      await fixture.whenStable()
      expect(apiOrder()).toEqual(moved)

      component.gridApi.applyColumnState({ state: [{ colId: 'year_ending_3', sort: 'asc' }] })
      ;(fixture.nativeElement as HTMLElement).querySelector<HTMLButtonElement>('button[aria-label="Reset Grid"]').click()
      fixture.detectChanges()
      await fixture.whenStable()
      expect(apiOrder()).toEqual(moved)
      expect(component.getSorts()).toEqual([])
    })
  })

  it('shows how many notes a record has', async () => {
    TestBed.resetTestingModule()
    await createGrid([3, 99, 100, 0].map((notes_count, i) => ({ property_view_id: i + 1, notes_count })))

    const cells = [...(fixture.nativeElement as HTMLElement).querySelectorAll('.ag-row [col-id="notes_count"]')]
    expect(cells.map((cell) => cell.querySelector('sub')?.textContent)).toEqual(['3', '99', '99+', undefined])
    expect(cells.map((cell) => cell.querySelector('[role="button"]')?.getAttribute('aria-label'))).toEqual([
      'Notes: 3',
      'Notes: 99',
      'Notes: 100',
      undefined,
    ])
  })

  it('shows new access levels that load after the rows', async () => {
    fixture.componentRef.setInput('accessLevelNames', ['Root', 'Region', 'Site'])
    fixture.detectChanges()
    await fixture.whenStable()

    expect(component.gridApi.getColumn('Building')).toBeNull()
    expect(component.gridApi.getColumn('Region')).not.toBeNull()
    expect(component.gridApi.getColumn('Site')).not.toBeNull()
  })

  describe('sorting by a shortcut column', () => {
    const headerIcon = (colId: string) => {
      return (fixture.nativeElement as HTMLElement).querySelector<HTMLElement>(`.ag-header-cell[col-id="${colId}"] seed-icon-header`)
    }
    const stateOf = (colId: string) => component.gridApi.getColumnState().find((state) => state.colId === colId)
    const sortOf = (colId: string) => stateOf(colId)?.sort ?? null
    const sortIconOf = (colId: string) => headerIcon(colId).querySelector('mat-icon')?.getAttribute('data-mat-icon-name') ?? null
    const pressEnter = async (colId: string, { shiftKey = false } = {}) => {
      component.gridApi.setFocusedHeader(colId)
      const header = (fixture.nativeElement as HTMLElement).querySelector<HTMLElement>(`.ag-header-cell[col-id="${colId}"]`)
      header.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', shiftKey, bubbles: true }))
      await fixture.whenStable()
    }
    const clickHeader = async (colId: string) => {
      headerIcon(colId).click()
      fixture.detectChanges()
      await fixture.whenStable()
    }
    const newRows = async () => {
      fixture.componentRef.setInput(
        'rowData',
        rowData.map((row) => ({ ...row })),
      )
      fixture.detectChanges()
      await fixture.whenStable()
    }
    // As the inventory page saves the grid's sorts before it loads the next page
    const saveSorts = () => {
      const userSettings = { sorts: { properties: [] as string[] } }
      fixture.componentRef.setInput('userSettings', userSettings)
      component.filterSortChange.subscribe(({ sorts }) => (userSettings.sorts.properties = sorts))
    }

    it('shows the records that have it first, then last, then as they were', async () => {
      const emitted: string[][] = []
      component.filterSortChange.subscribe(({ sorts }) => emitted.push(sorts))

      await clickHeader('notes_count')
      expect([sortOf('notes_count'), emitted.at(-1)]).toEqual(['desc', ['-notes_count']])
      await clickHeader('notes_count')
      expect([sortOf('notes_count'), emitted.at(-1)]).toEqual(['asc', ['notes_count']])
      await clickHeader('notes_count')
      expect([sortOf('notes_count'), emitted.at(-1)]).toEqual([null, []])
    })

    it('has each of the merged, meters, notes, and groups columns sort, with the arrow of the other headings', async () => {
      for (const colId of ['merged_indicator', 'meters_exist_indicator', 'notes_count', 'groups_indicator']) {
        await clickHeader(colId)
        expect(sortOf(colId), colId).toBe('desc')
        expect(sortIconOf(colId), colId).toBe('arrow-down')
      }
      await clickHeader('groups_indicator')
      expect(sortIconOf('groups_indicator')).toBe('arrow-up')
    })

    it('sorts with Enter on the focused heading', async () => {
      await pressEnter('meters_exist_indicator')

      expect(sortOf('meters_exist_indicator')).toBe('desc')
    })

    it("reports a multi-sort in the order it was added, rather than the columns' order", async () => {
      let emitted: string[]
      component.filterSortChange.subscribe(({ sorts }) => (emitted = sorts))
      component.gridApi.applyColumnState({ state: [{ colId: 'gross_floor_area_2', sort: 'asc' }] })
      // Shift+Enter adds a sort, and the shortcut columns are pinned before the others
      await pressEnter('notes_count', { shiftKey: true })

      expect(emitted).toEqual(['gross_floor_area_2', '-notes_count'])
    })

    it("replaces another column's sort", async () => {
      component.gridApi.applyColumnState({ state: [{ colId: 'address_line_1_1', sort: 'asc' }] })
      await clickHeader('merged_indicator')

      expect(sortOf('address_line_1_1')).toBeNull()
      expect(sortOf('merged_indicator')).toBe('desc')
    })

    it('keeps the saved sort when a new page arrives, and shows it again in the saved order', async () => {
      saveSorts()
      await clickHeader('groups_indicator')
      await newRows()
      expect(sortOf('groups_indicator')).toBe('desc')

      // e.g., after a reload
      TestBed.resetTestingModule()
      await createGrid(rowData)
      fixture.componentRef.setInput('userSettings', { sorts: { properties: ['-gross_floor_area_2', 'notes_count'] } })
      await newRows()
      expect(stateOf('notes_count')).toEqual(expect.objectContaining({ sort: 'asc', sortIndex: 1 }))
    })

    it("clears a sort that the saved settings don't have, e.g., another organization's", async () => {
      await clickHeader('notes_count')
      fixture.componentRef.setInput('userSettings', { sorts: { properties: [] } })
      await newRows()

      expect(sortOf('notes_count')).toBeNull()
      expect(sortIconOf('notes_count')).toBeNull()
    })

    it('leaves the other columns of shortcuts unsorted, and tax lots without meters to sort by', async () => {
      expect(component.gridApi.getColumn('property_view_id').isSortable()).toBe(false)
      expect(component.gridApi.getColumn('labels').isSortable()).toBe(false)

      fixture.componentRef.setInput('type', 'taxlots')
      await newRows()
      expect(component.gridApi.getColumn('meters_exist_indicator').isSortable()).toBe(false)
      expect(component.gridApi.getColumn('notes_count').isSortable()).toBe(true)
    })
  })

  describe('Labels column', () => {
    const width = (colId: string) => component.gridApi.getColumn(colId).getActualWidth()

    it('starts as narrow as the other shortcut columns', () => {
      expect(width('labels')).toBe(width('merged_indicator'))
    })

    it('opens wide and shrinks back to its collapsed width', () => {
      const collapsed = width('labels')

      component.toggleLabels()
      expect(width('labels')).toBeGreaterThan(collapsed)

      component.toggleLabels()
      expect(width('labels')).toBe(collapsed)
    })

    it('shrinks back after being resized by hand', () => {
      const collapsed = width('labels')
      component.gridApi.setColumnWidths([{ key: 'labels', newWidth: 150 }])

      component.toggleLabels()
      component.toggleLabels()

      expect(width('labels')).toBe(collapsed)
    })

    it('is left out of auto-sizing', async () => {
      const collapsed = width('labels')
      // jsdom has no layout, so give the form that ag-grid measures cloned cells in a width
      vi.spyOn(HTMLFormElement.prototype, 'offsetWidth', 'get').mockReturnValue(300)

      component.gridApi.autoSizeAllColumns()
      await fixture.whenStable()

      expect(width('address_line_1_1')).toBeGreaterThan(300)
      expect(width('labels')).toBe(collapsed)
    })
  })

  describe('footprint columns', () => {
    const footprints: ColDef[] = [
      { field: 'property_footprint_6', headerName: 'Property Footprint', filter: false },
      { field: 'taxlot_footprint_7', headerName: 'Tax Lot Footprint', filter: false },
    ]

    it('show the picture of the footprint as a tooltip, and no other API column has a tooltip', async () => {
      fixture.componentRef.setInput('columnDefs', [...apiColumnDefs, ...footprints])
      fixture.detectChanges()
      await fixture.whenStable()

      const tooltips = component.columnDefs.filter(({ field, tooltip }) => tooltip && field !== 'groups_indicator')
      expect(tooltips.map(({ field }) => field)).toEqual(['property_footprint_6', 'taxlot_footprint_7'])
      expect(tooltips.every(({ tooltipComponent }) => tooltipComponent === FootprintTooltipComponent)).toBe(true)
    })

    it('leave alone a column whose name only resembles that of a footprint column', async () => {
      const lookalikes: ColDef[] = [{ field: 'property_footprint_notes_8' }, { field: 'my_property_footprint_9' }, { field: 'property_footprint' }]
      fixture.componentRef.setInput('columnDefs', [...apiColumnDefs, ...lookalikes])
      fixture.detectChanges()
      await fixture.whenStable()

      expect(component.columnDefs.some(({ field, tooltip }) => tooltip && field !== 'groups_indicator')).toBe(false)
    })

    it('show it after half a second, as the legacy list does', () => {
      expect(component.gridOptions.tooltipShowDelay).toBe(500)
    })
  })
})
