import { TestBed } from '@angular/core/testing'
import { ActivatedRoute, convertToParamMap } from '@angular/router'
import { BehaviorSubject, of } from 'rxjs'
import { AgentService, InventoryService, UbidService, UserService } from '@seed/api'
import type { NavigationItem } from '@seed/components'
import { DrawerService } from '@seed/components'
import { DetailLayoutComponent, detailNavigationItems } from './detail-layout.component'

const links = (menu: NavigationItem[]) => menu[0].children.map(({ link }) => link)
const titles = (menu: NavigationItem[]) => menu[0].children.map(({ title }) => title)

describe('DetailLayoutComponent navigation', () => {
  const menu = ({ type, agentEnabled }: { type: 'properties' | 'taxlots'; agentEnabled: boolean }) => {
    // Without Angular, which building the menu doesn't use
    const layout = Object.assign(Object.create(DetailLayoutComponent.prototype) as DetailLayoutComponent, {
      type,
      agentEnabled,
      displayName: 'Property',
      items: detailNavigationItems({ type, viewId: 7 }),
    })
    return layout.buildNavigationMenu()
  }

  it('links to the agent after the notes of a property when the agent is on', () => {
    expect(titles(menu({ type: 'properties', agentEnabled: true }))).toEqual([
      'Detail',
      'Analyses',
      'Column Detail Profiles',
      'Cross Cycles',
      'Meters',
      'Notes',
      'Agent-Assisted Analysis',
      'Sensors',
      'Timeline',
      'UBIDs',
    ])
  })

  it('does not link to the agent when it is off', () => {
    expect(titles(menu({ type: 'properties', agentEnabled: false }))).not.toContain('Agent-Assisted Analysis')
  })

  it('does not link to the agent for tax lots', () => {
    expect(titles(menu({ type: 'taxlots', agentEnabled: true }))).toEqual([
      'Detail',
      'Column Detail Profiles',
      'Cross Cycles',
      'Notes',
      'UBIDs',
    ])
  })
})

describe('DetailLayoutComponent links follow the record', () => {
  let paramMap$: BehaviorSubject<ReturnType<typeof convertToParamMap>>
  let layout: DetailLayoutComponent

  beforeEach(() => {
    paramMap$ = new BehaviorSubject(convertToParamMap({ id: '7', type: 'properties' }))
    TestBed.configureTestingModule({
      providers: [
        { provide: ActivatedRoute, useValue: { snapshot: { paramMap: paramMap$.value }, paramMap: paramMap$ } },
        { provide: AgentService, useValue: { status$: of({ enabled: true }) } },
        { provide: UserService, useValue: { currentOrganizationId$: of(1) } },
        { provide: InventoryService, useValue: { getView: () => of(null) } },
        { provide: UbidService, useValue: { list: () => undefined } },
        { provide: DrawerService, useValue: {} },
      ],
    })
    layout = TestBed.runInInjectionContext(() => new DetailLayoutComponent())
    layout.ngOnInit()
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
