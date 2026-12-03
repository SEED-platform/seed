/*
 * True when a set of record values disagree. Missing, null and empty values are treated as the same "no value", but a
 * value in one record and no value in another counts as a difference (as in the old UI's merge/cycle highlighting).
 */
export const valuesDiffer = (values: unknown[]): boolean => {
  const normalized = values.map((value) => (value === undefined || value === null || value === '' ? null : JSON.stringify(value)))
  return new Set(normalized).size > 1
}

// Translucent yellows used to flag differing values (same as the Portfolio Summary baseline columns), readable in both themes
export const DIFFERENCE_CELL_STYLE = { backgroundColor: 'rgba(234,179,8,0.15)' }
export const DIFFERENCE_HEADER_STYLE = { backgroundColor: 'rgba(234,179,8,0.35)' }
