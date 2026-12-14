import type { AgentAdminOrganization, AgentAdminUsage, AgentTokenUser } from '@seed/api'
import { agentEmbeddedFraction } from '@seed/api'
import { naturalSort } from '@seed/utils'

export type AgentAdminRow = {
  id: number;
  name: string;
  enabled: boolean;
  // Switched off by a superuser, whatever its owner sets
  adminDisabled: boolean;
  sources: number;
  documents: number;
  // The reference library's and the property documents' together
  contexts: number;
  libraryTokens: number;
  documentTokens: number;
  tokens: number;
  embeddedFraction: number | null;
  // The monthly token budget (null for no limit), the tokens spent this month, and their share
  budget: number | null;
  spentThisMonth: number;
  budgetShare: number | null;
}

export type AgentAdminTotals = Omit<AgentAdminRow, 'id' | 'name' | 'enabled' | 'adminDisabled' | 'budget' | 'spentThisMonth' | 'budgetShare'> & {
  organizations: number;
}

export type AgentAdminSortColumn = keyof Omit<AgentAdminRow, 'id' | 'adminDisabled' | 'budget' | 'spentThisMonth'>

export type AgentAdminSort = {
  active: AgentAdminSortColumn;
  direction: 'asc' | 'desc';
}

// Largest first
export const DEFAULT_AGENT_ADMIN_SORT: AgentAdminSort = { active: 'tokens', direction: 'desc' }

export const toAgentAdminRow = (organization: AgentAdminOrganization): AgentAdminRow => {
  const { knowledge, documents } = organization
  return {
    id: organization.id,
    name: organization.name,
    enabled: organization.agent_enabled,
    adminDisabled: organization.agent_admin_disabled,
    sources: knowledge.sources,
    documents: documents.documents,
    contexts: organization.contexts,
    libraryTokens: knowledge.tokens,
    documentTokens: documents.tokens,
    tokens: organization.tokens,
    embeddedFraction: agentEmbeddedFraction({
      contexts: organization.contexts,
      embedded_contexts: knowledge.embedded_contexts + documents.embedded_contexts,
    }),
    budget: organization.monthly_token_budget ?? null,
    spentThisMonth: organization.spent_this_month ?? 0,
    budgetShare: agentBudgetShare(organization.spent_this_month ?? 0, organization.monthly_token_budget ?? null),
  }
}

// The share of a budget spent; a budget of 0 is all spent
export const agentBudgetShare = (spent: number, budget: number | null): number | null => {
  if (budget === null) return null
  return budget ? spent / budget : 1
}

/**
 * The totals row: the server's totals, with the library's and the documents' tokens (which it only has together) added up.
 */
export const toAgentAdminTotals = ({ usage, rows }: { usage: AgentAdminUsage; rows: AgentAdminRow[] }): AgentAdminTotals => {
  const { totals } = usage
  return {
    organizations: totals.organizations,
    sources: totals.sources,
    documents: totals.documents,
    contexts: totals.contexts,
    libraryTokens: rows.reduce((sum, row) => sum + row.libraryTokens, 0),
    documentTokens: rows.reduce((sum, row) => sum + row.documentTokens, 0),
    tokens: totals.tokens,
    embeddedFraction: agentEmbeddedFraction({ contexts: totals.contexts, embedded_contexts: totals.embedded_contexts }),
  }
}

// A row without contexts has no embedded share, which sorts as the least
const compareValues = (first: AgentAdminRow[AgentAdminSortColumn], second: AgentAdminRow[AgentAdminSortColumn]): number => {
  if (typeof first === 'string' && typeof second === 'string') return naturalSort(first, second)
  return Number(first ?? -1) - Number(second ?? -1)
}

/**
 * The rows by a column, with equal ones by name so that the order is stable. Doesn't change the rows it is given.
 */
export const sortAgentAdminRows = ({ rows, active, direction }: { rows: AgentAdminRow[] } & AgentAdminSort): AgentAdminRow[] => {
  const sign = direction === 'asc' ? 1 : -1
  return [...rows].sort((first, second) => {
    return sign * compareValues(first[active], second[active]) || naturalSort(first.name, second.name)
  })
}

export type AgentTokenPeriod = {
  id: string;
  // A translation key
  label: string;
  // Null is all time
  days: number | null;
}

export const AGENT_TOKEN_PERIODS: AgentTokenPeriod[] = [
  { id: '7-days', label: 'Last 7 days', days: 7 },
  { id: '30-days', label: 'Last 30 days', days: 30 },
  { id: '90-days', label: 'Last 90 days', days: 90 },
  { id: '1-year', label: 'Last year', days: 365 },
  { id: 'all-time', label: 'All time', days: null },
]

export const DEFAULT_AGENT_TOKEN_PERIOD_ID = '30-days'

export type AgentTokenCount = {
  // A translation key
  label: string;
  key: 'requests' | 'prompt_tokens' | 'completion_tokens' | 'embedding_tokens' | 'total_tokens';
}

// The counts the totals show, the tables show these but the total (which has the estimate's marker)
export const AGENT_TOKEN_COUNTS: AgentTokenCount[] = [
  { label: 'Requests', key: 'requests' },
  { label: 'Prompt tokens', key: 'prompt_tokens' },
  { label: 'Completion tokens', key: 'completion_tokens' },
  { label: 'Embedding tokens', key: 'embedding_tokens' },
  { label: 'Total tokens', key: 'total_tokens' },
]

export const AGENT_TOKEN_TABLE_COUNTS: (AgentTokenCount & { column: string })[] = [
  { column: 'requests', label: 'Requests', key: 'requests' },
  { column: 'prompt', label: 'Prompt', key: 'prompt_tokens' },
  { column: 'completion', label: 'Completion', key: 'completion_tokens' },
  { column: 'embedding', label: 'Embedding', key: 'embedding_tokens' },
]

/**
 * The days of a period: null for all time. An unknown period is the default one.
 */
export const agentTokenPeriodDays = (id: string): number | null => {
  const find = (periodId: string) => AGENT_TOKEN_PERIODS.find((candidate) => candidate.id === periodId)
  return (find(id) ?? find(DEFAULT_AGENT_TOKEN_PERIOD_ID)).days
}

export type AgentTokenUserLabel = {
  // Work that nobody started, or a user who was deleted: it has neither a name nor an email
  system: boolean;
  name: string;
  email: string | null;
}

/**
 * Who a row of tokens is for: the name, with the email below it when there is a name, or the email alone.
 */
export const agentTokenUserLabel = ({ user_id, name, email }: Pick<AgentTokenUser, 'user_id' | 'name' | 'email'>): AgentTokenUserLabel => {
  const trimmedName = name?.trim() ?? ''
  const trimmedEmail = email?.trim() ?? ''
  if (user_id === null && !trimmedEmail && !trimmedName) return { system: true, name: '', email: null }
  return {
    system: false,
    name: trimmedName || trimmedEmail || `#${user_id}`,
    email: trimmedName && trimmedEmail ? trimmedEmail : null,
  }
}

/**
 * The users whose organization, name or email contains the text, in any case. Everyone without text.
 */
export const filterAgentTokenUsers = ({ users, text }: { users: AgentTokenUser[]; text: string }): AgentTokenUser[] => {
  const needle = text.trim().toLowerCase()
  if (!needle) return users
  return users.filter(({ organization_name, name, email }) => {
    return [organization_name, name, email].some((value) => value?.toLowerCase().includes(needle))
  })
}
