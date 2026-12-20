import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core'
import { toObservable, toSignal } from '@angular/core/rxjs-interop'
import { TranslocoDirective } from '@jsverse/transloco'
import { catchError, map, of, startWith, switchMap } from 'rxjs'
import type { AgentQuestionMap, AgentQuestionScope } from '@seed/api'
import { AgentService } from '@seed/api'
import { MaterialImports } from '@seed/materials'
import { AgentQuestionFlowComponent } from './agent-question-flow.component'
import {
  dataLabel,
  intentLabel,
  QUESTION_SCOPES,
  QUESTION_STATE_CLASSES,
  QUESTION_STATE_LABELS,
  questionMatches,
} from './agent-question-map.utils'

type Loaded = { status: 'loading' } | { status: 'failed' } | { status: 'ready'; questionMap: AgentQuestionMap }

/**
 * The map of questions the agent is built and tested against, which an organization's owner can look through: those about
 * the whole portfolio and those about one building, by topic, with what each one needs of the organization's data and
 * whether it has it, as a list or as diagrams of how the questions lead on. It describes the agent; the agent does not read
 * it to answer.
 */
@Component({
  selector: 'seed-agent-question-map',
  templateUrl: './agent-question-map.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [AgentQuestionFlowComponent, MaterialImports, TranslocoDirective],
})
export class AgentQuestionMapComponent {
  private _agentService = inject(AgentService)

  orgId = input.required<number>()
  readonly view = signal<'list' | 'diagrams'>('list')
  readonly search = signal('')
  readonly onlyAvailable = signal(false)
  // Counts the tries, so that the map is fetched again after a failure
  private readonly _attempt = signal(0)

  readonly scopeTexts = QUESTION_SCOPES
  readonly stateLabels = QUESTION_STATE_LABELS
  readonly stateClasses = QUESTION_STATE_CLASSES
  readonly intentLabel = intentLabel
  readonly dataLabel = dataLabel

  private readonly _loaded = toSignal(
    toObservable(computed(() => ({ orgId: this.orgId(), attempt: this._attempt() }))).pipe(
      switchMap(({ orgId }) =>
        this._agentService.getQuestionMap(orgId).pipe(
          map((questionMap): Loaded => ({ status: 'ready', questionMap })),
          catchError(() => of<Loaded>({ status: 'failed' })),
          startWith<Loaded>({ status: 'loading' }),
        ),
      ),
    ),
    { initialValue: { status: 'loading' } },
  )

  readonly loading = computed(() => this._loaded().status === 'loading')
  readonly failed = computed(() => this._loaded().status === 'failed')
  readonly questionMap = computed(() => {
    const loaded = this._loaded()
    return loaded.status === 'ready' ? loaded.questionMap : null
  })
  // Whether the user is looking for something, in which case the topics that have it are open
  readonly searching = computed(() => this.search().trim().length > 0)

  // The scopes with only the questions the user looks for, and without the topics that have none
  readonly scopes = computed<AgentQuestionScope[]>(() => {
    const onlyAvailable = this.onlyAvailable()
    const search = this.search()
    return (this.questionMap()?.scopes ?? []).map((scope) => ({
      ...scope,
      topics: scope.topics
        .map((topic) => ({
          ...topic,
          questions: topic.questions.filter(
            (question) => (!onlyAvailable || question.state === 'available') && questionMatches(question, topic.title, search),
          ),
        }))
        .filter((topic) => topic.questions.length > 0),
    }))
  })

  onSearch(event: Event) {
    this.search.set((event.target as HTMLInputElement).value)
  }

  retry() {
    this._attempt.update((attempt) => attempt + 1)
  }
}
