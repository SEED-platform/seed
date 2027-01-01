import type { TranslocoService } from '@jsverse/transloco'
import type { Rule } from '@seed/api'
import { DataQualityUtils } from './data-quality.utils'

describe('DataQualityUtils.getRangeText', () => {
  const bounds: unknown[] = []
  const transloco = {
    translate: (key: string, params: unknown) => {
      bounds.push(params)
      return key
    },
  } as unknown as TranslocoService
  const boundsOf = (rule: Partial<Rule>) => {
    bounds.length = 0
    DataQualityUtils.getRangeText({ cross_cycle: false, min: null, max: null, severity: 0, units: '', ...rule } as Rule, transloco)
    return bounds[0]
  }

  it('shows the dates of a date rule, even with only one', () => {
    expect(boundsOf({ data_type: 2, min: 20200131, max: 20261231 })).toMatchObject({ min: 'Jan 31, 2020', max: 'Dec 31, 2026' })
    expect(boundsOf({ data_type: 2, max: 20261231 })).toMatchObject({ value: 'Dec 31, 2026' })
  })

  it('separates the thousands of numbers, but not years', () => {
    expect(boundsOf({ data_type: 0, max: 7000000 })).toMatchObject({ value: (7000000).toLocaleString() })
    expect(boundsOf({ data_type: 3, min: 1700, max: 2026 })).toMatchObject({ min: '1700', max: '2026' })
  })
})
