import { HttpErrorResponse } from '@angular/common/http'
import { neutralizeCsvFormula } from '@seed/utils'
import type { AgentBreakdownTable, AgentConfig, AgentEvent, AgentFeature, AgentStatus, AgentTurn } from './agent.types'

const EVENT_TYPES = new Set(['status', 'sources', 'token', 'result', 'report', 'chart', 'distribution', 'meter_chart', 'suggestions', 'advisor', 'done', 'error'])

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)

// Checks what the reducers rely on, so a malformed event can't break an answer being shown
const isAgentEvent = (value: unknown): value is AgentEvent => {
  if (!isRecord(value) || typeof value.type !== 'string' || !EVENT_TYPES.has(value.type)) return false

  switch (value.type) {
    case 'status':
    case 'token':
      return typeof value.text === 'string'
    case 'sources':
      return Array.isArray(value.sources)
    case 'report':
      return value.kind === 'breakdown' ? Array.isArray(value.tables) : value.kind === 'inconsistencies' && Array.isArray(value.groups)
    case 'chart':
      return typeof value.field === 'string' && Array.isArray(value.points)
    case 'distribution': {
      // What the chart reads: a curve of numbers, and the percentiles and the benchmark it is labeled from
      const numbers = (list: unknown) => Array.isArray(list) && list.every((item) => typeof item === 'number' && Number.isFinite(item))
      return (
        typeof value.title === 'string'
        && numbers(value.x)
        && numbers(value.density)
        && (value.x as number[]).length === (value.density as number[]).length
        && isRecord(value.percentiles)
        && ['5', '25', '50', '75', '95'].every((percent) => typeof (value.percentiles as Record<string, unknown>)[percent] === 'number')
        && isRecord(value.benchmark)
        && (value.histogram == null
          || (isRecord(value.histogram)
            && numbers(value.histogram.edges)
            && numbers(value.histogram.density)
            && (value.histogram.edges as number[]).length === (value.histogram.density as number[]).length + 1))
      )
    }
    case 'meter_chart':
      // What the charts read: the months with their values, the fuels, and the models with their points and line
      return (
        Array.isArray(value.fuels)
        && Array.isArray(value.months)
        && value.months.every((month) => isRecord(month) && typeof month.label === 'string' && isRecord(month.values))
        && Array.isArray(value.models)
        && value.models.every((model) => isRecord(model) && Array.isArray(model.points) && Array.isArray(model.line))
      )
    case 'suggestions':
      return Array.isArray(value.questions) && value.questions.every((question) => typeof question === 'string')
    case 'error':
      return typeof value.message === 'string'
    default:
      return true
  }
}

/**
 * Parses one line of the agent's NDJSON stream. Returns null for a blank, malformed, or unknown line.
 */
export const parseAgentEventLine = (line: string): AgentEvent | null => {
  const trimmed = line.trim()
  if (!trimmed) return null

  try {
    const event: unknown = JSON.parse(trimmed)
    return isAgentEvent(event) ? event : null
  } catch {
    return null
  }
}

/**
 * Parses the events in streamed text. The last line may not be complete yet, so it is returned as `rest` to be put
 * before the next chunk, unless `final`, when the stream has ended and a last line without a newline is complete too.
 */
export const parseAgentEventChunk = ({
  pending = '',
  chunk,
  final = false,
}: {
  pending?: string;
  chunk: string;
  final?: boolean;
}): { events: AgentEvent[]; rest: string } => {
  const lines = (pending + chunk).split('\n')
  const rest = final ? '' : (lines.pop() ?? '')
  const events = lines.map((line) => parseAgentEventLine(line)).filter((event): event is AgentEvent => event !== null)
  return { events, rest }
}

export const newAgentTurn = (): AgentTurn => ({
  text: '',
  status: '',
  sources: [],
  result: null,
  report: null,
  charts: [],
  distributions: [],
  meterCharts: [],
  suggestions: [],
  error: null,
  done: false,
})

/**
 * Adds an event to the answer being streamed. Doesn't change the turn it is given.
 */
export const applyAgentEvent = (turn: AgentTurn, event: AgentEvent): AgentTurn => {
  switch (event.type) {
    case 'status':
      return { ...turn, status: event.text }
    case 'sources':
      return { ...turn, sources: event.sources }
    case 'token':
      // The answer replaces the status, e.g., "Searching: ..."
      return { ...turn, text: turn.text + event.text, status: '' }
    case 'result': {
      const { type: _type, ...result } = event
      // The lists are optional in what the template and grid use
      return {
        ...turn,
        result: {
          ...result,
          view_ids: result.view_ids ?? [],
          filter_model: result.filter_model ?? {},
          interpretation: result.interpretation ?? [],
          evidence: result.evidence ?? [],
        },
      }
    }
    case 'report': {
      const { type: _type, ...report } = event
      // The lists are optional in what the template uses
      return {
        ...turn,
        report: { ...report, interpretation: report.interpretation ?? [], assumptions: report.assumptions ?? [] },
      }
    }
    case 'chart': {
      const { type: _type, ...chart } = event
      return { ...turn, charts: [...turn.charts, chart] }
    }
    case 'distribution': {
      const { type: _type, ...distribution } = event
      return { ...turn, distributions: [...turn.distributions, distribution] }
    }
    case 'meter_chart': {
      const { type: _type, ...chart } = event
      return { ...turn, meterCharts: [...turn.meterCharts, chart] }
    }
    case 'suggestions':
      return { ...turn, suggestions: event.questions }
    case 'advisor':
      // What the report was written from, which the report itself shows
      return turn
    case 'done':
      return { ...turn, done: true, status: '' }
    case 'error':
      return { ...turn, error: event.message, done: true, status: '' }
  }
}

/**
 * Whether the agent is still indexing a source of the reference library, which the page then checks again for.
 */
export const agentHasPendingSources = (config: AgentConfig): boolean => {
  return config.knowledge.sources.some((source) => source.status === 'pending')
}

/**
 * Whether the library is still changing, so the page checks again: a source is pending, just finished, or embedded more
 * contexts since the last check (embedding goes on after indexing; without an embedding model it never starts).
 */
export const agentIsIndexing = ({ previous, current }: { previous: AgentConfig | null; current: AgentConfig }): boolean => {
  if (agentHasPendingSources(current) || (current.reading?.in_progress ?? 0) > 0) return true

  const { sources } = current.knowledge
  if (!previous) return sources.some((source) => source.embedded_contexts < source.contexts)

  const before = new Map(previous.knowledge.sources.map((source) => [source.id, source]))
  return sources.some((source) => {
    const earlier = before.get(source.id)
    return !earlier || earlier.status === 'pending' || source.embedded_contexts > earlier.embedded_contexts
  })
}

/**
 * The share of contexts that have an embedding (for semantic search), from 0 to 1, or null when there are no contexts.
 */
export const agentEmbeddedFraction = ({ contexts, embedded_contexts }: { contexts: number; embedded_contexts: number }): number | null => {
  return contexts > 0 ? embedded_contexts / contexts : null
}

/**
 * The message of a failed request, which the backend sends as JSON (or text of JSON, when the response is text) with a
 * `message` or `detail`. Null when it has none.
 */
export const agentErrorMessage = (error: unknown): string | null => {
  if (!(error instanceof HttpErrorResponse)) return null

  let body: unknown = error.error
  if (typeof body === 'string') {
    try {
      body = JSON.parse(body)
    } catch {
      return null
    }
  }
  if (!isRecord(body)) return null

  const { message, detail } = body
  if (typeof message === 'string' && message) return message
  return typeof detail === 'string' && detail ? detail : null
}

// Whether members can use a part of the agent: it is on for the organization, and its owner left that part on
export const agentFeatureOn = (status: AgentStatus | null | undefined, feature: AgentFeature): boolean => {
  if (!status?.enabled) return false
  return status.features?.[feature] !== false
}

// The name of the file of an inconsistencies export, as the server names it: the field in lower case words joined by hyphens
export const inconsistenciesFilename = (field: string): string => {
  const name = field
    .toLowerCase()
    .replaceAll(/[^a-z0-9]+/g, '-')
    .replaceAll(/^-+|-+$/g, '')
  return `${name || 'field'}-inconsistencies.csv`
}

const FILENAME_PART_CHARS = 60

const filenameWords = (text: string): string => {
  return text
    .normalize('NFKD')
    .replaceAll(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replaceAll(/[^a-z0-9]+/g, '-')
    .replaceAll(/^-+|-+$/g, '')
}

// A long part is cut short at a whole word, unless its first word is already longer than that
const shortenWords = (words: string): string => {
  if (words.length <= FILENAME_PART_CHARS) return words

  const cut = words.slice(0, FILENAME_PART_CHARS)
  const lastHyphen = cut.lastIndexOf('-')
  const wholeWords = words[FILENAME_PART_CHARS] === '-' || lastHyphen < 1 ? cut : cut.slice(0, lastHyphen)
  return wholeWords.replace(/-+$/, '')
}

/**
 * What the name of a file of the agent's (without its extension) starts as: its parts (a property, a field, a question) as
 * lower case words joined by hyphens, so the name says what is in the file. A long part is cut short.
 */
export const agentFileBase = (parts: string[]): string => {
  const words = parts.map((part) => shortenWords(filenameWords(part))).filter(Boolean).join('-')
  return words || 'seed-agent'
}

/**
 * Makes names unique among a set of files (as a zip file needs) by numbering the repeats: a.png, a-2.png, a-3.png
 */
export const uniqueFilenames = (names: string[]): string[] => {
  const used = new Set<string>()
  return names.map((name) => {
    const dot = name.lastIndexOf('.')
    const [base, extension] = dot > 0 ? [name.slice(0, dot), name.slice(dot)] : [name, '']
    let candidate = name
    for (let count = 2; used.has(candidate); count++) candidate = `${base}-${count}${extension}`
    used.add(candidate)
    return candidate
  })
}

/**
 * The rows of a breakdown table as a file shows them: the header (the level, the values, and the totals), a row for each
 * instance, and the totals. Names and values are the organization's data, so none runs as a formula in a spreadsheet.
 */
export const breakdownRows = ({
  table,
  labels,
}: {
  table: AgentBreakdownTable;
  labels: { blank: string; other: string; total: string };
}): (string | number)[][] => {
  const hasOther = !!table.totals.other
  return [
    [table.level, ...table.values.map((value) => value || labels.blank), ...(hasOther ? [labels.other] : []), labels.total].map(
      (cell) => neutralizeCsvFormula(cell),
    ),
    ...table.rows.map((row) => [neutralizeCsvFormula(row.name), ...row.counts, ...(hasOther ? [row.other] : []), row.total]),
    [labels.total, ...table.totals.counts, ...(hasOther ? [table.totals.other] : []), table.totals.total],
  ]
}
