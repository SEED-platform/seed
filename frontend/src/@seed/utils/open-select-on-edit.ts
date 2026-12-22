import type { ICellEditorParams } from 'ag-grid-community'

/**
 * agSelectCellEditor only opens its list when editing starts with Enter or a typed character, so a single click would
 * need a second one. Treat every other start (a click, F2, etc.) as Enter so the list opens right away.
 */
export const openSelectOnEdit = ({ eventKey }: Pick<ICellEditorParams, 'eventKey'>) => ({
  eventKey: eventKey?.length === 1 ? eventKey : 'Enter',
})
