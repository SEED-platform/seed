import { TestBed } from '@angular/core/testing'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { columnNameWithIcon, ColumnTypeLegendComponent } from './column-type'

describe('columnNameWithIcon', () => {
  it('puts the type icon after the name in a row that centers it, named for screen readers', () => {
    const cell = columnNameWithIcon('Nickname <b>', 'extraData', 'Extra Data Column')

    expect(cell.className).toContain('items-center')
    expect(cell.textContent).toBe('Nickname <b>emergency')
    expect(cell.querySelector('b')).toBeNull()
    const icon = cell.querySelector('.material-icons')
    expect(icon.textContent).toBe('emergency')
    expect(icon.getAttribute('role')).toBe('img')
    expect(icon.getAttribute('aria-label')).toBe('Extra Data Column')
  })

  it('uses the link icon for derived columns', () => {
    expect(columnNameWithIcon('EUI Ratio', 'derived', 'Derived Column').querySelector('.material-icons').textContent).toBe('link')
  })
})

describe('ColumnTypeLegendComponent', () => {
  const render = async (inputs: { derived?: boolean } = {}) => {
    await TestBed.configureTestingModule({ imports: [ColumnTypeLegendComponent, getTranslocoTestingModule()] }).compileComponents()
    const fixture = TestBed.createComponent(ColumnTypeLegendComponent)
    for (const [name, value] of Object.entries(inputs)) fixture.componentRef.setInput(name, value)
    fixture.detectChanges()
    return (fixture.nativeElement as HTMLElement).textContent
  }

  it('explains both column types', async () => {
    const text = await render()
    expect(text).toContain('Extra Data Column')
    expect(text).toContain('Derived Column')
  })

  it('leaves out a type that the grid does not show', async () => {
    const text = await render({ derived: false })
    expect(text).toContain('Extra Data Column')
    expect(text).not.toContain('Derived Column')
  })
})
