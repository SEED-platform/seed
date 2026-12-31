import type { AgentAdminOrganization, AgentAdminUsage, AgentTokenUser } from '@seed/api'
import type { AgentAdminRow } from './agent-admin.utils'
import {
  AGENT_TOKEN_PERIODS,
  agentTokenPeriodDays,
  agentTokenUserLabel,
  DEFAULT_AGENT_TOKEN_PERIOD_ID,
  filterAgentTokenUsers,
  sortAgentAdminRows,
  toAgentAdminRow,
  toAgentAdminTotals,
} from './agent-admin.utils'

const organization = (
  overrides: Partial<AgentAdminOrganization> & Pick<AgentAdminOrganization, 'id' | 'name'>,
): AgentAdminOrganization => ({
  parent_org_id: null,
  agent_enabled: true,
  agent_admin_disabled: false,
  monthly_token_budget: null,
  spent_this_month: 0,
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
      adminDisabled: false,
      sources: 2,
      documents: 3,
      contexts: 100,
      libraryTokens: 4000,
      documentTokens: 1000,
      tokens: 5000,
      embeddedFraction: 0.8,
      budget: null,
      spentThisMonth: 0,
      budgetShare: null,
    })
  })

  it('has the share of its monthly budget spent, all of a budget of nothing', () => {
    expect(toAgentAdminRow(organization({ id: 1, name: 'Acme', monthly_token_budget: 1000, spent_this_month: 800 })).budgetShare).toBe(0.8)
    expect(toAgentAdminRow(organization({ id: 1, name: 'Acme', monthly_token_budget: 0 })).budgetShare).toBe(1)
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

    expect(toAgentAdminRow(empty)).toEqual(expect.objectContaining({ enabled: false, embeddedFraction: null }))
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
    adminDisabled: false,
    sources: 0,
    documents: 0,
    contexts: 0,
    libraryTokens: 0,
    documentTokens: 0,
    tokens: 0,
    embeddedFraction: null,
    budget: null,
    spentThisMonth: 0,
    budgetShare: null,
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

describe('agentTokenPeriodDays', () => {
  it('has the days of each period, none for all time, and the default for an unknown one', () => {
    expect(AGENT_TOKEN_PERIODS.map(({ id }) => agentTokenPeriodDays(id))).toEqual([7, 30, 90, 365, null])
    expect(agentTokenPeriodDays('unknown')).toBe(30)
    expect(agentTokenPeriodDays(DEFAULT_AGENT_TOKEN_PERIOD_ID)).toBe(30)
  })
})

describe('agentTokenUserLabel', () => {
  it('has the name with the email below it, or the email alone', () => {
    expect(agentTokenUserLabel({ user_id: 1, name: 'Ada Lovelace', email: 'ada@example.com' })).toEqual({
      system: false,
      name: 'Ada Lovelace',
      email: 'ada@example.com',
    })
    expect(agentTokenUserLabel({ user_id: 2, name: ' ', email: 'grace@example.com' })).toEqual({
      system: false,
      name: 'grace@example.com',
      email: null,
    })
  })

  it('is the system for work without a user or an email', () => {
    expect(agentTokenUserLabel({ user_id: null, name: null, email: null })).toEqual({ system: true, name: '', email: null })
    expect(agentTokenUserLabel({ user_id: null, name: null, email: 'gone@example.com' }).system).toBe(false)
    expect(agentTokenUserLabel({ user_id: 3, name: null, email: null })).toEqual({ system: false, name: '#3', email: null })
  })
})

describe('filterAgentTokenUsers', () => {
  const user = (overrides: Partial<AgentTokenUser>): AgentTokenUser => ({
    organization_id: 1,
    organization_name: 'Acme',
    user_id: 1,
    email: null,
    name: null,
    requests: 1,
    prompt_tokens: 1,
    completion_tokens: 1,
    embedding_tokens: 0,
    total_tokens: 2,
    estimated_requests: 0,
    last_used: null,
    ...overrides,
  })
  const users = [
    user({ user_id: 1, name: 'Ada Lovelace', email: 'ada@example.com' }),
    user({ user_id: 2, organization_name: 'Second Org', email: 'grace@example.com' }),
    user({ user_id: null, organization_name: 'Second Org' }),
  ]

  it('keeps everyone without text', () => {
    expect(filterAgentTokenUsers({ users, text: '  ' })).toBe(users)
  })

  it('keeps the users whose organization, name or email contains the text, in any case', () => {
    expect(filterAgentTokenUsers({ users, text: 'SECOND org' }).map((row) => row.user_id)).toEqual([2, null])
    expect(filterAgentTokenUsers({ users, text: 'lovelace' }).map((row) => row.user_id)).toEqual([1])
    expect(filterAgentTokenUsers({ users, text: 'grace@' }).map((row) => row.user_id)).toEqual([2])
    expect(filterAgentTokenUsers({ users, text: 'nobody' })).toEqual([])
  })
})
