import type { AutoSizeStrategy } from 'ag-grid-community'

/** A grid's `autoSizeStrategy` that fits its columns to their contents, and widens them to fill any space left */
export const AUTO_SIZE_COLUMNS: AutoSizeStrategy = { type: 'fitCellContents', continuous: true, scaleUpToFitGridWidth: true }
