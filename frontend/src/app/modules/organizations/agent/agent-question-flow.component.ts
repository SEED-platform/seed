import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import type { AgentQuestionCounts, AgentQuestionMap, AgentQuestionScope, AgentQuestionScopeName, AgentQuestionState } from '@seed/api'
import { MaterialImports } from '@seed/materials'
import { busiestTopic, connectedQuestions, dataGaps, journey, layoutFlow, layoutWheel, topicFlow } from './agent-question-flow.utils'
import { dataLabel, QUESTION_STATE_CLASSES, QUESTION_STATE_LABELS } from './agent-question-map.utils'

// The boxes of the topics round the wheel, and of the questions in columns, in pixels, and how much text fits on their lines
const WHEEL_SIZE = { nodeWidth: 190, nodeHeight: 50, radiusX: 450, radiusY: 245, padding: 12 }
const TOPIC_CHARS = 26
const JOURNEY_SIZE = { nodeWidth: 280, nodeHeight: 60, gapX: 100, gapY: 14, padding: 8 }
const JOURNEY_CHARS = 42
// The bars of the topic boxes, which show how many of a topic's questions the data supports
const BAR_STATES: { state: AgentQuestionState; className: string }[] = [
  { state: 'available', className: 'fill-green-600' },
  { state: 'needs_data', className: 'fill-amber-500' },
  { state: 'planned', className: 'fill-gray-400' },
]
// The boxes of questions, by whether the data supports the question
const NODE_CLASSES: Record<AgentQuestionState, string> = {
  available: 'fill-green-100 stroke-green-700 dark:fill-green-900 dark:stroke-green-400',
  needs_data: 'fill-amber-100 stroke-amber-700 dark:fill-amber-900 dark:stroke-amber-400',
  planned: 'fill-gray-100 stroke-gray-500 dark:fill-gray-800 dark:stroke-gray-400',
}

/**
 * Diagrams of the map of questions, for an organization's owner: how the topics lead on to each other, how a question leads on
 * from others, and which kinds of data would unlock the most questions. They are drawn from the same map as the list.
 */
@Component({
  selector: 'seed-agent-question-flow',
  templateUrl: './agent-question-flow.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MaterialImports, TranslocoDirective],
})
export class AgentQuestionFlowComponent {
  questionMap = input.required<AgentQuestionMap>()
  readonly scopeName = signal<AgentQuestionScopeName>('inventory')
  // What the user chose, until it is not in the diagram (the busiest topic, and its busiest question, are shown first)
  private readonly _chosenTopic = signal<string | null>(null)
  private readonly _chosenQuestion = signal<string | null>(null)

  readonly dataLabel = dataLabel
  readonly stateLabels = QUESTION_STATE_LABELS
  readonly stateClasses = QUESTION_STATE_CLASSES
  readonly nodeClasses = NODE_CLASSES
  readonly wheelSize = WHEEL_SIZE
  readonly journeySize = JOURNEY_SIZE
  readonly states = BAR_STATES.map(({ state }) => state)

  readonly scope = computed<AgentQuestionScope | null>(() => this.questionMap().scopes.find((item) => item.agent === this.scopeName()) ?? null)
  private readonly _topics = computed(() => {
    const scope = this.scope()
    return scope ? topicFlow(scope, TOPIC_CHARS) : { nodes: [], edges: [] }
  })
  readonly topicId = computed(() => {
    const chosen = this._chosenTopic()
    const { nodes, edges } = this._topics()
    return chosen && nodes.some((topic) => topic.id === chosen) ? chosen : busiestTopic(nodes, edges)
  })
  private readonly _wheel = computed(() => layoutWheel(this._topics().nodes, this._topics().edges, WHEEL_SIZE))
  readonly wheel = computed(() => {
    const topicId = this.topicId()
    const edges = this._wheel().edges.map((placed) => ({ ...placed, related: placed.edge.from === topicId || placed.edge.to === topicId }))
    // The arrows of the chosen topic last, so that they are on top
    return { ...this._wheel(), edges: [...edges.filter((placed) => !placed.related), ...edges.filter((placed) => placed.related)] }
  })
  private readonly _heaviest = computed(() => Math.max(1, ...this._topics().edges.map((edge) => edge.count)))

  readonly questions = computed(() => {
    const scope = this.scope()
    const topicId = this.topicId()
    return scope && topicId ? connectedQuestions(scope, topicId) : []
  })
  readonly questionId = computed(() => {
    const chosen = this._chosenQuestion()
    const questions = this.questions()
    if (chosen && questions.some((item) => item.id === chosen)) return chosen

    return questions.reduce<{ id: string; links: number } | null>((best, item) => (!best || item.links > best.links ? item : best), null)?.id ?? null
  })
  readonly questionText = computed(() => this.questions().find((item) => item.id === this.questionId())?.text ?? '')
  readonly steps = computed(() => {
    const scope = this.scope()
    const questionId = this.questionId()
    return scope && questionId ? journey(scope, questionId, JOURNEY_CHARS) : { nodes: [], edges: [], connected: false }
  })
  readonly stepsLayout = computed(() => layoutFlow(this.steps().nodes, this.steps().edges, JOURNEY_SIZE))

  readonly gaps = computed(() => {
    const scope = this.scope()
    return scope ? dataGaps(scope) : []
  })
  readonly mostNeeded = computed(() => Math.max(1, ...this.gaps().map((gap) => gap.needing)))

  chooseTopic(id: string) {
    this._chosenTopic.set(id)
    this._chosenQuestion.set(null)
  }

  // Follows a question of the diagram, which may be of another topic
  chooseQuestion(id: string) {
    const topic = this.scope()?.topics.find((item) => item.questions.some((question) => question.id === id))
    if (topic) this._chosenTopic.set(topic.id)
    this._chosenQuestion.set(id)
  }

  // The segments of a topic box's bar: the share of its questions in each state, across `width`
  bar(counts: AgentQuestionCounts, width: number): { x: number; width: number; className: string }[] {
    let x = 0
    return BAR_STATES.flatMap(({ state, className }) => {
      const segment = counts.questions ? (counts[state] / counts.questions) * width : 0
      const placed = { x, width: segment, className }
      x += segment
      return segment > 0 ? [placed] : []
    })
  }

  // How wide an arrow between topics is, by how many questions lead on: 1 to 4 pixels
  strokeOf(count: number): number {
    return 1 + (3 * count) / this._heaviest()
  }
}
