import type { AgentSessionMessage } from './agent-session-store'
import { forgetAgentSession, recallAgentSession, rememberAgentSession } from './agent-session-store'
import { newAgentTurn } from './agent.utils'

const message = (id: number, role: 'assistant' | 'user', text: string, changes: Partial<AgentSessionMessage> = {}): AgentSessionMessage => ({
  ...newAgentTurn(),
  id,
  role,
  text,
  done: true,
  stopped: false,
  ...changes,
})

describe('agent session store', () => {
  const asked = [message(1, 'user', 'Which have boilers?'), message(2, 'assistant', 'Three do.')]
  const users = [3, 4, 77, 98, 99]

  beforeEach(() => {
    sessionStorage.clear()
  })

  afterEach(() => {
    sessionStorage.clear()
    // The copy kept in memory outlasts the storage, so a test's session would otherwise be the next one's
    for (const orgUserId of users) forgetAgentSession(orgUserId)
  })

  it('brings back the conversation and the panel for the same user in the same organization only', () => {
    rememberAgentSession({ orgUserId: 3, orgId: 1, changes: { messages: asked, open: true, expanded: true } })

    expect(recallAgentSession({ orgUserId: 3, orgId: 1 })).toEqual({ orgId: 1, messages: asked, open: true, expanded: true })
    expect(recallAgentSession({ orgUserId: 3, orgId: 2 })).toBeNull()
    expect(recallAgentSession({ orgUserId: 4, orgId: 1 })).toBeNull()
  })

  it('keeps what is not changed, so the panel and the conversation are kept one at a time', () => {
    rememberAgentSession({ orgUserId: 3, orgId: 1, changes: { messages: asked } })
    rememberAgentSession({ orgUserId: 3, orgId: 1, changes: { open: true } })
    rememberAgentSession({ orgUserId: 3, orgId: 1, changes: { expanded: true } })

    expect(recallAgentSession({ orgUserId: 3, orgId: 1 })).toEqual({ orgId: 1, messages: asked, open: true, expanded: true })
  })

  it("starts again when the user comes with another organization's session, which is then lost", () => {
    rememberAgentSession({ orgUserId: 3, orgId: 1, changes: { messages: asked, open: true } })

    rememberAgentSession({ orgUserId: 3, orgId: 2, changes: { open: true } })

    expect(recallAgentSession({ orgUserId: 3, orgId: 2 })).toEqual({ orgId: 2, messages: [], open: true, expanded: false })
    expect(recallAgentSession({ orgUserId: 3, orgId: 1 })).toBeNull()
  })

  it('does not hand out the copy it keeps', () => {
    rememberAgentSession({ orgUserId: 3, orgId: 1, changes: { messages: asked } })

    recallAgentSession({ orgUserId: 3, orgId: 1 })?.messages.pop()

    expect(recallAgentSession({ orgUserId: 3, orgId: 1 })?.messages).toHaveLength(2)
  })

  it('forgets a session when asked to', () => {
    rememberAgentSession({ orgUserId: 3, orgId: 1, changes: { messages: asked, open: true } })

    forgetAgentSession(3)

    expect(recallAgentSession({ orgUserId: 3, orgId: 1 })).toBeNull()
    expect(sessionStorage.getItem('agent_session_3')).toBeNull()
  })

  it('keeps only the latest messages', () => {
    const many = Array.from({ length: 50 }, (_, index) => message(index + 1, index % 2 ? 'assistant' : 'user', `m${index + 1}`))

    rememberAgentSession({ orgUserId: 3, orgId: 1, changes: { messages: many } })

    const kept = recallAgentSession({ orgUserId: 3, orgId: 1 })?.messages ?? []
    expect(kept).toHaveLength(40)
    expect(kept[0].text).toBe('m11')
    expect(kept.at(-1)?.text).toBe('m50')
  })

  it('drops the oldest exchanges of one that is too big to keep, never half of one', () => {
    const big = 'x'.repeat(600_000)
    const exchanges = [1, 2, 3].flatMap((n) => [message(2 * n - 1, 'user', `q${n}`), message(2 * n, 'assistant', big)])

    rememberAgentSession({ orgUserId: 3, orgId: 1, changes: { messages: exchanges } })

    const kept = recallAgentSession({ orgUserId: 3, orgId: 1 })?.messages ?? []
    expect(kept.map(({ id }) => id)).toEqual([3, 4, 5, 6])
  })

  describe('read from the storage of the tab', () => {
    const stored = (value: unknown) => {
      sessionStorage.setItem('agent_session_99', typeof value === 'string' ? value : JSON.stringify(value))
      return recallAgentSession({ orgUserId: 99, orgId: 1 })
    }

    it('reads what the tab stored when this copy of the app has nothing in memory', () => {
      expect(stored({ orgId: 1, messages: asked, open: true, expanded: false })).toEqual({ orgId: 1, messages: asked, open: true, expanded: false })
    })

    it('ignores what it did not store', () => {
      for (const value of ['not json', 'null', '[1,2]', '{"orgId":"1","messages":[]}', '{"orgId":1}', '{"orgId":1,"messages":"x"}']) {
        expect(stored(value), value).toBeNull()
        forgetAgentSession(99)
      }
    })

    it('shows no part of a conversation that has a message it cannot read', () => {
      const session = stored({ orgId: 1, messages: [asked[0], { id: 'x', role: 'user', text: 'Hello' }], open: true })

      expect(session).toEqual({ orgId: 1, messages: [], open: true, expanded: false })
    })

    it('makes an answer that was never finished one that was stopped, and fills what an older copy did not keep', () => {
      const { distributions: _distributions, charts: _charts, ...old } = message(2, 'assistant', 'Tw', { done: false, status: 'Searching' })

      const session = stored({ orgId: 1, messages: [old], open: false, expanded: false })

      expect(session?.messages[0]).toEqual(expect.objectContaining({ text: 'Tw', done: true, stopped: true, status: '', distributions: [], charts: [] }))
    })
  })
})
