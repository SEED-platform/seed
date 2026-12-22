import type { CellValueChangedEvent, ColDef, ColGroupDef, ICellEditorParams, ICellRendererParams, ValueFormatterParams } from 'ag-grid-community'
import { EditHeaderComponent } from '@seed/components'
import { AutocompleteCellComponent } from '@seed/components/ag-grid/autocomplete.component'
import { escapeHtml } from '@seed/utils'
import { dataTypeOptions, unitMap } from './constants'

// Special cases
const canEdit = (to_data_type: string, field: string, isNewColumn: boolean): boolean => {
  const editMap: Record<string, boolean> = {
    to_data_type: isNewColumn,
    to_table_name: true,
    from_units: ['EUI', 'Area', 'GHG', 'GHG Intensity', 'Water use', 'WUI'].includes(to_data_type),
  }

  return editMap[field]
}

const dropdownRenderer = (params: ICellRendererParams) => {
  // show the translated label (from the column's valueFormatter) when there is one
  const value = (params.valueFormatted ?? params.value) as string
  const data = params.data as { to_data_type: string; isNewColumn: boolean }
  const field = params.colDef.field

  if (!canEdit(data.to_data_type, field, data.isNewColumn)) {
    return escapeHtml(value)
  }

  return `
    <div class="flex justify-between -ml-3 w-[115%] h-full cursor-pointer">
      <span class="px-2">${escapeHtml(value)}</span>
      <span class="material-icons text-secondary">arrow_drop_down</span>
    </div>
  `
}

const canEditClass = 'bg-primary/25'

/**
 * agSelectCellEditor only opens its list when editing starts with Enter or a typed character, so a single click would
 * need a second one. Treat every other start (a click, F2, etc.) as Enter so the list opens right away.
 */
export const openSelectOnEdit = ({ eventKey }: Pick<ICellEditorParams, 'eventKey'>) => ({
  eventKey: eventKey?.length === 1 ? eventKey : 'Enter',
})

const getColumnOptions = (params: ICellRendererParams, propertyColumnNames: string[], taxlotColumnNames: string[]) => {
  const data = params.data as { to_table_name: 'Property' | 'Tax Lot' }
  const to_table_name = data.to_table_name
  if (to_table_name === 'Tax Lot') {
    return taxlotColumnNames
  }
  return propertyColumnNames
}

export const buildColumnDefs = (
  propertyColumnNames: string[],
  taxlotColumnNames: string[],
  uploadedFilename: string,
  seedHeaderChange: (event: CellValueChangedEvent) => void,
  dataTypeChange: (event: CellValueChangedEvent) => void,
  validateData: (event?: CellValueChangedEvent) => void,
  translate: (key: string) => string,
): (ColDef | ColGroupDef)[] => {
  // option values stay in English (they are compared and mapped to API values); only their labels are translated
  const translateValue = ({ value }: ValueFormatterParams<unknown, string>) => (value ? translate(value) : '')

  const seedCols: ColDef[] = [
    { field: 'isExtraData', hide: true },
    { field: 'isNewColumn', hide: true },
    { field: 'to_field', hide: true },
    // OMIT
    {
      field: 'omit',
      headerName: translate('Omit'),
      cellEditor: 'agCheckboxCellEditor',
      editable: true,
      width: 70,
      onCellValueChanged: validateData,
    },
    {
      field: 'to_table_name',
      headerName: translate('Inventory Type'),
      headerComponent: EditHeaderComponent,
      headerComponentParams: {
        name: translate('Inventory Type'),
      },
      cellEditor: 'agSelectCellEditor',
      cellEditorParams: (params: ICellEditorParams) => ({ ...openSelectOnEdit(params), values: ['Property', 'Tax Lot'] }),
      valueFormatter: translateValue,
      cellRenderer: dropdownRenderer,
      editable: true,
      cellClass: canEditClass,
    },
    // SEED HEADER
    {
      field: 'to_field_display_name',
      headerName: translate('SEED Header'),
      cellEditor: AutocompleteCellComponent,
      cellEditorParams: (params: ICellRendererParams) => {
        return { values: getColumnOptions(params, propertyColumnNames, taxlotColumnNames) }
      },
      headerComponent: EditHeaderComponent,
      headerComponentParams: {
        name: translate('SEED Header'),
      },
      onCellValueChanged: seedHeaderChange,
      editable: true,
      cellClass: canEditClass,
    },
  ]

  const fileCols: ColDef[] = [
    // DATA TYPE: Editable if isExtraData is true
    {
      field: 'to_data_type',
      headerName: translate('Data Type'),
      headerComponent: EditHeaderComponent,
      headerComponentParams: {
        name: translate('Data Type'),
      },
      cellEditor: 'agSelectCellEditor',
      cellEditorParams: (params: ICellEditorParams) => ({ ...openSelectOnEdit(params), values: dataTypeOptions }),
      valueFormatter: translateValue,
      cellRenderer: dropdownRenderer,
      editable: (params) => {
        const data = params?.data as { isNewColumn: boolean }
        return canEdit(null, 'to_data_type', data.isNewColumn)
      },
      onCellValueChanged: dataTypeChange,
      cellClass: (params) => {
        const data = params?.data as { isNewColumn: boolean }
        return canEdit(null, 'to_data_type', data.isNewColumn) ? canEditClass : ''
      },
    },
    /* UNITS: Only editable for Area, EUI, GHG, GHGI, Water use, WUI
     * Dropdowns are populated based on a unit type map
     */
    {
      field: 'from_units',
      headerName: translate('Units'),
      headerComponent: EditHeaderComponent,
      headerComponentParams: {
        name: translate('Units'),
      },
      cellEditor: 'agSelectCellEditor',
      cellEditorParams: (params: ICellEditorParams<{ to_data_type: string }>) => ({
        ...openSelectOnEdit(params),
        values: unitMap[params.data.to_data_type] ?? [],
      }),
      cellRenderer: dropdownRenderer,
      editable: (params) => {
        const data = params?.data as { to_data_type: string }
        return canEdit(data.to_data_type, 'from_units', null)
      },
      cellClass: (params) => {
        const data = params?.data as { to_data_type: string }
        return canEdit(data.to_data_type, 'from_units', null) ? canEditClass : ''
      },
    },
    { field: 'from_field', headerName: translate('Data File Header') },
    // The values' types vary by row, so don't let AG Grid infer one (e.g., text would be blank in a column it treats as dates)
    { field: 'row1', headerName: translate('Row 1'), cellDataType: false },
    { field: 'row2', headerName: translate('Row 2'), cellDataType: false },
    { field: 'row3', headerName: translate('Row 3'), cellDataType: false },
    { field: 'row4', headerName: translate('Row 4'), cellDataType: false },
    { field: 'row5', headerName: translate('Row 5'), cellDataType: false },
  ]

  const columnDefs = [
    { headerName: 'SEED', children: seedCols } as ColGroupDef,
    { headerName: uploadedFilename, children: fileCols } as ColGroupDef,
  ]

  return columnDefs
}
