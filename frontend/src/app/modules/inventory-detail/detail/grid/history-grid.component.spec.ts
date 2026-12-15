import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { Router } from '@angular/router'
import { TranslocoService } from '@jsverse/transloco'
import { of } from 'rxjs'
import type { Column } from '@seed/api'
import { InventoryService } from '@seed/api'
import { ConfigService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import type { Profile, ProfileColumn, State, ViewResponse } from 'app/modules/inventory/inventory.types'
import { HistoryGridComponent } from './history-grid.component'

describe('HistoryGridComponent', () => {
  let component: HistoryGridComponent

  const column = (id: number, column_name: string, display_name: string, extra: Partial<Column> = {}) =>
    ({ id, column_name, display_name, is_extra_data: false, derived_column: null, ...extra }) as Column
  const profileColumn = (id: number, column_name: string, display_name: string, order: number) =>
    ({ id, column_name, display_name, order }) as ProfileColumn
  const state = (values: Record<string, unknown>) => ({ extra_data: {}, derived_data: {}, ...values }) as unknown as State

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        { provide: ConfigService, useValue: { gridTheme$: of({ withParams: () => ({}) }) } },
        { provide: InventoryService, useValue: {} },
        { provide: MatDialog, useValue: {} },
        { provide: Router, useValue: {} },
        { provide: SnackBarService, useValue: {} },
        { provide: TranslocoService, useValue: { translate: (key: string) => key } },
      ],
    })
    component = TestBed.runInInjectionContext(() => new HistoryGridComponent())
    component.columns = [
      column(1, 'site_eui', 'Site EUI'),
      column(2, 'address_line_1', 'Address Line 1'),
      column(3, 'format', 'Format', { is_extra_data: true }),
      column(4, 'Score', 'Score', { derived_column: 1 }),
    ]
    component.view = {
      state: state({ site_eui: 12.5, address_line_1: '1 Main St', extra_data: { format: 'Store' }, derived_data: { Score: -3 } }),
      history: [{ filename: 'import.csv', state: state({ site_eui: 10, address_line_1: '1 Main St', derived_data: { Score: 4 } }) }],
    } as unknown as ViewResponse
  })

  const fields = () => component.rowData.map((row) => row.field)

  it("shows a profile's fields in the profile's order", () => {
    component.currentProfile = {
      columns: [
        profileColumn(2, 'address_line_1', 'Address Line 1', 3),
        profileColumn(1, 'site_eui', 'Site EUI', 1),
        profileColumn(3, 'format', 'Format', 2),
      ],
    } as Profile
    component.getHistory()

    expect(fields()).toEqual(['Site EUI', 'Format', 'Address Line 1'])
    // without reordering the profile's own columns
    expect(component.currentProfile.columns.map((c) => c.order)).toEqual([3, 1, 2])
  })

  it('shows canonical fields alphabetically without a profile', () => {
    component.currentProfile = null
    component.getHistory()

    expect(fields()).toEqual(['Address Line 1', 'Score', 'Site EUI'])
  })

  // A number in the first row would otherwise make AG Grid format the column's text as 'Invalid Number'
  it("doesn't infer the value columns' types", () => {
    component.currentProfile = null
    component.getHistory()

    const valueColumns = component.columnDefs.filter(({ field }) => field === 'state' || field === 'import.csv')
    expect(valueColumns.length).toBe(2)
    expect(valueColumns.every(({ cellDataType }) => cellDataType === false)).toBe(true)
  })

  it("shows extra data and derived columns' values", () => {
    component.currentProfile = { columns: [profileColumn(3, 'format', 'Format', 1), profileColumn(4, 'Score', 'Score', 2)] } as Profile
    component.getHistory()

    expect(component.rowData.map(({ state }) => state)).toEqual(['Store', -3])
    expect(component.rowData[1]['import.csv']).toBe(4)
    expect(component.rowData[1].changed).toBe(true)
  })

  it('identifies derived columns by ID when different tables have the same column name', () => {
    component.columns.push(column(5, 'site_eui', 'Tax Lot Site EUI', { table_name: 'TaxLotState', derived_column: 2 }))
    component.view.state.derived_data = { ...component.view.state.derived_data, site_eui: 99 }
    component.view.history[0].state.derived_data = { ...component.view.history[0].state.derived_data, site_eui: 88 }

    for (const profile of [
      null,
      { columns: [profileColumn(1, 'site_eui', 'Site EUI', 1), profileColumn(5, 'site_eui', 'Tax Lot Site EUI', 2)] } as Profile,
    ]) {
      component.currentProfile = profile
      component.getHistory()

      const property = component.rowData.find((row) => row.field === 'Site EUI')
      const taxLot = component.rowData.find((row) => row.field === 'Tax Lot Site EUI')
      expect([property.state, property['import.csv'], property.derived_column]).toEqual([12.5, 10, false])
      expect([taxLot.state, taxLot['import.csv'], taxLot.derived_column]).toEqual([99, 88, true])
    }
  })
})
