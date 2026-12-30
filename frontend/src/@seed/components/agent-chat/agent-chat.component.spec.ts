import { Component } from '@angular/core'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { By } from '@angular/platform-browser'
import type { Chart } from 'chart.js'
import type { Observable } from 'rxjs'
import { of, Subject } from 'rxjs'
import type { Mock } from 'vitest'
import type { AgentChangePointModel, AgentEvent } from '@seed/api'
import { newAgentTurn } from '@seed/api'
import { ConfigService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentChartComponent, AgentPlotExportService, CHART_LIBRARY } from '../agent-chart'
import { AgentChatPrintService } from './agent-chat-print.service'
import type { AgentChatMessage, AgentChatRequest, AgentChatStore } from './agent-chat.component'
import { AGENT_HISTORY_LIMIT, AgentChatComponent } from './agent-chat.component'

describe('AgentChatComponent', () => {
  let fixture: ComponentFixture<AgentChatComponent>
  let component: AgentChatComponent
  // The streams of the answers asked for, and the requests that asked
  let answers: Subject<AgentEvent>[]
  let requests: AgentChatRequest[]
  // What saving a plot asks of the export, which needs a canvas that jsdom has not
  let plotExport: { downloadAll: Mock<AgentPlotExportService['downloadAll']> }
  let printing: { print: Mock<AgentChatPrintService['print']> }

  const element = () => fixture.nativeElement as HTMLElement
  const text = () => element().textContent.replace(/\s+/g, ' ')

  const emit = (...events: AgentEvent[]) => {
    for (const event of events) answers.at(-1).next(event)
    fixture.detectChanges()
  }

  const answer = (content: string) => {
    emit({ type: 'token', text: content }, { type: 'done' })
    answers.at(-1).complete()
  }

  const type = (question: string) => {
    component.question.setValue(question)
    fixture.detectChanges()
  }

  beforeEach(async () => {
    answers = []
    requests = []
    plotExport = { downloadAll: vi.fn<AgentPlotExportService['downloadAll']>().mockResolvedValue(undefined) }
    printing = { print: vi.fn<AgentChatPrintService['print']>().mockResolvedValue(undefined) }
    await TestBed.configureTestingModule({
      imports: [AgentChatComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        { provide: ConfigService, useValue: { scheme$: of('light') } },
        { provide: AgentPlotExportService, useValue: plotExport },
        { provide: AgentChatPrintService, useValue: printing },
        // jsdom has no canvas for a chart in an answer to draw on
        { provide: CHART_LIBRARY, useValue: () => new Promise<typeof Chart>(() => undefined) },
      ],
    }).compileComponents()

    fixture = TestBed.createComponent(AgentChatComponent)
    component = fixture.componentInstance
    fixture.componentRef.setInput('ask', (request: AgentChatRequest) => {
      const stream = new Subject<AgentEvent>()
      requests.push(request)
      answers.push(stream)
      return stream
    })
    fixture.detectChanges()
  })

  it('appends the question and shows the answer as it streams in', () => {
    type('What boiler?')
    component.send()
    fixture.detectChanges()

    expect(component.messages().map(({ role, text: content }) => [role, content])).toEqual([
      ['user', 'What boiler?'],
      ['assistant', ''],
    ])
    expect(component.streaming()).toBe(true)
    expect(component.question.disabled).toBe(true)
    expect(component.question.value).toBe('')

    emit({ type: 'status', text: 'Searching: boiler' })
    expect(component.statusText()).toBe('Searching: boiler')
    expect(text()).toContain('Searching: boiler')

    emit({ type: 'token', text: 'It is ' }, { type: 'token', text: 'a Trane [1].' })
    expect(component.messages()[1].text).toBe('It is a Trane [1].')
    expect(text()).toContain('It is a Trane')
    expect(component.statusText()).toBe('')

    emit({ type: 'done' })
    expect(component.streaming()).toBe(false)
    expect(component.question.enabled).toBe(true)
  })

  it('shows an error event in the conversation', () => {
    component.send('Anything?')
    emit({ type: 'error', message: 'The language model is not reachable' })

    expect(component.messages()[1].error).toBe('The language model is not reachable')
    expect(text()).toContain('The language model is not reachable')
    expect(component.streaming()).toBe(false)
  })

  it('shows each chart of an answer under its text', () => {
    type('Plot site EUI and gross floor area over time')
    component.send()
    const points = [{ cycle_id: 1, cycle: '2021', start: '2021-01-01', value: 100 }]
    emit(
      { type: 'chart', field: 'Site EUI', field_id: 'site_eui_1', unit: '', points },
      { type: 'chart', field: 'Gross Floor Area', field_id: 'gross_floor_area_2', unit: 'ft²', points },
      { type: 'token', text: 'Both held.' },
      { type: 'done' },
    )

    const charts = [...element().querySelectorAll('seed-agent-chart')]
    expect(charts.map((chart) => chart.querySelector('figcaption').textContent.trim())).toEqual(['Site EUI by cycle', 'Gross Floor Area by cycle'])
    const answer = element().querySelector('seed-agent-message:last-of-type')
    expect(answer.compareDocumentPosition(charts[0]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(element().querySelectorAll('seed-agent-chart')).toHaveLength(2)
  })

  describe('saving the conversation', () => {
    const pdfButton = () => element().querySelector<HTMLButtonElement>('button[aria-label="Save conversation as PDF"]')

    it('prints the whole conversation once there is one and no answer is coming', async () => {
      fixture.componentRef.setInput('subject', 'Main Street Tower')
      expect(pdfButton().disabled).toBe(true)

      type('Create a change-point model')
      component.send()
      emit({ type: 'token', text: 'A heating model.' })
      expect(pdfButton().disabled).toBe(true)
      emit({ type: 'done' })
      answers.at(-1).complete()
      fixture.detectChanges()

      pdfButton().click()

      await vi.waitFor(() => {
        expect(printing.print).toHaveBeenCalledOnce()
      })
      const [{ messages, subject }] = printing.print.mock.lastCall
      expect(messages.map(({ role, text }) => [role, text])).toEqual([
        ['user', 'Create a change-point model'],
        ['assistant', 'A heating model.'],
      ])
      expect(subject).toBe('Main Street Tower')
    })
  })

  describe('saving plots', () => {
    const points = [{ cycle_id: 1, cycle: '2021', start: '2021-01-01', value: 100 }]
    const chart = (field: string, field_id: string): AgentEvent => ({ type: 'chart', field, field_id, unit: '', points })
    const allButton = () => [...element().querySelectorAll('button')].find((item) => item.textContent.trim() === 'Download all plots')

    it('saves all the plots of an answer as one file, named for the property and the question', async () => {
      fixture.componentRef.setInput('subject', 'Main Street Tower')
      type('Plot site EUI and gross floor area over time')
      component.send()
      emit(chart('Site EUI', 'site_eui_1'), chart('Gross Floor Area', 'gross_floor_area_2'), { type: 'token', text: 'Both held.' }, { type: 'done' })

      allButton().click()

      await vi.waitFor(() => {
        expect(plotExport.downloadAll).toHaveBeenCalledOnce()
      })
      const [{ plots, subject, zipBase }] = plotExport.downloadAll.mock.lastCall
      expect(plots.charts.map(({ field }) => field)).toEqual(['Site EUI', 'Gross Floor Area'])
      expect(plots.distributions).toEqual([])
      expect(subject).toBe('Main Street Tower')
      expect(zipBase).toBe('main-street-tower-plot-site-eui-and-gross-floor-area-over-time-plots')
    })

    it('counts both plots of meter data with models, and saves them with the answer', async () => {
      const model: AgentChangePointModel = {
        fuel: 'Natural Gas',
        kind: '3PH',
        intercept: 100,
        heating_slope: 20,
        heating_change_point: 60,
        cooling_slope: null,
        cooling_change_point: null,
        r2: 0.95,
        cv_rmse: 0.08,
        months: 24,
        points: [{ month: '2023-01', temperature: 30, value: 700 }],
        line: [{ temperature: 30, value: 700 }],
      }
      const meterChart = (models: AgentChangePointModel[]): AgentEvent => ({
        type: 'meter_chart',
        unit: 'kBtu',
        temperature_unit: '°F',
        weather: null,
        fuels: ['Natural Gas'],
        months: [{ month: '2023-01', label: 'Jan 2023', partial: false, temperature: 30, values: { 'Natural Gas': 21700 } }],
        models,
      })
      type('Create a change-point model')
      component.send()
      emit(meterChart([model]), { type: 'token', text: 'A heating model.' }, { type: 'done' })

      allButton().click()

      await vi.waitFor(() => {
        expect(plotExport.downloadAll).toHaveBeenCalledOnce()
      })
      const [{ plots }] = plotExport.downloadAll.mock.lastCall
      expect(plots.images.map(({ title }) => title)).toEqual([
        'Metered energy by month',
        'Change-point models: average daily use against outdoor temperature',
      ])

      // The months alone are one plot, which has its own download
      type('Plot the meter data')
      component.send()
      emit(meterChart([]), { type: 'token', text: 'Gas use by month.' }, { type: 'done' })
      expect(component.plotCount(component.messages().at(-1))).toBe(1)
    })

    it('leaves a single plot to its own download', () => {
      type('Plot site EUI over time')
      component.send()
      emit(chart('Site EUI', 'site_eui_1'), { type: 'token', text: 'It held.' }, { type: 'done' })

      expect(allButton()).toBeUndefined()
      expect(element().querySelector('seed-agent-chart').textContent).toContain('Download plot')
    })

    it('waits for the answer to end, as plots can still come', () => {
      type('Plot site EUI and gross floor area over time')
      component.send()
      emit(chart('Site EUI', 'site_eui_1'), chart('Gross Floor Area', 'gross_floor_area_2'))

      expect(allButton()).toBeUndefined()

      emit({ type: 'done' })
      expect(allButton()).toBeDefined()
    })

    it("names the plots' files after the subject", () => {
      fixture.componentRef.setInput('subject', 'Main Street Tower')
      type('Plot site EUI over time')
      component.send()
      emit(chart('Site EUI', 'site_eui_1'), { type: 'done' })

      expect((fixture.debugElement.query(By.directive(AgentChartComponent)).componentInstance as AgentChartComponent).subject()).toBe(
        'Main Street Tower',
      )
    })
  })

  it('shows each distribution of an answer under its text, as a chart', () => {
    type('Where are my buildings compared with national benchmarks for each property type?')
    component.send()
    const distribution = {
      type: 'distribution' as const,
      title: 'Office',
      metric: 'Site EUI',
      unit: 'kBtu/ft²/year',
      x: [20, 40],
      density: [0.01, 0.02],
      percentiles: { 5: 25, 25: 38, 50: 47, 75: 60, 95: 100 },
      benchmark: {
        type: 'Office',
        level: 'subcategory' as const,
        size: 'All',
        age: 'All',
        sample: '100-249',
        year: 2023,
        source: 'ENERGY STAR Data Explorer',
        relaxed: [],
        compared_with: 'Office buildings',
      },
      marker: null,
      histogram: null,
      buildings: null,
    }
    emit(distribution, { ...distribution, benchmark: { ...distribution.benchmark, compared_with: 'Retail buildings' } }, { type: 'token', text: 'Here.' }, { type: 'done' })

    const charts = [...element().querySelectorAll('seed-agent-distribution')]
    expect(charts.map((chart) => chart.querySelector('figcaption span').textContent.trim())).toEqual(['Site EUI among Office buildings', 'Site EUI among Retail buildings'])
    const answer = element().querySelector('seed-agent-message:last-of-type')
    expect(answer.compareDocumentPosition(charts[0]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  describe('suggested questions', () => {
    // They follow the answer, which is done by then
    const suggest = (...questions: string[]) => {
      emit({ type: 'token', text: 'Twelve buildings.' }, { type: 'done' }, { type: 'suggestions', questions })
    }
    const chips = () => [...element().querySelectorAll<HTMLButtonElement>('[aria-labelledby="agent-chat-suggestions-label"] button')]

    beforeEach(() => {
      type('Which buildings have EUI > 100?')
      component.send()
    })

    it('are offered under the conversation when they arrive, after the answer is done', () => {
      emit({ type: 'token', text: 'Twelve buildings.' }, { type: 'done' })
      expect(chips()).toEqual([])
      expect(component.question.enabled).toBe(true) // the answer is not held up for them

      emit({ type: 'suggestions', questions: ['Which have boilers?'] })
      expect(chips().map((chip) => chip.textContent.trim())).toEqual(['Which have boilers?'])
      expect(text()).toContain('Follow-up questions')
    })

    it('are not shown for an answer that is already replaced by another question', () => {
      emit({ type: 'token', text: 'Twelve buildings.' }, { type: 'done' })
      const first = answers.at(-1)
      type('Which have chillers?')
      component.send()
      fixture.detectChanges()

      first.next({ type: 'suggestions', questions: ['Which have boilers?'] }) // the first stream is still open
      fixture.detectChanges()
      expect(chips()).toEqual([])
      expect(component.messages()[1].suggestions).toEqual([])
    })

    it('ask the question that is clicked, as typed', () => {
      suggest('Which have boilers?', 'Give me a breakdown of property types')
      chips()[1].click()
      fixture.detectChanges()

      expect(requests.at(-1).question).toBe('Give me a breakdown of property types')
      expect(component.messages().at(-2)).toEqual(expect.objectContaining({ role: 'user', text: 'Give me a breakdown of property types' }))
    })

    it('go when another question is asked, and are only those of the latest answer', () => {
      suggest('Which have boilers?')
      answers.at(-1).complete()
      type('Which have chillers?')
      component.send()
      fixture.detectChanges()
      expect(chips()).toEqual([])

      emit({ type: 'token', text: 'None.' }, { type: 'done' })
      expect(chips()).toEqual([]) // the first answer's are not offered again
    })

    it('are not offered after an error, or when there are none', () => {
      emit({ type: 'suggestions', questions: ['Which have boilers?'] }, { type: 'error', message: 'The model stopped' })
      expect(chips()).toEqual([])

      component.reset()
      type('Which have EUI > 100?')
      component.send()
      emit({ type: 'token', text: 'Twelve buildings.' }, { type: 'done' })
      expect(chips()).toEqual([])
      expect(text()).not.toContain('Follow-up questions')
    })
  })

  it('sends only non-empty questions, one at a time', () => {
    component.send('   ')
    expect(requests).toEqual([])

    component.send('First')
    component.send('Second')
    expect(requests.map(({ question }) => question)).toEqual(['First'])
  })

  it('sends a question when Enter is pressed, but not with Shift', () => {
    type('Hello?')
    const textarea = element().querySelector('textarea')

    textarea.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', shiftKey: true, cancelable: true }))
    expect(requests).toEqual([])

    const enter = new KeyboardEvent('keydown', { key: 'Enter', cancelable: true })
    textarea.dispatchEvent(enter)
    expect(requests.map(({ question }) => question)).toEqual(['Hello?'])
    expect(enter.defaultPrevented).toBe(true)
  })

  it('sends the answered questions as history, the latest few', () => {
    for (let index = 1; index <= 5; index++) {
      component.send(`Question ${index}`)
      answer(`Answer ${index}`)
    }
    component.send('Question 6')

    const { history } = requests.at(-1)
    expect(history.length).toBe(AGENT_HISTORY_LIMIT)
    expect(history.map(({ content }) => content)).toEqual(['Question 3', 'Answer 3', 'Question 4', 'Answer 4', 'Question 5', 'Answer 5'])
    expect(history.map(({ role }) => role)).toEqual(['user', 'assistant', 'user', 'assistant', 'user', 'assistant'])
  })

  it('leaves a failed answer, and its question, out of the history', () => {
    component.send('Fails')
    emit({ type: 'error', message: 'Nope' })
    component.send('Works')
    answer('Fine')
    component.send('Next')

    expect(requests.at(-1).history).toEqual([
      { role: 'user', content: 'Works' },
      { role: 'assistant', content: 'Fine' },
    ])
  })

  it('stops an answer, keeping its text, and cancels the request', () => {
    component.send('Long one')
    emit({ type: 'token', text: 'Partial' })
    expect(answers.at(-1).observed).toBe(true)

    component.stop()
    fixture.detectChanges()

    expect(answers.at(-1).observed).toBe(false)
    expect(component.streaming()).toBe(false)
    expect(component.messages()[1]).toEqual(expect.objectContaining({ text: 'Partial', stopped: true, done: true }))
    expect(text()).toContain('Stopped')
  })

  describe('reset', () => {
    it('sends no history after reset, and cancels the request under way', () => {
      component.send('First')
      answer('First answer')
      component.send('Second')
      emit({ type: 'token', text: 'Partial' })
      const inFlight = answers.at(-1)
      expect(inFlight.observed).toBe(true)

      component.reset()
      fixture.detectChanges()

      expect(inFlight.observed).toBe(false)
      expect(component.messages()).toEqual([])
      expect(component.streaming()).toBe(false)
      expect(component.question.enabled).toBe(true)

      component.send('Third')
      expect(requests.at(-1)).toEqual({ question: 'Third', history: [] })
    })

    it('ignores the events of a request that was reset, even if its stream goes on', () => {
      // A stream that doesn't stop when unsubscribed from, as an RxJS one does
      let observer: { next: (event: AgentEvent) => void; complete: () => void }
      const stubborn = {
        subscribe: (subscribed: typeof observer) => {
          observer = subscribed
          return { unsubscribe: () => undefined }
        },
      } as unknown as Observable<AgentEvent>
      fixture.componentRef.setInput('ask', () => stubborn)
      component.send('First')
      const first = observer

      component.reset()
      component.send('Second')
      first.next({ type: 'token', text: 'LATE' })
      first.complete()
      fixture.detectChanges()

      expect(component.messages().map(({ text: content }) => content)).toEqual(['Second', ''])
      expect(component.streaming()).toBe(true)
    })
  })

  it('clears the conversation', () => {
    component.send('One')
    answer('Two')
    component.clear()

    expect(component.messages()).toEqual([])
  })

  it('offers example questions until the conversation starts, and asks one when chosen', () => {
    fixture.componentRef.setInput('examples', ['Which buildings are large?'])
    fixture.detectChanges()

    const chip = element().querySelector<HTMLButtonElement>('[role=group] button')
    expect(chip.textContent.trim()).toBe('Which buildings are large?')
    chip.click()
    fixture.detectChanges()

    expect(requests.map(({ question }) => question)).toEqual(['Which buildings are large?'])
    expect(element().querySelector('[role=group] button')).toBeNull()
  })

  describe('actions', () => {
    const REPORT = 'Recommend energy efficiency measures'
    let advise: Mock<(request: AgentChatRequest) => Subject<AgentEvent>>
    let reports: Subject<AgentEvent>[]

    const actionButton = () => [...element().querySelectorAll('button')].find((item) => item.textContent.trim() === REPORT)

    beforeEach(() => {
      reports = []
      advise = vi
        .fn<(request: AgentChatRequest) => Subject<AgentEvent>>()
        .mockName('advise')
        .mockImplementation(() => {
          const stream = new Subject<AgentEvent>()
          reports.push(stream)
          return stream
        })
      fixture.componentRef.setInput('actions', [{ label: REPORT, ask: advise }])
      fixture.detectChanges()
    })

    it('asks for the report like a question, with its label as the question', () => {
      actionButton().click()
      fixture.detectChanges()

      // Not the chat's own request
      expect(requests).toEqual([])
      expect(advise).toHaveBeenCalledExactlyOnceWith({ question: REPORT, history: [] })
      expect(component.messages().map(({ role, text: content }) => [role, content])).toEqual([
        ['user', REPORT],
        ['assistant', ''],
      ])

      reports[0].next({ type: 'status', text: 'Reviewing systems' })
      reports[0].next({ type: 'token', text: '## Candidate measures' })
      fixture.detectChanges()
      expect(component.messages()[1].text).toBe('## Candidate measures')
      expect(text()).toContain('Candidate measures')
    })

    it('is offered with the example questions, like them, until the conversation starts', () => {
      fixture.componentRef.setInput('examples', ['Which buildings are large?'])
      fixture.detectChanges()

      const chips = [...element().querySelectorAll<HTMLButtonElement>('[aria-labelledby="agent-chat-examples-label"] button')]
      expect(chips.map((chip) => chip.textContent.trim())).toEqual([REPORT, 'Which buildings are large?'])
      // Not a row of buttons of its own
      expect(element().querySelector('[aria-label="Actions"]')).toBeNull()

      chips[0].click()
      fixture.detectChanges()
      expect(element().querySelector('[aria-labelledby="agent-chat-examples-label"]')).toBeNull()
    })

    it('is offered when there are no example questions', () => {
      expect(element().querySelector('#agent-chat-examples-label')).not.toBeNull()
      expect(actionButton()).toBeDefined()
    })

    it('is not asked for while an answer streams', () => {
      component.send('A question')
      fixture.detectChanges()
      component.runAction({ action: { label: REPORT, ask: advise }, text: REPORT })

      expect(advise).not.toHaveBeenCalled()
    })

    it('is disabled when the agent is not available', () => {
      fixture.componentRef.setInput('disabled', true)
      fixture.detectChanges()

      expect(actionButton().disabled).toBe(true)
    })

    it("shows the report's error", () => {
      actionButton().click()
      reports[0].next({ type: 'error', message: 'The agent is not available' })
      fixture.detectChanges()

      expect(component.messages()[1].error).toBe('The agent is not available')
      expect(component.streaming()).toBe(false)
    })
  })

  it("doesn't ask while disabled", () => {
    fixture.componentRef.setInput('disabled', true)
    fixture.detectChanges()
    component.send('Hello')

    expect(requests).toEqual([])
    expect(component.canSend()).toBe(false)
  })
})

// Content the page projects is shown once, in the empty conversation; only a `#agentMessage` template repeats under answers
@Component({
  imports: [AgentChatComponent],
  template: `
    <seed-agent-chat [ask]="ask">
      <div seedAgentChatEmpty>
        @if (showNote) {
          <p class="note">Note</p>
        }
      </div>
      <ng-template #agentMessage let-message><p class="under-answer">{{ message.role }}</p></ng-template>
    </seed-agent-chat>
  `,
})
class AgentChatHostComponent {
  showNote = true
  ask = () => new Subject<AgentEvent>()
}

describe('AgentChatComponent projected content', () => {
  it('does not mistake a control-flow block in the empty state for the message template', async () => {
    await TestBed.configureTestingModule({
      imports: [AgentChatHostComponent, MatIconTestingModule, getTranslocoTestingModule()],
    }).compileComponents()
    const fixture = TestBed.createComponent(AgentChatHostComponent)
    fixture.detectChanges()
    const element = fixture.nativeElement as HTMLElement
    expect(element.querySelectorAll('.note').length).toBe(1)

    const chat = fixture.debugElement.query((debug) => debug.name === 'seed-agent-chat').componentInstance as AgentChatComponent
    chat.send('Hello')
    fixture.detectChanges()

    expect(element.querySelectorAll('.note').length).toBe(0)
    // Under the answer, not the question
    expect(element.querySelectorAll('.under-answer').length).toBe(1)
  })
})

describe('AgentChatComponent kept conversation', () => {
  let saved: AgentChatMessage[][]
  let kept: AgentChatMessage[]
  let stream: Subject<AgentEvent>
  let requests: AgentChatRequest[]

  const message = (id: number, role: 'assistant' | 'user', content: string, changes: Partial<AgentChatMessage> = {}): AgentChatMessage => ({
    ...newAgentTurn(),
    id,
    role,
    text: content,
    done: true,
    stopped: false,
    ...changes,
  })

  const open = () => {
    const fixture = TestBed.createComponent(AgentChatComponent)
    fixture.componentRef.setInput('ask', (request: AgentChatRequest) => {
      requests.push(request)
      stream = new Subject<AgentEvent>()
      return stream
    })
    fixture.componentRef.setInput('store', {
      load: () => kept,
      save: (messages: AgentChatMessage[]) => {
        saved.push(messages)
      },
    } satisfies AgentChatStore)
    fixture.detectChanges()
    return { fixture, chat: fixture.componentInstance }
  }

  beforeEach(async () => {
    saved = []
    kept = [message(1, 'user', 'Which have boilers?'), message(2, 'assistant', 'Three do.')]
    requests = []
    await TestBed.configureTestingModule({
      imports: [AgentChatComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        { provide: ConfigService, useValue: { scheme$: of('light') } },
        { provide: CHART_LIBRARY, useValue: () => new Promise<typeof Chart>(() => undefined) },
      ],
    }).compileComponents()
  })

  it('shows the conversation the user left, and goes on from it', () => {
    const { fixture, chat } = open()

    expect(chat.messages().map(({ role, text }) => [role, text])).toEqual([
      ['user', 'Which have boilers?'],
      ['assistant', 'Three do.'],
    ])
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Three do.')

    chat.send('And chillers?')

    // the question has the earlier ones as its history, and its messages do not take the ids of the kept ones
    expect(requests[0].history).toEqual([
      { role: 'user', content: 'Which have boilers?' },
      { role: 'assistant', content: 'Three do.' },
    ])
    expect(new Set(chat.messages().map(({ id }) => id)).size).toBe(4)
  })

  it('keeps nothing until an answer ends, and then keeps the conversation with it', () => {
    const { chat } = open()
    chat.send('And chillers?')
    stream.next({ type: 'token', text: 'Two.' })
    expect(saved).toEqual([])

    stream.next({ type: 'done' })

    expect(saved).toHaveLength(1)
    expect(saved[0].map(({ text }) => text)).toEqual(['Which have boilers?', 'Three do.', 'And chillers?', 'Two.'])
  })

  it('keeps a stopped answer as far as it got', () => {
    const { chat } = open()
    chat.send('And chillers?')
    stream.next({ type: 'token', text: 'Tw' })

    chat.stop()

    expect(saved.at(-1)?.at(-1)).toEqual(expect.objectContaining({ text: 'Tw', stopped: true, done: true }))
  })

  it('keeps an answer that was coming when the page goes, as one that was stopped', () => {
    const { fixture, chat } = open()
    chat.send('And chillers?')
    stream.next({ type: 'token', text: 'Tw' })

    fixture.destroy()

    expect(stream.observed).toBe(false)
    expect(saved.at(-1)?.at(-1)).toEqual(expect.objectContaining({ text: 'Tw', stopped: true, done: true, status: '' }))
  })

  it('keeps the conversation as it is when the page goes between questions', () => {
    const { fixture } = open()

    fixture.destroy()

    expect(saved.at(-1)?.map(({ text }) => text)).toEqual(['Which have boilers?', 'Three do.'])
  })

  it('forgets the kept conversation when it is cleared', () => {
    const { chat } = open()

    chat.reset()

    expect(chat.messages()).toEqual([])
    expect(saved.at(-1)).toEqual([])
  })

  it('has no conversation to show, or to keep, without a store', () => {
    const fixture = TestBed.createComponent(AgentChatComponent)
    fixture.componentRef.setInput('ask', () => new Subject<AgentEvent>())
    fixture.detectChanges()

    fixture.componentInstance.send('Hello')
    fixture.destroy()

    expect(saved).toEqual([])
  })
})
