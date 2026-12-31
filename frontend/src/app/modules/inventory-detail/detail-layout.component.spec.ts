import { TestBed } from '@angular/core/testing'
import type { ParamMap } from '@angular/router'
import { ActivatedRoute, convertToParamMap } from '@angular/router'
import type { Observable } from 'rxjs'
import { BehaviorSubject, of, Subject } from 'rxjs'
import { AgentService, InventoryService, UbidService, UserService } from '@seed/api'
import type { NavigationItem } from '@seed/components'
import { DrawerService } from '@seed/components'
import { DetailLayoutComponent } from './detail-layout.component'

const links = (menu: NavigationItem[]) => menu[0].children.filter(({ type }) => type !== 'divider').map(({ link }) => link)
const titles = (menu: NavigationItem[]) => menu[0].children.filter(({ type }) => type !== 'divider').map(({ title }) => title)

const createLayout = ({ paramMap$, status$ }: { paramMap$: Observable<ParamMap>; status$: Observable<unknown> }) => {
  TestBed.configureTestingModule({
    providers: [
      { provide: ActivatedRoute, useValue: { paramMap: paramMap$ } },
      { provide: AgentService, useValue: { status$ } },
      { provide: UserService, useValue: { currentOrganizationId$: of(1) } },
      { provide: InventoryService, useValue: { getView: () => of(null) } },
      { provide: UbidService, useValue: { list: () => undefined } },
      { provide: DrawerService, useValue: {} },
    ],
  })
  const layout = TestBed.runInInjectionContext(() => new DetailLayoutComponent())
  layout.ngOnInit()
  return layout
}

describe('DetailLayoutComponent navigation', () => {
  const layoutFor = (type: 'properties' | 'taxlots', status$: Observable<unknown>) =>
    createLayout({ paramMap$: of(convertToParamMap({ id: '7', type })), status$ })

  it("links to the agent, in alphabetical order with a property's other pages, when the agent is on", () => {
    expect(titles(layoutFor('properties', of({ enabled: true })).detailNavigationMenu)).toEqual([
      'Detail',
      'Agent-Assisted Analysis',
      'Analyses',
      'Column Detail Profiles',
      'Cross Cycles',
      'Meters',
      'Notes',
      'Sensors',
      'Timeline',
      'UBIDs',
    ])
  })

  it('does not link to the agent when it is off', () => {
    expect(titles(layoutFor('properties', of({ enabled: false })).detailNavigationMenu)).not.toContain('Agent-Assisted Analysis')
  })

  it("adds the link when the agent's status arrives after the record", () => {
    const status$ = new Subject<unknown>()
    const layout = layoutFor('properties', status$)
    expect(titles(layout.detailNavigationMenu)).not.toContain('Agent-Assisted Analysis')

    status$.next({ enabled: true })

    expect(titles(layout.detailNavigationMenu)).toContain('Agent-Assisted Analysis')
  })

  it('does not link to the agent for tax lots', () => {
    expect(titles(layoutFor('taxlots', of({ enabled: true })).detailNavigationMenu)).toEqual([
      'Detail',
      'Column Detail Profiles',
      'Cross Cycles',
      'Notes',
      'UBIDs',
    ])
  })
})

describe('DetailLayoutComponent links follow the record', () => {
  let paramMap$: BehaviorSubject<ParamMap>
  let layout: DetailLayoutComponent

  beforeEach(() => {
    paramMap$ = new BehaviorSubject(convertToParamMap({ id: '7', type: 'properties' }))
    layout = createLayout({ paramMap$, status$: of({ enabled: true }) })
  })

  it('targets the record of the route', () => {
    expect(links(layout.detailNavigationMenu).every((link) => link.startsWith('/properties/7/'))).toBe(true)
    expect(links(layout.detailNavigationMenu)).toContain('/properties/7/agent')
  })

  it('targets another record when the route moves to it, with new items for the navigation to show', () => {
    const before = layout.detailNavigationMenu
    const beforeItems = before[0].children

    paramMap$.next(convertToParamMap({ id: '8', type: 'properties' }))

    const after = layout.detailNavigationMenu
    expect(after).not.toBe(before)
    expect(after[0].children.some((item) => beforeItems.includes(item))).toBe(false)
    // Every link, including the agent's and the others'
    expect(links(after).length).toBe(links(before).length)
    expect(links(after).every((link) => link.startsWith('/properties/8/'))).toBe(true)
    expect(links(after)).toContain('/properties/8/agent')
    expect(layout.viewId).toBe(8)
  })

  it("doesn't rebuild the navigation for the same record", () => {
    const before = layout.detailNavigationMenu

    paramMap$.next(convertToParamMap({ id: '7', type: 'properties' }))

    expect(layout.detailNavigationMenu).toBe(before)
  })
})
