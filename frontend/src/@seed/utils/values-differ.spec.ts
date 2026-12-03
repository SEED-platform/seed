import { valuesDiffer } from './values-differ'

describe('valuesDiffer', () => {
  it('is false when every value matches', () => {
    expect(valuesDiffer(['a', 'a', 'a'])).toBeFalse()
  })

  it('treats missing, null and empty values as the same', () => {
    expect(valuesDiffer([undefined, null, ''])).toBeFalse()
  })

  it('is true when one record has a value and another has none', () => {
    expect(valuesDiffer(['2A', undefined])).toBeTrue()
  })

  it('is true when values differ', () => {
    expect(valuesDiffer([100, 200])).toBeTrue()
  })

  it('is false for a single value', () => {
    expect(valuesDiffer([5])).toBeFalse()
  })
})
