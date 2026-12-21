import { TestBed } from '@angular/core/testing'
import type { GridApi } from 'ag-grid-community'
import type { MockedObject } from 'vitest'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import type { FiltersSorts } from '../../../inventory/inventory.types'
import { FilterSortChipsComponent } from './filter-sort-chips.component'

const createComponent = (translations: Record<string, string> = {}) => {
  TestBed.configureTestingModule({ imports: [getTranslocoTestingModule(translations)] })
  return TestBed.runInInjectionContext(() => new FilterSortChipsComponent())
}

describe('FilterSortChipsComponent removing chips', () => {
  const filters = {
    address_line_1_1: { filterType: 'text', type: 'contains', filter: 'Main' },
    removed_column_2: { filterType: 'number', type: 'equals', filter: 1 },
  }
  let component: FilterSortChipsComponent
  let gridApi: MockedObject<GridApi>
  let removed: FiltersSorts[]

  beforeEach(() => {
    gridApi = {
      getFilterModel: vi.fn().mockName('GridApi.getFilterModel'),
      setFilterModel: vi.fn().mockName('GridApi.setFilterModel'),
      getColumnState: vi.fn().mockName('GridApi.getColumnState'),
      applyColumnState: vi.fn().mockName('GridApi.applyColumnState'),
    } as unknown as MockedObject<GridApi>
    gridApi.getFilterModel.mockReturnValue({ address_line_1_1: { ...filters.address_line_1_1 } })
    gridApi.getColumnState.mockReturnValue([{ colId: 'site_eui_3', sort: 'desc' }])
    component = createComponent()
    component.gridApi = gridApi
    component.type = 'properties'
    component.userSettings = { filters: { properties: filters }, sorts: { properties: ['-site_eui_3', 'removed_column_2'] } }
    removed = []
    component.savedFilterSortRemoved.subscribe((filtersSorts) => removed.push(filtersSorts))
  })

  it("removes the grid's filters and sorts from the grid", () => {
    component.removeFilter('address_line_1_1')
    component.removeSort('site_eui_3')

    expect(gridApi.setFilterModel).toHaveBeenCalledWith({})
    expect(gridApi.applyColumnState).toHaveBeenCalledWith({ state: [{ colId: 'site_eui_3', sort: null }] })
    expect(removed).toEqual([])
  })

  // e.g., on columns outside the profile, which only the server applies
  it("removes saved filters and sorts the grid doesn't have from the saved ones", () => {
    component.removeFilter('removed_column_2')
    component.removeSort('removed_column_2')

    expect(removed).toEqual([
      { filters: { address_line_1_1: filters.address_line_1_1 }, sorts: ['-site_eui_3', 'removed_column_2'] },
      { filters, sorts: ['-site_eui_3'] },
    ])
    expect(gridApi.setFilterModel).not.toHaveBeenCalled()
    expect(gridApi.applyColumnState).not.toHaveBeenCalled()
  })
})

describe('FilterSortChipsComponent sort chips', () => {
  it('names a sort of a shortcut column by its translated heading', () => {
    const component = createComponent({ Notes: 'Remarques' })
    component.type = 'properties'
    component.columns = []
    component.columnDefs = [{ field: 'site_eui_3', headerName: 'Site EUI' }]
    component.userSettings = { sorts: { properties: ['-notes_count', 'meters_exist_indicator', '-site_eui_3'] } }

    component.getSortChips()

    expect(component.sortChips.map(({ original, displayName }) => [original, displayName])).toEqual([
      ['notes_count', 'Remarques desc'],
      ['meters_exist_indicator', 'Meters asc'],
      ['site_eui_3', 'Site EUI desc'],
    ])
  })
})
