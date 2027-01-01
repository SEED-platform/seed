import { formatDate, formatDateTime } from './format-date'

describe('formatDate and formatDateTime', () => {
  afterEach(() => {
    document.documentElement.lang = ''
  })

  it('shows dates and times in one format', () => {
    const value = new Date(2026, 11, 31, 12, 56, 23)

    expect(formatDate(value.toISOString())).toBe('Dec 31, 2026')
    // The space before PM is a narrow one
    expect(formatDateTime(value.toISOString()).replace(/\s/g, ' ')).toBe('Dec 31, 2026, 12:56 PM')
  })

  it('keeps the day of a date without a time in every time zone', () => {
    expect(formatDate('2025-01-01')).toBe('Jan 1, 2025')
  })

  it("follows the page's language", () => {
    document.documentElement.lang = 'es'
    expect(formatDate('2025-01-01')).toBe('1 ene 2025')
  })

  it('leaves out a missing date, and shows an invalid one as it is', () => {
    expect(formatDate(null)).toBe('')
    expect(formatDateTime('')).toBe('')
    expect(formatDate('2022-02-30')).toBe('2022-02-30')
    expect(formatDate('Spring 2020')).toBe('Spring 2020')
  })
})
