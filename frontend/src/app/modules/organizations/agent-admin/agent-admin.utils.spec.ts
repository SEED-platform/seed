import type { AgentAdminOrganization, AgentAdminUsage } from '@seed/api'
import type { AgentAdminRow } from './agent-admin.utils'
import { sortAgentAdminRows, toAgentAdminRow, toAgentAdminTotals } from './agent-admin.utils'

const organization = (overrides: Partial<AgentAdminOrganization> & Pick<AgentAdminOrganization, 'id' | 'name'>): AgentAdminOrganization => ({
  parent_org_id: null,
  agent_enabled: true,
  knowledge: { sources: 2, contexts: 80, tokens: 4000, embedded_contexts: 60 },
  documents: { documents: 3, contexts: 20, tokens: 1000, embedded_contexts: 20 },
  contexts: 100,
  tokens: 5000,
  ...overrides,
})

describe('toAgentAdminRow', () => {
  it('has the library and the documents separately and together', () => {
    expect(toAgentAdminRow(organization({ id: 1, name: 'Acme' }))).toEqual({
      id: 1,
      name: 'Acme',
      enabled: true,
      sources: 2,
      documents: 3,
      contexts: 100,
      libraryTokens: 4000,
      documentTokens: 1000,
      tokens: 5000,
      embeddedFraction: 0.8,
    })
  })

  it('has no embedded share without contexts', () => {
    const empty = organization({
      id: 2,
      name: 'Empty',
      agent_enabled: false,
      knowledge: { sources: 0, contexts: 0, tokens: 0, embedded_contexts: 0 },
      documents: { documents: 0, contexts: 0, tokens: 0, embedded_contexts: 0 },
      contexts: 0,
      tokens: 0,
    })

    expect(toAgentAdminRow(empty)).toEqual(jasmine.objectContaining({ enabled: false, embeddedFraction: null }))
  })
})

describe('toAgentAdminTotals', () => {
  it("uses the server's totals, and adds up the tokens of the library and of the documents", () => {
    const usage: AgentAdminUsage = {
      organizations: [],
      totals: { organizations: 2, sources: 5, documents: 7, contexts: 300, tokens: 9000, embedded_contexts: 150 },
      embedding_model: 'embedding-model',
    }
    const rows = [
      toAgentAdminRow(organization({ id: 1, name: 'A' })),
      toAgentAdminRow(organization({ id: 2, name: 'B', knowledge: { sources: 3, contexts: 200, tokens: 3000, embedded_contexts: 100 } })),
    ]

    expect(toAgentAdminTotals({ usage, rows })).toEqual({
      organizations: 2,
      sources: 5,
      documents: 7,
      contexts: 300,
      libraryTokens: 7000,
      documentTokens: 2000,
      tokens: 9000,
      embeddedFraction: 0.5,
    })
  })
})

describe('sortAgentAdminRows', () => {
  const row = (overrides: Partial<AgentAdminRow> & Pick<AgentAdminRow, 'name'>): AgentAdminRow => ({
    id: 0,
    enabled: true,
    sources: 0,
    documents: 0,
    contexts: 0,
    libraryTokens: 0,
    documentTokens: 0,
    tokens: 0,
    embeddedFraction: null,
    ...overrides,
  })
  const rows = [
    row({ name: 'Beta', tokens: 500, enabled: false, embeddedFraction: 0.5 }),
    row({ name: 'alpha', tokens: 9000, embeddedFraction: 1 }),
    row({ name: 'Gamma', tokens: 500 }),
    row({ name: 'Org 10', tokens: 20 }),
    row({ name: 'Org 2', tokens: 20 }),
  ]
  const names = (sorted: AgentAdminRow[]) => sorted.map(({ name }) => name)

  it('puts the largest first by tokens, ordering equal ones by name', () => {
    expect(names(sortAgentAdminRows({ rows, active: 'tokens', direction: 'desc' }))).toEqual(['alpha', 'Beta', 'Gamma', 'Org 2', 'Org 10'])
  })

  it('reverses with the direction, keeping equal ones by name', () => {
    expect(names(sortAgentAdminRows({ rows, active: 'tokens', direction: 'asc' }))).toEqual(['Org 2', 'Org 10', 'Beta', 'Gamma', 'alpha'])
  })

  it('sorts names as people read them, ignoring case and counting numbers', () => {
    expect(names(sortAgentAdminRows({ rows, active: 'name', direction: 'asc' }))).toEqual(['alpha', 'Beta', 'Gamma', 'Org 2', 'Org 10'])
  })

  it('sorts whether the agent is on, and the embedded share, which an empty one has none of', () => {
    expect(names(sortAgentAdminRows({ rows, active: 'enabled', direction: 'asc' }))[0]).toBe('Beta')
    expect(names(sortAgentAdminRows({ rows, active: 'embeddedFraction', direction: 'desc' })).slice(0, 2)).toEqual(['alpha', 'Beta'])
    expect(names(sortAgentAdminRows({ rows, active: 'embeddedFraction', direction: 'asc' })).at(-1)).toBe('alpha')
  })

  it("doesn't change the rows it is given", () => {
    const before = names(rows)
    sortAgentAdminRows({ rows, active: 'tokens', direction: 'asc' })
    expect(names(rows)).toEqual(before)
  })
})
