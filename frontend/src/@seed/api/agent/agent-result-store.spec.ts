import type { OrganizationUserSettings } from '../organization/organization.types'
import type { StoredAgentResult } from './agent-result-store'
import { recallAgentResult, rememberAgentResult, withoutAgentResult } from './agent-result-store'

describe('agent result store', () => {
  const own = { filters: { city_2: { filterType: 'text', type: 'contains', filter: 'Denver' } }, sorts: ['city_2'] }
  const agent = { filters: { site_eui_1: { filterType: 'number', type: 'greaterThan', filter: 100 } }, sorts: ['-site_eui_1'] }
  const result: StoredAgentResult = { cycleId: 2, viewIds: [4, 5, 6], shown: agent, before: own }
  const settings: OrganizationUserSettings = { cycleId: 2, filters: { properties: agent.filters, taxlots: { a: 1 } }, sorts: { properties: agent.sorts } }

  beforeEach(() => {
    sessionStorage.clear()
  })

  afterEach(() => {
    sessionStorage.clear()
    // The copy kept in memory outlasts the storage, so a test's result would otherwise be the next one's
    for (const orgUserId of [3, 77]) rememberAgentResult(orgUserId, null)
  })

  it('brings back a result for the same user in the same organization only', () => {
    rememberAgentResult(3, result)

    expect(recallAgentResult(3)).toEqual(result)
    expect(recallAgentResult(4)).toBeNull()
  })

  it('keeps a result without records, and forgets one when asked to', () => {
    rememberAgentResult(3, { ...result, viewIds: null })
    expect(recallAgentResult(3)?.viewIds).toBeNull()

    rememberAgentResult(3, null)
    expect(recallAgentResult(3)).toBeNull()
  })

  it("saves the user's own filters and sorts while a result is shown", () => {
    rememberAgentResult(3, result)

    const saved = withoutAgentResult(3, settings)
    expect(saved.filters).toEqual({ properties: own.filters, taxlots: { a: 1 } })
    expect(saved.sorts).toEqual({ properties: own.sorts })
    expect(saved.cycleId).toBe(2)
  })

  it('leaves the settings alone without a result', () => {
    expect(withoutAgentResult(3, settings)).toBe(settings)
  })

  it('ignores what it did not store', () => {
    // for a user the tab has never had a result for, which is the only one that is read from the storage
    for (const stored of ['not json', '{"cycleId":2}', '{"cycleId":2,"viewIds":["a"],"shown":{},"before":{}}', 'null', '[1,2]']) {
      sessionStorage.setItem('agent_result_99', stored)

      expect(recallAgentResult(99), stored).toBeNull()
    }
  })

  it('reads a result that the tab stored before, when this copy of the app has none in memory', () => {
    sessionStorage.setItem('agent_result_98', JSON.stringify(result))

    expect(recallAgentResult(98)).toEqual(result)
  })

  it('keeps the result in memory when the browser will not store, so the user settings still leave it out', () => {
    const blocked = () => {
      throw new Error('blocked')
    }
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(blocked)
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(blocked)
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(blocked)

    expect(() => {
      rememberAgentResult(77, result)
    }).not.toThrow()
    expect(recallAgentResult(77)).toEqual(result)
    expect(withoutAgentResult(77, settings).filters).toEqual({ properties: own.filters, taxlots: { a: 1 } })

    // and forgets it when asked, though the storage can't
    rememberAgentResult(77, null)
    expect(recallAgentResult(77)).toBeNull()
    expect(withoutAgentResult(77, settings)).toBe(settings)
  })

  it('keeps what it remembers apart from what it is given, which the caller may change', () => {
    const given = structuredClone(result)
    rememberAgentResult(3, given)
    given.shown.filters = {}

    expect(recallAgentResult(3)).toEqual(result)
    const recalled = recallAgentResult(3)
    recalled.viewIds = null
    expect(recallAgentResult(3).viewIds).toEqual([4, 5, 6])
  })
})
