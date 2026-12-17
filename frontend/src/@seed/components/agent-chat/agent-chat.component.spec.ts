import { Component } from '@angular/core'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import type { Observable } from 'rxjs'
import { Subject } from 'rxjs'
import type { Mock } from 'vitest'
import type { AgentEvent } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import type { AgentChatRequest } from './agent-chat.component'
import { AGENT_HISTORY_LIMIT, AgentChatComponent } from './agent-chat.component'

describe('AgentChatComponent', () => {
  let fixture: ComponentFixture<AgentChatComponent>
  let component: AgentChatComponent
  // The streams of the answers asked for, and the requests that asked
  let answers: Subject<AgentEvent>[]
  let requests: AgentChatRequest[]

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
    await TestBed.configureTestingModule({
      imports: [AgentChatComponent, MatIconTestingModule, getTranslocoTestingModule()],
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

    it('is disabled while an answer streams, like Send, and then enabled again', () => {
      expect(actionButton().disabled).toBe(false)

      component.send('A question')
      fixture.detectChanges()
      expect(actionButton().disabled).toBe(true)
      component.runAction({ action: { label: REPORT, ask: advise }, text: REPORT })
      expect(advise).not.toHaveBeenCalled()

      emit({ type: 'done' })
      expect(actionButton().disabled).toBe(false)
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
