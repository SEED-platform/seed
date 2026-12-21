const PDF_TYPE = 'application/pdf'
const TEXT_TYPE = 'text/plain;charset=utf-8'

// The files a browser can show as they are. Anything else is only downloaded
const VIEWABLE_TYPES = new Map<string, string>([
  ['pdf', PDF_TYPE],
  ['txt', TEXT_TYPE],
  ['md', TEXT_TYPE],
  ['xml', TEXT_TYPE],
  ['idf', TEXT_TYPE],
  ['osm', TEXT_TYPE],
  ['dxf', TEXT_TYPE],
])

/**
 * The type to show a file in a browser tab as, from its name, or null if it should only be downloaded.
 *
 * Members upload these files, so the type is chosen here, never taken from the file or the server: a file that is an
 * HTML page, an SVG, or XML with a stylesheet must show as plain text, or it would run from SEED's origin
 */
export const viewableType = (filename: string): string | null => {
  const dot = filename.lastIndexOf('.')
  if (dot === -1) return null
  return VIEWABLE_TYPES.get(filename.slice(dot + 1).toLowerCase()) ?? null
}
