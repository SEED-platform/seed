import { downloadBlob } from './download-blob'

// Quote every field and double embedded quotes (RFC 4180), so commas, quotes, and newlines survive
const csvField = (value: unknown) => {
  const text = value == null ? '' : typeof value === 'string' ? value : JSON.stringify(value)
  return `"${text.replaceAll('"', '""')}"`
}

// A spreadsheet runs a cell that starts with one of these as a formula, so text that is not ours (a model's, or a record's)
// gets an apostrophe, which the spreadsheet does not show. A plain number such as -5 is not text.
const FORMULA_START = /^[=+\-@\t\r]/
const PLAIN_NUMBER = /^[-+]?\d[\d,]*(\.\d+)?%?$/

export const neutralizeCsvFormula = (value: string): string => {
  return FORMULA_START.test(value) && !PLAIN_NUMBER.test(value) ? `'${value}` : value
}

/**
 * Saves rows of fields (the first is usually the header) as `title`.csv, for a table whose columns can't be keys of a record
 */
export const csvDownloadRows = ({ title, rows }: { title: string; rows: unknown[][] }) => {
  if (!rows.length) return

  const csv = rows.map((fields) => fields.map(csvField).join(',')).join('\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
  downloadBlob(blob, `${title}.csv`)
}

export const csvDownload = (title: string, data: Record<string, unknown>[]) => {
  if (!data.length) return

  const headers = Object.keys(data[0])
  csvDownloadRows({ title, rows: [headers, ...data.map((row) => headers.map((header) => row[header]))] })
}
