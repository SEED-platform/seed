import { valuesDiffer } from './values-differ'

describe('valuesDiffer', () => {
  it('is false when every value matches', () => {
    expect(valuesDiffer(['a', 'a', 'a'])).toBe(false)
  })

  it('treats missing, null and empty values as the same', () => {
    expect(valuesDiffer([undefined, null, ''])).toBe(false)
  })

  it('is true when one record has a value and another has none', () => {
    expect(valuesDiffer(['2A', undefined])).toBe(true)
  })

  it('is true when values differ', () => {
    expect(valuesDiffer([100, 200])).toBe(true)
  })

  it('is false for a single value', () => {
    expect(valuesDiffer([5])).toBe(false)
  })
})
