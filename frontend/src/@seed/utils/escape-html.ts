/**
 * Escapes a value for use in an HTML string, as text or in a quoted attribute. Use it for every value interpolated
 * into HTML built as a string, e.g., by an ag-grid `cellRenderer` that returns a string (ag-grid inserts the string
 * as HTML, without Angular's sanitization), since names, notes, and field values are user data
 */
export const escapeHtml = (value: string | number | boolean | null | undefined): string =>
  String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;')
