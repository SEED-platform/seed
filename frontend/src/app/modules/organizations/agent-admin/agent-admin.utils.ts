import type { AgentAdminOrganization, AgentAdminUsage } from '@seed/api'
import { agentEmbeddedFraction } from '@seed/api'
import { naturalSort } from '@seed/utils'

export type AgentAdminRow = {
  id: number;
  name: string;
  enabled: boolean;
  sources: number;
  documents: number;
  // The reference library's and the property documents' together
  contexts: number;
  libraryTokens: number;
  documentTokens: number;
  tokens: number;
  embeddedFraction: number | null;
}

export type AgentAdminTotals = Omit<AgentAdminRow, 'id' | 'name' | 'enabled'> & { organizations: number }

export type AgentAdminSortColumn = keyof Omit<AgentAdminRow, 'id'>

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
  }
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
