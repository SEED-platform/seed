import type { AgentRole, AgentTurn } from './agent.types'
import { newAgentTurn } from './agent.utils'

/**
 * The inventory agent panel of a user in an organization, kept for the browser tab, so that coming back to the list from
 * another page (a property's detail, say) finds the conversation, and the panel open or full screen, as they were left.
 * It is never saved with the user's settings or sent to the server: the answers are about the organization's records.
 */
export type AgentSessionMessage = AgentTurn & {
  id: number;
  role: AgentRole;
  // The user stopped the answer before it finished
  stopped: boolean;
}

export type AgentSession = {
  // The organization the conversation is about: another organization's is never shown
  orgId: number;
  messages: AgentSessionMessage[];
  open: boolean;
  // The panel fills the page, not just its right side
  expanded: boolean;
}

// What a conversation keeps: the latest messages, and no more characters than a tab's storage can be trusted with
const MAX_MESSAGES = 40
const MAX_CHARS = 1_500_000

// An org user is one user in one organization
const storageKey = (orgUserId: number) => `agent_session_${orgUserId}`

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)

// A stored message made whole (an older copy of the app may not have kept every part of an answer), or null if it is not one.
// An answer that was not finished can't go on, so it is one that was stopped.
const toMessage = (value: unknown): AgentSessionMessage | null => {
  if (!isRecord(value) || typeof value.id !== 'number' || (value.role !== 'user' && value.role !== 'assistant') || typeof value.text !== 'string') {
    return null
  }

  const message = { ...newAgentTurn(), ...value } as AgentSessionMessage
  const finished = value.done === true
  return { ...message, done: true, stopped: message.stopped === true || !finished, status: '' }
}

const toSession = (value: unknown): AgentSession | null => {
  if (!isRecord(value) || typeof value.orgId !== 'number' || !Array.isArray(value.messages)) return null

  const parsed = value.messages.map((message) => toMessage(message))
  const messages = parsed.filter((message): message is AgentSessionMessage => message !== null)
  return {
    orgId: value.orgId,
    // A conversation with a message that can't be read is not one to show part of
    messages: messages.length === parsed.length ? messages : [],
    open: value.open === true,
    expanded: value.expanded === true,
  }
}

// The latest messages that fit: whole exchanges (a question and its answer) are dropped from the start
const fit = (messages: AgentSessionMessage[]): AgentSessionMessage[] => {
  let kept = messages.slice(-MAX_MESSAGES)
  while (kept.length > 2 && JSON.stringify(kept).length > MAX_CHARS) kept = kept.slice(2)
  return kept
}

const sessions = new Map<number, AgentSession>()

const write = (orgUserId: number, session: AgentSession) => {
  try {
    sessionStorage.setItem(storageKey(orgUserId), JSON.stringify(session))
  } catch {
    // The copy kept in memory still serves the pages of this tab, which is what is lost if the browser's storage is full
  }
}

/**
 * The session the user left for the organization, or null if there is none (or it was for another organization)
 */
export function recallAgentSession({ orgUserId, orgId }: { orgUserId: number; orgId: number }): AgentSession | null {
  let session = sessions.get(orgUserId) ?? null
  if (!session) {
    try {
      session = toSession(JSON.parse(sessionStorage.getItem(storageKey(orgUserId)) ?? 'null'))
    } catch {
      session = null
    }
    if (session) sessions.set(orgUserId, session)
  }
  return session?.orgId === orgId ? structuredClone(session) : null
}

/**
 * Keeps changes to the session, which starts again when it was for another organization
 */
export function rememberAgentSession({
  orgUserId,
  orgId,
  changes,
}: {
  orgUserId: number;
  orgId: number;
  changes: Partial<Omit<AgentSession, 'orgId'>>;
}): void {
  const before = recallAgentSession({ orgUserId, orgId }) ?? { orgId, messages: [], open: false, expanded: false }
  const session = { ...before, ...changes, ...(changes.messages ? { messages: fit(changes.messages) } : {}) }
  sessions.set(orgUserId, structuredClone(session))
  write(orgUserId, session)
}

/**
 * Forgets the session of a user, for the tab
 */
export function forgetAgentSession(orgUserId: number): void {
  sessions.delete(orgUserId)
  try {
    sessionStorage.removeItem(storageKey(orgUserId))
  } catch {
    // Nothing is kept in the storage that could be read back
  }
}
