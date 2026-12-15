import type { OrganizationUserSettings } from '../organization/organization.types'
import type { StoredAgentResult } from './agent-result-store'
import { recallAgentResult, rememberAgentResult, withAgentResult, withoutAgentResult } from './agent-result-store'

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

  it("saves the user's own filters and sorts while a result is shown, and shows the result's", () => {
    rememberAgentResult(3, result)

    const saved = withoutAgentResult(3, settings)
    expect(saved.filters).toEqual({ properties: own.filters, taxlots: { a: 1 } })
    expect(saved.sorts).toEqual({ properties: own.sorts })
    expect(saved.cycleId).toBe(2)

    const shown = withAgentResult(3, saved)
    expect(shown.filters?.properties).toEqual(agent.filters)
    expect(shown.sorts?.properties).toEqual(agent.sorts)
  })

  it('leaves the settings alone without a result', () => {
    expect(withoutAgentResult(3, settings)).toBe(settings)
    expect(withAgentResult(3, settings)).toBe(settings)
  })

  it('ignores what it did not store', () => {
    for (const stored of ['not json', '{"cycleId":2}', '{"cycleId":2,"viewIds":["a"],"shown":{},"before":{}}', 'null', '[1,2]']) {
      sessionStorage.setItem('agent_result_3', stored)

      expect(recallAgentResult(3), stored).toBeNull()
    }
  })

  it('does nothing when the browser will not store', () => {
    const blocked = () => {
      throw new Error('blocked')
    }
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(blocked)
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(blocked)

    expect(() => {
      rememberAgentResult(3, result)
    }).not.toThrow()
    expect(recallAgentResult(3)).toBeNull()
    expect(withoutAgentResult(3, settings)).toBe(settings)
  })
})
