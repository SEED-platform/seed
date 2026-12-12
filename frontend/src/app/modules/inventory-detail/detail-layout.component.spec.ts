import type { NavigationItem } from '@seed/components'
import { DetailLayoutComponent } from './detail-layout.component'

describe('DetailLayoutComponent navigation', () => {
  const item = (title: string): NavigationItem => ({ title, type: 'basic' })
  const items = { detail: item('Detail'), notes: item('Notes'), agent: item('Query Agent'), sensors: item('Sensors') }

  const menu = ({ type, agentEnabled }: { type: string; agentEnabled: boolean }) => {
    // Without Angular, which building the menu doesn't use
    const layout = Object.assign(Object.create(DetailLayoutComponent.prototype) as DetailLayoutComponent, {
      type,
      agentEnabled,
      displayName: 'Property',
      detail: items.detail,
      notes: items.notes,
      agent: items.agent,
      propertyChildren: [items.detail, items.notes, items.sensors],
      taxlotChildren: [items.detail, items.notes],
    })
    return layout.buildNavigationMenu()[0].children.map(({ title }) => title)
  }

  it('links to the agent after the notes of a property when the agent is on', () => {
    expect(menu({ type: 'properties', agentEnabled: true })).toEqual(['Detail', 'Notes', 'Query Agent', 'Sensors'])
  })

  it('does not link to the agent when it is off', () => {
    expect(menu({ type: 'properties', agentEnabled: false })).toEqual(['Detail', 'Notes', 'Sensors'])
  })

  it('does not link to the agent for tax lots', () => {
    expect(menu({ type: 'taxlots', agentEnabled: true })).toEqual(['Detail', 'Notes'])
  })
})
