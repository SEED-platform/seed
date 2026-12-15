import { Injector } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import type { ColDef, GridApi } from 'ag-grid-community'
import type { Observable } from 'rxjs'
import { of, Subject } from 'rxjs'
import type { Mock, MockedObject } from 'vitest'
import type { AgentResult, FilterGroup } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import type { Profile } from 'app/modules/inventory'
import { FilterGroupSelectorComponent, FilterSortChipsComponent, InventoryGridControlsComponent } from './grid'
import { applyColumnProfile, InventoryComponent, savedFilterModel, updatePageSelection, withLoadingOverlay } from './inventory.component'

describe('InventoryComponent profile columns', () => {
  it('applies saved order and pins using unique API field IDs', () => {
    const profile: Profile = {
      id: 1,
      name: 'Test profile',
      inventory_type: 'Property',
      profile_location: 'List View Profile',
      columns: [
        {
          id: 11,
          column_name: 'address_line_1',
          display_name: 'Address',
          name: 'address_line_1',
          table_name: 'PropertyState',
          order: 2,
          pinned: false,
        },
        {
          id: 22,
          column_name: 'address_line_1',
          display_name: 'Address',
          name: 'address_line_1',
          table_name: 'TaxLotState',
          order: 1,
          pinned: true,
        },
      ],
    }
    const columnDefs: ColDef[] = [{ field: 'address_line_1_11' }, { field: 'address_line_1_22' }, { field: 'other' }]

    const result = applyColumnProfile(profile, columnDefs)

    expect(result.map((column) => [column.field, column.pinned])).toEqual([
      ['address_line_1_22', 'left'],
      ['address_line_1_11', null],
      ['other', undefined],
    ])
    expect(columnDefs[0].field).toBe('address_line_1_11')
  })

  it('keeps the API definitions unchanged when no profile is selected', () => {
    const columnDefs: ColDef[] = [{ field: 'address_line_1' }]
    expect(applyColumnProfile(null, columnDefs)).toBe(columnDefs)
  })
})

describe('InventoryComponent page selection', () => {
  it('preserves selected IDs from other pages while updating the current page', () => {
    expect(updatePageSelection([1, 2, 3, 4], [1, 2], [2])).toEqual([3, 4, 2])
  })

  it('removes only the current page IDs when all its rows are unchecked', () => {
    expect(updatePageSelection([1, 2, 3, 4], [1, 2], [])).toEqual([3, 4])
  })
})

describe('InventoryComponent saved filters', () => {
  const columnDefs: ColDef[] = [{ field: 'address_line_1_1' }, { field: 'long_lat_2', filter: false }, { field: 'city_4' }]
  const filters = {
    address_line_1_1: { filterType: 'text', type: 'contains', filter: 'Main' },
    long_lat_2: { filterType: 'text', type: 'notBlank' },
    Root: { filterType: 'text', type: 'equals', filter: 'All' },
    Building: { filterType: 'text', type: 'equals', filter: 'A' },
    removed_column_3: { filterType: 'number', type: 'equals', filter: 1 },
    // Legacy UI filters, which only the server applies
    city_4: 'Denver',
    city_4__ne: 'Boulder',
  }

  it('keeps AG Grid filters on filterable API columns and non-root access level columns', () => {
    expect(savedFilterModel({ filters, columnDefs, accessLevelNames: ['Root', 'Building'] })).toEqual({
      address_line_1_1: filters.address_line_1_1,
      Building: filters.Building,
    })
  })

  it('copies the saved filters, which AG Grid would otherwise share', () => {
    const model = savedFilterModel({ filters, columnDefs, accessLevelNames: [] }) as typeof filters
    model.address_line_1_1.filter = 'Oak'
    expect(filters.address_line_1_1.filter).toBe('Main')
  })
})

describe('InventoryComponent saved sorts', () => {
  it('sorts the next column defs in the saved order without reporting a sort change', () => {
    const columnDefs: ColDef[] = [{ field: 'address_line_1_1' }, { field: 'site_eui_2' }, { field: 'gross_floor_area_3' }]
    const gridApi = {
      applyColumnState: vi.fn().mockName('GridApi.applyColumnState'),
      onSortChanged: vi.fn().mockName('GridApi.onSortChanged'),
    }
    const component = Object.assign(Object.create(InventoryComponent.prototype) as InventoryComponent, {
      type: 'properties',
      columnDefs,
      gridApi,
      userSettings: { sorts: { properties: ['-site_eui_2', 'gross_floor_area_3', 'removed_column_4'] } },
    })

    component.setSorts()

    expect(columnDefs.map(({ sort, sortIndex }) => [sort, sortIndex])).toEqual([
      [undefined, undefined],
      ['desc', 0],
      ['asc', 1],
    ])
    expect(gridApi.applyColumnState).not.toHaveBeenCalled()
    expect(gridApi.onSortChanged).not.toHaveBeenCalled()
  })
})

describe('InventoryComponent filter and sort changes', () => {
  const filters = {
    address_line_1_1: { filterType: 'text', type: 'contains', filter: 'Main' },
    Building: { filterType: 'text', type: 'equals', filter: 'A' },
  }
  let component: InventoryComponent
  let refresh: Mock

  beforeEach(() => {
    // Without Angular, which these handlers don't use
    component = Object.assign(Object.create(InventoryComponent.prototype) as InventoryComponent, {
      type: 'properties',
      page: 3,
      accessLevelNames: ['Root', 'Building'],
      columnDefs: [{ field: 'address_line_1_1' }, { field: 'site_eui_2' }],
      refreshInventory$: new Subject<number | null>(),
      userSettings: { filters: { properties: structuredClone(filters) }, sorts: { properties: ['-site_eui_2'] } },
      requestedFilterSorts: { filters: structuredClone(filters), sorts: ['-site_eui_2'] },
    })
    refresh = vi.spyOn(component.refreshInventory$, 'next').mockReturnValue(undefined)
  })

  it('keeps the loaded inventory for the filters and sorts it has, in any order', () => {
    const reordered = structuredClone({ Building: filters.Building, address_line_1_1: filters.address_line_1_1 })
    component.onGridFilterSortChange({ filters: reordered, sorts: ['-site_eui_2'] })

    expect(refresh).not.toHaveBeenCalled()
    expect(component.page).toBe(3)
  })

  it('reloads the first page for new filters or sorts', () => {
    component.onGridFilterSortChange({ filters: {}, sorts: ['-site_eui_2'] })
    expect(refresh).toHaveBeenCalledTimes(1)
    expect(component.page).toBe(1)
    expect(component.userSettings.filters.properties).toEqual({})

    component.onGridFilterSortChange({ filters: {}, sorts: [] })
    expect(refresh).toHaveBeenCalledTimes(2)
    expect(component.userSettings.sorts.properties).toEqual([])
  })

  it('compares with the latest request, before its inventory loads', () => {
    component.onGridFilterSortChange({ filters: {}, sorts: ['-site_eui_2'] })
    // e.g., resetting the grid to the loaded filters before that reload
    component.onGridFilterSortChange({ filters: structuredClone(filters), sorts: ['-site_eui_2'] })
    component.onGridFilterSortChange({ filters: structuredClone(filters), sorts: ['-site_eui_2'] })
    expect(refresh).toHaveBeenCalledTimes(2)
  })

  it('reloads for changes the saved filters and sorts already have', () => {
    // A sort the shared saved settings already have when the grid's (asynchronous) event reports it
    component.userSettings.sorts.properties = ['site_eui_2']
    component.onGridFilterSortChange({ filters, sorts: ['site_eui_2'] })
    expect(refresh).toHaveBeenCalledTimes(1)

    // Resetting the grid, which clears the saved filters and sorts first
    component.userSettings.filters.properties = {}
    component.userSettings.sorts.properties = []
    component.onGridFilterSortChange({ filters: {}, sorts: [] })
    expect(refresh).toHaveBeenCalledTimes(2)
  })

  // The grid's own columns, unlike the API's, e.g., with the third click of the Notes heading, or removing its chip
  it('clears a saved sort of a shortcut column when the grid has none', () => {
    component.onGridFilterSortChange({ filters, sorts: ['notes_count'] })
    component.onGridFilterSortChange({ filters, sorts: [] })

    expect(refresh).toHaveBeenCalledTimes(2)
    expect(component.sorts).toEqual([])
  })

  it("keeps a tax lot's saved sort of meters, which its grid can't show", () => {
    Object.assign(component, {
      type: 'taxlots',
      userSettings: { filters: { taxlots: {} }, sorts: { taxlots: ['-meters_exist_indicator', 'notes_count'] } },
      requestedFilterSorts: { filters: {}, sorts: ['-meters_exist_indicator', 'notes_count'] },
    })
    component.onGridFilterSortChange({ filters: {}, sorts: [] })

    expect(component.sorts).toEqual(['-meters_exist_indicator'])
  })

  describe("with saved filters and sorts the grid can't show", () => {
    // On a column outside the profile, and a legacy UI filter (e.g., in its filter groups), which only the server applies
    const hiddenFilters = {
      removed_column_3: { filterType: 'number', type: 'equals', filter: 1 },
      site_eui_2__gt: '100',
    }
    const savedFilters = { ...filters, ...hiddenFilters }
    const savedSorts = ['-removed_column_3', 'site_eui_2']

    beforeEach(() => {
      Object.assign(component, {
        userSettings: { filters: { properties: structuredClone(savedFilters) }, sorts: { properties: [...savedSorts] } },
        requestedFilterSorts: structuredClone({ filters: savedFilters, sorts: savedSorts }),
      })
    })

    it('keeps them when the grid shows the saved filters and sorts it can', () => {
      component.onGridFilterSortChange({ filters, sorts: ['site_eui_2'] })

      expect(refresh).not.toHaveBeenCalled()
      expect(component.page).toBe(3)
      expect(component.userSettings).toEqual({ filters: { properties: savedFilters }, sorts: { properties: savedSorts } })
    })

    it('keeps them when a visible filter changes', () => {
      const edited = { ...filters, address_line_1_1: { ...filters.address_line_1_1, filter: 'Oak' } }
      component.onGridFilterSortChange({ filters: edited, sorts: ['site_eui_2'] })

      expect(refresh).toHaveBeenCalledTimes(1)
      expect(component.requestedFilterSorts).toEqual({ filters: { ...edited, ...hiddenFilters }, sorts: savedSorts })
      expect(component.userSettings).toEqual({ filters: { properties: { ...edited, ...hiddenFilters } }, sorts: { properties: savedSorts } })
    })

    it('keeps the hidden sorts when a visible sort is removed, while a new sort replaces them', () => {
      component.onGridFilterSortChange({ filters, sorts: [] })
      expect(component.sorts).toEqual(['-removed_column_3'])

      component.onGridFilterSortChange({ filters, sorts: ['-site_eui_2'] })
      expect(component.sorts).toEqual(['-site_eui_2'])
      expect(component.filters).toEqual(savedFilters)
      expect(refresh).toHaveBeenCalledTimes(2)
    })

    it("deletes a removed chip's", () => {
      const gridApi = {
        getFilterModel: vi.fn().mockName('GridApi.getFilterModel'),
        getColumnState: vi.fn().mockName('GridApi.getColumnState'),
      }
      gridApi.getFilterModel.mockImplementation(() => structuredClone(filters))
      gridApi.getColumnState.mockReturnValue([{ colId: 'site_eui_2', sort: 'asc' }])
      TestBed.configureTestingModule({ imports: [getTranslocoTestingModule()] })
      const chips = Object.assign(TestBed.runInInjectionContext(() => new FilterSortChipsComponent()), {
        gridApi,
        type: 'properties',
        userSettings: component.userSettings,
      })
      // As the template routes them, apart from the grid's events
      chips.savedFilterSortRemoved.subscribe((filtersSorts) => {
        component.onFilterSortChange(filtersSorts)
      })

      chips.removeFilter('removed_column_3')
      chips.removeFilter('site_eui_2__gt')
      chips.removeSort('removed_column_3')

      expect(refresh).toHaveBeenCalledTimes(3)
      expect(component.requestedFilterSorts).toStrictEqual({ filters, sorts: ['site_eui_2'] })
      expect(component.userSettings).toStrictEqual({ filters: { properties: filters }, sorts: { properties: ['site_eui_2'] } })
    })

    it('deletes them when resetting the grid', () => {
      const gridApi = {
        setFilterModel: vi.fn().mockName('GridApi.setFilterModel'),
      }
      const controls = Object.assign(Object.create(InventoryGridControlsComponent.prototype) as InventoryGridControlsComponent, {
        gridApi,
        userSettings: component.userSettings,
      })
      controls.resetFilters()
      controls.resetSorts()
      // As the grid clears its filters, and then its sorts once the reset is saved
      component.onGridFilterSortChange({ filters: {}, sorts: ['site_eui_2'] })
      component.onGridFilterSortChange({ filters: {}, sorts: [] })

      expect(refresh).toHaveBeenCalledTimes(2)
      expect(component.requestedFilterSorts).toStrictEqual({ filters: {}, sorts: [] })
      expect(component.filters).toStrictEqual({})
      expect(component.sorts).toEqual([])
    })

    it("keeps a filter group's filters the grid can't show, e.g., the legacy UI's", () => {
      const gridApi = {
        setFilterModel: vi.fn().mockName('GridApi.setFilterModel'),
      } as unknown as MockedObject<GridApi>
      component.gridApi = gridApi
      const queryDict = { address_line_1_1: { filterType: 'text', type: 'equals', filter: 'Oak' }, ...hiddenFilters }
      component.onFilterGroupApplied({ query_dict: structuredClone(queryDict) })
      // The label selections' reload, before the grid's (asynchronous) event
      component.requestedFilterSorts = structuredClone({ filters: component.filters, sorts: component.sorts })
      component.onGridFilterSortChange({ filters: { address_line_1_1: queryDict.address_line_1_1 }, sorts: ['site_eui_2'] })

      expect(gridApi.setFilterModel).toHaveBeenCalledExactlyOnceWith({ address_line_1_1: queryDict.address_line_1_1 })
      expect(refresh).not.toHaveBeenCalled()
      expect(component.filters).toEqual(queryDict)
    })

    it('keeps them when deselecting a filter group', () => {
      const gridApi = {
        getFilterModel: vi.fn().mockName('GridApi.getFilterModel'),
      } as unknown as MockedObject<GridApi>
      gridApi.getFilterModel.mockReturnValue(structuredClone(filters))
      component.gridApi = gridApi
      component.onFilterGroupApplied(null)

      expect(component.filters).toEqual(savedFilters)
    })

    it('saves them in filter groups', () => {
      const filterGroupService = {
        create: vi.fn().mockName('FilterGroupService.create'),
        update: vi.fn().mockName('FilterGroupService.update'),
      }
      filterGroupService.create.mockReturnValue(of({ id: 2, name: 'New' } as FilterGroup))
      filterGroupService.update.mockReturnValue(of({ id: 1, name: 'Saved' } as FilterGroup))
      const selector = Object.create(FilterGroupSelectorComponent.prototype) as FilterGroupSelectorComponent
      Object.assign(selector, {
        _dialog: { open: () => ({ afterClosed: () => of('New') }) },
        _filterGroupService: filterGroupService,
        _snackBar: { success: () => undefined },
        andLabels: [],
        excludeLabels: [],
        // As the template binds the page's
        filters: component.filters,
        orLabels: [],
        orgId: 1,
        selectedFilterGroup: { id: 1, name: 'Saved' },
      })

      selector.saveFilterGroup()
      selector.newFilterGroup()

      expect(filterGroupService.update).toHaveBeenCalledExactlyOnceWith(1, 1, expect.objectContaining({ query_dict: savedFilters }))
      expect(filterGroupService.create).toHaveBeenCalledExactlyOnceWith(1, expect.objectContaining({ query_dict: savedFilters }))
    })

    it("shows them on the columns a load adds, e.g., a new profile's", () => {
      const gridApi = {
        setFilterModel: vi.fn().mockName('GridApi.setFilterModel'),
      } as unknown as MockedObject<GridApi>
      const inventoryService = {
        getAgInventory: vi.fn().mockName('InventoryService.getAgInventory'),
      }
      // With the column outside the previous profile, and without address_line_1_1
      const columnDefs: ColDef[] = [{ field: 'site_eui_2' }, { field: 'removed_column_3' }]
      inventoryService.getAgInventory.mockImplementation(() => of({ results: [], column_defs: structuredClone(columnDefs) }))
      Object.assign(component, {
        _injector: TestBed.inject(Injector),
        _inventoryService: inventoryService,
        _withLoadingOverlay: withLoadingOverlay(() => undefined),
        appliedLabels: [],
        chunk: 100,
        cycle: { organization: 1 },
        cycleId: 2,
        gridApi,
        labelSelections: { andLabels: [], orLabels: [], excludeLabels: [] },
        orgId: 1,
      })
      const load = () => {
        component.loadInventory().subscribe()
        TestBed.tick()
      }

      load()
      expect(component.columnDefs.map(({ sort }) => sort)).toEqual(['asc', 'desc'])
      expect(gridApi.setFilterModel).toHaveBeenCalledExactlyOnceWith({ Building: filters.Building, removed_column_3: hiddenFilters.removed_column_3 })
      // As the grid then reports them, having dropped address_line_1_1's filter with its column
      component.onGridFilterSortChange({
        filters: gridApi.setFilterModel.mock.lastCall[0],
        sorts: ['site_eui_2', '-removed_column_3'],
      })
      expect(refresh).not.toHaveBeenCalled()
      expect(component.userSettings).toEqual({ filters: { properties: savedFilters }, sorts: { properties: savedSorts } })

      // Not on loads with the same columns, whose filters the grid keeps
      load()
      expect(gridApi.setFilterModel).toHaveBeenCalledTimes(1)

      // But on the first load, even without API columns (e.g., for the access level columns' filters)
      component.columnDefs = []
      inventoryService.getAgInventory.mockReturnValue(of({ results: [], column_defs: [] }))
      load()
      expect(gridApi.setFilterModel).toHaveBeenCalledWith({ Building: filters.Building })
    })
  })
})

describe('InventoryComponent agent result', () => {
  const filterModel = { site_eui_1: { filterType: 'number', type: 'greaterThan', filter: 100 } }
  const agentResult = (overrides: Partial<AgentResult> = {}): AgentResult => ({
    cycle_id: 2,
    count: 3,
    total: 40,
    view_ids: [4, 5, 6],
    truncated: false,
    exact: true,
    filter_model: filterModel,
    sort: [{ colId: 'site_eui_1', sort: 'desc' }],
    interpretation: [],
    ...overrides,
  })
  const previousFilters = { city_2: { filterType: 'text', type: 'contains', filter: 'Denver' } }
  let component: InventoryComponent
  let gridApi: MockedObject<GridApi>
  let refresh: Mock
  let inventoryService: { getAgInventory: Mock }

  beforeEach(() => {
    sessionStorage.clear()
    gridApi = {
      setFilterModel: vi.fn().mockName('GridApi.setFilterModel'),
      applyColumnState: vi.fn().mockName('GridApi.applyColumnState'),
      getFilterModel: vi.fn().mockName('GridApi.getFilterModel'),
    } as unknown as MockedObject<GridApi>
    gridApi.getFilterModel.mockImplementation(() => structuredClone(gridApi.setFilterModel.mock.lastCall?.[0] ?? {}))
    inventoryService = { getAgInventory: vi.fn().mockName('InventoryService.getAgInventory') }
    inventoryService.getAgInventory.mockReturnValue(of({ results: [], column_defs: [{ field: 'site_eui_1' }, { field: 'city_2' }] }))
    // Without Angular, which these handlers don't use
    component = Object.assign(Object.create(InventoryComponent.prototype) as InventoryComponent, {
      type: 'properties',
      page: 3,
      accessLevelNames: [],
      appliedLabels: [],
      chunk: 100,
      columnDefs: [{ field: 'site_eui_1' }, { field: 'city_2' }],
      currentUser: { id: 7 },
      orgUserId: 3,
      cycle: { organization: 1 },
      cycleId: 2,
      gridApi,
      labelSelections: { andLabels: [], orLabels: [], excludeLabels: [] },
      orgId: 1,
      refreshInventory$: new Subject<number | null>(),
      userSettings: { filters: { properties: structuredClone(previousFilters) }, sorts: { properties: ['city_2'] } },
      requestedFilterSorts: { filters: structuredClone(previousFilters), sorts: ['city_2'] },
      _injector: TestBed.inject(Injector),
      _inventoryService: inventoryService,
      _withLoadingOverlay: withLoadingOverlay(() => undefined),
    })
    refresh = vi.spyOn(component.refreshInventory$, 'next').mockReturnValue(undefined)
  })

  afterEach(() => {
    sessionStorage.clear()
  })

  // The list as it is when the user comes back to it, after leaving it, with the user's saved settings
  const comeBack = (fields: Record<string, unknown> = {}) => {
    const returned = Object.assign(Object.create(InventoryComponent.prototype) as InventoryComponent, {
      type: 'properties',
      orgUserId: 3,
      cycleId: 2,
      userSettings: { filters: { properties: structuredClone(previousFilters) }, sorts: { properties: ['city_2'] } },
      ...fields,
    })
    returned.restoreAgentResult()
    return returned
  }

  // The body of the latest inventory request
  const lastRequestBody = () => inventoryService.getAgInventory.mock.lastCall[1] as { include_view_ids?: number[] }
  const requestBody = () => {
    component.loadInventory().subscribe()
    TestBed.tick()
    return lastRequestBody()
  }

  describe('coming back to the list', () => {
    it("shows the result again, limited to its records when its filters alone don't find them", () => {
      component.onAgentApplied(agentResult({ exact: false }))

      const returned = comeBack()
      expect(returned.agentViewIds).toEqual([4, 5, 6])
      expect(returned.filters).toEqual(filterModel)
      expect(returned.sorts).toEqual(['-site_eui_1'])
    })

    it('shows the filters of a result that its filters find, without records to limit the inventory to', () => {
      component.onAgentApplied(agentResult({ exact: true }))

      expect(comeBack().agentViewIds).toBeNull()
      expect(comeBack().filters).toEqual(filterModel)
    })

    it('forgets the records when a result that its filters find replaces them', () => {
      component.onAgentApplied(agentResult({ exact: false }))
      component.onAgentApplied(agentResult({ exact: true }))

      expect(comeBack().agentViewIds).toBeNull()
    })

    it("shows the user's own filters once the result is cleared", () => {
      component.onAgentApplied(agentResult({ exact: false }))
      component.onAgentCleared()

      const returned = comeBack()
      expect(returned.agentViewIds).toBeNull()
      expect(returned.filters).toEqual(previousFilters)
      expect(returned.sorts).toEqual(['city_2'])
    })

    it("forgets the records, but not the result's filters, when the chip is removed", () => {
      component.onAgentApplied(agentResult({ exact: false }))
      component.onAgentViewIdsRemoved()
      TestBed.tick()

      expect(comeBack().agentViewIds).toBeNull()
      expect(comeBack().filters).toEqual(filterModel)
    })

    it('forgets the records when the cycle changes', () => {
      component.onAgentApplied(agentResult({ exact: false }))
      Object.assign(component, { cycles: [{ id: 3 }], cycleId$: new Subject<number>(), _fetchAppliedLabels: () => undefined })
      component.onCycleChange(3)

      expect(comeBack().agentViewIds).toBeNull()
      expect(comeBack({ cycleId: 3 }).agentViewIds).toBeNull()
    })

    it('limits the inventory only in the cycle of the records', () => {
      component.onAgentApplied(agentResult({ exact: false }))

      expect(comeBack({ cycleId: 3 }).agentViewIds).toBeNull()
      expect(comeBack({ cycleId: 3 }).filters).toEqual(filterModel)
    })

    it('is for the user in this organization, and not for tax lots', () => {
      component.onAgentApplied(agentResult({ exact: false }))

      expect(comeBack({ orgUserId: 4 }).filters).toEqual(previousFilters)
      expect(comeBack({ orgUserId: 4 }).agentViewIds).toBeNull()
      const taxlots = comeBack({ type: 'taxlots', userSettings: { filters: { taxlots: {} } } })
      expect(taxlots.agentViewIds).toBeNull()
      expect(taxlots.userSettings as unknown).toEqual({ filters: { taxlots: {} } })
    })

    it('keeps changes made to the filters while the result is shown, until it is cleared', () => {
      component.onAgentApplied(agentResult({ exact: false }))
      const changed = { ...filterModel, city_2: { filterType: 'text', type: 'contains', filter: 'Boulder' } }
      component.onFilterSortChange({ filters: changed, sorts: ['-site_eui_1'] })

      expect(comeBack().filters).toEqual(changed)
      expect(comeBack().agentViewIds).toEqual([4, 5, 6])

      component.onAgentCleared()
      expect(comeBack().filters).toEqual(previousFilters)
    })

    describe('when the list loads', () => {
      const load = (cycleId: number) => {
        const returned = Object.assign(Object.create(InventoryComponent.prototype) as InventoryComponent, {
          type: 'properties',
          orgId: 1,
          labelMap: {},
        })
        // The saved settings, which never have the result's filters
        const user = { id: 7, org_user_id: 3, settings: { cycleId, filters: { properties: previousFilters }, profile: { list: {} } } }
        returned.setDependencies([[], user, [{ id: 2 }, { id: 3 }], [], []] as never)
        return returned
      }

      it('shows the result, limited to its records, in the cycle it shows', () => {
        component.onAgentApplied(agentResult({ exact: false }))

        expect(load(2).agentViewIds).toEqual([4, 5, 6])
        expect(load(2).filters).toEqual(filterModel)
      })

      it('shows its filters, without its records, in another cycle', () => {
        component.onAgentApplied(agentResult({ exact: false }))

        expect(load(3).agentViewIds).toBeNull()
        expect(load(3).filters).toEqual(filterModel)
      })
    })

    it('keeps nothing before the user in the organization is known', () => {
      Object.assign(component, { orgUserId: undefined })
      component.onAgentApplied(agentResult({ exact: false }))

      expect(component.agentViewIds).toEqual([4, 5, 6])
      expect(comeBack().agentViewIds).toBeNull()
      expect(comeBack().filters).toEqual(previousFilters)
    })
  })

  describe('limiting the inventory to its records', () => {
    it("doesn't limit the inventory without a result", () => {
      expect(Object.hasOwn(requestBody(), 'include_view_ids')).toBe(false)
    })

    it('limits the inventory to the records of a result', () => {
      component.agentViewIds = [4, 5]
      expect(requestBody().include_view_ids).toEqual([4, 5])
    })

    it('limits the inventory to the records that the labels also include', () => {
      component.agentViewIds = [4, 5, 6]
      component.labelSelections = { andLabels: [9], orLabels: [], excludeLabels: [] }
      component.appliedLabels = [{ id: 9, is_applied: [5, 6, 7] }] as never
      expect(requestBody().include_view_ids).toEqual([5, 6])
    })

    it('limits the inventory to no records when none are in the result, or in the labels too', () => {
      component.agentViewIds = []
      expect(requestBody().include_view_ids).toEqual([0])

      component.agentViewIds = [4]
      component.labelSelections = { andLabels: [9], orLabels: [], excludeLabels: [] }
      component.appliedLabels = [{ id: 9, is_applied: [7] }] as never
      expect(requestBody().include_view_ids).toEqual([0])
    })

    it('stops limiting the inventory when the cycle changes', () => {
      component.agentViewIds = [4, 5]
      Object.assign(component, { cycles: [{ id: 3 }], cycleId$: new Subject<number>(), orgId: null })
      component.onCycleChange(3)

      expect(component.agentViewIds).toBeNull()
    })

    it('stops limiting the inventory when the chip is removed', () => {
      component.agentViewIds = [4, 5]
      component.onAgentViewIdsRemoved()
      TestBed.tick()

      expect(component.agentViewIds).toBeNull()
      expect(component.page).toBe(1)
      expect(Object.hasOwn(lastRequestBody(), 'include_view_ids')).toBe(false)
    })
  })

  describe('applying a result', () => {
    it('shows its filters and sorts on the grid, and loads the first page once', () => {
      component.onAgentApplied(agentResult())

      expect(gridApi.setFilterModel).toHaveBeenCalledExactlyOnceWith(filterModel)
      expect(gridApi.applyColumnState).toHaveBeenCalledExactlyOnceWith({
        state: [{ colId: 'site_eui_1', sort: 'desc', sortIndex: 0 }],
        defaultState: { sort: null },
      })
      expect(component.filters).toEqual(filterModel)
      expect(component.sorts).toEqual(['-site_eui_1'])
      expect(component.page).toBe(1)
      expect(component.agentViewIds).toBeNull()
      expect(refresh).toHaveBeenCalledTimes(1)

      // As the grid then reports them
      component.onGridFilterSortChange({ filters: structuredClone(filterModel), sorts: ['-site_eui_1'] })
      component.onGridFilterSortChange({ filters: structuredClone(filterModel), sorts: ['-site_eui_1'] })
      expect(refresh).toHaveBeenCalledTimes(1)
    })

    it('limits the inventory to its records when its filters do not find them', () => {
      component.onAgentApplied(agentResult({ exact: false }))

      expect(component.agentViewIds).toEqual([4, 5, 6])
      expect(refresh).toHaveBeenCalledTimes(1)
    })

    it('shows the records of a search, which has no filters, by limiting the inventory to them', () => {
      component.onAgentApplied(
        agentResult({
          exact: false,
          filter_model: {},
          sort: null,
          interpretation: [{ kind: 'search', text: 'Mentions of “boiler”' }],
          evidence: [{ view_id: 4, name: '100 Main St', items: [{ kind: 'element', text: 'Boiler' }] }],
        }),
      )

      expect(gridApi.setFilterModel).toHaveBeenCalledExactlyOnceWith({})
      expect(component.filters).toEqual({})
      expect(component.agentViewIds).toEqual([4, 5, 6])
      expect(component.sorts).toEqual(['city_2'])
      expect(refresh).toHaveBeenCalledTimes(1)
    })

    it('keeps the sorts when the result has none', () => {
      component.onAgentApplied(agentResult({ sort: null }))

      expect(component.sorts).toEqual(['city_2'])
    })

    it('returns the grid to what it showed before the first result when cleared', () => {
      component.onAgentApplied(agentResult({ exact: false }))
      component.onAgentApplied(agentResult({ filter_model: {}, sort: [{ colId: 'city_2', sort: 'asc' }] }))
      refresh.mockClear()
      gridApi.setFilterModel.mockClear()

      component.onAgentCleared()

      expect(gridApi.setFilterModel).toHaveBeenCalledExactlyOnceWith(previousFilters)
      expect(component.filters).toEqual(previousFilters)
      expect(component.sorts).toEqual(['city_2'])
      expect(component.agentViewIds).toBeNull()
      expect(refresh).toHaveBeenCalledTimes(1)
    })

    it('leaves the grid alone when cleared without a result applied', () => {
      component.onAgentCleared()

      expect(gridApi.setFilterModel).not.toHaveBeenCalled()
      expect(refresh).not.toHaveBeenCalled()
    })
  })
})

describe('withLoadingOverlay', () => {
  let setGridOption: Mock
  let withOverlay: <T>(load$: Observable<T>) => Observable<T>

  beforeEach(() => {
    setGridOption = vi.fn().mockName('setGridOption')
    withOverlay = withLoadingOverlay(() => ({ setGridOption, isDestroyed: () => false }) as unknown as GridApi)
  })

  const loading = () => vi.mocked(setGridOption).mock.lastCall as [string, boolean]

  it('shows until every overlapping load ends', () => {
    const first = new Subject<null>()
    const second = new Subject<null>()
    withOverlay(first).subscribe()
    withOverlay(second).subscribe({ error: () => undefined })
    expect(loading()).toEqual(['loading', true])

    first.complete()
    expect(loading()).toEqual(['loading', true])
    second.error(new Error('Bad Request'))
    expect(loading()).toEqual(['loading', false])
  })

  it('hides when a newer load replaces the only pending one', () => {
    withOverlay(new Subject<null>()).subscribe().unsubscribe()
    expect(loading()).toEqual(['loading', false])
  })

  it('waits for the grid', () => {
    const grid: { api?: GridApi } = {}
    const load$ = new Subject<null>()
    withLoadingOverlay(() => grid.api)(load$).subscribe()
    grid.api = { setGridOption, isDestroyed: () => false } as unknown as GridApi
    load$.complete()
    expect(loading()).toEqual(['loading', false])
  })

  it('leaves a destroyed grid alone', () => {
    const load$ = new Subject<null>()
    withLoadingOverlay(() => ({ setGridOption, isDestroyed: () => true }) as unknown as GridApi)(load$).subscribe()
    load$.complete()
    expect(setGridOption).not.toHaveBeenCalled()
  })
})
