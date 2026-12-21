import { sanitizeEmailHtml } from './sanitize-email-html'

describe('sanitizeEmailHtml', () => {
  it('removes scripts, event handlers, and script URLs', () => {
    const html = [
      '<img src="x" onerror="alert(1)">',
      '<script>alert(2)</script>',
      '<a href="java\tscript:alert(3)">a</a>',
      '<svg onload="alert(4)"></svg>',
      '<iframe srcdoc="<script>alert(5)</script>"></iframe>',
      '<meta http-equiv="refresh" content="0;url=https://example.com">',
      '<noscript><p title="</noscript><img src=x onerror=alert(6)>"></p></noscript>',
    ].join('')

    const sanitized = sanitizeEmailHtml(html)

    expect(sanitized).toBe('<img src="x"><a>a</a>')
  })

  it('keeps email formatting', () => {
    const html
      = '<table style="width: 100%"><tbody><tr><td style="color: red">Hi {{first_name}}</td></tr></tbody></table>'
        + '<img src="https://example.com/logo.png" alt="Logo"><a href="mailto:info@example.com">Contact</a>'

    expect(sanitizeEmailHtml(html)).toBe(html)
  })

  it('handles empty content', () => {
    expect(sanitizeEmailHtml('')).toBe('')
    expect(sanitizeEmailHtml(null)).toBe('')
  })
})
