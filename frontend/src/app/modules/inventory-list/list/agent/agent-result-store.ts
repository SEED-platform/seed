/**
 * An agent result that limits the inventory to its records (a search, or meter based question) can't be saved with the grid's
 * filters, which only describe columns. It is kept for the browser tab, so the grid still shows it when the user leaves the list
 * and comes back, without saving a list of records with the user's settings, which would outlive what it found.
 */
export type AgentResultScope = { userId: number; orgId: number; cycleId: number }

type StoredAgentResult = { cycleId: number; viewIds: number[] }

// One result for each user and organization: a result is for one cycle's records
const storageKey = ({ userId, orgId }: AgentResultScope) => `agent_result_${userId}_${orgId}`

const isStoredAgentResult = (value: unknown): value is StoredAgentResult => {
  const { cycleId, viewIds } = (value ?? {}) as Partial<StoredAgentResult>
  return typeof cycleId === 'number' && Array.isArray(viewIds) && viewIds.every((id) => typeof id === 'number')
}

/** Keep the records of a result, or forget them with null */
export function rememberAgentViewIds(scope: AgentResultScope, viewIds: number[] | null): void {
  try {
    if (viewIds) {
      sessionStorage.setItem(storageKey(scope), JSON.stringify({ cycleId: scope.cycleId, viewIds } satisfies StoredAgentResult))
    } else {
      sessionStorage.removeItem(storageKey(scope))
    }
  } catch {
    // Storage is unavailable, so the result only lasts while the list is open
  }
}

/** The records of the result kept for this user, organization and cycle, if any */
export function recallAgentViewIds(scope: AgentResultScope): number[] | null {
  try {
    const stored: unknown = JSON.parse(sessionStorage.getItem(storageKey(scope)) ?? 'null')
    return isStoredAgentResult(stored) && stored.cycleId === scope.cycleId ? stored.viewIds : null
  } catch {
    return null
  }
}
