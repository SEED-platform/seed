import { recallAgentViewIds, rememberAgentViewIds } from './agent-result-store'

describe('agent result store', () => {
  const scope = { userId: 7, orgId: 1, cycleId: 2 }

  beforeEach(() => {
    sessionStorage.clear()
  })

  afterEach(() => {
    sessionStorage.clear()
  })

  it('brings back the records of a result', () => {
    rememberAgentViewIds(scope, [4, 5, 6])

    expect(recallAgentViewIds(scope)).toEqual([4, 5, 6])
  })

  it('keeps an empty result, which limits the inventory to no records', () => {
    rememberAgentViewIds(scope, [])

    expect(recallAgentViewIds(scope)).toEqual([])
  })

  it('has nothing until a result is kept, and forgets it when asked to', () => {
    expect(recallAgentViewIds(scope)).toBeNull()

    rememberAgentViewIds(scope, [4])
    rememberAgentViewIds(scope, null)

    expect(recallAgentViewIds(scope)).toBeNull()
  })

  it('keeps one result for each user and organization, and a newer one replaces it', () => {
    rememberAgentViewIds(scope, [4])
    rememberAgentViewIds({ ...scope, userId: 8 }, [5])
    rememberAgentViewIds({ ...scope, orgId: 2 }, [6])
    rememberAgentViewIds({ ...scope, cycleId: 3 }, [7])

    expect(recallAgentViewIds({ ...scope, userId: 8 })).toEqual([5])
    expect(recallAgentViewIds({ ...scope, orgId: 2 })).toEqual([6])
    expect(recallAgentViewIds(scope)).toBeNull() // replaced by the result for cycle 3
    expect(recallAgentViewIds({ ...scope, cycleId: 3 })).toEqual([7])
  })

  it('is only for the cycle whose records it found', () => {
    rememberAgentViewIds(scope, [4, 5])

    expect(recallAgentViewIds({ ...scope, cycleId: 3 })).toBeNull()
    expect(recallAgentViewIds(scope)).toEqual([4, 5])
  })

  it('ignores what it did not store', () => {
    for (const stored of ['not json', '{"cycleId":2}', '{"cycleId":"2","viewIds":[1]}', '{"cycleId":2,"viewIds":["a"]}', 'null', '[1,2]']) {
      sessionStorage.setItem('agent_result_7_1', stored)

      expect(recallAgentViewIds(scope)).withContext(stored).toBeNull()
    }
  })

  it('does nothing when the browser will not store', () => {
    spyOn(Storage.prototype, 'setItem').and.throwError('blocked')
    spyOn(Storage.prototype, 'getItem').and.throwError('blocked')

    expect(() => {
      rememberAgentViewIds(scope, [4])
    }).not.toThrow()
    expect(recallAgentViewIds(scope)).toBeNull()
  })
})
