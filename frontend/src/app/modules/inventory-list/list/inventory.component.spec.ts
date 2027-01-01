import { HttpClient } from '@angular/common/http'
import { Injector } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { ActivatedRoute } from '@angular/router'
import type { ColDef, GridApi } from 'ag-grid-community'
import type { Observable } from 'rxjs'
import { BehaviorSubject, EMPTY, map, NEVER, of, Subject, throwError } from 'rxjs'
import type { Mock, MockedObject } from 'vitest'
import type { AgentResult, CurrentUser, Cycle, FilterGroup, Label, OrganizationUserResponse, OrganizationUserSettings } from '@seed/api'
import { ColumnService, CycleService, forgetAgentSession, GroupsService, InventoryService, LabelService, rememberAgentResult, UserService, withoutAgentResult } from '@seed/api'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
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

  it("leaves out filters that a column's filter can't show, e.g., saved before its data type changed", () => {
    const typedColumnDefs: ColDef[] = ['text', 'number', 'date', 'boolean'].map((filterType) => ({ field: filterType, context: { filterType } }))
    const contains = { filterType: 'text', type: 'contains', filter: '10' }
    const above = { filterType: 'number', type: 'greaterThan', filter: 10 }
    const shown = (saved: Record<string, unknown>) =>
      Object.keys(savedFilterModel({ filters: saved, columnDefs: typedColumnDefs, accessLevelNames: ['Root', 'Building'] }))

    expect(shown({ number: contains, date: contains, boolean: contains, text: above, Building: above })).toEqual([])
    expect(shown({ number: above, text: contains, boolean: { filterType: 'text', type: 'true' }, Building: contains })).toEqual([
      'number',
      'text',
      'boolean',
      'Building',
    ])
    // AG Grid would drop both conditions for either one
    expect(shown({ number: { filterType: 'number', operator: 'OR', conditions: [above, contains] } })).toEqual([])
    expect(shown({ number: { filterType: 'number', operator: 'OR', conditions: [above, above] } })).toEqual(['number'])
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

describe('InventoryComponent saved pins', () => {
  it("shows them on the load's columns, and keeps the profile's pins for resetting the grid", () => {
    const applyColumnState = vi.fn().mockName('GridApi.applyColumnState')
    const component: InventoryComponent = Object.assign(Object.create(InventoryComponent.prototype) as InventoryComponent, {
      _injector: TestBed.inject(Injector),
      type: 'properties',
      columnDefs: [
        { field: 'address_line_1_1', pinned: 'left' },
        { field: 'site_eui_2', pinned: null },
        { field: 'city_4', pinned: 'left' },
      ],
      gridApi: { applyColumnState },
      userSettings: { pins: { properties: { left: ['site_eui_2'], right: ['city_4'] } } },
    })

    component.setPins()
    expect(component.columnDefs).toStrictEqual([
      { field: 'address_line_1_1', pinned: 'left' },
      { field: 'site_eui_2', initialPinned: null },
      { field: 'city_4', initialPinned: 'left' },
    ])
    // The grid doesn't have this load's columns yet
    expect(applyColumnState).not.toHaveBeenCalled()

    TestBed.tick()
    expect(applyColumnState).toHaveBeenCalledExactlyOnceWith({
      state: [
        { colId: 'site_eui_2', pinned: 'left' },
        { colId: 'city_4', pinned: 'right' },
      ],
    })
  })
})

describe('InventoryComponent access levels', () => {
  let component: InventoryComponent
  let showAccessLevelColumns: Mock
  // Each save's organization user, organization, and choice, and its response
  let saves: { ids: number[]; hide: boolean; response$: Subject<OrganizationUserResponse> }[]

  const respond = (save: number) => {
    saves[save].response$.next({} as OrganizationUserResponse)
    saves[save].response$.complete()
  }

  beforeEach(() => {
    showAccessLevelColumns = vi.fn().mockName('InventoryGridComponent.showAccessLevelColumns')
    saves = []
    const settings: OrganizationUserSettings = {}
    // Without Angular, which these handlers don't use
    component = Object.assign(Object.create(InventoryComponent.prototype) as InventoryComponent, {
      accessLevelNames: ['Root', 'Campus', 'Building'],
      currentUser: { org_id: 1, org_user_id: 9, settings },
      gridComponent: { showAccessLevelColumns },
      orgId: 1,
      userSettings: settings,
      _accessLevelsToggled$: new Subject<CurrentUser>(),
      _organizationService: {
        updateOrganizationUser: (orgUserId: number, orgId: number, { hideAccessLevels: hide }: OrganizationUserSettings) => {
          const response$ = new Subject<OrganizationUserResponse>()
          saves.push({ ids: [orgUserId, orgId], hide, response$ })
          return response$
        },
      },
      _unsubscribeAll$: new Subject<void>(),
    })
    component.saveToggledAccessLevels()
  })

  it('shows the levels below the root as columns, until the user hides them', () => {
    expect(component.accessLevelColumnNames).toEqual(['Campus', 'Building'])
    expect(component.accessLevelsShown).toBe(true)
  })

  it('hides them, and saves that', () => {
    component.onToggleAccessLevelInstances()

    expect(component.accessLevelsShown).toBe(false)
    expect(showAccessLevelColumns).toHaveBeenCalledExactlyOnceWith(false)
    expect(saves.map(({ ids, hide }) => ({ ids, hide }))).toEqual([{ ids: [9, 1], hide: true }])
  })

  it('shows them again', () => {
    component.userSettings.hideAccessLevels = true

    component.onToggleAccessLevelInstances()

    expect(component.accessLevelsShown).toBe(true)
    expect(showAccessLevelColumns).toHaveBeenCalledExactlyOnceWith(true)
    expect(saves.map(({ hide }) => hide)).toEqual([false])
  })

  it('saves quick choices one at a time, so that the last one is saved last, even after leaving the page', () => {
    component.onToggleAccessLevelInstances()
    component.onToggleAccessLevelInstances()
    component.ngOnDestroy()
    expect(saves.map(({ hide }) => hide)).toEqual([true])

    respond(0)
    expect(saves.map(({ hide }) => hide)).toEqual([true, false])
  })

  it("waits for the organization's settings", () => {
    // After switching, until the new organization's load
    component.orgId = 2
    component.onToggleAccessLevelInstances()
    component.currentUser = undefined
    component.onToggleAccessLevelInstances()

    expect(showAccessLevelColumns).not.toHaveBeenCalled()
    expect(saves).toEqual([])
  })

  it('still saves the next choice after a failed save', () => {
    component.onToggleAccessLevelInstances()
    saves[0].response$.error(new Error('Bad Gateway'))
    component.onToggleAccessLevelInstances()

    expect(saves.map(({ hide }) => hide)).toEqual([true, false])
  })

  it('has no access level columns for an organization with only a root level', () => {
    component.accessLevelNames = ['Root']
    expect(component.accessLevelColumnNames).toEqual([])
  })
})

describe('InventoryComponent saved settings', () => {
  let component: InventoryComponent
  let currentUser$: BehaviorSubject<CurrentUser>
  let currentOrganizationId$: BehaviorSubject<number>
  // The inventory requests, which wait for each test to load them
  let loads: { params: URLSearchParams; data: Record<string, unknown>; load: () => void }[]
  let loadedFilters: unknown
  let applyColumnState: Mock
  // The saves' bodies, and responses as the server sends them once told to
  let saves: { url: string; settings: OrganizationUserSettings; respond: () => void; fail: () => void }[]

  const cyclesOf = (orgId: number) => [orgId * 10, orgId * 10 + 1].map((id) => ({ id, organization: orgId }) as Cycle)
  const profilesOf = (orgId: number) =>
    ['Alpha', 'Zeta'].map((name, i) => ({ id: orgId * 1000 + i, name, inventory_type: 0, columns: [] }) as unknown as Profile)
  const userOf = (orgId: number, settings: OrganizationUserSettings) =>
    ({
      id: 1,
      org_id: orgId,
      org_user_id: orgId * 100,
      settings: {
        cycleId: orgId * 10,
        filters: { properties: {}, taxlots: {} },
        profile: { list: { properties: orgId * 1000 + 1, taxlots: null } },
        sorts: { properties: [], taxlots: [] },
        ...settings,
      },
    }) as CurrentUser
  // As the organization selector does
  const startSwitchTo = (user: CurrentUser) => {
    currentUser$.next(user)
    currentOrganizationId$.next(user.org_id)
  }
  const switchTo = (user: CurrentUser) => {
    startSwitchTo(user)
    loads.at(-1).load()
    TestBed.tick()
  }

  beforeEach(() => {
    saves = []
    loads = []
    loadedFilters = undefined
    applyColumnState = vi.fn().mockName('GridApi.applyColumnState')
    currentUser$ = new BehaviorSubject(userOf(1, {}))
    currentOrganizationId$ = new BehaviorSubject(1)
    const put = (url: string, { settings }: { settings: OrganizationUserSettings }) => {
      const response$ = new Subject<OrganizationUserResponse>()
      const body = structuredClone(settings)
      const respond = () => {
        response$.next({ data: { settings: structuredClone(body) } } as OrganizationUserResponse)
        response$.complete()
      }
      const fail = () => {
        response$.error(new Error('Bad Gateway'))
      }
      saves.push({ url, settings: body, respond, fail })
      return response$
    }
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: ActivatedRoute, useValue: { snapshot: { paramMap: new Map([['type', 'properties']]) } } },
        { provide: ColumnService, useValue: { propertyColumns$: of([]) } },
        {
          provide: CycleService,
          useValue: { cycles$: currentOrganizationId$.pipe(map((orgId) => cyclesOf(orgId))), getCycles: () => undefined },
        },
        { provide: ErrorService, useValue: { handleError: (error: Error) => throwError(() => error) } },
        { provide: GroupsService, useValue: {} },
        { provide: HttpClient, useValue: { get: () => NEVER, put } },
        {
          provide: InventoryService,
          useValue: {
            getAgInventory: (query: string, data: Record<string, unknown>) => {
              const response$ = new Subject<unknown>()
              const params = new URLSearchParams(query)
              // Columns are the organization's own, unlike its access levels
              const column_defs = [{ field: `city_${params.get('organization_id')}` }]
              loads.push({
                params,
                data,
                load: () => {
                  response$.next({ results: [{ cycle: params.get('cycle') }], column_defs })
                  response$.complete()
                },
              })
              return response$
            },
            // The previous organization's, until the service has the new organization
            getColumnListProfile: (id: number) => of(profilesOf(Math.floor(id / 1000)).find((profile) => profile.id === id)),
            getColumnListProfiles: () => of(profilesOf(currentOrganizationId$.value)),
          },
        },
        { provide: LabelService, useValue: { labels$: of([]), getInventoryLabels: () => of([]) } },
        { provide: SnackBarService, useValue: {} },
        { provide: UserService, useValue: { currentUser$, currentOrganizationId$ } },
      ],
    })
    component = TestBed.runInInjectionContext(() => new InventoryComponent())
    component.gridApi = {
      applyColumnState,
      isDestroyed: () => false,
      setFilterModel: (model: unknown) => (loadedFilters = model),
      setGridOption: () => undefined,
    } as unknown as GridApi
    component.ngOnInit()
  })

  it("uses and saves each organization's own settings after switching organizations", () => {
    loads[0].load()
    component.onToggleAccessLevelInstances()
    component.onCycleChange(11)
    component.onProfileChange(1000)
    for (const { respond } of saves) respond()
    switchTo(userOf(2, { hideAccessLevels: false }))

    expect(component.accessLevelsShown).toBe(true)
    expect([component.cycleId, component.profileId]).toEqual([20, 2001])
    expect(loads.at(-1).params.get('cycle')).toBe('20')

    saves = []
    component.onFilterSortChange({ filters: { city_2: { filter: 'Denver' } }, sorts: [] })
    expect(saves).toHaveLength(1)
    const [{ url, settings }] = saves
    expect(url).toContain('/200/?organization_id=2')
    expect([settings.cycleId, settings.hideAccessLevels, settings.profile.list.properties]).toEqual([20, false, 2001])
  })

  it('saves a waiting choice for the organization it was made in, even after switching', () => {
    loads[0].load()
    component.onToggleAccessLevelInstances()
    component.onToggleAccessLevelInstances()
    switchTo(userOf(2, { hideAccessLevels: true }))
    saves[0].respond()

    expect(saves.map(({ url, settings }) => [url, settings.hideAccessLevels])).toEqual([
      ['/api/v4/organization_users/100/?organization_id=1', true],
      ['/api/v4/organization_users/100/?organization_id=1', false],
    ])
  })

  it("clears the previous organization's filters from the grid, which keeps one on an access level of the same name", () => {
    component.accessLevelNames = ['Root', 'Building']
    loads[0].load()
    component.onFilterSortChange({ filters: { Building: { filter: 'North' } }, sorts: [] })
    switchTo(userOf(2, {}))

    expect(loadedFilters).toEqual({})
  })

  it("starts the new organization's list without the previous one's page, labels, filter group, or selected rows", () => {
    const reset = vi.fn().mockName('FilterGroupSelectorComponent.reset')
    component.filterGroupSelector = { reset } as unknown as FilterGroupSelectorComponent
    loads[0].load()
    reset.mockClear()
    component.onLabelSelectionsChanged({ andLabels: [5], orLabels: [], excludeLabels: [] })
    component.page = 3
    component.selectedViewIds = [7]
    component.selectedStateIds = [8]
    startSwitchTo(userOf(2, {}))
    // Nor its rows until the new ones load, which could otherwise be selected
    expect([component.rowData, component.inventory, component.pagination]).toEqual([[], [], undefined])

    const { params, data } = loads.at(-1)
    expect([params.get('page'), data.include_view_ids]).toEqual(['1', undefined])
    expect([component.selectedViewIds, component.selectedStateIds]).toEqual([[], []])
    expect(reset).toHaveBeenCalledTimes(1)
  })

  it('loads once for each change, including after switching organizations', () => {
    loads[0].load()
    switchTo(userOf(2, {}))
    loads = []
    saves = []

    component.onPageChange(2)
    expect(saves).toHaveLength(1)
    saves[0].respond()
    expect(loads).toHaveLength(1)
  })

  it('keeps the rows of the latest load when an older one ends after it', () => {
    loads[0].load()
    startSwitchTo(userOf(2, {}))
    component.onCycleChange(21)
    saves[0].respond()
    const [, saved, chosen] = loads
    chosen.load()
    saved.load()

    expect(component.rowData).toEqual([{ cycle: '21' }])
  })

  it('still loads later changes when a label chosen during the first load replaces that load', () => {
    component.onLabelSelectionsChanged({ andLabels: [], orLabels: [5], excludeLabels: [] })
    for (const { load } of loads) load()

    component.onPageChange(2)
    expect(saves).toHaveLength(1)
  })

  it("keeps a profile chosen just before another change, whose refresh doesn't wait for its details", () => {
    loads[0].load()
    const getColumnListProfile = vi.spyOn(TestBed.inject(InventoryService), 'getColumnListProfile').mockReturnValue(NEVER)
    component.onProfileChange(1000)
    component.onPageChange(2)

    expect(getColumnListProfile.mock.calls).toEqual([[1000], [1000]])
    expect(component.userSettings.profile.list.properties).toBe(1000)
  })

  describe('with a profile from the actions, e.g., Only Show Populated Columns', () => {
    it('selects it and loads its columns once', () => {
      loads[0].load()
      component.onRefreshInventory(1000)
      expect(component.profileId).toBe(1000)

      for (const { respond } of saves) respond()
      expect(loads.slice(1).map(({ data }) => data.profile_id)).toEqual([1000])
    })

    it('keeps it when another change comes before its details load', () => {
      loads[0].load()
      const getColumnListProfile = vi.spyOn(TestBed.inject(InventoryService), 'getColumnListProfile').mockReturnValue(NEVER)
      component.onRefreshInventory(1000)
      component.onPageChange(2)

      expect(getColumnListProfile.mock.calls).toEqual([[1000], [1000]])
    })

    it('loads it after a first load that was still loading', () => {
      component.onRefreshInventory(1000)
      loads[0].load()
      for (const { respond } of saves) respond()

      expect(loads.at(-1).data.profile_id).toBe(1000)
    })
  })

  it('still loads the next change after a failed save', () => {
    loads[0].load()
    component.onPageChange(2)
    saves[0].fail()
    component.onPageChange(3)
    saves[1].respond()

    expect(loads.at(-1).params.get('page')).toBe('3')
  })

  it('shows the saved pins after every load, since its column defs clear them', () => {
    component.userSettings.pins = { properties: { left: ['city_1'], right: [] } }
    loads[0].load()
    TestBed.tick()
    expect(applyColumnState).toHaveBeenCalledTimes(1)

    component.onPageChange(2)
    saves[0].respond()
    loads[1].load()
    TestBed.tick()
    expect(applyColumnState).toHaveBeenCalledTimes(2)
    expect(applyColumnState).toHaveBeenLastCalledWith({ state: [{ colId: 'city_1', pinned: 'left' }] })
  })

  it("doesn't load a cycle or profile chosen before switching organizations during the first load", () => {
    component.onCycleChange(11)
    component.onProfileChange(1000)
    switchTo(userOf(2, {}))

    expect([component.cycleId, component.profileId]).toEqual([20, 2001])
    expect(saves).toEqual([])
  })

  it('loads the cycle and profile chosen during the first load', () => {
    component.onCycleChange(11)
    component.onProfileChange(1000)
    loads[0].load()
    for (const { respond } of saves) respond()

    expect(loads.at(-1).params.get('cycle')).toBe('11')
    expect(component.profileId).toBe(1000)
  })

  it('keeps changes in the copy that the next page uses, including those after a save', () => {
    loads[0].load()
    component.onToggleAccessLevelInstances()
    saves[0].respond()
    component.onFilterSortChange({ filters: { city_1: { filter: 'Denver' } }, sorts: ['city_1'] })
    component.userSettings.cycleId = 11

    const { settings } = currentUser$.value
    expect([settings.hideAccessLevels, settings.cycleId]).toEqual([true, 11])
    expect([settings.filters.properties, settings.sorts.properties]).toEqual([{ city_1: { filter: 'Denver' } }, ['city_1']])
  })

  it("keeps a change made during a save, rather than the save's older settings", () => {
    loads[0].load()
    component.onToggleAccessLevelInstances()
    component.onFilterSortChange({ filters: { city_1: { filter: 'Denver' } }, sorts: [] })
    saves[0].respond()

    expect(component.filters).toEqual({ city_1: { filter: 'Denver' } })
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
      currentUser: {},
      page: 3,
      accessLevelNames: ['Root', 'Building'],
      columnDefs: [{ field: 'address_line_1_1' }, { field: 'site_eui_2' }],
      refreshInventory$: new Subject<void>(),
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

    it("keeps a text filter on a column that is now a number, which the grid can't show", () => {
      const contains = { filterType: 'text', type: 'contains', filter: '10' }
      component.columnDefs = [...component.columnDefs, { field: 'score_4', context: { filterType: 'number' } }]
      component.userSettings.filters.properties = { ...structuredClone(savedFilters), score_4: contains }
      component.onGridFilterSortChange({ filters, sorts: ['-site_eui_2'] })

      expect(component.filters).toEqual({ ...savedFilters, score_4: contains })
    })

    it('keeps them when a visible filter changes', () => {
      const edited = { ...filters, address_line_1_1: { ...filters.address_line_1_1, filter: 'Oak' } }
      component.onGridFilterSortChange({ filters: edited, sorts: ['site_eui_2'] })

      expect(refresh).toHaveBeenCalledTimes(1)
      expect(component.requestedFilterSorts).toEqual({ filters: { ...edited, ...hiddenFilters }, sorts: savedSorts })
      expect(component.userSettings).toEqual({
        filters: { properties: { ...edited, ...hiddenFilters } },
        sorts: { properties: savedSorts },
      })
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
      const chips = Object.assign(
        TestBed.runInInjectionContext(() => new FilterSortChipsComponent()),
        {
          gridApi,
          type: 'properties',
          userSettings: component.userSettings,
        },
      )
      // As the template routes them, apart from the grid's events, and binds the page's settings
      chips.savedFilterSortRemoved.subscribe((filtersSorts) => {
        component.onFilterSortChange(filtersSorts)
        chips.userSettings = component.userSettings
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
        _transloco: { translate: (key: string) => key },
        // As the template binds the page's
        filters: component.filters,
        labelSelections: { andLabels: [], orLabels: [], excludeLabels: [] },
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
      const columnDefs: ColDef[] = [{ field: 'site_eui_2' }, { field: 'removed_column_3', context: { filterType: 'number' } }]
      inventoryService.getAgInventory.mockImplementation(() => of({ results: [], column_defs: structuredClone(columnDefs) }))
      Object.assign(component, {
        _injector: TestBed.inject(Injector),
        _inventoryService: inventoryService,
        _loadId: 0,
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
      expect(gridApi.setFilterModel).toHaveBeenCalledExactlyOnceWith({
        Building: filters.Building,
        removed_column_3: hiddenFilters.removed_column_3,
      })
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
    inventoryService.getAgInventory.mockReturnValue(of({ results: [], column_defs: [{ field: 'site_eui_1', context: { filterType: 'number' } }, { field: 'city_2' }] }))
    // Without Angular, which these handlers don't use
    component = Object.assign(Object.create(InventoryComponent.prototype) as InventoryComponent, {
      type: 'properties',
      page: 3,
      accessLevelNames: [],
      appliedLabels: [],
      chunk: 100,
      columnDefs: [{ field: 'site_eui_1', context: { filterType: 'number' } }, { field: 'city_2' }],
      currentUser: { id: 7 },
      orgUserId: 3,
      cycle: { organization: 1 },
      cycleId: 2,
      gridApi,
      labelSelections: { andLabels: [], orLabels: [], excludeLabels: [] },
      orgId: 1,
      refreshInventory$: new Subject<void>(),
      userSettings: { filters: { properties: structuredClone(previousFilters) }, sorts: { properties: ['city_2'] } },
      requestedFilterSorts: { filters: structuredClone(previousFilters), sorts: ['city_2'] },
      _injector: TestBed.inject(Injector),
      _inventoryService: inventoryService,
      _loadId: 0,
      _withLoadingOverlay: withLoadingOverlay(() => undefined),
    })
    refresh = vi.spyOn(component.refreshInventory$, 'next').mockReturnValue(undefined)
  })

  afterEach(() => {
    sessionStorage.clear()
    // The result is also kept in memory, which the storage's clearing leaves
    rememberAgentResult(3, null)
  })

  // The list as it is when the user comes back to it, after leaving it, with the user's saved settings
  const comeBack = (fields: Record<string, unknown> = {}) => {
    const returned = Object.assign(Object.create(InventoryComponent.prototype) as InventoryComponent, {
      type: 'properties',
      orgUserId: 3,
      cycleId: 2,
      currentUser: { settings: {} },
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

    it('can still be cleared after coming back to the list, when the panel has no conversation to clear it from', () => {
      component.onAgentApplied(agentResult({ exact: true }))

      const returned = comeBack({ refreshInventory$: new Subject<void>() })
      expect(returned.agentResultShown).toBe(true)
      returned.onAgentCleared()

      expect(returned.agentResultShown).toBe(false)
      expect(returned.filters).toEqual(previousFilters)
      expect(comeBack().agentResultShown).toBe(false)
    })

    it('forgets the records when the cycle changes', () => {
      component.onAgentApplied(agentResult({ exact: false }))
      Object.assign(component, { cycles: [{ id: 3 }], cycleId$: new Subject<number>(), _resetAppliedLabels: () => undefined })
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

    describe("on a group's page", () => {
      // The app's copy of the user's settings still has the filters and sorts of the result shown by the list
      const resultSettings = () => ({ filters: { properties: structuredClone(filterModel) }, sorts: { properties: ['-site_eui_1'] } })

      it("shows the user's own filters, without the portfolio's result or its records", () => {
        component.onAgentApplied(agentResult({ exact: false }))

        const group = comeBack({ groupId: 9, userSettings: resultSettings() })
        expect(group.agentViewIds).toBeNull()
        expect(group.agentResultShown).toBe(false)
        expect(group.filters).toEqual(previousFilters)
        expect(group.sorts).toEqual(['city_2'])
        expect(group.currentUser.settings).toBe(group.userSettings)
      })

      it("leaves the portfolio's result for its list, even after the group's page changes the cycle", () => {
        component.onAgentApplied(agentResult({ exact: false }))

        const group = comeBack({
          groupId: 9,
          userSettings: resultSettings(),
          cycles: [{ id: 3 }],
          cycleId$: new Subject<number>(),
          _resetAppliedLabels: () => undefined,
        })
        group.onCycleChange(3)

        const list = comeBack({ userSettings: group.userSettings })
        expect(list.agentViewIds).toEqual([4, 5, 6])
        expect(list.filters).toEqual(filterModel)
        expect(list.sorts).toEqual(['-site_eui_1'])
      })

      it("keeps the group's settings as they are when there is no result", () => {
        const group = comeBack({ groupId: 9 })

        expect(group.agentViewIds).toBeNull()
        expect(group.filters).toEqual(previousFilters)
      })
    })

    describe("changing a group's list", () => {
      const nextFilters = { state_5: { filterType: 'text', type: 'contains', filter: 'CO' } }

      it('is saved, though the portfolio keeps a result', () => {
        component.onAgentApplied(agentResult({ exact: false }))
        const group = comeBack({ groupId: 9, refreshInventory$: new Subject<number | null>() })

        group.onFilterSortChange({ filters: nextFilters, sorts: ['-state_5'] })

        const saved = withoutAgentResult(3, group.currentUser.settings)
        expect(saved.filters.properties).toEqual(nextFilters)
        expect(saved.sorts.properties).toEqual(['-state_5'])
        // The portfolio's list still has the result, and goes back to the group's change once it is cleared
        const returned = comeBack({ refreshInventory$: new Subject<number | null>() })
        expect([returned.filters, returned.agentViewIds]).toEqual([filterModel, [4, 5, 6]])
        returned.onAgentCleared()
        expect(returned.filters).toEqual(nextFilters)
      })

      it('keeps no result when there is none', () => {
        const group = comeBack({ groupId: 9, refreshInventory$: new Subject<number | null>() })
        group.onFilterSortChange({ filters: nextFilters, sorts: [] })

        expect(comeBack().agentResultShown).toBe(false)
      })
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
      Object.assign(component, { _appliedLabels$: of([{ id: 9, is_applied: [5, 6, 7] }]) })
      expect(requestBody().include_view_ids).toEqual([5, 6])
    })

    it('limits the inventory to no records when none are in the result, or in the labels too', () => {
      component.agentViewIds = []
      expect(requestBody().include_view_ids).toEqual([0])

      component.agentViewIds = [4]
      component.labelSelections = { andLabels: [9], orLabels: [], excludeLabels: [] }
      Object.assign(component, { _appliedLabels$: of([{ id: 9, is_applied: [7] }]) })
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

  describe('the list the agent is asked about', () => {
    const emptyList = () => Object.assign(component, { userSettings: { filters: { properties: {} }, sorts: { properties: [] } } })

    it('is narrowed by the filters, the labels and the records of a result', () => {
      expect(component.agentListNarrowed).toBe(true)

      emptyList()
      expect(component.agentListNarrowed).toBe(false)
      component.labelSelections = { andLabels: [], orLabels: [], excludeLabels: [9] }
      expect(component.agentListNarrowed).toBe(true)
      component.labelSelections = { andLabels: [], orLabels: [], excludeLabels: [] }
      component.agentViewIds = []
      expect(component.agentListNarrowed).toBe(true)
    })

    it('is what the grid sends to filter its rows', () => {
      component.agentViewIds = [4, 5, 6]
      component.labelSelections = { andLabels: [9], orLabels: [], excludeLabels: [8] }
      component.appliedLabels = [
        { id: 9, is_applied: [5, 6, 7] },
        { id: 8, is_applied: [6] },
      ] as never

      expect(component.agentListScope()).toEqual({ filters: previousFilters, include_view_ids: [5, 6], exclude_view_ids: [6] })
    })

    it('has only the filters, when they are all that narrows it', () => {
      expect(component.agentListScope()).toEqual({ filters: previousFilters })
    })

    it('is the one from before a result on the grid, whose conditions a follow-up question repeats', () => {
      component.onAgentApplied(agentResult({ exact: false }))
      expect(component.agentListScope()).toEqual({ filters: previousFilters })
      expect(comeBack({ appliedLabels: [], labelSelections: component.labelSelections }).agentListScope()).toEqual({ filters: previousFilters })
    })

    it('is not narrowed by a result alone', () => {
      emptyList()
      component.onAgentApplied(agentResult({ exact: false }))
      expect(component.agentListNarrowed).toBe(false)
      expect(component.agentListScope()).toBeNull()
    })

    it("is what the grid shows once the user changes a result's filters", () => {
      component.onAgentApplied(agentResult({ exact: false }))
      const changed = { ...filterModel, ...previousFilters }
      component.onFilterSortChange({ filters: changed, sorts: [] })

      expect(component.agentListScope()).toEqual({ filters: changed, include_view_ids: [4, 5, 6] })
    })

    describe('when another answer is applied after the user changed the filters of a result', () => {
      const changed = { city_2: { filterType: 'text', type: 'contains', filter: 'Boulder' } }
      const anotherFilters = { state_5: { filterType: 'text', type: 'contains', filter: 'CO' } }

      beforeEach(() => {
        component.onAgentApplied(agentResult({ exact: false }))
        component.onFilterSortChange({ filters: changed, sorts: [] })
        component.onAgentApplied(agentResult({ filter_model: anotherFilters, exact: false, view_ids: [5] }))
      })

      it('is still the changed list, which that answer was asked of', () => {
        const scope = { filters: changed, include_view_ids: [4, 5, 6] }
        expect(component.agentListScope()).toEqual(scope)
        expect(comeBack({ appliedLabels: [], labelSelections: component.labelSelections }).agentListScope()).toEqual(scope)

        // And after one more, applied to the unchanged result
        component.onAgentApplied(agentResult({ exact: false }))
        expect(component.agentListScope()).toEqual(scope)
      })

      it('has no records of another cycle', () => {
        expect(comeBack({ cycleId: 7, appliedLabels: [], labelSelections: component.labelSelections }).agentListScope()).toEqual({ filters: changed })
      })

      it('goes back to the list from before the results once they are cleared', () => {
        component.onAgentCleared()
        expect(component.agentListScope()).toEqual({ filters: previousFilters })
      })
    })

    it('is none when nothing narrows it, so that the agent asks about every record', () => {
      emptyList()
      expect(component.agentListScope()).toBeNull()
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

describe('InventoryComponent label filters', () => {
  const labelResponses: Subject<Label[]>[] = []
  const inventoryRequest = vi.fn().mockName('InventoryService.getAgInventory')
  let component: InventoryComponent

  const respond = (index: number, is_applied: number[]) => {
    labelResponses[index].next([{ id: 5, is_applied }] as Label[])
    labelResponses[index].complete()
  }
  const requestedViewIds = () => inventoryRequest.mock.calls.map(([, data]: [string, { include_view_ids?: number[] }]) => data.include_view_ids)

  beforeEach(() => {
    labelResponses.length = 0
    inventoryRequest.mockReset().mockReturnValue(EMPTY)
    // Without Angular, which loading doesn't use
    component = Object.assign(Object.create(InventoryComponent.prototype) as InventoryComponent, {
      _inventoryService: { getAgInventory: inventoryRequest },
      _labelService: {
        getInventoryLabels: () => {
          labelResponses.push(new Subject<Label[]>())
          return labelResponses.at(-1)
        },
      },
      _loadId: 0,
      _withLoadingOverlay: withLoadingOverlay(() => undefined),
      appliedLabels: [],
      chunk: 100,
      cycle: { organization: 1 },
      cycleId: 2,
      cycleId$: new Subject<number>(),
      cycles: [
        { id: 2, organization: 1 },
        { id: 3, organization: 1 },
      ],
      labelSelections: { andLabels: [5], orLabels: [], excludeLabels: [] },
      orgId: 1,
      page: 1,
      refreshInventory$: new Subject<void>(),
      type: 'properties',
      userSettings: { filters: {}, sorts: {} },
    })
    component.onRefreshInventory(null)
  })

  it('waits for which records have the labels, and asks again only after an action', () => {
    component.loadInventory().subscribe()
    expect(inventoryRequest).not.toHaveBeenCalled()
    respond(0, [7, 8])
    // e.g., another page
    component.loadInventory().subscribe()
    expect(labelResponses).toHaveLength(1)
    expect(requestedViewIds()).toEqual([
      [7, 8],
      [7, 8],
    ])

    // An action that removed the label from a record
    component.onRefreshInventory(null)
    component.loadInventory().subscribe()
    expect(inventoryRequest).toHaveBeenCalledTimes(2)
    respond(1, [8])
    expect(requestedViewIds().at(-1)).toEqual([8])
  })

  it("filters a new cycle by its own records, even if the previous cycle's arrive later", () => {
    component.loadInventory().subscribe()
    component.onCycleChange(3)
    component.loadInventory().subscribe()
    respond(1, [30])
    respond(0, [20])

    expect(requestedViewIds()[0]).toEqual([30])
    expect(component.appliedLabels[0].is_applied).toEqual([30])
  })

  it("doesn't ask without a label filter", () => {
    component.labelSelections = { andLabels: [], orLabels: [], excludeLabels: [] }
    component.loadInventory().subscribe()
    expect(labelResponses).toHaveLength(0)
    expect(inventoryRequest).toHaveBeenCalledTimes(1)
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

describe('InventoryComponent agent panel', () => {
  const agentResult: AgentResult = {
    cycle_id: 2,
    count: 3,
    total: 40,
    view_ids: [4, 5, 6],
    truncated: false,
    exact: true,
    filter_model: {},
    sort: [],
    interpretation: [],
  }
  let component: InventoryComponent

  // The list as it is for a user in an organization, which a page of the list is with
  const listOf = (fields: Record<string, unknown> = {}): InventoryComponent =>
    Object.assign(Object.create(InventoryComponent.prototype) as InventoryComponent, {
      type: 'properties',
      orgUserId: 3,
      orgId: 1,
      cycleId: 2,
      agentPanelOpen: false,
      agentExpanded: false,
      requestedFilterSorts: { filters: {}, sorts: [] },
      userSettings: {},
      _injector: TestBed.inject(Injector),
      _replaceSettings: vi.fn(),
      _applyFilterSorts: vi.fn(),
      ...fields,
    })
  // The list when the user comes back to it from another page
  const comeBack = (fields: Record<string, unknown> = {}) => {
    const returned = listOf(fields)
    returned.restoreAgentPanel()
    return returned
  }

  beforeEach(() => {
    sessionStorage.clear()
    component = listOf()
  })

  afterEach(() => {
    sessionStorage.clear()
    forgetAgentSession(3)
  })

  it('is closed and at the side until the user opens it', () => {
    expect([component.agentPanelOpen, component.agentExpanded]).toEqual([false, false])
    expect([comeBack().agentPanelOpen, comeBack().agentExpanded]).toEqual([false, false])
  })

  it('is open, at the side, when the user comes back to the list', () => {
    component.toggleAgentPanel()

    const returned = comeBack()

    expect([returned.agentPanelOpen, returned.agentExpanded]).toEqual([true, false])
  })

  it('fills the page, in place of the grid, when the user comes back to the list', () => {
    component.toggleAgentPanel()
    component.onAgentExpandToggled(true)

    const returned = comeBack()

    expect([returned.agentPanelOpen, returned.agentExpanded]).toEqual([true, true])
  })

  it('is part of the page only while the agent answers questions there, so that it never hides the grid for nothing', () => {
    component.toggleAgentPanel()
    component.onAgentExpandToggled(true)

    // The agent was turned off, or its status can't be known, since
    expect(comeBack({ agentEnabled: false }).agentPanelShown).toBe(false)
    expect(comeBack({ agentEnabled: true }).agentPanelShown).toBe(true)
    expect(comeBack({ agentEnabled: true, cycleId: null }).agentPanelShown).toBe(false)
  })

  it('goes back to the side when the user wants the grid, and stays there when they come back', () => {
    component.toggleAgentPanel()
    component.onAgentExpandToggled(true)
    component.onAgentExpandToggled(false)

    expect([component.agentPanelOpen, component.agentExpanded]).toEqual([true, false])
    expect([comeBack().agentPanelOpen, comeBack().agentExpanded]).toEqual([true, false])
  })

  it('does not leave the page covered when it is closed from full screen', () => {
    component.toggleAgentPanel()
    component.onAgentExpandToggled(true)

    component.toggleAgentPanel()

    expect([component.agentPanelOpen, component.agentExpanded]).toEqual([false, false])
    expect([comeBack().agentPanelOpen, comeBack().agentExpanded]).toEqual([false, false])
  })

  it('shows the grid when its result is applied, which a full screen panel hides', () => {
    component.toggleAgentPanel()
    component.onAgentExpandToggled(true)

    component.onAgentApplied(agentResult)

    expect([component.agentPanelOpen, component.agentExpanded]).toEqual([true, false])
    expect([comeBack().agentPanelOpen, comeBack().agentExpanded]).toEqual([true, false])
    rememberAgentResult(3, null)
  })

  it("is not shown for another organization, a group's page, tax lots, or a user the page does not know", () => {
    component.toggleAgentPanel()
    component.onAgentExpandToggled(true)

    for (const fields of [{ orgId: 2 }, { groupId: 9 }, { type: 'taxlots' }, { orgUserId: null }, { orgUserId: 4 }]) {
      const returned = comeBack(fields)
      expect([returned.agentPanelOpen, returned.agentExpanded], JSON.stringify(fields)).toEqual([false, false])
    }
  })

  it('keeps nothing for a page that has no panel, or no user', () => {
    for (const fields of [{ groupId: 9 }, { type: 'taxlots' }, { orgUserId: null }]) {
      const page = listOf(fields)
      page.toggleAgentPanel()
      page.onAgentExpandToggled(true)
    }

    expect(sessionStorage.length).toBe(0)
  })
})
