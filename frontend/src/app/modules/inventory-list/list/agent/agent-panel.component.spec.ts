import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { By } from '@angular/platform-browser'
import { Subject } from 'rxjs'
import type { MockedObject } from 'vitest'
import type { AgentEvent, AgentReport, AgentResult } from '@seed/api'
import { AgentService } from '@seed/api'
import { AgentChatComponent } from '@seed/components'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentPanelComponent } from './agent-panel.component'

// The keys with a parameter, which the testing module shows as they are unless they are translated
const INTERPOLATED_KEYS = [
  '{{field}} by access level',
  'Inconsistencies in {{field}}',
  '{{count}} of {{total}} properties counted',
  'By {{level}}',
  '{{count}} more not shown',
  '{{count}} properties are assigned above {{level}}, so they are not in this table',
  'No inconsistencies were found among {{count}} distinct values',
  '{{count}} properties',
  'and {{count}} more',
  '{{count}} more sets not shown',
  '{{count}} properties have no value',
]

const result: AgentResult = {
  cycle_id: 5,
  count: 12,
  total: 340,
  view_ids: [1, 2, 3],
  truncated: false,
  exact: true,
  filter_model: { site_eui_1: { filterType: 'number', type: 'greaterThan', filter: 100 } },
  sort: [{ colId: 'site_eui_1', sort: 'desc' }],
  interpretation: [{ kind: 'filter', text: 'Site EUI > 100 kBtu/ft²/yr' }],
  evidence: [],
}

describe('AgentPanelComponent', () => {
  let fixture: ComponentFixture<AgentPanelComponent>
  let component: AgentPanelComponent
  let agentService: MockedObject<AgentService>
  let answer: Subject<AgentEvent>

  const element = () => fixture.nativeElement as HTMLElement
  const button = (label: string) => [...element().querySelectorAll('button')].find((item) => item.textContent.trim() === label)

  // Asks a question and gets a result back
  const askAndAnswer = (overrides: Partial<AgentResult> = {}) => {
    const chat = fixture.debugElement.query(By.directive(AgentChatComponent)).componentInstance as AgentChatComponent
    chat.send('Which buildings have EUI > 100?')
    answer.next({ type: 'token', text: 'Twelve buildings.' })
    answer.next({ type: 'result', ...result, ...overrides })
    answer.next({ type: 'done' })
    fixture.detectChanges()
  }

  beforeEach(async () => {
    answer = new Subject<AgentEvent>()
    agentService = { askInventory: vi.fn().mockName('AgentService.askInventory') } as unknown as MockedObject<AgentService>
    agentService.askInventory.mockReturnValue(answer)
    await TestBed.configureTestingModule({
      imports: [
        AgentPanelComponent,
        MatIconTestingModule,
        getTranslocoTestingModule({
          ...Object.fromEntries(INTERPOLATED_KEYS.map((key) => [key, key])),
          '{{count}} of {{total}} properties match': '{{count}} of {{total}} properties match',
          Close: 'Close',
        }),
      ],
      providers: [{ provide: AgentService, useValue: agentService }],
    }).compileComponents()

    fixture = TestBed.createComponent(AgentPanelComponent)
    component = fixture.componentInstance
    fixture.componentRef.setInput('orgId', 1)
    fixture.componentRef.setInput('cycleId', 5)
    fixture.detectChanges()
  })

  it('asks about the properties of the selected cycle', () => {
    const history = [{ role: 'user' as const, content: 'Earlier' }]
    component.ask({ question: 'Which are large?', history }).subscribe()

    expect(agentService.askInventory).toHaveBeenCalledExactlyOnceWith({ orgId: 1, cycleId: 5, question: 'Which are large?', history })
  })

  it('offers example questions', () => {
    expect(element().textContent).toContain('Which buildings have EUI > 100?')
    expect(element().textContent).toContain('Which buildings have source EUI > 150?')
    expect(element().textContent).toContain('Which buildings are larger than 1,000,000 sqft?')
    expect(element().textContent).toContain('Which buildings have large summer energy use?')
    expect(element().textContent).toContain('Which buildings have boilers?')
  })

  it('shows the result with its summary and how the question was read', () => {
    askAndAnswer()

    expect(element().textContent).toContain('Twelve buildings.')
    expect(element().textContent).toContain('12 of 340 properties match')
    expect(element().textContent).toContain('Site EUI > 100 kBtu/ft²/yr')
  })

  describe('evidence', () => {
    const searchResult: Partial<AgentResult> = {
      count: 2,
      exact: false,
      filter_model: {},
      sort: null,
      interpretation: [{ kind: 'search', text: 'Mentions of “boiler” or “boilers” in elements, recorded measures or documents' }],
      evidence: [
        {
          view_id: 1,
          name: '100 Main St',
          items: [
            { kind: 'element', text: 'Boiler, gas-fired' },
            { kind: 'measure', text: 'Replace boiler' },
          ],
        },
        { view_id: 2, name: 'Annex', items: [{ kind: 'document', text: 'The boiler was installed in 1998. '.repeat(8).trim() }] },
      ],
    }
    const header = () => element().querySelector<HTMLElement>('mat-expansion-panel-header')

    it('is a collapsed section of why the properties matched, which opens on its header', () => {
      askAndAnswer(searchResult)

      expect(header().textContent).toContain('Why these matched')
      expect(header().getAttribute('aria-expanded')).toBe('false')

      header().click()
      fixture.detectChanges()
      expect(header().getAttribute('aria-expanded')).toBe('true')

      header().click()
      fixture.detectChanges()
      expect(header().getAttribute('aria-expanded')).toBe('false')
    })

    it('shows each property with what matched, and what kind of thing it is', () => {
      askAndAnswer(searchResult)

      const text = element().textContent.replace(/\s+/g, ' ')
      expect(text).toContain('100 Main St')
      expect(text).toContain('Boiler, gas-fired')
      expect(text).toContain('Replace boiler')
      expect(text).toContain('Annex')
      expect(text).toContain('The boiler was installed in 1998.')
      for (const label of ['Element', 'Recorded measure', 'Document']) {
        expect(text).toContain(label)
      }
    })

    it('shows how a search was read, and applies it without filters', () => {
      const applied: AgentResult[] = []
      component.applied.subscribe((applyResult) => applied.push(applyResult))
      askAndAnswer(searchResult)

      expect(element().textContent).toContain('Mentions of “boiler” or “boilers” in elements, recorded measures or documents')
      button('Apply to grid').click()

      expect(applied[0]).toEqual(expect.objectContaining({ exact: false, filter_model: {}, view_ids: [1, 2, 3] }))
    })

    it('is not there without evidence, or for a result that has none', () => {
      askAndAnswer()
      expect(header()).toBeNull()
      expect(element().textContent).not.toContain('Why these matched')
    })

    it('is not there for an older result without the evidence', () => {
      const { evidence: _evidence, ...older } = result
      const chat = fixture.debugElement.query(By.directive(AgentChatComponent)).componentInstance as AgentChatComponent
      chat.send('Which buildings have EUI > 100?')
      answer.next({ type: 'result', ...older })
      answer.next({ type: 'done' })
      fixture.detectChanges()

      expect(element().textContent).toContain('12 of 340 properties match')
      expect(header()).toBeNull()
    })
  })

  it('applies the result to the grid', () => {
    const applied: AgentResult[] = []
    component.applied.subscribe((applyResult) => applied.push(applyResult))
    askAndAnswer()

    button('Apply to grid').click()

    expect(applied).toEqual([result])
  })

  describe('reports', () => {
    const base = { cycle_id: 5, count: 11, total: 12, interpretation: [], assumptions: [] }
    const breakdown: AgentReport = {
      ...base,
      kind: 'breakdown',
      field: 'Property Type',
      tables: [
        {
          level: 'X1',
          values: ['Office', ''],
          rows: [
            { name: 'child', total: 6, counts: [3, 1], other: 2 },
            { name: 'North', total: 5, counts: [0, 0], other: 5 },
          ],
          more_rows: 4,
          totals: { total: 11, counts: [3, 1], other: 7 },
          not_at_level: 1,
        },
      ],
    }
    const inconsistencies: AgentReport = {
      ...base,
      kind: 'inconsistencies',
      field: 'Property Type',
      levels: ['X1'],
      distinct: 8,
      blank: 1,
      groups: [
        {
          basis: ['formatting', 'meaning'],
          buildings: 5,
          variants: [
            { value: 'Office', buildings: 3, where: [{ level: 'X1', places: ['child'], more: 0 }] },
            { value: 'Offices', buildings: 2, where: [{ level: 'X1', places: ['North', 'East'], more: 3 }] },
          ],
        },
      ],
      more_groups: 2,
      assumptions: ['The model could not compare what the values mean.'],
    }

    const askForReport = (report: AgentReport) => {
      const chat = fixture.debugElement.query(By.directive(AgentChatComponent)).componentInstance as AgentChatComponent
      chat.send('Give me a breakdown of property types at each access level')
      answer.next({ type: 'token', text: 'Mostly offices.' })
      answer.next({ type: 'report', ...report })
      answer.next({ type: 'done' })
      fixture.detectChanges()
    }
    const cells = (row: Element) => [...row.querySelectorAll('th, td')].map((cell) => cell.textContent.trim())
    const text = () => element().textContent.replace(/\s+/g, ' ')

    it('shows a breakdown as a table of the instances of each level, with the values across and the totals', () => {
      askForReport(breakdown)

      expect(text()).toContain('Mostly offices.')
      expect(text()).toContain('Property Type by access level')
      expect(text()).toContain('11 of 12 properties counted')
      const table = element().querySelector('table')
      expect(table.querySelector('caption').textContent.trim()).toBe('By X1')
      expect(cells(table.querySelector('thead tr'))).toEqual(['X1', 'Office', '(blank)', 'Other values', 'Total'])
      expect([...table.querySelectorAll('tbody tr')].map(cells)).toEqual([
        ['child', '3', '1', '2', '6'],
        ['North', '0', '0', '5', '5'],
      ])
      expect(cells(table.querySelector('tfoot tr'))).toEqual(['Total', '3', '1', '7', '11'])
    })

    it('says how many instances are not shown and how many properties sit above the level', () => {
      askForReport(breakdown)

      expect(text()).toContain('4 more not shown')
      expect(text()).toContain('1 properties are assigned above X1, so they are not in this table')
    })

    it('leaves out the column of other values when the table shows every value', () => {
      const [table] = breakdown.tables
      askForReport({
        ...breakdown,
        tables: [{ ...table, totals: { ...table.totals, other: 0 }, more_rows: 0, not_at_level: 0 }],
      })

      expect(cells(element().querySelector('thead tr'))).toEqual(['X1', 'Office', '(blank)', 'Total'])
      expect(text()).not.toContain('more not shown')
    })

    it('has nothing to apply to the grid', () => {
      askForReport(breakdown)

      expect(button('Apply to grid')).toBeUndefined()
    })

    it('shows the ways a value is written, why they go together, and where each is used', () => {
      askForReport(inconsistencies)

      expect(text()).toContain('Inconsistencies in Property Type')
      expect(text()).toContain('Formatting')
      expect(text()).toContain('Same meaning')
      expect(text()).toContain('5 properties')
      expect(text()).toContain('“Office” 3')
      expect(text()).toContain('X1: child')
      expect(text()).toContain('“Offices” 2')
      expect(text()).toContain('X1: North, East and 3 more')
      expect(text()).toContain('2 more sets not shown')
      expect(text()).toContain('1 properties have no value')
      expect(text()).toContain('The model could not compare what the values mean.')
    })

    it('says when no values are written differently', () => {
      askForReport({ ...inconsistencies, groups: [], more_groups: 0, blank: 0, assumptions: [] })

      expect(text()).toContain('No inconsistencies were found among 8 distinct values')
      expect(element().querySelectorAll('li')).toHaveLength(0)
    })
  })

  it('clears the result and the conversation', () => {
    let cleared = 0
    component.cleared.subscribe(() => cleared++)
    askAndAnswer()

    button('Clear').click()
    fixture.detectChanges()

    expect(cleared).toBe(1)
    expect(element().textContent).not.toContain('12 of 340 properties match')
  })

  it("can't apply the result of another cycle than the grid shows", () => {
    askAndAnswer({ cycle_id: 4 })

    expect(button('Apply to grid').disabled).toBe(true)
    expect(element().textContent).toContain('This result is for a different cycle')
  })

  it('tells the page when it is closed', () => {
    let closed = 0
    component.closed.subscribe(() => closed++)

    element().querySelector<HTMLButtonElement>('button[aria-label="Close"]').click()

    expect(closed).toBe(1)
  })
})
