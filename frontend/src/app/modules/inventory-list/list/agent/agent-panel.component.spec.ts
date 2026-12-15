import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { By } from '@angular/platform-browser'
import { Subject } from 'rxjs'
import type { MockedObject } from 'vitest'
import type { AgentEvent, AgentResult } from '@seed/api'
import { AgentService } from '@seed/api'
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
        getTranslocoTestingModule({ '{{count}} of {{total}} properties match': '{{count}} of {{total}} properties match', Close: 'Close' }),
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
