import { NO_ERRORS_SCHEMA } from '@angular/core'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import type { MatSelectChange } from '@angular/material/select'
import { Router } from '@angular/router'
import type { CellValueChangedEvent, GridApi, SelectionChangedEvent } from 'ag-grid-community'
import { BehaviorSubject, of, ReplaySubject, Subject } from 'rxjs'
import type { Mock } from 'vitest'
import type {
  Column,
  CurrentUser,
  CycleGoal,
  Goal,
  GoalPagination,
  GoalProperty,
  Organization,
  PortfolioSummary,
  PropertyViewLabel,
  WeightedEUI,
} from '@seed/api'
import {
  ColumnService,
  ConfigService as DeploymentConfigService,
  GoalService,
  LabelService,
  OrganizationService,
  SalesforcePortfolioService,
  UserService,
} from '@seed/api'
import { ConfigService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { PortfolioSummaryComponent } from './portfolio-summary.component'

// ─── Mock data ────────────────────────────────────────────────────────────────

const mockOrganization = {
  id: 2,
  name: 'Test Org',
  bb_salesforce_enabled: true,
  access_level_names: ['Organization', 'Department'],
} as unknown as Organization

const mockCycleGoal: CycleGoal = { id: 10, current_cycle: { id: 5, name: 'FY2024', start: '2024-01-01', end: '2024-12-31' } }
const mockOlderCycleGoal: CycleGoal = { id: 9, current_cycle: { id: 4, name: 'FY2023', start: '2023-01-01', end: '2023-12-31' } }

const mockGoal: Goal = {
  id: 1,
  name: 'Test Goal',
  organization: 2,
  access_level_instance: 1,
  access_level_instance_name: 'Root',
  area_column: 1,
  area_column_name: 'Gross Floor Area',
  baseline_cycle: 3,
  baseline_cycle_name: 'FY2020',
  commitment_sqft: 100000,
  eui_column1: 1,
  eui_column1_name: 'Site EUI',
  level_name: 'Organization',
  level_name_index: 0,
  partner_note: 'Initial note',
  partner_note_approval: false,
  target_percentage: 20,
  type: 'standard',
  cycle_goals: [mockCycleGoal, mockOlderCycleGoal],
}

const mockPortfolioSummary: PortfolioSummary = {
  baseline_cycle_name: 'FY2020',
  baseline_total_sqft: 500000,
  baseline_total_kbtu: 10000000,
  baseline_weighted_eui: 100,
  total_properties: 50,
  shared_sqft: 450000,
  total_passing: 40,
  total_new_or_acquired: 5,
  passing_committed: 35,
  passing_shared: 30,
  current_cycle_name: 'FY2024',
  current_total_sqft: 480000,
  current_total_kbtu: '9000000',
  current_weighted_eui: 88,
  sqft_change: -4,
  eui_change: 12,
}

const mockWeightedEUIs: WeightedEUI[] = [
  { 'Cycle Name': 'FY2020', 'Baseline?': 'Yes', EUI: '100.00', Goal: 80, 'Annual % Imp': 0, 'Cumulative % Imp': 0 },
  { 'Cycle Name': 'FY2024', 'Baseline?': 'No', EUI: '88.00', Goal: 80, 'Annual % Imp': 12, 'Cumulative % Imp': 12 },
]

const mockPagination: GoalPagination = { page: 1, start: 1, end: 10, num_pages: 3, has_next: true, has_previous: false, total: 30 }

const mockGoalProperty: GoalProperty = {
  id: 101,
  baseline_cycle: 'FY2020',
  current_cycle: 'FY2024',
  baseline_view_id: 201,
  current_view_id: 202,
  baseline_sqft: 10000,
  current_sqft: 9500,
  baseline_eui: 100,
  current_eui: 88,
  baseline_kbtu: 1000000,
  current_kbtu: 836000,
  sqft_change: -5,
  eui_change: 12,
  goal_note: { id: 1, goal: 1, property: 101, question: null, resolution: null, passed_checks: true, new_or_acquired: false },
  historical_note: { id: 1, text: 'Test note', property: 101 },
}

const mockPropertiesResponse = {
  properties: [mockGoalProperty],
  pagination: mockPagination,
  property_lookup: {},
}

// ─── Suite ────────────────────────────────────────────────────────────────────

describe('PortfolioSummaryComponent', () => {
  let component: PortfolioSummaryComponent
  let fixture: ComponentFixture<PortfolioSummaryComponent>

  let currentUser$: BehaviorSubject<CurrentUser>
  let updateOrganizationUserSpy: Mock
  let orgSubject: ReplaySubject<Organization>
  let deploymentConfigSubject: BehaviorSubject<{ integrations: { salesforce: boolean; better: boolean } }>
  let goalsSubject: BehaviorSubject<Goal[]>
  let columnsSubject: BehaviorSubject<Column[]>

  let getPortfolioSummarySpy: Mock
  let getWeightedEUIsSpy: Mock
  let getCycleGoalsSpy: Mock
  let getPropertiesSpy: Mock
  let getPropertyViewIdsSpy: Mock
  let deleteCycleGoalSpy: Mock
  let editGoalSpy: Mock
  let updateGoalNoteSpy: Mock
  let updateHistoricalNoteSpy: Mock
  let listByCycleGoalSpy: Mock
  let verifyTokenSpy: Mock
  let getLoginUrlSpy: Mock
  let alertSpy: Mock
  let dialogOpenSpy: Mock
  let routerNavigateSpy: Mock

  beforeEach(async () => {
    currentUser$ = new BehaviorSubject({ org_id: 2, org_user_id: 99, settings: { cycleId: 5 } } as CurrentUser)
    updateOrganizationUserSpy = vi.fn().mockName('updateOrganizationUser').mockReturnValue(of({}))
    orgSubject = new ReplaySubject<Organization>(1)
    deploymentConfigSubject = new BehaviorSubject({ integrations: { salesforce: true, better: true } })
    goalsSubject = new BehaviorSubject<Goal[]>([])
    columnsSubject = new BehaviorSubject<Column[]>([])

    getPortfolioSummarySpy = vi.fn().mockName('getPortfolioSummary').mockReturnValue(of(mockPortfolioSummary))
    getWeightedEUIsSpy = vi
      .fn()
      .mockName('getWeightedEUIs')
      .mockReturnValue(of({ status: 'success', results: mockWeightedEUIs }))
    getCycleGoalsSpy = vi
      .fn()
      .mockName('getCycleGoals')
      .mockReturnValue(of([mockCycleGoal, mockOlderCycleGoal]))
    getPropertiesSpy = vi.fn().mockName('getProperties').mockReturnValue(of(mockPropertiesResponse))
    getPropertyViewIdsSpy = vi
      .fn()
      .mockName('getPropertyViewIds')
      .mockReturnValue(of([201]))
    deleteCycleGoalSpy = vi.fn().mockName('deleteCycleGoal').mockReturnValue(of({}))
    editGoalSpy = vi
      .fn()
      .mockName('editGoal')
      .mockReturnValue(of({ ...mockGoal }))
    updateGoalNoteSpy = vi.fn().mockName('updateGoalNote').mockReturnValue(of({}))
    updateHistoricalNoteSpy = vi.fn().mockName('updateHistoricalNote').mockReturnValue(of({}))
    listByCycleGoalSpy = vi.fn().mockName('listByCycleGoal').mockReturnValue(of([]))
    verifyTokenSpy = vi
      .fn()
      .mockName('verifyToken')
      .mockReturnValue(of({ valid: true }))
    getLoginUrlSpy = vi
      .fn()
      .mockName('getLoginUrl')
      .mockReturnValue(of({ url: 'http://sf.example.com' }))
    alertSpy = vi.fn().mockName('alert')
    dialogOpenSpy = vi
      .fn()
      .mockName('open')
      .mockReturnValue({ afterClosed: () => of(null) })
    routerNavigateSpy = vi.fn().mockName('navigate').mockResolvedValue(true)

    await TestBed.configureTestingModule({
      imports: [
        PortfolioSummaryComponent,
        getTranslocoTestingModule({
          'Approved on {{timestamp}} by {{user}}': 'Approved on {{timestamp}} by {{user}}',
          'Approved on {{timestamp}}': 'Approved on {{timestamp}}',
        }),
      ],
      providers: [
        {
          provide: OrganizationService,
          useValue: { currentOrganization$: orgSubject.asObservable(), updateOrganizationUser: updateOrganizationUserSpy },
        },
        {
          provide: GoalService,
          useValue: {
            goals$: goalsSubject.asObservable(),
            getPortfolioSummary: getPortfolioSummarySpy,
            getWeightedEUIs: getWeightedEUIsSpy,
            getCycleGoals: getCycleGoalsSpy,
            getProperties: getPropertiesSpy,
            getPropertyViewIds: getPropertyViewIdsSpy,
            deleteCycleGoal: deleteCycleGoalSpy,
            editGoal: editGoalSpy,
            updateGoalNote: updateGoalNoteSpy,
            updateHistoricalNote: updateHistoricalNoteSpy,
            bulkUpdateGoalNotes: vi.fn().mockName('bulkUpdateGoalNotes').mockReturnValue(of({})),
          },
        },
        { provide: ColumnService, useValue: { propertyColumns$: columnsSubject.asObservable() } },
        { provide: LabelService, useValue: { listByCycleGoal: listByCycleGoalSpy } },
        {
          provide: SalesforcePortfolioService,
          useValue: {
            verifyToken: verifyTokenSpy,
            getLoginUrl: getLoginUrlSpy,
          },
        },
        { provide: UserService, useValue: { currentUser$ } },
        { provide: MatDialog, useValue: { open: dialogOpenSpy } },
        { provide: Router, useValue: { navigate: routerNavigateSpy } },
        { provide: SnackBarService, useValue: { success: vi.fn().mockName('success'), alert: alertSpy } },
        { provide: DeploymentConfigService, useValue: { config$: deploymentConfigSubject.asObservable() } },
        { provide: ConfigService, useValue: { gridTheme$: of(null) } },
      ],
      schemas: [NO_ERRORS_SCHEMA],
    })
      .overrideComponent(PortfolioSummaryComponent, {
        set: { template: '<div></div>', imports: [], schemas: [NO_ERRORS_SCHEMA] },
      })
      .compileComponents()

    fixture = TestBed.createComponent(PortfolioSummaryComponent)
    component = fixture.componentInstance
    fixture.detectChanges() // triggers ngOnInit; no org emitted yet so goal chain doesn't start
  })

  afterEach(() => {
    fixture.destroy()
  })

  // ─── Creation ───────────────────────────────────────────────────────────────

  it('should create', () => {
    expect(component).toBeTruthy()
  })

  // ─── ngOnInit: organization and token ────────────────────────────────────────

  describe('ngOnInit — organization loading', () => {
    it('should skip Salesforce verification when disabled on this deployment', () => {
      deploymentConfigSubject.next({ integrations: { salesforce: false, better: true } })
      orgSubject.next(mockOrganization)
      expect(verifyTokenSpy).not.toHaveBeenCalled()
      expect(component.isLoggedIntoBbSalesforce).toBe(false)
    })

    it('should set isLoggedIntoBbSalesforce true when token is valid', () => {
      verifyTokenSpy.mockReturnValue(of({ valid: true }))
      orgSubject.next(mockOrganization)
      expect(component.isLoggedIntoBbSalesforce).toBe(true)
    })

    it('should set isLoggedIntoBbSalesforce false when token is invalid', () => {
      verifyTokenSpy.mockReturnValue(of({ valid: false }))
      orgSubject.next(mockOrganization)
      expect(component.isLoggedIntoBbSalesforce).toBe(false)
    })

    it('should store the current organization', () => {
      orgSubject.next(mockOrganization)
      expect(component.organization).toEqual(mockOrganization)
    })
  })

  // ─── loginToSalesforce ──────────────────────────────────────────────────────

  describe('loginToSalesforce', () => {
    it('should show why instead of redirecting when there is no login URL', () => {
      orgSubject.next(mockOrganization)
      const reason = 'Portfolio Salesforce Connection is not properly configured.'
      getLoginUrlSpy.mockReturnValue(of({ status: 'error', valid: false, response: reason }))

      component.loginToSalesforce()

      expect(alertSpy).toHaveBeenCalledWith(reason)
    })
  })

  // ─── ngOnInit: goal auto-selection ──────────────────────────────────────────

  describe('ngOnInit — goal auto-selection', () => {
    beforeEach(() => {
      orgSubject.next(mockOrganization)
    })

    it('should auto-select the first goal when goals arrive', () => {
      goalsSubject.next([mockGoal])
      expect(component.currentGoal?.id).toBe(1)
    })

    it('should not auto-select when goals list is empty', () => {
      goalsSubject.next([])
      expect(component.currentGoal).toBeNull()
    })

    it('should not replace an already-selected goal when goals refresh', () => {
      goalsSubject.next([mockGoal])
      const secondGoal = { ...mockGoal, id: 2, name: 'Second Goal' }
      goalsSubject.next([secondGoal, mockGoal])
      // currentGoal was set to mockGoal (id:1) on first emit — should not be replaced
      expect(component.currentGoal?.id).toBe(1)
    })

    it("should update the selected goal, but not its loaded cycles, when goals refresh, e.g., after its level's name changes", () => {
      goalsSubject.next([mockGoal])
      const { cycle_goals } = component.currentGoal
      getCycleGoalsSpy.mockClear()
      goalsSubject.next([{ ...mockGoal, level_name: 'Area', cycle_goals: [] }])

      expect(component.currentGoal).toEqual({ ...mockGoal, level_name: 'Area', cycle_goals })
      expect(getCycleGoalsSpy).not.toHaveBeenCalled()
    })

    it('should reload the figures when the settings that they are calculated from are edited', () => {
      goalsSubject.next([mockGoal])
      getWeightedEUIsSpy.mockClear()
      getPortfolioSummarySpy.mockClear()
      goalsSubject.next([{ ...mockGoal, commitment_sqft: 200000 }])

      expect(component.currentGoal.commitment_sqft).toBe(200000)
      expect(getWeightedEUIsSpy).toHaveBeenCalledTimes(1)
      expect(getPortfolioSummarySpy).toHaveBeenCalledTimes(1)
    })

    it('should select another goal, if any, when the selected one was deleted', () => {
      goalsSubject.next([mockGoal, { ...mockGoal, id: 2 }])
      goalsSubject.next([{ ...mockGoal, id: 2 }])
      expect(component.currentGoal.id).toBe(2)

      goalsSubject.next([])
      expect(component.currentGoal).toBeNull()
    })
  })

  // ─── _applyGoalSelection ─────────────────────────────────────────────────────

  describe('_applyGoalSelection', () => {
    beforeEach(() => {
      orgSubject.next(mockOrganization)
    })

    it('should fetch weighted EUIs for the selected goal', () => {
      goalsSubject.next([mockGoal])
      expect(getWeightedEUIsSpy).toHaveBeenCalledWith(1, 2)
    })

    it('should populate goalSummaryData from the weighted EUIs response', () => {
      goalsSubject.next([mockGoal])
      expect(component.goalSummaryData).toEqual(mockWeightedEUIs)
    })

    it('should fetch cycle goals for the selected goal', () => {
      goalsSubject.next([mockGoal])
      expect(getCycleGoalsSpy).toHaveBeenCalledWith(1, 2)
    })

    it('should auto-select the cycle with the latest end date', () => {
      // mockCycleGoal ends 2024-12-31, mockOlderCycleGoal ends 2023-12-31 — FY2024 should win
      goalsSubject.next([mockGoal])
      expect(component.currentCycleGoal?.id).toBe(10)
    })

    it('should reset portfolioSummary when a new goal is selected', () => {
      component.portfolioSummary = mockPortfolioSummary
      goalsSubject.next([mockGoal])
      // portfolioSummary is reset during _applyGoalSelection, then re-populated by selectCycleGoal
      expect(component.portfolioSummary).toEqual(mockPortfolioSummary) // repopulated
    })

    it("should keep the goal in the app's copy of the user's settings, which other pages save", () => {
      goalsSubject.next([mockGoal])
      expect(currentUser$.value.settings).toEqual({ cycleId: 5, insights: { portfolioSummary: { goalId: mockGoal.id } } })
    })

    it("should only offer, select, and save the new organization's goals after switching organizations", () => {
      const newGoals = [7, 8].map((id) => ({ ...mockGoal, id, organization: 3 }))
      goalsSubject.next([mockGoal])
      const { settings: previousSettings } = currentUser$.value
      updateOrganizationUserSpy.mockClear()

      // The user, the organization, and its goals load one after another, with the previous goals until then
      currentUser$.next({ org_id: 3, org_user_id: 100, settings: { insights: { portfolioSummary: { goalId: 8 } } } } as CurrentUser)
      orgSubject.next({ ...mockOrganization, id: 3 })
      expect([component.goals, component.currentGoal]).toEqual([[], null])
      component.selectGoal({ value: mockGoal.id } as MatSelectChange)
      expect(updateOrganizationUserSpy).not.toHaveBeenCalled()

      goalsSubject.next(newGoals)
      expect(component.currentGoal.id).toBe(8)
      component.selectGoal({ value: 7 } as MatSelectChange)

      const { settings } = currentUser$.value
      expect(settings).toEqual({ insights: { portfolioSummary: { goalId: 7 } } })
      expect(updateOrganizationUserSpy).toHaveBeenLastCalledWith(100, 3, settings)
      expect(previousSettings.insights.portfolioSummary.goalId).toBe(mockGoal.id)
    })

    it('should wait for the organization when switching back before the other goals load', () => {
      goalsSubject.next([mockGoal])
      const user = currentUser$.value
      currentUser$.next({ org_id: 3, org_user_id: 100, settings: {} } as CurrentUser)
      orgSubject.next({ ...mockOrganization, id: 3 })
      updateOrganizationUserSpy.mockClear()

      currentUser$.next(user)
      expect(component.currentGoal).toBeNull()
      expect(updateOrganizationUserSpy).not.toHaveBeenCalled()

      orgSubject.next(mockOrganization)
      goalsSubject.next([mockGoal])
      expect(component.currentGoal.id).toBe(mockGoal.id)
      expect(updateOrganizationUserSpy).toHaveBeenCalledExactlyOnceWith(99, 2, user.settings)
    })

    it('should keep the selected goal, without selecting it again, when the same user is refreshed', () => {
      goalsSubject.next([mockGoal, { ...mockGoal, id: 7 }])
      component.selectGoal({ value: 7 } as MatSelectChange)
      updateOrganizationUserSpy.mockClear()
      currentUser$.next({ ...currentUser$.value })

      expect(component.currentGoal.id).toBe(7)
      expect(updateOrganizationUserSpy).not.toHaveBeenCalled()
    })

    it('should initialize the partner note form with the goal note text', () => {
      goalsSubject.next([mockGoal])
      expect(component.partnerNoteForm.value.text).toBe('Initial note')
    })
  })

  // ─── selectCycleGoal ─────────────────────────────────────────────────────────

  describe('selectCycleGoal', () => {
    beforeEach(() => {
      orgSubject.next(mockOrganization)
      goalsSubject.next([mockGoal])
      getPropertiesSpy.mockClear()
      getPortfolioSummarySpy.mockClear()
    })

    it('should set currentCycleGoal', () => {
      component.selectCycleGoal(mockOlderCycleGoal)
      expect(component.currentCycleGoal).toEqual(mockOlderCycleGoal)
    })

    it('should fetch the portfolio summary', () => {
      component.selectCycleGoal(mockOlderCycleGoal)
      expect(getPortfolioSummarySpy).toHaveBeenCalledWith(1, 9, 2)
    })

    it('should populate cycleGoalSummaryData with the portfolio summary', () => {
      component.selectCycleGoal(mockCycleGoal)
      expect(component.cycleGoalSummaryData).toEqual([mockPortfolioSummary])
    })

    it('should reset the property page to 1', () => {
      component.propertyPage = 5
      component.selectCycleGoal(mockCycleGoal)
      expect(component.propertyPage).toBe(1)
    })

    it('should fetch properties for the new cycle', () => {
      component.selectCycleGoal(mockCycleGoal)
      expect(getPropertiesSpy).toHaveBeenCalledWith(1, 10, 2, 1)
    })

    it('should show only labels associated with the selected goal', () => {
      const labels: PropertyViewLabel[] = [
        { id: 1, propertyview: 201, statuslabel: 10, goal: 1, name: 'Goal label', color: 'red', show_in_list: true },
        { id: 2, propertyview: 201, statuslabel: 11, goal: 2, name: 'Other goal label', color: 'blue', show_in_list: true },
        { id: 3, propertyview: 201, statuslabel: 12, goal: null, name: 'Unattached label', color: 'green', show_in_list: true },
        { id: 4, propertyview: 202, statuslabel: 10, goal: 1, name: 'Goal label', color: 'red', show_in_list: true },
        { id: 5, propertyview: 202, statuslabel: 12, goal: null, name: 'Unattached label', color: 'green', show_in_list: true },
      ]
      listByCycleGoalSpy.mockReturnValue(of(labels))

      component.selectCycleGoal(mockCycleGoal)

      expect(component.baselineLabels.get(201)).toEqual([labels[0]])
      expect(component.currentLabels.get(202)).toEqual([labels[3]])
    })

    it('should populate goalProperties from the API response', () => {
      component.selectCycleGoal(mockCycleGoal)
      expect(component.goalProperties).toEqual([mockGoalProperty])
    })
  })

  // ─── Slow responses ──────────────────────────────────────────────────────────

  describe('slow responses', () => {
    const otherGoal: Goal = { ...mockGoal, id: 7, partner_note: 'Other note' }

    // The responses to a method's next calls, in order, for the test to send
    const hold = (spy: Mock) => {
      const responses: Subject<unknown>[] = []
      spy.mockImplementation(() => {
        const response$ = new Subject<unknown>()
        responses.push(response$)
        return response$
      })
      return responses
    }
    const select = (goal: Goal) => {
      component.selectGoal({ value: goal.id } as MatSelectChange)
    }
    const labelOf = (propertyview: number) => ({ propertyview, goal: mockGoal.id }) as PropertyViewLabel

    beforeEach(() => {
      orgSubject.next(mockOrganization)
      goalsSubject.next([mockGoal, otherGoal])
    })

    it("should keep the selected goal's chart, summary, and cycles when a previous goal's arrive", () => {
      const weightedEUIs = hold(getWeightedEUIsSpy)
      const cycleGoals = hold(getCycleGoalsSpy)
      select(mockGoal)
      select(otherGoal)
      for (const i of [1, 0]) {
        weightedEUIs[i].next({ results: [mockWeightedEUIs[i]] })
        cycleGoals[i].next([[mockCycleGoal, mockOlderCycleGoal][i]])
      }

      expect(component.goalSummaryData).toEqual([mockWeightedEUIs[1]])
      expect(component.currentGoal).toEqual({ ...otherGoal, cycle_goals: [mockOlderCycleGoal] })
      expect(component.currentCycleGoal).toEqual(mockOlderCycleGoal)
    })

    it("should clear the previous goal's chart and summary until the selected goal's arrive", () => {
      const destroy = vi.fn().mockName('Chart.destroy')
      component.chart = { destroy } as unknown as typeof component.chart
      hold(getWeightedEUIsSpy)
      select(otherGoal)

      expect(destroy).toHaveBeenCalledTimes(1)
      expect([component.chart, component.goalSummaryData]).toEqual([null, []])
    })

    it("should keep the selected cycle's summary, properties, and labels when a previous cycle's arrive", () => {
      const summaries = hold(getPortfolioSummarySpy)
      const properties = hold(getPropertiesSpy)
      // Each cycle's baseline labels, and then its current ones
      const labels = hold(listByCycleGoalSpy)
      component.selectCycleGoal(mockCycleGoal)
      component.selectCycleGoal(mockOlderCycleGoal)
      for (const i of [1, 0]) {
        summaries[i].next({ ...mockPortfolioSummary, total_passing: i })
        properties[i].next({ ...mockPropertiesResponse, properties: [{ ...mockGoalProperty, id: i }] })
        labels[2 * i].next([labelOf(i)])
        labels[2 * i + 1].next([labelOf(i)])
      }

      expect(component.portfolioSummary.total_passing).toBe(1)
      expect(component.goalProperties.map(({ id }) => id)).toEqual([1])
      expect([...component.baselineLabels.keys(), ...component.currentLabels.keys()]).toEqual([1, 1])
    })

    it("should keep the selected cycle's summary when a previous cycle's data quality checks refresh theirs", () => {
      dialogOpenSpy.mockReturnValue({ afterClosed: () => of(true) })
      const summaries = hold(getPortfolioSummarySpy)
      component.runDataQualityChecks()
      component.selectCycleGoal(mockOlderCycleGoal)
      for (const i of [1, 0]) summaries[i].next({ ...mockPortfolioSummary, total_passing: i })

      expect(component.portfolioSummary.total_passing).toBe(1)
    })

    it('should keep the latest page when a previous one arrives', () => {
      const properties = hold(getPropertiesSpy)
      component.changePage(2)
      component.changePage(3)
      for (const page of [3, 2]) properties[page - 2].next({ ...mockPropertiesResponse, pagination: { ...mockPagination, page } })

      expect([component.propertyPage, component.propertiesPagination.page]).toEqual([3, 3])
    })

    it('should stay on the page shown when the latest one fails', () => {
      const properties = hold(getPropertiesSpy)
      component.changePage(2)
      component.changePage(3)
      properties[1].error(new Error('Bad Gateway'))
      expect([component.propertyPage, component.propertiesPagination.page]).toEqual([1, 1])

      component.changePage(2)
      expect(getPropertiesSpy).toHaveBeenLastCalledWith(mockGoal.id, mockCycleGoal.id, mockOrganization.id, 2)
    })

    it('should keep a cycle selected while another is deleted', () => {
      const deletions = hold(deleteCycleGoalSpy)
      component.openDeleteCycleGoal()
      component.selectCycleGoal(mockOlderCycleGoal)
      getPortfolioSummarySpy.mockClear()
      deletions[0].next({})

      expect(component.currentGoal.cycle_goals).toEqual([mockOlderCycleGoal])
      expect(component.currentCycleGoal).toBe(mockOlderCycleGoal)
      // It isn't selected again
      expect(getPortfolioSummarySpy).not.toHaveBeenCalled()
    })

    it('should keep a cycle selected while the cycles load after editing another', () => {
      dialogOpenSpy.mockReturnValue({ afterClosed: () => of(mockCycleGoal) })
      const cycleGoals = hold(getCycleGoalsSpy)
      component.openEditCycleGoal()
      component.selectCycleGoal(mockOlderCycleGoal)
      cycleGoals[0].next([mockCycleGoal, mockOlderCycleGoal])

      expect(component.currentCycleGoal).toBe(mockOlderCycleGoal)
    })

    it("should keep an edited cycle's summary when the one from before its edit arrives", () => {
      const summaries = hold(getPortfolioSummarySpy)
      component.selectCycleGoal(mockCycleGoal)
      component.selectCycleGoal({ ...mockCycleGoal, current_cycle: mockOlderCycleGoal.current_cycle })
      for (const i of [1, 0]) summaries[i].next({ ...mockPortfolioSummary, total_passing: i })

      expect(component.portfolioSummary.total_passing).toBe(1)
    })

    it("should not leave the selected goal's note in edit mode when a previous goal's is still saving", () => {
      hold(editGoalSpy)
      component.setEditingPartnerNote(true)
      component.savePartnerNote()
      select(otherGoal)

      expect(component.partnerNoteForm.disabled).toBe(true)
    })

    it.each([
      { change: 'adding', open: () => { component.openAddCycle() } },
      { change: 'editing', open: () => { component.openEditCycleGoal() } },
    ])("should keep the selected goal's cycles when a previous goal's arrive after $change one", ({ open }) => {
      dialogOpenSpy.mockReturnValue({ afterClosed: () => of(mockCycleGoal) })
      const cycleGoals = hold(getCycleGoalsSpy)
      open()
      select(otherGoal)
      cycleGoals[1].next([mockOlderCycleGoal])
      cycleGoals[0].next([mockCycleGoal])

      expect(component.currentGoal.cycle_goals).toEqual([mockOlderCycleGoal])
      expect(component.currentCycleGoal).toEqual(mockOlderCycleGoal)
    })

    it.each([
      { change: "saving a goal's note", spy: () => editGoalSpy, start: () => { component.savePartnerNote() } },
      { change: "approving a goal's note", spy: () => editGoalSpy, start: () => { component.changePartnerNoteApproval(true) } },
      { change: "deleting a goal's cycle", spy: () => deleteCycleGoalSpy, start: () => { component.openDeleteCycleGoal() } },
    ])('should finish $change after another goal is selected, without changing that one', ({ spy, start }) => {
      const changes = hold(spy())
      start()
      select(otherGoal)
      component.selectCycleGoal(mockOlderCycleGoal)
      component.setEditingPartnerNote(true)
      const { currentGoal } = component
      // Otherwise, the change would be canceled
      expect(changes[0].observed).toBe(true)

      changes[0].next({ ...mockGoal, partner_note: 'Saved note' })
      expect(component.currentGoal).toBe(currentGoal)
      expect(component.currentCycleGoal).toEqual(mockOlderCycleGoal)
      expect(component.partnerNoteForm.enabled).toBe(true)
    })
  })

  describe('runDataQualityChecks', () => {
    beforeEach(() => {
      orgSubject.next(mockOrganization)
      goalsSubject.next([mockGoal])
      dialogOpenSpy.mockReturnValue({ afterClosed: () => of(true) })
      getPortfolioSummarySpy.mockClear()
      getPropertiesSpy.mockClear()
    })

    it('passes the selected goal and refreshes summary and properties after checks', () => {
      component.runDataQualityChecks()

      const dialogConfig = vi.mocked(dialogOpenSpy).mock.lastCall[1] as { data: { goalId: number } }
      expect(dialogConfig.data.goalId).toBe(mockGoal.id)
      expect(getPortfolioSummarySpy).toHaveBeenCalledWith(mockGoal.id, mockCycleGoal.id, mockOrganization.id)
      expect(getPropertiesSpy).toHaveBeenCalledWith(mockGoal.id, mockCycleGoal.id, mockOrganization.id, 1)
    })
  })

  // ─── changePage ──────────────────────────────────────────────────────────────

  describe('changePage', () => {
    beforeEach(() => {
      orgSubject.next(mockOrganization)
      goalsSubject.next([mockGoal])
      component.propertiesPagination = mockPagination // num_pages: 3
      getPropertiesSpy.mockClear()
    })

    it('should load the requested page', () => {
      component.changePage(2)
      expect(getPropertiesSpy).toHaveBeenCalledWith(1, 10, 2, 2)
    })

    it('should not load when page is less than 1', () => {
      component.changePage(0)
      expect(getPropertiesSpy).not.toHaveBeenCalled()
    })

    it('should not load when page exceeds num_pages', () => {
      component.changePage(4)
      expect(getPropertiesSpy).not.toHaveBeenCalled()
    })

    it('should not load when propertiesPagination is null', () => {
      component.propertiesPagination = null
      component.changePage(1)
      expect(getPropertiesSpy).not.toHaveBeenCalled()
    })
  })

  // ─── openDeleteCycleGoal ─────────────────────────────────────────────────────

  describe('openDeleteCycleGoal', () => {
    beforeEach(() => {
      orgSubject.next(mockOrganization)
      goalsSubject.next([mockGoal])
      component.currentCycleGoal = mockCycleGoal
    })

    it('should call deleteCycleGoal with the correct IDs', () => {
      component.openDeleteCycleGoal()
      expect(deleteCycleGoalSpy).toHaveBeenCalledWith(1, 10)
    })

    it('should remove the deleted cycle from currentGoal.cycle_goals', () => {
      component.openDeleteCycleGoal()
      expect(component.currentGoal?.cycle_goals.some((cg) => cg.id === 10)).toBe(false)
    })

    it('should select the next remaining cycle after deletion', () => {
      component.openDeleteCycleGoal()
      // mockOlderCycleGoal (id: 9) is the remaining cycle
      expect(component.currentCycleGoal?.id).toBe(9)
    })

    it('should clear all summary data when the last cycle is deleted', () => {
      component.currentGoal = { ...mockGoal, cycle_goals: [mockCycleGoal] }
      component.openDeleteCycleGoal()
      expect(component.cycleGoalSummaryData).toEqual([])
      expect(component.portfolioSummary).toBeNull()
      expect(component.goalProperties).toEqual([])
      expect(component.propertiesPagination).toBeNull()
    })

    it('should do nothing when currentGoal is null', () => {
      component.currentGoal = null
      component.openDeleteCycleGoal()
      expect(deleteCycleGoalSpy).not.toHaveBeenCalled()
    })
  })

  // ─── Partner note ─────────────────────────────────────────────────────────────

  describe('setEditingPartnerNote', () => {
    it('should enable the form when editing starts', () => {
      component.setEditingPartnerNote(true)
      expect(component.partnerNoteForm.enabled).toBe(true)
    })

    it('should disable the form when editing ends', () => {
      component.partnerNoteForm.enable()
      component.setEditingPartnerNote(false)
      expect(component.partnerNoteForm.enabled).toBe(false)
    })
  })

  describe('savePartnerNote', () => {
    beforeEach(() => {
      orgSubject.next(mockOrganization)
      goalsSubject.next([mockGoal])
    })

    it('should call editGoal with the form text', () => {
      component.partnerNoteForm.setValue({ text: 'New note' })
      component.savePartnerNote()
      expect(editGoalSpy).toHaveBeenCalledWith(1, { partner_note: 'New note' }, 2)
    })

    it('should update currentGoal.partner_note after save', () => {
      editGoalSpy.mockReturnValue(of({ ...mockGoal, partner_note: 'Updated note' }))
      component.savePartnerNote()
      expect(component.currentGoal?.partner_note).toBe('Updated note')
    })

    it('should disable the form after a successful save', () => {
      component.partnerNoteForm.enable()
      component.savePartnerNote()
      expect(component.partnerNoteForm.enabled).toBe(false)
    })

    it('should do nothing when currentGoal is null', () => {
      component.currentGoal = null
      component.savePartnerNote()
      expect(editGoalSpy).not.toHaveBeenCalled()
    })
  })

  // ─── changePartnerNoteApproval ───────────────────────────────────────────────

  describe('changePartnerNoteApproval', () => {
    it("should keep the goal's cycles, which the response doesn't have", () => {
      orgSubject.next(mockOrganization)
      goalsSubject.next([mockGoal])
      const { cycle_goals, ...response } = mockGoal
      editGoalSpy.mockReturnValue(of({ ...response, partner_note_approval: true }))
      component.changePartnerNoteApproval(true)

      expect(component.currentGoal.partner_note_approval).toBe(true)
      expect(component.currentGoal.cycle_goals).toEqual(cycle_goals)
    })
  })

  describe('partnerNoteApprovalLabel', () => {
    it('should return empty string when there is no approval timestamp', () => {
      component.currentGoal = { ...mockGoal, partner_note_approval_time: undefined }
      expect(component.partnerNoteApprovalLabel).toBe('')
    })

    it('should include the user name when present', () => {
      component.currentGoal = {
        ...mockGoal,
        partner_note_approval_time: '2024-06-15T12:00:00Z',
        partner_note_approval_user_name: 'Jane Doe',
      }
      expect(component.partnerNoteApprovalLabel).toContain('Jane Doe')
    })

    it('should still return a label without user name when only timestamp is present', () => {
      component.currentGoal = {
        ...mockGoal,
        partner_note_approval_time: '2024-06-15T12:00:00Z',
        partner_note_approval_user_name: undefined,
        partner_note_approval_user: undefined,
      }
      expect(component.partnerNoteApprovalLabel).toContain('Approved on')
    })
  })

  // ─── reviewAndSyncToSalesforce ───────────────────────────────────────────────

  describe('reviewAndSyncToSalesforce', () => {
    beforeEach(() => {
      orgSubject.next(mockOrganization)
      goalsSubject.next([mockGoal])
    })

    it('should open the SyncSalesforceDialog when goal and cycle are set', () => {
      component.currentCycleGoal = mockCycleGoal
      component.reviewAndSyncToSalesforce()
      expect(dialogOpenSpy).toHaveBeenCalled()
    })

    it('should pass the current goal, cycle goal and organization to the dialog', () => {
      component.currentCycleGoal = mockCycleGoal
      component.reviewAndSyncToSalesforce()
      const dialogData = (vi.mocked(dialogOpenSpy).mock.lastCall[1] as { data: { goal: Goal; currentCycleGoal: CycleGoal } }).data
      expect(dialogData.goal.id).toBe(1)
      expect(dialogData.currentCycleGoal.id).toBe(10)
    })

    it('should not open the dialog when currentGoal is null', () => {
      component.currentGoal = null
      component.currentCycleGoal = mockCycleGoal
      component.reviewAndSyncToSalesforce()
      expect(dialogOpenSpy).not.toHaveBeenCalled()
    })

    it('should not open the dialog when currentCycleGoal is null', () => {
      component.currentCycleGoal = null
      component.reviewAndSyncToSalesforce()
      expect(dialogOpenSpy).not.toHaveBeenCalled()
    })
  })

  // ─── toSettings ──────────────────────────────────────────────────────────────

  describe('toSettings', () => {
    it('should navigate to the Salesforce settings route', () => {
      component.toSettings()
      expect(routerNavigateSpy).toHaveBeenCalledWith(['/organizations/settings/salesforce-building-integration'])
    })
  })

  // ─── selectAllProperties / selectNoProperties ────────────────────────────────

  describe('selectAllProperties / selectNoProperties', () => {
    const mockGridApi = {
      deselectAll: vi.fn().mockName('deselectAll'),
      getSelectedRows: vi.fn().mockName('getSelectedRows').mockReturnValue([mockGoalProperty]),
      forEachNode: vi.fn().mockName('forEachNode'),
    }

    beforeEach(() => {
      component.propertyGridApi = mockGridApi as unknown as GridApi
      component.goalProperties = [mockGoalProperty]
      component.currentGoal = mockGoal
      component.currentCycleGoal = mockCycleGoal
      component.organization = mockOrganization
      component.propertiesPagination = mockPagination
    })

    it('selectAllProperties should load all goal properties, not only the current page', () => {
      getPropertyViewIdsSpy.mockReturnValue(of([201, 202]))
      component.selectAllProperties()
      expect(getPropertyViewIdsSpy).toHaveBeenCalledWith(mockGoal.id, mockCycleGoal.id, mockOrganization.id)
      expect(component.selectedPropertyViewIds).toEqual([201, 202])
    })

    it('selectNoProperties should call deselectAll on the grid', () => {
      component.selectNoProperties()
      expect(mockGridApi.deselectAll).toHaveBeenCalled()
    })

    it('selectNoProperties should empty selectedPropertyViewIds', () => {
      component.selectedPropertyViewIds = [201]
      component.selectNoProperties()
      expect(component.selectedPropertyViewIds).toEqual([])
    })

    it('preserves selections from other pages when a row changes on this page', () => {
      component.selectedPropertyViewIds = [101]
      component.goalProperties = [{ ...mockGoalProperty, baseline_view_id: 201 }]
      mockGridApi.getSelectedRows.mockReturnValue([{ ...mockGoalProperty, baseline_view_id: 201 }])

      component.onPropertySelectionChanged({ source: 'checkboxSelected' } as SelectionChangedEvent)

      expect(component.selectedPropertyViewIds).toEqual([101, 201])
    })

    it('treats the grid header select-all as a request to select across all pages', () => {
      getPropertyViewIdsSpy.mockReturnValue(of([201, 202]))
      mockGridApi.getSelectedRows.mockReturnValue([mockGoalProperty])

      component.onPropertySelectionChanged({ source: 'uiSelectAll' } as SelectionChangedEvent)

      expect(getPropertyViewIdsSpy).toHaveBeenCalledWith(mockGoal.id, mockCycleGoal.id, mockOrganization.id)
      expect(component.selectedPropertyViewIds).toEqual([201, 202])
    })
  })

  // ─── defaultColDef.valueFormatter ────────────────────────────────────────────

  describe('defaultColDef.valueFormatter', () => {
    const fmt = (value: unknown) => (component.defaultColDef.valueFormatter as (p: { value: unknown }) => string)({ value })

    it('should return an em dash for null values', () => {
      expect(fmt(null)).toBe('\u2014')
    })

    it('should return an em dash for undefined values', () => {
      expect(fmt(undefined)).toBe('\u2014')
    })

    it('should stringify numeric values', () => {
      expect(fmt(42)).toBe('42')
    })

    it('should pass through string values unchanged', () => {
      expect(fmt('hello')).toBe('hello')
    })
  })

  // ─── cycleGoalSummaryColumnDefs: eui_change cell style ───────────────────────

  describe('eui_change cell style', () => {
    const euiChangeDef = () => component.cycleGoalSummaryColumnDefs.find((c) => c.field === 'eui_change')
    const cellStyle = (value: number | null) =>
      (euiChangeDef().cellStyle as (p: { value: unknown }) => Record<string, string> | null)({ value })

    beforeEach(() => {
      orgSubject.next(mockOrganization)
      goalsSubject.next([mockGoal]) // sets currentGoal.target_percentage = 20
    })

    it('should return null for null values', () => {
      expect(cellStyle(null)).toBeNull()
    })

    it('should return green when eui_change meets the target percentage', () => {
      const style = cellStyle(20)
      expect(style?.backgroundColor).toContain('34,197,94')
    })

    it('should return green when eui_change exceeds the target percentage', () => {
      const style = cellStyle(25)
      expect(style?.backgroundColor).toContain('34,197,94')
    })

    it('should return red when eui_change is below the target percentage', () => {
      const style = cellStyle(10)
      expect(style?.backgroundColor).toContain('239,68,68')
    })
  })

  // ─── onPropertyCellValueChanged ──────────────────────────────────────────────

  describe('onPropertyCellValueChanged', () => {
    const makeEvent = (colId: string, newValue: unknown, data: GoalProperty): CellValueChangedEvent =>
      ({
        column: { getColId: () => colId },
        data,
        newValue,
      }) as unknown as CellValueChangedEvent

    beforeEach(() => {
      orgSubject.next(mockOrganization)
      goalsSubject.next([mockGoal])
    })

    it('should call updateGoalNote for goal_note_question changes', () => {
      component.onPropertyCellValueChanged(makeEvent('goal_note_question', 'Is this correct?', mockGoalProperty))
      expect(updateGoalNoteSpy).toHaveBeenCalledWith(101, 1, { question: 'Is this correct?' })
    })

    it('should call updateGoalNote with null for empty question', () => {
      component.onPropertyCellValueChanged(makeEvent('goal_note_question', '', mockGoalProperty))
      expect(updateGoalNoteSpy).toHaveBeenCalledWith(101, 1, { question: null })
    })

    it('should call updateGoalNote for goal_note_resolution changes', () => {
      component.onPropertyCellValueChanged(makeEvent('goal_note_resolution', 'Resolved', mockGoalProperty))
      expect(updateGoalNoteSpy).toHaveBeenCalledWith(101, 1, { resolution: 'Resolved' })
    })

    it('should call updateHistoricalNote for historical_note_text changes', () => {
      component.onPropertyCellValueChanged(makeEvent('historical_note_text', 'New history', mockGoalProperty))
      expect(updateHistoricalNoteSpy).toHaveBeenCalledWith(101, 1, { text: 'New history' })
    })

    it('should not call any service when goal_note is null', () => {
      const propertyNoNote = { ...mockGoalProperty, goal_note: null }
      component.onPropertyCellValueChanged(makeEvent('goal_note_question', 'test', propertyNoNote))
      expect(updateGoalNoteSpy).not.toHaveBeenCalled()
    })
  })

  // ─── exportTable ─────────────────────────────────────────────────────────────

  describe('exportTable', () => {
    beforeEach(() => {
      // Keeps the download's deferred URL revoke from running after the spies are gone
      vi.useFakeTimers()
    })

    afterEach(() => {
      vi.useRealTimers()
    })

    it('should not throw when goalSummaryData is empty', () => {
      component.goalSummaryData = []
      expect(() => {
        component.exportTable()
      }).not.toThrow()
    })

    it('should not create a download when goalSummaryData is empty', () => {
      const createElementSpy = vi.spyOn(document, 'createElement')
      component.goalSummaryData = []
      component.exportTable()
      // createElement for <a> should NOT be called when data is empty
      expect(createElementSpy).not.toHaveBeenCalledWith('a')
    })

    it('should trigger a download when data is present', () => {
      const mockAnchor = { href: '', download: '', click: vi.fn().mockName('click') }
      vi.spyOn(document, 'createElement').mockReturnValue(mockAnchor as unknown as HTMLElement)
      vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test')
      vi.spyOn(URL, 'revokeObjectURL').mockReturnValue(undefined)
      component.goalSummaryData = mockWeightedEUIs
      component.exportTable()
      expect(mockAnchor.click).toHaveBeenCalled()
      expect(mockAnchor.download).toBe('portfolio_summary_table.csv')
    })

    it('should keep the columns and escape commas and quotes in cycle names', async () => {
      vi.spyOn(document, 'createElement').mockReturnValue({
        href: '',
        download: '',
        click: vi.fn().mockName('click'),
      } as unknown as HTMLElement)
      const createObjectURL = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test')
      vi.spyOn(URL, 'revokeObjectURL').mockReturnValue(undefined)
      component.goalSummaryData = [{ ...mockWeightedEUIs[1], 'Cycle Name': 'FY2024 "Q4", final' }]
      component.exportTable()
      const [blob] = vi.mocked(createObjectURL).mock.lastCall as [Blob]
      expect(await blob.text()).toBe(
        [
          '"Cycle Name","Baseline?","EUI","Goal","Annual % Imp","Cumulative % Imp"',
          '"FY2024 ""Q4"", final","No","88.00","80","12","12"',
        ].join('\n'),
      )
    })
  })

  // ─── ngOnDestroy ─────────────────────────────────────────────────────────────

  describe('ngOnDestroy', () => {
    it('should complete the unsubscribeAll subject', () => {
      const ctx = component as unknown as { _unsubscribeAll$: { complete: () => void } }
      const completeSpy = vi.spyOn(ctx._unsubscribeAll$, 'complete').mockReturnValue(undefined)
      component.ngOnDestroy()
      expect(completeSpy).toHaveBeenCalled()
    })
  })
})
