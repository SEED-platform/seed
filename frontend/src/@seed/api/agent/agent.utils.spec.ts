import { HttpErrorResponse } from '@angular/common/http'
import type { AgentConfig, AgentEvent, AgentKnowledgeSource, AgentResultEvent } from './agent.types'
import {
  agentEmbeddedFraction,
  agentErrorMessage,
  agentFeatureOn,
  agentHasPendingSources,
  agentIsIndexing,
  applyAgentEvent,
  newAgentTurn,
  parseAgentEventChunk,
  parseAgentEventLine,
} from './agent.utils'

const resultEvent: AgentResultEvent = {
  type: 'result',
  cycle_id: 1,
  count: 2,
  total: 10,
  view_ids: [4, 5],
  truncated: false,
  exact: true,
  filter_model: { site_eui_1: { filterType: 'number', type: 'greaterThan', filter: 100 } },
  sort: [{ colId: 'site_eui_1', sort: 'desc' }],
  interpretation: [{ kind: 'filter', text: 'Site EUI > 100' }],
}

describe('parseAgentEventLine', () => {
  it('parses each type of event', () => {
    expect(parseAgentEventLine('{"type":"status","text":"Searching"}')).toEqual({ type: 'status', text: 'Searching' })
    expect(parseAgentEventLine('{"type":"token","text":"Hi"}')).toEqual({ type: 'token', text: 'Hi' })
    expect(parseAgentEventLine('{"type":"sources","sources":[]}')).toEqual({ type: 'sources', sources: [] })
    expect(parseAgentEventLine('{"type":"done","seconds":4.2}')).toEqual({ type: 'done', seconds: 4.2 })
    expect(parseAgentEventLine('{"type":"error","message":"No"}')).toEqual({ type: 'error', message: 'No' })
    expect(parseAgentEventLine(JSON.stringify(resultEvent))).toEqual(resultEvent)
  })

  it('ignores blank, malformed, and unknown lines', () => {
    expect(parseAgentEventLine('')).toBeNull()
    expect(parseAgentEventLine('  \r')).toBeNull()
    expect(parseAgentEventLine('{"type":"token","te')).toBeNull()
    expect(parseAgentEventLine('not json')).toBeNull()
    expect(parseAgentEventLine('[1, 2]')).toBeNull()
    expect(parseAgentEventLine('{"type":"other"}')).toBeNull()
  })

  it('ignores events missing what the answer needs', () => {
    expect(parseAgentEventLine('{"type":"token"}')).toBeNull()
    expect(parseAgentEventLine('{"type":"token","text":5}')).toBeNull()
    expect(parseAgentEventLine('{"type":"sources","sources":"none"}')).toBeNull()
    expect(parseAgentEventLine('{"type":"error"}')).toBeNull()
  })
})

describe('parseAgentEventChunk', () => {
  it('parses the complete lines and keeps the unfinished one', () => {
    const { events, rest } = parseAgentEventChunk({ chunk: '{"type":"token","text":"a"}\n{"type":"token","te' })

    expect(events).toEqual([{ type: 'token', text: 'a' }])
    expect(rest).toBe('{"type":"token","te')
  })

  it('finishes a line split across chunks', () => {
    const first = parseAgentEventChunk({ chunk: '{"type":"token","te' })
    const second = parseAgentEventChunk({ pending: first.rest, chunk: 'xt":"b"}\n' })

    expect(first.events).toEqual([])
    expect(second).toEqual({ events: [{ type: 'token', text: 'b' }], rest: '' })
  })

  it('skips blank lines and Windows line endings', () => {
    const { events, rest } = parseAgentEventChunk({ chunk: '\n{"type":"token","text":"a"}\r\n\n\n{"type":"done"}\r\n' })

    expect(events.map((event) => event.type)).toEqual(['token', 'done'])
    expect(rest).toBe('')
  })

  it('skips a malformed line without losing the others', () => {
    const { events } = parseAgentEventChunk({ chunk: '{"type":"token","text":"a"}\n{oops\n{"type":"token","text":"b"}\n' })

    expect(events).toEqual([
      { type: 'token', text: 'a' },
      { type: 'token', text: 'b' },
    ])
  })

  it('parses a last line without a newline once the stream has ended', () => {
    const open = parseAgentEventChunk({ chunk: '{"type":"done"}' })
    const final = parseAgentEventChunk({ chunk: '{"type":"done"}', final: true })

    expect(open).toEqual({ events: [], rest: '{"type":"done"}' })
    expect(final).toEqual({ events: [{ type: 'done' }], rest: '' })
  })
})

describe('applyAgentEvent', () => {
  const apply = (events: AgentEvent[]) => events.reduce(applyAgentEvent, newAgentTurn())

  it('accumulates tokens and replaces the status with them', () => {
    const turn = apply([
      { type: 'status', text: 'Searching: heating' },
      { type: 'token', text: 'The ' },
      { type: 'token', text: 'boiler [1].' },
    ])

    expect(turn.text).toBe('The boiler [1].')
    expect(turn.status).toBe('')
    expect(turn.done).toBe(false)
  })

  it('keeps sources and the result without its event type', () => {
    const sources = [{ n: 1, kind: 'property' as const, title: 'Property', document_id: null, page: null, excerpt: 'EUI 50' }]
    const turn = apply([{ type: 'sources', sources }, resultEvent, { type: 'done', seconds: 1 }])
    const { type: _type, ...result } = resultEvent

    expect(turn.sources).toEqual(sources)
    expect(turn.result).toEqual({ ...result, evidence: [] })
    expect(turn.done).toBe(true)
  })

  it('keeps the evidence of a result, of why properties matched', () => {
    const evidence = [{ view_id: 1, name: '100 Main St', items: [{ kind: 'element' as const, text: 'Boiler, gas-fired' }] }]
    const search = { kind: 'search' as const, text: 'Mentions of “boiler”' }
    const turn = apply([{ ...resultEvent, exact: false, filter_model: {}, interpretation: [search], evidence }])

    expect(turn.result.evidence).toEqual(evidence)
    expect(turn.result.interpretation).toEqual([search])
  })

  it('fills in the lists a result leaves out', () => {
    const { view_ids: _viewIds, filter_model: _filterModel, interpretation: _interpretation, ...partial } = resultEvent
    const turn = apply([partial as AgentEvent])

    expect(turn.result).toEqual(expect.objectContaining({ view_ids: [], filter_model: {}, interpretation: [], evidence: [], count: 2 }))
  })

  it('keeps a report without its event type, filling in the lists it leaves out, and has no result for the grid', () => {
    const report = {
      type: 'report' as const,
      kind: 'breakdown' as const,
      field: 'Property Type',
      cycle_id: 1,
      count: 12,
      total: 12,
      tables: [],
    }
    const turn = apply([report as unknown as AgentEvent, { type: 'done' }])
    const { type: _type, ...expected } = report

    expect(turn.result).toBeNull()
    expect(turn.report).toEqual({ ...expected, interpretation: [], assumptions: [] })
    expect(turn.report).not.toHaveProperty('type')
  })

  it('accepts a report that has its lists and refuses one without', () => {
    const breakdown = { type: 'report', kind: 'breakdown', tables: [] }
    const inconsistencies = { type: 'report', kind: 'inconsistencies', groups: [] }

    expect(parseAgentEventLine(JSON.stringify(breakdown))).toEqual(breakdown)
    expect(parseAgentEventLine(JSON.stringify(inconsistencies))).toEqual(inconsistencies)
    expect(parseAgentEventLine(JSON.stringify({ type: 'report', kind: 'breakdown' }))).toBeNull()
    expect(parseAgentEventLine(JSON.stringify({ type: 'report', kind: 'inconsistencies', tables: [] }))).toBeNull()
    expect(parseAgentEventLine(JSON.stringify({ type: 'report', kind: 'chart', tables: [], groups: [] }))).toBeNull()
  })

  it('ends an answer with an error, keeping its text', () => {
    const turn = apply([
      { type: 'token', text: 'Partial' },
      { type: 'error', message: 'The model stopped' },
    ])

    expect(turn).toEqual(expect.objectContaining({ text: 'Partial', error: 'The model stopped', done: true }))
  })

  it('leaves the answer as it is for the advisor findings, which come with the report', () => {
    const advisor: AgentEvent = {
      type: 'advisor',
      property_view_id: 7,
      mode: 'detail',
      assumed_systems: false,
      components: [],
      candidates: [],
      recorded_measures: [],
      missing: [],
    }

    expect(parseAgentEventLine(JSON.stringify(advisor))).toEqual(advisor)
    expect(apply([{ type: 'token', text: 'Report' }, advisor, { type: 'done' }])).toEqual(
      expect.objectContaining({ text: 'Report', done: true, error: null }),
    )
  })

  it("doesn't change the turn it is given", () => {
    const turn = newAgentTurn()
    applyAgentEvent(turn, { type: 'token', text: 'a' })
    expect(turn.text).toBe('')
  })
})

describe('agentHasPendingSources', () => {
  const config = (...statuses: AgentKnowledgeSource['status'][]) => {
    return { knowledge: { sources: statuses.map((status) => ({ status })) } } as AgentConfig
  }

  it('is whether a source is still being indexed', () => {
    expect(agentHasPendingSources(config())).toBe(false)
    expect(agentHasPendingSources(config('indexed', 'failed'))).toBe(false)
    expect(agentHasPendingSources(config('indexed', 'pending'))).toBe(true)
  })
})

describe('agentIsIndexing', () => {
  const source = (id: number, overrides: Partial<AgentKnowledgeSource> = {}) => {
    return { id, status: 'indexed', contexts: 100, embedded_contexts: 100, ...overrides } as AgentKnowledgeSource
  }
  const config = (...sources: AgentKnowledgeSource[]) => ({ knowledge: { sources } }) as AgentConfig

  it('is while a source is pending', () => {
    const pending = config(source(1, { status: 'pending' }))

    expect(agentIsIndexing({ previous: null, current: pending })).toBe(true)
    expect(agentIsIndexing({ previous: pending, current: pending })).toBe(true)
  })

  it('is while the contexts of a source are being embedded, which only a later check shows', () => {
    const embedded = (count: number) => config(source(1, { embedded_contexts: count }))

    expect(agentIsIndexing({ previous: embedded(20), current: embedded(60) })).toBe(true)
    expect(agentIsIndexing({ previous: embedded(60), current: embedded(60) })).toBe(false)
    // Not before a check to compare with, unless some contexts are not embedded
    expect(agentIsIndexing({ previous: null, current: embedded(60) })).toBe(true)
    expect(agentIsIndexing({ previous: null, current: embedded(100) })).toBe(false)
  })

  it('is once more when a source finishes, or a new one is there', () => {
    const pending = config(source(1, { status: 'pending', contexts: 0, embedded_contexts: 0 }))

    expect(agentIsIndexing({ previous: pending, current: config(source(1)) })).toBe(true)
    expect(agentIsIndexing({ previous: config(source(1)), current: config(source(1), source(2)) })).toBe(true)
  })

  it('is not when nothing changed, or a source went away or failed', () => {
    const failed = config(source(1, { status: 'failed', contexts: 0, embedded_contexts: 0 }))

    expect(agentIsIndexing({ previous: config(source(1), source(2)), current: config(source(1)) })).toBe(false)
    expect(agentIsIndexing({ previous: failed, current: failed })).toBe(false)
    expect(agentIsIndexing({ previous: null, current: failed })).toBe(false)
    expect(agentIsIndexing({ previous: null, current: config() })).toBe(false)
  })
})

describe('agentEmbeddedFraction', () => {
  it('is the share of contexts embedded, or null without contexts', () => {
    expect(agentEmbeddedFraction({ contexts: 200, embedded_contexts: 50 })).toBe(0.25)
    expect(agentEmbeddedFraction({ contexts: 10, embedded_contexts: 0 })).toBe(0)
    expect(agentEmbeddedFraction({ contexts: 0, embedded_contexts: 0 })).toBeNull()
  })
})

describe('agentErrorMessage', () => {
  const failure = (error: unknown) => new HttpErrorResponse({ status: 400, error })

  it('is the message of a JSON error body, or its text', () => {
    expect(agentErrorMessage(failure({ status: 'error', message: 'Bad file' }))).toBe('Bad file')
    expect(agentErrorMessage(failure(JSON.stringify({ message: 'Bad file' })))).toBe('Bad file')
    expect(agentErrorMessage(failure({ detail: 'Not allowed' }))).toBe('Not allowed')
  })

  it('is null without one', () => {
    expect(agentErrorMessage(failure('<html>Error</html>'))).toBeNull()
    expect(agentErrorMessage(failure({ message: '' }))).toBeNull()
    expect(agentErrorMessage(failure(['a']))).toBeNull()
    expect(agentErrorMessage(failure(null))).toBeNull()
    expect(agentErrorMessage(new Error('Bad file'))).toBeNull()
  })
})

describe('agentFeatureOn', () => {
  it('is on when the agent is, unless the owner switched that part off', () => {
    const features = { property_questions: true, inventory_questions: false, efficiency_advice: true }
    expect(agentFeatureOn({ enabled: true, features }, 'property_questions')).toBe(true)
    expect(agentFeatureOn({ enabled: true, features }, 'inventory_questions')).toBe(false)
    // An older server says nothing of features, so all are on
    expect(agentFeatureOn({ enabled: true }, 'inventory_questions')).toBe(true)
    expect(agentFeatureOn({ enabled: false, features }, 'property_questions')).toBe(false)
    expect(agentFeatureOn(undefined, 'property_questions')).toBe(false)
  })
})
