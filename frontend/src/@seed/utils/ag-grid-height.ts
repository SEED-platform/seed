// What a default-theme ag-grid draws around its rows: the 48px header and its 1px bottom border, and the grid's 1px top
// and bottom borders
const AG_GRID_ROW_HEIGHT = 42
const AG_GRID_CHROME_HEIGHT = 51

/**
 * The height for an ag-grid that shows all its rows without a vertical scrollbar, up to maxHeight (past which it
 * scrolls)
 */
export const agGridHeight = (rowCount: number, maxHeight = Number.POSITIVE_INFINITY): number =>
  Math.min(rowCount * AG_GRID_ROW_HEIGHT + AG_GRID_CHROME_HEIGHT, maxHeight)
