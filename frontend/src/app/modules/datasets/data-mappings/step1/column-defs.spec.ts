import type { ColDef, ColGroupDef } from 'ag-grid-community'
import { buildColumnDefs } from './column-defs'

type EditorParamsFn = (params: { eventKey: string | null; data?: Record<string, unknown> }) => Record<string, unknown>

describe('Data mapping column defs', () => {
  const columns = (buildColumnDefs([], [], 'file.csv', vi.fn(), vi.fn(), vi.fn(), (key) => key) as ColGroupDef[]).flatMap(
    (group) => group.children as ColDef[],
  )
  const editorParams = (field: string) => columns.find((c) => c.field === field).cellEditorParams as EditorParamsFn

  it('opens every dropdown column on a click', () => {
    expect(editorParams('to_table_name')({ eventKey: null })).toEqual({ eventKey: 'Enter', values: ['Property', 'Tax Lot'] })
    expect(editorParams('to_data_type')({ eventKey: null })).toMatchObject({ eventKey: 'Enter' })
    expect(editorParams('from_units')({ eventKey: null, data: { to_data_type: 'Area' } })).toEqual({
      eventKey: 'Enter',
      values: ['ft²', 'm²'],
    })
  })
})
