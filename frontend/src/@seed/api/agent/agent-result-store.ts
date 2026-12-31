import type { OrganizationUserSettings } from '../organization/organization.types'

/**
 * An inventory agent result lasts for the browser tab, and is never saved with the user's settings: the saved filters and
 * sorts stay the user's own, so another session, or the list after "Clear", shows what the user had before.
 */
export type AgentFiltersSorts = { filters: Record<string, unknown>; sorts: string[] }

export type AgentListLimits = { filters: Record<string, unknown>; viewIds: number[] | null }

export type StoredAgentResult = {
  // The records it limits the inventory to (null when its filters find them), in this cycle only
  cycleId: number;
  viewIds: number[] | null;
  shown: AgentFiltersSorts;
  before: AgentFiltersSorts;
  // Its filters as it was applied, which `shown` no longer has once the user changes them
  applied?: Record<string, unknown>;
  // The list it was applied to, when that was an earlier result the user had changed, and not the one from before the results
  scope?: AgentListLimits & { cycleId: number };
}

// An org user is one user in one organization
const storageKey = (orgUserId: number) => `agent_result_${orgUserId}`

const isFiltersSorts = (value: unknown): value is AgentFiltersSorts => {
  const { filters, sorts } = (value ?? {}) as Partial<AgentFiltersSorts>
  return typeof filters === 'object' && filters !== null && !Array.isArray(filters) && Array.isArray(sorts) && sorts.every((sort) => typeof sort === 'string')
}

const isStoredAgentResult = (value: unknown): value is StoredAgentResult => {
  const { cycleId, viewIds, shown, before } = (value ?? {}) as Partial<StoredAgentResult>
  return (
    typeof cycleId === 'number'
    && (viewIds === null || (Array.isArray(viewIds) && viewIds.every((id) => typeof id === 'number')))
    && isFiltersSorts(shown)
    && isFiltersSorts(before)
  )
}

const activeResults = new Map<number, StoredAgentResult | null>()

/** Keep the result for the tab, or forget it with null */
export function rememberAgentResult(orgUserId: number, result: StoredAgentResult | null): void {
  activeResults.set(orgUserId, structuredClone(result))
  try {
    if (result) {
      sessionStorage.setItem(storageKey(orgUserId), JSON.stringify(result))
    } else {
      sessionStorage.removeItem(storageKey(orgUserId))
    }
  } catch {
    // The in-memory copy still protects the user's saved settings.
  }
}

export function recallAgentResult(orgUserId: number): StoredAgentResult | null {
  if (activeResults.has(orgUserId)) return structuredClone(activeResults.get(orgUserId) ?? null)
  try {
    const stored: unknown = JSON.parse(sessionStorage.getItem(storageKey(orgUserId)) ?? 'null')
    return isStoredAgentResult(stored) ? stored : null
  } catch {
    return null
  }
}

const withPropertiesList = <T extends OrganizationUserSettings>(settings: T, { filters, sorts }: AgentFiltersSorts): T => ({
  ...settings,
  filters: { ...settings.filters, properties: structuredClone(filters) },
  sorts: { ...settings.sorts, properties: [...sorts] },
})

/** The settings to save: with the properties list's filters and sorts from before the result, if one is shown */
export function withoutAgentResult<T extends OrganizationUserSettings>(orgUserId: number, settings: T): T {
  const result = recallAgentResult(orgUserId)
  return result ? withPropertiesList(settings, result.before) : settings
}
