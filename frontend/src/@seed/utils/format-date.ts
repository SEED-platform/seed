// new Date('YYYY-MM-DD') is UTC midnight (the previous day in US time zones), so read date-only strings as local dates
export const parseDate = (value: Date | string): Date => {
  const [, y, m, d] = (typeof value === 'string' && /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)) || []
  if (!y) return new Date(value)
  const date = new Date(+y, +m - 1, +d)
  // Reject impossible dates like 2022-02-30 instead of rolling them over to another day
  return date.getMonth() === +m - 1 ? date : new Date(NaN)
}

const format = (value: Date | string | null | undefined, options: Intl.DateTimeFormatOptions): string => {
  if (!value) return ''
  // Browsers also read a date out of other text, e.g., January 1 for 'Spring 2020'
  if (typeof value === 'string' && !/^\d{4}-\d{2}-\d{2}/.test(value)) return value
  const date = parseDate(value)
  // The page's language follows the user's (app.config.ts)
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString(document.documentElement.lang || 'en-US', options)
}

/** How every date without a time is shown, e.g., 'Dec 31, 2026'. Any other text is shown as it is. */
export const formatDate = (value: Date | string | null | undefined): string => format(value, { dateStyle: 'medium' })

/** How every date with a time is shown, e.g., 'Dec 31, 2026, 12:56 PM', in the user's time zone */
export const formatDateTime = (value: Date | string | null | undefined): string => format(value, { dateStyle: 'medium', timeStyle: 'short' })
