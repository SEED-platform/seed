import { agGridHeight } from './ag-grid-height'

describe('agGridHeight', () => {
  it('fits the header, borders, and every row', () => {
    expect(agGridHeight(0)).toBe(51)
    expect(agGridHeight(1)).toBe(93)
    expect(agGridHeight(3)).toBe(177)
  })

  it('stops at the maximum height', () => {
    expect(agGridHeight(20, 500)).toBe(500)
    expect(agGridHeight(2, 500)).toBe(135)
  })
})
