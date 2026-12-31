import { NgTemplateOutlet } from '@angular/common'
import type { OnDestroy, OnInit, TemplateRef } from '@angular/core'
import {
  afterNextRender,
  ChangeDetectionStrategy,
  Component,
  computed,
  contentChild,
  ElementRef,
  inject,
  Injector,
  input,
  signal,
  viewChild,
} from '@angular/core'
import { toSignal } from '@angular/core/rxjs-interop'
import { FormControl, ReactiveFormsModule } from '@angular/forms'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Observable, Subscription } from 'rxjs'
import type { AgentEvent, AgentMessage, AgentRole, AgentTurn } from '@seed/api'
import { agentFileBase, applyAgentEvent, newAgentTurn } from '@seed/api'
import { MaterialImports } from '@seed/materials'
import { AgentChartComponent, AgentDistributionComponent, AgentMeterChartComponent, AgentPlotExportService } from '../agent-chart'
import { meterImages } from '../agent-chart/agent-meter-chart.utils'
import { AgentMessageComponent } from '../agent-message'
import { AgentChatPrintService } from './agent-chat-print.service'

export type AgentChatMessage = AgentTurn & {
  id: number;
  role: AgentRole;
  // The user stopped the answer before it finished
  stopped: boolean;
}

export type AgentChatRequest = {
  question: string;
  history: AgentMessage[];
}

// A button that asks for something other than the input's question, e.g., a report. Its label is a key, which
// the chat translates, and is the question shown in the conversation. It is offered with the example questions.
export type AgentChatAction = {
  label: string;
  ask: (request: AgentChatRequest) => Observable<AgentEvent>;
}

// What a message's template gets, to show more of an answer under it, e.g., a result
export type AgentChatMessageContext = {
  $implicit: AgentChatMessage;
}

// Where a conversation is kept, so that the user finds it as they left it when they come back to the page
export type AgentChatStore = {
  load: () => AgentChatMessage[];
  save: (messages: AgentChatMessage[]) => void;
}

// The latest messages the backend gets as the conversation so far
export const AGENT_HISTORY_LIMIT = 6

// Pixels from the bottom of the conversation within which it keeps scrolling to new text
const STICK_TO_BOTTOM_PX = 48

/**
 * A conversation with the agent: the user's questions, and the answers as they stream in. The page says how to ask
 * (`ask`), and can show more under an answer with a `<ng-template #agentMessage let-message>` child.
 */
@Component({
  selector: 'seed-agent-chat',
  templateUrl: './agent-chat.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'flex min-h-0 min-w-0 flex-auto flex-col' },
  imports: [
    AgentChartComponent,
    AgentDistributionComponent,
    AgentMeterChartComponent,
    AgentMessageComponent,
    MaterialImports,
    NgTemplateOutlet,
    ReactiveFormsModule,
    TranslocoDirective,
  ],
})
export class AgentChatComponent implements OnInit, OnDestroy {
  private _exportService = inject(AgentPlotExportService)
  private _transloco = inject(TranslocoService)
  private _printService = inject(AgentChatPrintService)
  private _injector = inject(Injector)
  private _nextId = 1
  // Which request's events are shown, so those of one that was stopped or reset never are, even if its stream goes on
  private _requestId = 0
  private _stickToBottom = true
  private _subscription: Subscription | null = null

  ask = input.required<(request: AgentChatRequest) => Observable<AgentEvent>>()
  actions = input<AgentChatAction[]>([])
  disabled = input(false)
  examples = input<string[]>([])
  label = input('Ask a question')
  // Whether a question can be typed; without it, the chat only runs its actions
  typing = input(true)
  // Keeps the conversation when an answer ends, and brings it back when the chat is shown again
  store = input<AgentChatStore | null>(null)
  // What the conversation is about, e.g., the property's name, which the files saved from an answer are named after
  subject = input('')
  messageTemplate = contentChild<TemplateRef<AgentChatMessageContext>>('agentMessage')

  question = new FormControl('', { nonNullable: true })
  messages = signal<AgentChatMessage[]>([])
  streaming = signal(false)
  downloadingPlots = signal(false)
  printing = signal(false)

  private readonly _draft = toSignal(this.question.valueChanges, { initialValue: this.question.value })
  private readonly _scroller = viewChild<ElementRef<HTMLElement>>('scroller')
  private readonly _input = viewChild<ElementRef<HTMLTextAreaElement>>('input')
  // The button is a component, whose host element is what is focused
  private readonly _stopButton = viewChild<string, ElementRef<HTMLButtonElement>>('stopButton', { read: ElementRef })

  canSend = computed(() => !this.streaming() && !this.disabled() && this._draft().trim().length > 0)
  // The questions the latest answer suggests, which are not offered while another is being answered
  suggestions = computed(() => {
    const latest = this.messages().at(-1)
    return !this.streaming() && latest?.role === 'assistant' && !latest.error ? latest.suggestions : []
  })
  // The latest answer's progress, e.g., "Searching: ..."
  statusText = computed(() => this.messages().findLast((message) => message.role === 'assistant')?.status ?? '')

  /**
   * Asks a question, which is the draft in the input unless given one.
   */
  send(question?: string) {
    this._start({ text: (question ?? this.question.value).trim(), ask: this.ask() })
  }

  /**
   * Asks for what an action does, with the text (its translated label) as the question in the conversation.
   */
  runAction({ action, text }: { action: AgentChatAction; text: string }) {
    this._start({ text: text.trim(), ask: action.ask })
  }

  /**
   * Stops the answer, keeping what it has so far. Unsubscribing cancels the request.
   */
  stop() {
    this._requestId++
    this._subscription?.unsubscribe()
    this._subscription = null
    const last = this.messages().at(-1)
    if (!this.streaming() || !last) return

    this._update({ id: last.id, changes: { stopped: true, done: true, status: '' } })
    this._endStreaming()
  }

  /**
   * Ends the conversation: cancels the request under way (whose later events are ignored) and forgets the messages, so
   * that the next question has no history.
   */
  reset() {
    this.stop()
    this.messages.set([])
    this._persist()
  }

  clear() {
    this.reset()
    this.focusInput()
  }

  focusInput() {
    afterNextRender(
      () => {
        this._input()?.nativeElement.focus()
      },
      { injector: this._injector },
    )
  }

  // Enter sends and Shift+Enter starts a new line, unless composing text, where Enter picks a character
  onEnter(event: Event) {
    const { shiftKey, isComposing } = event as KeyboardEvent
    if (shiftKey || isComposing) return

    event.preventDefault()
    this.send()
  }

  // The question an answer is for, which is the message before it
  questionOf(index: number): string {
    const asked = this.messages()[index - 1]
    return asked?.role === 'user' ? asked.text : ''
  }

  // How many images the answer's plots make; a meter chart makes two when it has change-point models
  plotCount(message: AgentChatMessage): number {
    const meterPlots = message.meterCharts.reduce((count, chart) => count + (chart.models.length ? 2 : 1), 0)
    return message.charts.length + message.distributions.length + meterPlots
  }

  // All the plots of an answer, as the images of one zip file
  async downloadPlots(index: number) {
    const message = this.messages()[index]
    if (!message) return

    this.downloadingPlots.set(true)
    const translate = (key: string) => this._transloco.translate(key)
    await this._exportService.downloadAll({
      plots: {
        charts: message.charts,
        distributions: message.distributions,
        images: message.meterCharts.flatMap((chart) => meterImages({ chart, subject: this.subject(), translate })),
      },
      subject: this.subject(),
      zipBase: agentFileBase([this.subject(), this.questionOf(index), 'plots']),
    })
    this.downloadingPlots.set(false)
  }

  // The whole conversation, with its plots, for the browser to print or save as a PDF
  async print() {
    if (!this.messages().length || this.streaming() || this.printing()) return

    this.printing.set(true)
    await this._printService.print({ messages: this.messages(), subject: this.subject() })
    this.printing.set(false)
  }

  onScroll() {
    const scroller = this._scroller()?.nativeElement
    if (!scroller) return
    this._stickToBottom = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < STICK_TO_BOTTOM_PX
  }

  ngOnInit() {
    const kept = this.store()?.load() ?? []
    if (!kept.length) return

    this.messages.set(kept)
    this._nextId = Math.max(...kept.map((message) => message.id)) + 1
    this._scrollToEnd()
  }

  ngOnDestroy() {
    // The request goes with the chat: an answer that was coming is kept as far as it got, as one that was stopped
    const last = this.messages().at(-1)
    if (this.streaming() && last) this._update({ id: last.id, changes: { stopped: true, done: true, status: '' } })
    this._subscription?.unsubscribe()
    this._persist()
  }

  private _start({ text, ask }: { text: string; ask: (request: AgentChatRequest) => Observable<AgentEvent> }) {
    if (!text || this.streaming() || this.disabled()) return

    const history = this._history()
    const answer: AgentChatMessage = { ...newAgentTurn(), id: this._nextId++, role: 'assistant', stopped: false }
    const asked: AgentChatMessage = { ...newAgentTurn(), id: this._nextId++, role: 'user', text, done: true, stopped: false }
    this.messages.update((messages) => [...messages, asked, answer])
    this.question.reset('')
    this.question.disable()
    this.streaming.set(true)
    this._stickToBottom = true
    this._scrollToEnd()
    // The input is disabled while streaming, which would drop the focus
    afterNextRender(
      () => {
        this._stopButton()?.nativeElement.focus()
      },
      { injector: this._injector },
    )

    const requestId = ++this._requestId
    this._subscription = ask({ question: text, history }).subscribe({
      next: (event) => {
        if (requestId === this._requestId) this._apply({ id: answer.id, event })
      },
      complete: () => {
        if (requestId === this._requestId) this._finish(answer.id)
      },
    })
  }

  private _apply({ id, event }: { id: number; event: AgentEvent }) {
    const message = this.messages().find((item) => item.id === id)
    if (!message) return

    this._update({ id, changes: applyAgentEvent(message, event) })
    this._scrollToEnd()
    if (event.type === 'done' || event.type === 'error') this._endStreaming()
  }

  // An answer ends with a done or error event, but the stream can complete without one
  private _finish(id: number) {
    const message = this.messages().find((item) => item.id === id)
    if (message && !message.done) this._update({ id, changes: { done: true, status: '' } })
    this._endStreaming()
  }

  private _endStreaming() {
    if (!this.streaming()) return

    this.streaming.set(false)
    this._subscription = null
    this.question.enable()
    this.focusInput()
    this._persist()
  }

  private _persist() {
    this.store()?.save(this.messages())
  }

  private _update({ id, changes }: { id: number; changes: Partial<AgentChatMessage> }) {
    this.messages.update((messages) => messages.map((message) => (message.id === id ? { ...message, ...changes } : message)))
  }

  // The answered questions: an answer that failed (and its question) would only confuse the next ones
  private _history(): AgentMessage[] {
    const messages = this.messages()
    const history: AgentMessage[] = []
    for (let index = 0; index + 1 < messages.length; index += 2) {
      const [asked, answer] = [messages[index], messages[index + 1]]
      if (answer.error || !answer.text) continue

      history.push({ role: 'user', content: asked.text }, { role: 'assistant', content: answer.text })
    }
    return history.slice(-AGENT_HISTORY_LIMIT)
  }

  private _scrollToEnd() {
    if (!this._stickToBottom) return

    afterNextRender(
      () => {
        const scroller = this._scroller()?.nativeElement
        if (scroller) scroller.scrollTop = scroller.scrollHeight
      },
      { injector: this._injector },
    )
  }
}
