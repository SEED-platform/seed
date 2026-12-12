import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { By } from '@angular/platform-browser'
import { Subject } from 'rxjs'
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
}

describe('AgentPanelComponent', () => {
  let fixture: ComponentFixture<AgentPanelComponent>
  let component: AgentPanelComponent
  let agentService: jasmine.SpyObj<AgentService>
  let answer: Subject<AgentEvent>

  const element = () => fixture.nativeElement as HTMLElement
  const button = (label: string) => [...element().querySelectorAll('button')].find((item) => item.textContent.trim() === label)

  // Asks a question and gets a result back
  const askAndAnswer = (cycleId = 5) => {
    const chat = fixture.debugElement.query(By.directive(AgentChatComponent)).componentInstance as AgentChatComponent
    chat.send('Which buildings have EUI > 100?')
    answer.next({ type: 'token', text: 'Twelve buildings.' })
    answer.next({ type: 'result', ...result, cycle_id: cycleId })
    answer.next({ type: 'done' })
    fixture.detectChanges()
  }

  beforeEach(async () => {
    answer = new Subject<AgentEvent>()
    agentService = jasmine.createSpyObj<AgentService>('AgentService', ['askInventory'])
    agentService.askInventory.and.returnValue(answer)
    await TestBed.configureTestingModule({
      imports: [AgentPanelComponent, MatIconTestingModule, getTranslocoTestingModule({ '{{count}} of {{total}} properties match': '{{count}} of {{total}} properties match', Close: 'Close' })],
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

    expect(agentService.askInventory).toHaveBeenCalledOnceWith({ orgId: 1, cycleId: 5, question: 'Which are large?', history })
  })

  it('offers example questions', () => {
    expect(element().textContent).toContain('Which buildings have EUI > 100?')
    expect(element().textContent).toContain('Which buildings have large summer energy use?')
  })

  it('shows the result with its summary and how the question was read', () => {
    askAndAnswer()

    expect(element().textContent).toContain('Twelve buildings.')
    expect(element().textContent).toContain('12 of 340 properties match')
    expect(element().textContent).toContain('Site EUI > 100 kBtu/ft²/yr')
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
    askAndAnswer(4)

    expect(button('Apply to grid').disabled).toBeTrue()
    expect(element().textContent).toContain('This result is for a different cycle')
  })

  it('tells the page when it is closed', () => {
    let closed = 0
    component.closed.subscribe(() => closed++)

    element().querySelector<HTMLButtonElement>('button[aria-label="Close"]').click()

    expect(closed).toBe(1)
  })
})
