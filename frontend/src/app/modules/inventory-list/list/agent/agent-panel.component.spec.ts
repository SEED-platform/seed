import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { By } from '@angular/platform-browser'
import { of, Subject, throwError } from 'rxjs'
import type { MockedObject } from 'vitest'
import type { AgentEvent, AgentReport, AgentResult } from '@seed/api'
import { AgentService, forgetAgentSession } from '@seed/api'
import { AgentChatComponent } from '@seed/components'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentPanelComponent } from './agent-panel.component'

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

const EXAMPLES = [
  'Which buildings have EUI > 100?',
  'Which buildings have source EUI > 150?',
  'Which buildings are larger than 1,000,000 sqft?',
  'Which buildings have large summer energy use?',
  'Which buildings have boilers?',
]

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
    agentService = {
      askInventory: vi.fn().mockName('AgentService.askInventory'),
      getInventoryExamples: vi.fn().mockName('AgentService.getInventoryExamples'),
      exportInconsistencies: vi.fn().mockName('AgentService.exportInconsistencies'),
    } as unknown as MockedObject<AgentService>
    agentService.askInventory.mockReturnValue(answer)
    agentService.getInventoryExamples.mockReturnValue(of(EXAMPLES))
    await TestBed.configureTestingModule({
      imports: [
        AgentPanelComponent,
        MatIconTestingModule,
        getTranslocoTestingModule(),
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

    expect(agentService.askInventory).toHaveBeenCalledExactlyOnceWith({ orgId: 1, cycleId: 5, question: 'Which are large?', history, suggest: true })
  })

  describe('example questions', () => {
    it('are the questions the properties of the cycle have the data for', () => {
      expect(agentService.getInventoryExamples).toHaveBeenCalledExactlyOnceWith({ orgId: 1, cycleId: 5 })
      for (const question of EXAMPLES) expect(element().textContent).toContain(question)
    })

    it('leave out what the backend does not offer, such as boilers when no record mentions them', () => {
      agentService.getInventoryExamples.mockReturnValue(of(['Which buildings have EUI > 100?']))
      fixture = TestBed.createComponent(AgentPanelComponent)
      fixture.componentRef.setInput('orgId', 1)
      fixture.componentRef.setInput('cycleId', 6)
      fixture.detectChanges()

      expect(element().textContent).toContain('Which buildings have EUI > 100?')
      expect(element().textContent).not.toContain('Which buildings have boilers?')
      expect(element().textContent).not.toContain('Which buildings have large summer energy use?')
    })

    it('are asked for again when the cycle changes', () => {
      agentService.getInventoryExamples.mockReturnValue(of(['Which buildings have boilers?']))
      fixture.componentRef.setInput('cycleId', 6)
      fixture.detectChanges()

      expect(agentService.getInventoryExamples).toHaveBeenLastCalledWith({ orgId: 1, cycleId: 6 })
      expect(element().textContent).toContain('Which buildings have boilers?')
      expect(element().textContent).not.toContain('Which buildings have EUI > 100?')
    })

    it('are not asked for before there is a cycle, and none are shown', () => {
      agentService.getInventoryExamples.mockClear()
      fixture.componentRef.setInput('cycleId', 0)
      fixture.detectChanges()

      expect(agentService.getInventoryExamples).not.toHaveBeenCalled()
      expect(element().textContent).not.toContain('Try asking')
    })

    it('are not shown when they cannot be found, and the chat still works', () => {
      agentService.getInventoryExamples.mockReturnValue(of([] as string[]))
      fixture.componentRef.setInput('cycleId', 7)
      fixture.detectChanges()

      expect(element().textContent).not.toContain('Try asking')
      component.ask({ question: 'Which are large?', history: [] }).subscribe()
      expect(agentService.askInventory).toHaveBeenCalled()
    })
  })

  it('shows the result with its summary and how the question was read', () => {
    askAndAnswer()

    expect(element().textContent).toContain('Twelve buildings.')
    expect(element().textContent).toContain('12 of 340 properties match')
    expect(element().textContent).toContain('Site EUI > 100 kBtu/ft²/yr')
    expect(element().textContent).not.toContain('looked at')
  })

  describe('asking about the list', () => {
    const list = { filters: { city_2: { filterType: 'text', type: 'contains', filter: 'Denver' } }, exclude_view_ids: [4] }
    const checkbox = () => element().querySelector<HTMLInputElement>('mat-checkbox input')
    const lastAsked = () => agentService.askInventory.mock.lastCall[0]

    beforeEach(() => {
      fixture.componentRef.setInput('listNarrowed', true)
      fixture.componentRef.setInput('listScope', () => list)
      fixture.detectChanges()
    })

    it('offers to look at only the buildings of the list once it is narrowed, and is on by default', () => {
      expect(element().textContent).toContain('Only the buildings in the current list')
      expect(checkbox().checked).toBe(true)

      fixture.componentRef.setInput('listNarrowed', false)
      fixture.detectChanges()
      expect(checkbox()).toBeNull()
    })

    it('asks about the list as the grid has it when the question is asked', () => {
      component.ask({ question: 'Which are large?', history: [] }).subscribe()

      expect(lastAsked()).toEqual({ orgId: 1, cycleId: 5, question: 'Which are large?', history: [], suggest: true, list })
    })

    it('asks about every building when the user turns it off, and again about the list when on', () => {
      checkbox().click()
      fixture.detectChanges()
      component.ask({ question: 'Which are large?', history: [] }).subscribe()
      expect(lastAsked()).not.toHaveProperty('list')

      checkbox().click()
      fixture.detectChanges()
      component.ask({ question: 'Which are large?', history: [] }).subscribe()
      expect(lastAsked()).toHaveProperty('list', list)
    })

    it('asks about every building when the list is not narrowed, whatever the checkbox says', () => {
      fixture.componentRef.setInput('listNarrowed', false)
      component.ask({ question: 'Which are large?', history: [] }).subscribe()
      expect(lastAsked()).not.toHaveProperty('list')

      fixture.componentRef.setInput('listNarrowed', true)
      fixture.componentRef.setInput('listScope', () => null)
      component.ask({ question: 'Which are large?', history: [] }).subscribe()
      expect(lastAsked()).not.toHaveProperty('list')
    })

    it('says on the result that only the list was looked at', () => {
      askAndAnswer({ in_list: true, total: 40 })

      expect(element().textContent).toContain('12 of 40 properties match')
      expect(element().textContent).toContain('Only the buildings in the list were looked at.')
    })
  })

  it('says what was assumed, and what of the question was not applied', () => {
    askAndAnswer({ assumptions: ['“large” was read as the top 10%'], could_not_express: 'the East region' })

    expect(element().textContent).toContain('“large” was read as the top 10%')
    expect(element().textContent).toContain('Not applied from your question: the East region')
  })

  it('says nothing about it when all of the question was applied', () => {
    askAndAnswer({ assumptions: [], could_not_express: '' })

    expect(element().textContent).not.toContain('Not applied')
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
      export: { field: 'property_type_2', sets: [{ basis: ['formatting', 'meaning'], values: ['Office', 'Offices'] }], view_ids: null },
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

    it('says what of the question it did not apply', () => {
      askForReport({ ...breakdown, could_not_express: 'the East region' })

      expect(element().textContent).toContain('Not applied from your question: the East region')
    })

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

    describe('export', () => {
      let downloads: { name: string; blob: Blob }[]

      beforeEach(() => {
        downloads = []
        vi.useFakeTimers() // keeps the deferred revoke of the file's address from outliving the spies
        vi.spyOn(URL, 'createObjectURL').mockImplementation((blob) => {
          downloads.push({ name: '', blob: blob as Blob })
          return 'blob:test'
        })
        vi.spyOn(URL, 'revokeObjectURL').mockReturnValue(undefined)
        vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
          downloads[downloads.length - 1].name = this.download
        })
      })

      afterEach(() => {
        vi.useRealTimers()
      })

      it('saves the table of a breakdown as it is shown, named for the field and the level', async () => {
        askForReport(breakdown)

        button('Download as CSV').click()

        expect(downloads.map(({ name }) => name)).toEqual(['property-type-by-x1.csv'])
        expect(await downloads[0].blob.text()).toBe(
          ['"X1","Office","(blank)","Other values","Total"', '"child","3","1","2","6"', '"North","0","0","5","5"', '"Total","3","1","7","11"'].join(
            '\n',
          ),
        )
      })

      it('has no table to save in a report of the values written differently', () => {
        askForReport(inconsistencies)

        expect(button('Download as CSV')).toBeUndefined()
      })

      it('is offered for the values written differently, with nothing to fix in a breakdown or a report without sets', () => {
        askForReport(breakdown)
        expect(button('Export CSV')).toBeUndefined()

        askForReport({ ...inconsistencies, export: null })
        expect(button('Export CSV')).toBeUndefined()

        askForReport(inconsistencies)
        expect(button('Export CSV')).toBeDefined()
      })

      it('saves the properties of every set of the report, named for its field', async () => {
        agentService.exportInconsistencies.mockReturnValue(of(new Blob(['Property View ID\n1'])))
        askForReport(inconsistencies)

        button('Export CSV').click()

        expect(agentService.exportInconsistencies).toHaveBeenCalledExactlyOnceWith({
          orgId: 1,
          cycleId: 5,
          data: inconsistencies.export,
        })
        expect(downloads.map(({ name }) => name)).toEqual(['property-type-inconsistencies.csv'])
        expect(await downloads[0].blob.text()).toBe('Property View ID\n1')
      })

      it('cannot be asked again while the file is being made', () => {
        const file = new Subject<Blob>()
        agentService.exportInconsistencies.mockReturnValue(file)
        askForReport(inconsistencies)

        button('Export CSV').click()
        fixture.detectChanges()
        expect(button('Export CSV').disabled).toBe(true)
        button('Export CSV').click()
        expect(agentService.exportInconsistencies).toHaveBeenCalledTimes(1)

        file.next(new Blob(['x']))
        file.complete()
        fixture.detectChanges()
        expect(button('Export CSV').disabled).toBe(false)
      })

      it('saves nothing, and can be asked again, when the file cannot be made', () => {
        agentService.exportInconsistencies.mockReturnValue(throwError(() => new Error('down')))
        askForReport(inconsistencies)

        button('Export CSV').click()
        fixture.detectChanges()

        expect(downloads).toEqual([])
        expect(button('Export CSV').disabled).toBe(false)
      })
    })

    it.each([
      ['a breakdown', breakdown],
      ['inconsistencies', inconsistencies],
    ])('shows no placeholders for %s, even for text a language has no translation for', (_name, report) => {
      askForReport(report)

      expect(text()).not.toContain('{{')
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

  describe('full screen', () => {
    const toggle = () => element().querySelector<HTMLButtonElement>('button[aria-label="Full screen"], button[aria-label="Exit full screen"]')
    let toggled: boolean[]

    beforeEach(() => {
      toggled = []
      component.expandToggled.subscribe((expanded) => toggled.push(expanded))
    })

    it('asks the page to fill the page from the side, and to go back from the page', () => {
      expect(toggle().getAttribute('aria-label')).toBe('Full screen')
      toggle().click()

      fixture.componentRef.setInput('expanded', true)
      fixture.detectChanges()
      expect(toggle().getAttribute('aria-label')).toBe('Exit full screen')
      toggle().click()

      expect(toggled).toEqual([true, false])
    })

    it('has no line at its left, and a column to read in, when it fills the page', () => {
      const section = element().querySelector('section')
      const chat = element().querySelector('seed-agent-chat')
      expect([section.classList.contains('border-l'), chat.classList.contains('max-w-5xl')]).toEqual([true, false])

      fixture.componentRef.setInput('expanded', true)
      fixture.detectChanges()

      expect([section.classList.contains('border-l'), chat.classList.contains('max-w-5xl')]).toEqual([false, true])
    })

    it('goes back to the side with Escape, but only from full screen', () => {
      const press = () => {
        element().querySelector('section').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
      }
      press()
      expect(toggled).toEqual([])

      fixture.componentRef.setInput('expanded', true)
      fixture.detectChanges()
      press()

      expect(toggled).toEqual([false])
    })

    it('leaves an Escape that something else took, such as a closing menu', () => {
      fixture.componentRef.setInput('expanded', true)
      fixture.detectChanges()
      const event = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
      event.preventDefault()

      element().querySelector('section').dispatchEvent(event)

      expect(toggled).toEqual([])
    })
  })

  describe('kept conversation', () => {
    const open = ({ orgId = 1, orgUserId = 7 } = {}) => {
      fixture = TestBed.createComponent(AgentPanelComponent)
      component = fixture.componentInstance
      fixture.componentRef.setInput('orgId', orgId)
      fixture.componentRef.setInput('orgUserId', orgUserId)
      fixture.componentRef.setInput('cycleId', 5)
      fixture.detectChanges()
      return fixture.debugElement.query(By.directive(AgentChatComponent)).componentInstance as AgentChatComponent
    }
    const finish = (chat: AgentChatComponent, question: string) => {
      chat.send(question)
      answer.next({ type: 'token', text: 'Twelve buildings.' })
      answer.next({ type: 'done' })
      fixture.detectChanges()
    }

    afterEach(() => {
      forgetAgentSession(7)
    })

    it('is shown again when the user comes back to the list', () => {
      finish(open(), 'Which buildings have EUI > 100?')
      fixture.destroy()

      const chat = open()

      expect(chat.messages().map(({ text }) => text)).toEqual(['Which buildings have EUI > 100?', 'Twelve buildings.'])
      expect(element().textContent).toContain('Twelve buildings.')
    })

    it('is not shown to the user in another organization, whose answers are about other records', () => {
      finish(open(), 'Which buildings have EUI > 100?')
      fixture.destroy()

      expect(open({ orgId: 2 }).messages()).toEqual([])
    })

    it('is kept only for a user the page knows', () => {
      finish(open({ orgUserId: null }), 'Which buildings have EUI > 100?')
      fixture.destroy()

      expect(open().messages()).toEqual([])
    })

    it('is forgotten when the organization changes, and not when the page first knows it', () => {
      const chat = open()
      finish(chat, 'Which buildings have EUI > 100?')

      fixture.componentRef.setInput('orgId', 1)
      fixture.detectChanges()
      expect(chat.messages()).toHaveLength(2)

      fixture.componentRef.setInput('orgId', 2)
      fixture.detectChanges()
      expect(chat.messages()).toEqual([])
    })

    it('is forgotten when the user clears it', () => {
      const chat = open()
      finish(chat, 'Which buildings have EUI > 100?')

      chat.clear()
      fixture.destroy()

      expect(open().messages()).toEqual([])
    })
  })
})
