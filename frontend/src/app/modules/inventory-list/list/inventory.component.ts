import type { OnDestroy, OnInit } from '@angular/core'
import { afterNextRender, ChangeDetectionStrategy, Component, inject, Injector, Input, ViewChild, ViewEncapsulation } from '@angular/core'
import { ActivatedRoute } from '@angular/router'
import type { ColDef, ColumnState, GridApi } from 'ag-grid-community'
import { isEqual, sortBy } from 'lodash-es'
import type { Observable } from 'rxjs'
import {
  BehaviorSubject,
  catchError,
  combineLatest,
  concatMap,
  defaultIfEmpty,
  defer,
  EMPTY,
  filter,
  finalize,
  forkJoin,
  map,
  of,
  shareReplay,
  Subject,
  switchMap,
  take,
  takeUntil,
  tap,
} from 'rxjs'
import type { Column, CurrentUser, Cycle, Label, LabelSelections, OrganizationUserResponse, OrganizationUserSettings } from '@seed/api'
import { ColumnService, CycleService, GroupsService, InventoryService, LabelService, OrganizationService, UserService } from '@seed/api'
import { PageComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { naturalSort } from '@seed/utils'
import type {
  AgFilter,
  AgFilterResponse,
  FiltersSorts,
  InventoryDependencies,
  InventoryType,
  Pagination,
  Profile,
  ProfileColumn,
  State,
} from 'app/modules/inventory'
import type { LabelChip } from '../label-filter'
import { hasLabelSelections, NO_LABEL_SELECTIONS } from '../label-filter'
import {
  AccessLevelsToggleComponent,
  ActionsComponent,
  canShowFilter,
  ConfigSelectorComponent,
  FilterGroupSelectorComponent,
  FilterSortChipsComponent,
  InventoryGridComponent,
  isSortableShortcut,
} from './grid'
import type { ApiColumnContext } from './grid/grid.component'

const profileField = ({ column_name, id }: ProfileColumn) => `${column_name}_${id}`
const profileOrder = (column?: ProfileColumn) => column?.order ?? Number.MAX_SAFE_INTEGER

export function applyColumnProfile(profile: Profile, columnDefs: ColDef[]): ColDef[] {
  if (!profile?.columns) return columnDefs

  const profileColumns = new Map(profile.columns.map((column) => [profileField(column), column]))
  return columnDefs
    .map((column) => {
      const profileColumn = profileColumns.get(column.field)
      return profileColumn ? { ...column, pinned: profileColumn.pinned ? ('left' as const) : null } : column
    })
    .sort((first, second) => profileOrder(profileColumns.get(first.field)) - profileOrder(profileColumns.get(second.field)))
}

/*
 * The profile with its columns in the order of the list's fields. Any that the list doesn't have (e.g., that someone else
 * just added) keep their places.
 */
export function reorderProfile(profile: Profile, fields: string[]): Profile {
  const columns = sortBy(profile.columns, profileOrder)
  const byField = new Map(columns.map((column) => [profileField(column), column]))
  const listed = fields.filter((field) => byField.has(field)).map((field) => byField.get(field))
  const isListed = new Set(listed)
  const reordered = columns.map((column) => (isListed.has(column) ? listed.shift() : column))
  return { ...profile, columns: reordered.map((column, i) => ({ ...column, order: i + 1 })) }
}

/*
 * The saved filters the grid can show: AG Grid filter models (rather than the legacy UI's filters, e.g., string values
 * in its filter groups, which only the server applies) on filterable API columns and on access level columns, which are
 * keyed by level name (skipping the root), that their column's filter offers. Returns a copy, since AG Grid keeps
 * references to the model objects.
 */
export function savedFilterModel({
  filters,
  columnDefs,
  accessLevelNames,
}: {
  filters: Record<string, unknown>;
  columnDefs: ColDef[];
  accessLevelNames: string[];
}): Record<string, unknown> {
  const colIds = new Set([...columnDefs.filter((c) => c.filter !== false).map((c) => c.field), ...accessLevelNames.slice(1)])
  const isFilterModel = (model: unknown): model is AgFilter => typeof model === 'object' && model !== null && !Array.isArray(model)
  const filterTypes = new Map(columnDefs.map(({ field, context }) => [field, (context as ApiColumnContext | undefined)?.filterType]))
  const isShown = ([colId, model]: [string, unknown]) =>
    colIds.has(colId) && isFilterModel(model) && canShowFilter(model, filterTypes.get(colId))
  return structuredClone(Object.fromEntries(Object.entries(filters).filter(isShown)))
}

/*
 * Wraps loads to show a grid's loading overlay, which AG Grid announces to screen readers, until every pending load
 * ends (including by an error, or a newer load replacing it)
 */
export function withLoadingOverlay(getGridApi: () => GridApi | undefined) {
  let pendingLoads = 0
  // Not once the grid is destroyed, e.g., when leaving the page during a load
  const setLoading = (loading: boolean) => {
    const gridApi = getGridApi()
    if (gridApi && !gridApi.isDestroyed()) gridApi.setGridOption('loading', loading)
  }
  return <T>(load$: Observable<T>): Observable<T> =>
    defer(() => {
      pendingLoads++
      setLoading(true)
      return load$.pipe(
        finalize(() => {
          pendingLoads--
          setLoading(pendingLoads > 0)
        }),
      )
    })
}

export function updatePageSelection(selectedViewIds: number[], pageViewIds: number[], selectedPageViewIds: number[]): number[] {
  const pageIds = new Set(pageViewIds)
  return [...new Set([...selectedViewIds.filter((id) => !pageIds.has(id)), ...selectedPageViewIds])]
}

@Component({
  selector: 'seed-inventory',
  templateUrl: './inventory.component.html',
  encapsulation: ViewEncapsulation.None,
  host: { class: 'flex flex-col flex-auto min-h-0' },
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [
    AccessLevelsToggleComponent,
    ActionsComponent,
    ConfigSelectorComponent,
    FilterGroupSelectorComponent,
    FilterSortChipsComponent,
    InventoryGridComponent,
    PageComponent,
    SharedImports,
  ],
})
export class InventoryComponent implements OnDestroy, OnInit {
  private _activatedRoute = inject(ActivatedRoute)
  private _columnService = inject(ColumnService)
  private _cycleService = inject(CycleService)
  private _groupsService = inject(GroupsService)
  private _injector = inject(Injector)
  // Filters, sorts, and pages wait for the server
  private _withLoadingOverlay = withLoadingOverlay(() => this.gridApi)
  private _inventoryService = inject(InventoryService)
  private _organizationService = inject(OrganizationService)
  private _labelService = inject(LabelService)
  private _userService = inject(UserService)
  private readonly _accessLevelsToggled$ = new Subject<CurrentUser>()
  private readonly _unsubscribeAll$ = new Subject<void>()
  readonly tabs: InventoryType[] = ['properties', 'taxlots']
  readonly type = this._resolveType()
  @Input() groupId?: number
  @ViewChild('grid') gridComponent: InventoryGridComponent
  @ViewChild(FilterGroupSelectorComponent) filterGroupSelector: FilterGroupSelectorComponent
  private _groupPropertyIds: number[] | null = null
  private _loadId = 0
  // Completes once every change of the columns' order is saved
  private _columnOrderSaved$: Observable<unknown> = of(null)
  // The latest change of each profile's order
  private _columnOrders = new Map<number, string[]>()
  private _appliedLabels$: Observable<Label[]>
  private _selectAllRequestId = 0
  accessLevelNames: string[] = []
  chunk = 100
  columns: Column[] = []
  columnDefs: ColDef[] = []
  currentUser: CurrentUser
  cycle: Cycle
  cycleId: number
  cycleId$ = new BehaviorSubject<number>(null)
  cycles: Cycle[]
  gridApi: GridApi
  labelMap: Record<number, Label> = {}
  labels: Label[] = []
  // Which of the cycle's records have each label, for the latest load filtered by labels
  appliedLabels: Label[] = []
  labelSelections = NO_LABEL_SELECTIONS
  inventory: Record<string, unknown>[]
  // The filters and sorts of the latest inventory request
  requestedFilterSorts: FiltersSorts
  orgId: number = null
  orgUserId: number
  page = 1
  pageTitle = this.type === 'taxlots' ? 'Tax Lots' : 'Properties'
  pagination: Pagination
  profile: Profile
  profileId: number
  // The profile of the columns shown, which is the previous one while a new one loads
  shownProfileId: number | null = null
  profileId$ = new BehaviorSubject<number>(null)
  propertyProfiles: Profile[]
  refreshInventory$ = new Subject<void>()
  rowData: Record<string, unknown>[]
  selectedViewIds: number[] = []
  selectedStateIds: number[] = []
  taxlotProfiles: Profile[]
  // The app's copy (`currentUser.settings`) once loaded, so that changes are kept for the next page
  userSettings: OrganizationUserSettings = {}

  /*
   * 1. get org
   * 2. get dependencies: cycles, profiles, labels, current user
   * 3. set dependencies & get profile
   * 4. load inventory
   * 5. set filters and sorts from user settings
   */
  ngOnInit(): void {
    this.initPage()
    this.saveToggledAccessLevels()
  }

  initPage() {
    this._userService.currentOrganizationId$
      .pipe(
        switchMap((orgId) => {
          this._invalidateSelectAllRequest()
          this._clearPreviousOrganization()
          return this.getDependencies(orgId)
        }),
        map((results) => this.setDependencies(results)),
        switchMap((profile_id) => this.getProfile(profile_id)),
        tap(() => {
          this._resetAppliedLabels()
        }),
        switchMap(() => this.loadInventory()),
        // Only after the first load, since the streams last until the page is left
        filter((_, index) => index === 0),
        tap(() => {
          this.initStreams()
        }),
        takeUntil(this._unsubscribeAll$),
        catchError((err) => {
          console.error('Error initializing inventory:', err)
          return of(null)
        }),
      )
      .subscribe()
  }

  initStreams() {
    this._organizationService.currentOrganization$
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap((org) => {
          this.accessLevelNames = org.access_level_names ?? []
        }),
      )
      .subscribe()

    this.profileId$
      .pipe(
        filter(Boolean),
        takeUntil(this._unsubscribeAll$),
        switchMap((id) => this.refreshInventory(id)),
      )
      .subscribe()

    this.cycleId$
      .pipe(
        filter(Boolean),
        takeUntil(this._unsubscribeAll$),
        switchMap(() => this.refreshInventory()),
      )
      .subscribe()

    this.refreshInventory$
      .pipe(
        takeUntil(this._unsubscribeAll$),
        switchMap(() => this.refreshInventory()),
      )
      .subscribe()
  }

  onRefreshInventory(profileId: number | null) {
    /*
     * A profile an action made or changed (e.g., Only Show Populated Columns) loads as if chosen in the dropdown: selected
     * first, so another refresh meanwhile can't load the previous one, and not lost if the first load hasn't ended yet
     */
    if (profileId) {
      this.onProfileChange(profileId)
      return
    }
    this._invalidateSelectAllRequest()
    // The action may have changed which records have the labels the list is filtered by
    this._resetAppliedLabels()
    this.refreshInventory$.next()
  }

  refreshInventory(newProfileId?: number | null) {
    const refresh$ = this._inventoryService.getColumnListProfiles('List View Profile', 'properties', true).pipe(
      tap((profiles) => {
        this.propertyProfiles = profiles.filter((p) => p.inventory_type === 0)
        this.taxlotProfiles = profiles.filter((p) => p.inventory_type === 1)
      }),
      switchMap(() => {
        const targetId = newProfileId ?? this.profileId
        if (targetId) {
          return this.getProfile(targetId)
        }
        return of(null)
      }),
      switchMap(() => this.updateOrgUserSettings()),
      switchMap(() => this.loadInventory()),
    )
    // The error is already shown, and would otherwise end the stream that refreshes, e.g., for the next page or filter
    return this._withLoadingOverlay(refresh$).pipe(catchError(() => EMPTY))
  }

  /*
   * get cycles, profiles, columns, inventory, current user
   */
  getDependencies(org_id: number) {
    this.orgId = org_id
    this._cycleService.getCycles(this.orgId)
    const columns$ = this.type === 'taxlots' ? this._columnService.taxLotColumns$ : this._columnService.propertyColumns$

    return combineLatest([
      columns$,
      // A switch emits the new organization's user first, whose settings the previous organization's profile isn't for
      this._userService.currentUser$.pipe(filter((user) => user.org_id === org_id)),
      this._cycleService.cycles$,
      this._labelService.labels$,
      this._inventoryService.getColumnListProfiles('List View Profile', 'properties', true),
    ])
  }

  /*
   * set class variables: cycles, profiles, inventory. returns profile id
   */
  setDependencies([columns, currentUser, cycles, labels, profiles]: InventoryDependencies) {
    if (!cycles) {
      return null
    }
    this.columns = columns

    const { org_user_id, settings } = currentUser
    this.currentUser = currentUser
    this.orgUserId = org_user_id
    this.userSettings = settings

    this.cycles = cycles
    this.cycle = this.cycles.find((c) => c.id === this.userSettings?.cycleId) ?? this.cycles[0]
    this.cycleId = this.cycle?.id

    this.propertyProfiles = profiles.filter((p) => p.inventory_type === 0)
    this.taxlotProfiles = profiles.filter((p) => p.inventory_type === 1)

    for (const label of labels) {
      this.labelMap[label.id] = label
    }
    this.labels = labels

    const profileId = this.profiles.find((p) => p.id === this.userSettings.profile.list[this.type])?.id ?? this.profiles[0]?.id
    return profileId
  }

  get profiles() {
    const profiles = this.type === 'properties' ? this.propertyProfiles : this.taxlotProfiles
    if (!profiles) return
    return profiles.sort((a, b) => naturalSort(a.name, b.name))
  }

  /*
   * get profile and reload inventory
   * retrieve profile returns a more detailed Profile object than list profiles
   */
  getProfile(id: number): Observable<Profile | null> {
    if (!id) {
      this.profile = null
      this.profileId = null
      return of(null)
    }

    return this._getSavedProfile(id).pipe(
      tap((profile) => {
        this.profile = profile
        this.profileId = profile.id
        this.userSettings.profile.list[this.type] = profile.id
      }),
    )
  }

  /*
   * Loads inventory for the grid.
   * returns a null observable to track completion
   */
  loadInventory(): Observable<null> {
    const loadId = ++this._loadId
    this.validateCycleId()
    // org change can lead to a mismatch
    if (!this.cycleId || this.orgId !== this.cycle.organization) {
      return of(null)
    }

    // If in group mode, fetch group property IDs first
    const groupIds$ = this.groupId
      ? this._groupsService.getProperties(this.orgId, this.groupId).pipe(
          tap((props) => {
            this._groupPropertyIds = props.map((p) => p.property_id)
          }),
        )
      : of(null)

    // The request below sends the ids of the records that have the labels, so it waits for them
    const appliedLabels$ = hasLabelSelections(this.labelSelections) ? this._appliedLabels$.pipe(catchError(() => of([]))) : of(null)

    const load$ = forkJoin([groupIds$, appliedLabels$]).pipe(
      switchMap(([, appliedLabels]) => {
        if (appliedLabels && loadId === this._loadId) this.appliedLabels = appliedLabels

        const { profileId } = this
        const params = this._inventoryParams({ idsOnly: false })
        params.set('page', this.page.toString())
        params.set('per_page', this.chunk.toString())
        this.requestedFilterSorts = structuredClone({ filters: this.filters, sorts: this.sorts })

        return this._inventoryService.getAgInventory(params.toString(), this._inventoryFilterData()).pipe(
          tap(({ pagination, results, column_defs }: AgFilterResponse) => {
            // A slower, older load, e.g., of the cycle before the one chosen during it
            if (loadId !== this._loadId) return

            const fields = new Set(this.columnDefs.map(({ field }) => field))
            this.pagination = pagination
            this.inventory = results
            this.shownProfileId = profileId
            this.columnDefs = this.applyProfileColumns(column_defs)
            this.rowData = results
            this.setPins()
            if (!fields.size || this.columnDefs.some(({ field }) => !fields.has(field))) this.setFilterSorts()
          }),
          map(() => null),
          catchError(() => of(null)),
        )
      }),
    ) as Observable<null>
    return this._withLoadingOverlay(load$)
  }

  validateCycleId() {
    if (!this.cycleId) this.cycleId = null
    const settingsCycleId = this.userSettings?.cycleId
    if (!settingsCycleId) return
    if (settingsCycleId !== this.cycleId) this.cycleId = settingsCycleId
  }

  applyProfileColumns(columnDefs: ColDef[]): ColDef[] {
    return applyColumnProfile(this.profile, columnDefs)
  }

  /*
   * Shows the saved filters and sorts on a load's new columns (e.g., on the first load, or a new profile's), since the
   * grid keeps only those on the columns it had
   */
  setFilterSorts() {
    // The grid gets this load's columns (and access level columns) on the next render, and setFilterModel ignores unknown columns
    afterNextRender(
      () => {
        this.setFilters()
      },
      { injector: this._injector },
    )
    this.setSorts()
  }

  onGridReady(gridApi: GridApi) {
    this.gridApi = gridApi
  }

  // The levels below the organization's root, which the list shows as columns
  get accessLevelColumnNames(): string[] {
    return this.accessLevelNames.slice(1)
  }

  get accessLevelsShown(): boolean {
    return !this.userSettings?.hideAccessLevels
  }

  onToggleAccessLevelInstances() {
    // The organization's settings haven't loaded yet, e.g., after switching
    if (this.currentUser?.org_id !== this.orgId) return

    const hide = this.accessLevelsShown
    this.userSettings.hideAccessLevels = hide
    this.gridComponent?.showAccessLevelColumns(!hide)
    this._accessLevelsToggled$.next(this.currentUser)
  }

  // One save at a time, so that the last of several quick choices is saved last, even after switching organizations or leaving
  saveToggledAccessLevels() {
    this._accessLevelsToggled$.pipe(concatMap((user) => this.updateOrgUserSettings(user).pipe(catchError(() => EMPTY)))).subscribe()
  }

  onSelectionChanged() {
    this._invalidateSelectAllRequest()
    const selectedRows = this.gridApi.getSelectedRows() as State[]
    const pageRows = (this.inventory ?? []) as State[]
    const viewIdForState = (state: State) => (this.type === 'taxlots' ? state.taxlot_view_id : state.property_view_id)
    this.selectedViewIds = updatePageSelection(this.selectedViewIds, pageRows.map(viewIdForState), selectedRows.map(viewIdForState))

    if (this.type === 'taxlots') {
      this.selectedStateIds = selectedRows.map((state) => state.taxlot_state_id)
    } else {
      this.selectedStateIds = selectedRows.map((state) => state.property_state_id)
    }
  }

  /*
   * Selects every record matching the current cycle, filters, labels, and group, including those on other pages.
   * State ids are only known for the rows loaded on this page.
   */
  selectAllMatching() {
    if (!this.gridApi || !this.cycleId || !this.orgId) return
    this.gridApi.selectAll()
    const requestId = ++this._selectAllRequestId
    const params = this._inventoryParams({ idsOnly: true })
    this._inventoryService
      .getAgInventory(params.toString(), this._inventoryFilterData())
      .pipe(take(1))
      .subscribe(({ results }: { results: number[] }) => {
        if (requestId !== this._selectAllRequestId) return

        this.selectedViewIds = results
        this.selectedStateIds
          = this.type === 'taxlots'
            ? this.gridApi.getSelectedRows().map((state: State) => state.taxlot_state_id)
            : this.gridApi.getSelectedRows().map((state: State) => state.property_state_id)
      })
  }

  onProfileChange(id: number) {
    this._invalidateSelectAllRequest()
    // Before its details load, so that another change's refresh meanwhile doesn't load the previous profile
    this.profileId = id
    this.userSettings.profile.list[this.type] = id
    this.profileId$.next(id)
  }

  // Only if their new order can be saved, i.e., in a profile, by a user whom the API lets change it
  get columnsMovable(): boolean {
    return !!this.shownProfileId && (this.currentUser?.is_ali_root ?? false) && this.currentUser.org_role !== 'viewer'
  }

  // Saves the order in the profile, which everyone in the organization shares
  onColumnOrderChange(fields: string[]) {
    const { orgId, shownProfileId: profileId } = this
    this._columnOrders.set(profileId, fields)
    // For a load that ends before the save
    if (this.profile?.id === profileId) this.profile = reorderProfile(this.profile, fields)

    const save$ = this._columnOrderSaved$.pipe(
      // Only the latest of several quick changes
      filter(() => this._columnOrders.get(profileId) === fields),
      // The profile as it is now, since a save replaces its columns
      switchMap(() => this._inventoryService.getColumnListProfile(profileId, orgId)),
      switchMap((profile) => this._inventoryService.updateColumnListProfile(orgId, profileId, reorderProfile(profile, fields))),
      catchError(() => {
        // The error is already shown, so show the saved order again
        if (this.orgId === orgId) this.refreshInventory$.next()
        return EMPTY
      }),
      defaultIfEmpty(null),
      shareReplay(1),
    )
    this._columnOrderSaved$ = save$
    // Even after leaving the page
    save$.subscribe()
  }

  onCycleChange(id: number) {
    this._invalidateSelectAllRequest()
    this.cycleId = id
    this.cycle = this.cycles.find((cycle) => cycle.id === id)
    this.page = 1
    this.userSettings.cycleId = id
    this._resetAppliedLabels()
    this.cycleId$.next(id)
  }

  updateOrgUserSettings({ org_id, org_user_id, settings } = this.currentUser): Observable<OrganizationUserResponse> {
    return this._organizationService.updateOrganizationUser(org_user_id, org_id, settings)
  }

  onPageChange(page: number) {
    this._invalidateSelectAllRequest()
    this.page = page
    this.refreshInventory$.next()
  }

  // Even when there are none, to clear a previous organization's filter on an access level of the same name
  setFilters() {
    this.gridApi.setFilterModel(
      savedFilterModel({ filters: this.filters, columnDefs: this.columnDefs, accessLevelNames: this.accessLevelNames }),
    )
  }

  /*
   * On this load's column defs, which the grid gets on the next render, rather than reporting a sort change before the
   * grid has this load's columns and filters
   */
  setSorts() {
    if (!this.sorts.length) return

    // In the saved order, which the grid's sorts keep (see `InventoryGridComponent.getSorts`)
    for (const [sortIndex, sort] of this.sorts.entries()) {
      const colId = sort.replace(/^-/, '')
      const direction = sort.startsWith('-') ? 'desc' : 'asc'
      const colDef = this.columnDefs.find((col) => col.field === colId)
      if (colDef) Object.assign(colDef, { sort: direction, sortIndex })
    }
  }

  /*
   * Saved pins are the grid's column state, rather than on the column defs, whose pins (i.e., the profile's) resetting the
   * grid restores. As initial pins, the profile's don't replace the saved ones on each load.
   */
  setPins() {
    const { left = [], right = [] } = this.userSettings.pins?.[this.type] ?? {}
    const state: ColumnState[] = [
      ...left.map((colId) => ({ colId, pinned: 'left' as const })),
      ...right.map((colId) => ({ colId, pinned: 'right' as const })),
    ]
    if (!state.length) return

    const savedPins = new Set([...left, ...right])
    for (const colDef of this.columnDefs.filter(({ field }) => savedPins.has(field))) {
      colDef.initialPinned = colDef.pinned
      delete colDef.pinned
    }
    // The grid gets this load's columns on the next render
    afterNextRender(
      () => {
        this.gridApi.applyColumnState({ state })
      },
      { injector: this._injector },
    )
  }

  get sorts() {
    return this.userSettings.sorts?.[this.type] ?? []
  }

  get filters() {
    return this.userSettings.filters?.[this.type] ?? {}
  }

  get filterGroupInventoryType() {
    return this.type === 'taxlots' ? ('Tax Lot' as const) : ('Property' as const)
  }

  onFilterGroupApplied(fg: { query_dict?: Record<string, unknown> } | null): void {
    this._invalidateSelectAllRequest()
    // Sync filter group's query_dict into userSettings so loadInventory uses consistent filters
    if (fg?.query_dict) {
      this._replaceSettings({
        filters: { ...this.userSettings.filters, [this.type]: fg.query_dict as Record<string, Record<string, unknown>> },
      })
      // The grid shows those it can, e.g., not the legacy UI's
      this.gridApi?.setFilterModel(
        savedFilterModel({ filters: fg.query_dict, columnDefs: this.columnDefs, accessLevelNames: this.accessLevelNames }),
      )
    } else {
      // When deselecting a filter group, preserve whatever filters the grid currently has (and the saved ones it can't show)
      const currentGridFilters = this._withHiddenFilters(this.gridApi?.getFilterModel() ?? {})
      this._replaceSettings({
        filters: { ...this.userSettings.filters, [this.type]: currentGridFilters as Record<string, Record<string, unknown>> },
      })
    }
    this.page = 1
    // Don't call loadInventory here — labelSelectionsChanged always fires right after
    // and will trigger the reload with the correct label state
  }

  onLabelSelectionsChanged(selections: LabelSelections): void {
    this._invalidateSelectAllRequest()
    this.labelSelections = selections
    this.page = 1
    this._replaceSettings()
    this.loadInventory().pipe(take(1)).subscribe()
  }

  onLabelChipRemoved({ id, operator }: LabelChip): void {
    this.filterGroupSelector?.toggleLabel(id, operator)
  }

  // The grid reports only the filters and sorts it can show, so this keeps the saved ones it can't
  onGridFilterSortChange({ sorts, filters }: FiltersSorts) {
    this.onFilterSortChange({ filters: this._withHiddenFilters(filters), sorts: this._withHiddenSorts(sorts) })
  }

  // Saves and loads exactly these filters and sorts, e.g., the saved ones without a removed chip's that the grid doesn't show
  onFilterSortChange({ sorts, filters }: FiltersSorts) {
    /*
     * The inventory has (or will have) these, e.g., when the grid shows the saved filters and sorts after the first load.
     * This compares with the request, since other components change the saved filters and sorts before the grid's
     * (asynchronous) events (e.g., resetting the grid).
     */
    if (isEqual({ filters, sorts }, this.requestedFilterSorts)) return
    this.requestedFilterSorts = structuredClone({ filters, sorts })

    this._invalidateSelectAllRequest()
    this.page = 1
    this._replaceSettings({
      filters: { ...this.userSettings.filters, [this.type]: filters },
      sorts: { ...this.userSettings.sorts, [this.type]: sorts },
    })
    this.refreshInventory$.next()
  }

  ngOnDestroy(): void {
    this._accessLevelsToggled$.complete()
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  // Once its order is saved, including one that changes during the request
  private _getSavedProfile(id: number): Observable<Profile> {
    const saved$ = this._columnOrderSaved$
    return saved$.pipe(
      switchMap(() => this._inventoryService.getColumnListProfile(id)),
      switchMap((profile) => (saved$ === this._columnOrderSaved$ ? of(profile) : this._getSavedProfile(id))),
    )
  }

  private _inventoryParams({ idsOnly }: { idsOnly: boolean }): URLSearchParams {
    return new URLSearchParams({
      cycle: this.cycleId.toString(),
      ids_only: idsOnly.toString(),
      include_related: 'true',
      organization_id: this.orgId.toString(),
      inventory_type: this.type === 'properties' ? 'property' : 'taxlot',
    })
  }

  // A new object, so that FilterSortChipsComponent's OnChanges runs. It is also the app's copy, which other pages use.
  private _replaceSettings(changes: Partial<OrganizationUserSettings> = {}): void {
    this.userSettings = { ...this.userSettings, ...changes }
    this.currentUser.settings = this.userSettings
  }

  // What was chosen in the previous organization's list, and the rows and labels to choose from until the new ones load
  private _clearPreviousOrganization(): void {
    this._loadId++
    this.cycleId$.next(null)
    this.profileId$.next(null)
    this.page = 1
    this.labelSelections = NO_LABEL_SELECTIONS
    this.labels = []
    this.filterGroupSelector?.reset()
    this.selectedViewIds = []
    this.selectedStateIds = []
    this.inventory = []
    this.pagination = undefined
    this.shownProfileId = null
    // Not before the first load, when the grid shows that it's loading
    if (this.rowData) this.rowData = []
  }

  private _invalidateSelectAllRequest(): void {
    this._selectAllRequestId++
  }

  // The grid's filters and the saved ones it can't show (e.g., on columns outside the profile), which only the server applies
  private _withHiddenFilters(gridFilters: Record<string, unknown>): Record<string, unknown> {
    const shown = savedFilterModel({ filters: this.filters, columnDefs: this.columnDefs, accessLevelNames: this.accessLevelNames })
    const hidden = Object.entries(this.filters).filter(([colId]) => !Object.hasOwn(shown, colId))
    return { ...Object.fromEntries(hidden), ...gridFilters }
  }

  /*
   * Grid sorts that are all saved ones (e.g., when the grid shows the saved sorts, or after removing one) keep the saved
   * order and the saved sorts on columns the grid doesn't have, while a new sort replaces them, as the column menu's does
   */
  private _withHiddenSorts(gridSorts: string[]): string[] {
    if (!gridSorts.every((sort) => this.sorts.includes(sort))) return gridSorts

    // The API's columns, and the grid's own shortcut columns that sort (e.g., Notes)
    const fields = new Set(this.columnDefs.map(({ field }) => field))
    const isShown = (field: string) => fields.has(field) || isSortableShortcut(field, this.type)
    return this.sorts.filter((sort) => gridSorts.includes(sort) || !isShown(sort.replace(/^-/, '')))
  }

  // Request body shared by the paged grid load and the ids-only "select all" so both honor the same filters
  private _inventoryFilterData(): Record<string, unknown> {
    const { includeViewIds, excludeViewIds } = this._computeLabelViewIds()
    const data: Record<string, unknown> = {
      include_property_ids: this.groupId ? (this._groupPropertyIds?.length ? this._groupPropertyIds : [0]) : null,
      profile_id: this.profileId,
      filters: this.filters,
      sorts: this.sorts,
    }
    if (includeViewIds) {
      data.include_view_ids = includeViewIds
    }
    if (excludeViewIds) {
      data.exclude_view_ids = excludeViewIds
    }
    return data
  }

  // Compute include/exclude view IDs from label selections and is_applied data
  private _computeLabelViewIds(): { includeViewIds: number[] | null; excludeViewIds: number[] | null } {
    const { andLabels, orLabels, excludeLabels } = this.labelSelections
    let includeViewIds: number[] | null = null
    let excludeViewIds: number[] | null = null

    // AND labels: intersection of all is_applied arrays
    if (andLabels.length > 0) {
      const sets = andLabels
        .map((id) => this.appliedLabels.find((l) => l.id === id))
        .filter((l): l is Label => !!l && !!l.is_applied)
        .map((l) => new Set(l.is_applied))

      if (sets.length > 0) {
        const intersection = [...sets[0]].filter((id) => sets.every((s) => s.has(id)))
        includeViewIds = intersection.length > 0 ? intersection : [0]
      } else {
        includeViewIds = [0]
      }
    }

    // OR labels: union of all is_applied arrays
    if (orLabels.length > 0) {
      const union = new Set<number>()
      for (const id of orLabels) {
        const label = this.appliedLabels.find((l) => l.id === id)
        if (label?.is_applied) {
          for (const viewId of label.is_applied) {
            union.add(viewId)
          }
        }
      }

      if (includeViewIds !== null) {
        // If AND-label filtering already produced the no-match sentinel, preserve it by skipping
        // the OR intersection logic.
        if (!(includeViewIds.length === 1 && includeViewIds[0] === 0)) {
          // Intersect with AND results
          const orSet = union
          const combined = includeViewIds.filter((id) => orSet.has(id))
          includeViewIds = combined.length > 0 ? combined : [0]
        }
      } else {
        includeViewIds = union.size > 0 ? [...union] : [0]
      }
    }

    // Exclude labels: union of all is_applied arrays
    if (excludeLabels.length > 0) {
      const excludeSet = new Set<number>()
      for (const id of excludeLabels) {
        const label = this.appliedLabels.find((l) => l.id === id)
        if (label?.is_applied) {
          for (const viewId of label.is_applied) {
            excludeSet.add(viewId)
          }
        }
      }
      excludeViewIds = [...excludeSet]
    }

    return { includeViewIds, excludeViewIds }
  }

  // Requested by the first load that needs them, and kept for the next ones, e.g., for another page
  private _resetAppliedLabels(): void {
    this._appliedLabels$ = defer(() => this._labelService.getInventoryLabels(this.orgId, [], this.cycleId, this.type)).pipe(
      shareReplay({ bufferSize: 1, refCount: true }),
    )
  }

  private _resolveType(): InventoryType {
    // Check current route first, then walk up route tree (for group detail context)
    return (
      (this._activatedRoute.snapshot.paramMap.get('type') as InventoryType)
      ?? ([...this._activatedRoute.pathFromRoot]
        .reverse()
        .map((route) => route.snapshot.paramMap.get('type'))
        .find((type): type is string => !!type) as InventoryType)
      ?? 'properties'
    )
  }
}
