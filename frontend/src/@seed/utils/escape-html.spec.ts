import { escapeHtml } from './escape-html'

describe('escapeHtml', () => {
  it('escapes markup and both kinds of quotes', () => {
    expect(escapeHtml('<img src=x onerror="a(\'b\')">&')).toBe('&lt;img src=x onerror=&quot;a(&#39;b&#39;)&quot;&gt;&amp;')
  })

  it('stringifies other values, and treats null and undefined as empty', () => {
    expect(escapeHtml(42)).toBe('42')
    expect(escapeHtml(false)).toBe('false')
    expect(escapeHtml(null)).toBe('')
    expect(escapeHtml(undefined)).toBe('')
  })

  it('leaves text without special characters unchanged', () => {
    expect(escapeHtml('Main St. 100 → 200')).toBe('Main St. 100 → 200')
  })
})
