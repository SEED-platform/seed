import type { ICellEditorParams } from 'ag-grid-community'
import { AutocompleteCellComponent } from './autocomplete.component'

describe('AutocompleteCellComponent', () => {
  const create = () => {
    const component = new AutocompleteCellComponent()
    component.agInit({ value: '', values: ['Address Line 1', 'Building Count', 'Count Total'] } as ICellEditorParams & { values: string[] })
    return component
  }

  it('matches any part of an option, ignoring case', () => {
    const component = create()
    component.inputCtrl.setValue('count')
    expect(component.filteredOptions).toEqual(['Building Count', 'Count Total'])
  })

  it('offers every option when the input is cleared', () => {
    const component = create()
    component.inputCtrl.setValue('zzz')
    expect(component.filteredOptions).toEqual([])
    component.inputCtrl.setValue(null)
    expect(component.filteredOptions).toHaveLength(3)
  })
})
