import { openSelectOnEdit } from './open-select-on-edit'

describe('openSelectOnEdit', () => {
  it('opens the select list unless editing started with a typed character', () => {
    expect(openSelectOnEdit({ eventKey: null })).toEqual({ eventKey: 'Enter' })
    expect(openSelectOnEdit({ eventKey: 'F2' })).toEqual({ eventKey: 'Enter' })
    expect(openSelectOnEdit({ eventKey: 'Enter' })).toEqual({ eventKey: 'Enter' })
    expect(openSelectOnEdit({ eventKey: 't' })).toEqual({ eventKey: 't' })
  })
})
